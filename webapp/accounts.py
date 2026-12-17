"""Accounts of the login demo site (/site), kept in the DynamoDB table rba-accounts.

One item per account:
  username     partition key, lower case
  pw           "scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>"
  created      epoch seconds
  pending_mfa  {code_hash, salt, expires, attempts, event_id}   only while a step-up is open

The risk engine knows the account as user_id "site:<username>", so it cannot collide with the
generated demo users (u02941, ...).
"""
import hashlib
import hmac
import re
import secrets
import time

from botocore.exceptions import ClientError

TABLE_NAME = "rba-accounts"
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
MIN_PASSWORD = 8
MAX_PASSWORD = 128  # scrypt cost must not depend on what an attacker sends
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}
MFA_TTL_S = 300
MFA_MAX_ATTEMPTS = 5

_table = None


def table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(TABLE_NAME)
    return _table


def normalize_username(name):
    """Lower-cased username, or None when it is not 3-32 characters of [a-z0-9_.-]."""
    if not isinstance(name, str):
        return None
    name = name.strip().lower()
    return name if USERNAME_RE.match(name) else None


def user_id(username):
    return "site:" + username


def password_problem(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        return f"password must have at least {MIN_PASSWORD} characters"
    if len(password) > MAX_PASSWORD:
        return f"password must have at most {MAX_PASSWORD} characters"
    return None


def _scrypt(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, **SCRYPT)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${_scrypt(password, salt).hex()}"


def verify_password(password, stored):
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt" or (int(n), int(r), int(p)) != (SCRYPT["n"], SCRYPT["r"], SCRYPT["p"]):
            return False
        return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))
    except (ValueError, AttributeError):
        return False


_DUMMY = None


def create(username, password):
    """Create the account. False when the username is taken (conditional put, so no race)."""
    try:
        table().put_item(
            Item={"username": username, "pw": hash_password(password), "created": int(time.time())},
            ConditionExpression="attribute_not_exists(username)")
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def get(username):
    return table().get_item(Key={"username": username}).get("Item")


def check_password(username, password):
    """(account exists, password correct). Unknown users cost the same time as wrong passwords."""
    global _DUMMY
    item = get(username) if username else None
    if item is None:
        _DUMMY = _DUMMY or hash_password("dummy-password")
        verify_password(password if isinstance(password, str) else "", _DUMMY)
        return False, False
    return True, verify_password(password if isinstance(password, str) else "", item.get("pw", ""))


# ------------------------------------------------------------------ simulated SMS code (step-up)
def _code_hash(code, salt):
    return hashlib.sha256(bytes.fromhex(salt) + code.encode()).hexdigest()


def start_mfa(username, event_id, now=None):
    """Open a step-up for this event. Returns the 6-digit code (a real system would text it)."""
    code = f"{secrets.randbelow(10 ** 6):06d}"
    salt = secrets.token_hex(8)
    pending = {"code_hash": _code_hash(code, salt), "salt": salt, "event_id": event_id,
               "expires": int((now or time.time()) + MFA_TTL_S), "attempts": 0}
    table().update_item(Key={"username": username}, UpdateExpression="SET pending_mfa = :p",
                        ExpressionAttributeValues={":p": pending})
    return code


def check_mfa(username, event_id, code, now=None):
    """'ok', 'bad_code', 'expired', 'too_many_attempts' or 'no_pending' (wrong event or nothing open).

    Every try is counted first, atomically, so parallel guesses cannot beat the 5-attempt limit.
    """
    now = int(now or time.time())
    try:
        table().update_item(
            Key={"username": username},
            UpdateExpression="SET pending_mfa.attempts = pending_mfa.attempts + :one",
            ConditionExpression="pending_mfa.event_id = :e AND pending_mfa.attempts < :max",
            ExpressionAttributeValues={":one": 1, ":e": event_id, ":max": MFA_MAX_ATTEMPTS})
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        item = get(username) or {}
        pend = item.get("pending_mfa")
        if not pend or pend.get("event_id") != event_id:
            return "no_pending"
        return "too_many_attempts"
    pend = (get(username) or {}).get("pending_mfa")
    if not pend or pend.get("event_id") != event_id:
        return "no_pending"
    if now > int(pend["expires"]):
        return "expired"
    if not isinstance(code, str) or not hmac.compare_digest(_code_hash(code.strip(), pend["salt"]),
                                                            pend["code_hash"]):
        return "bad_code"
    try:  # single use: the code cannot be replayed
        table().update_item(Key={"username": username}, UpdateExpression="REMOVE pending_mfa",
                            ConditionExpression="pending_mfa.event_id = :e",
                            ExpressionAttributeValues={":e": event_id})
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return "no_pending"
        raise
    return "ok"
