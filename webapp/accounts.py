"""Accounts of the login demo site (/site): passwords in Amazon Cognito, step-up codes by e-mail (SES).

Cognito user pool (server side only: the browser never talks to Cognito)
  username = our normalized username, attribute email, password checked by Cognito (ADMIN_USER_PASSWORD_AUTH).
  The tokens Cognito returns are discarded: our risk engine decides ALLOW / STEP_UP / BLOCK, not Cognito.
DynamoDB table rba-accounts (second factor state only)
  username     partition key, lower case
  pending_mfa  {code_hash, salt, expires, attempts, event_id}   only while a step-up is open
SES: the 6-digit step-up code is e-mailed to the account's address; it is never returned to the browser.

The risk engine knows the account as user_id "site:<username>", so it cannot collide with the
generated demo users (u02941, ...).

Environment: USER_POOL_ID, USER_POOL_CLIENT_ID, SES_FROM (verified SES sender address).
"""
import hashlib
import hmac
import os
import re
import secrets
import time

from botocore.exceptions import BotoCoreError, ClientError

TABLE_NAME = "rba-accounts"
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
MIN_PASSWORD = 8
MAX_PASSWORD = 128
MFA_TTL_S = 300
MFA_MAX_ATTEMPTS = 5
MAIL_SUBJECT = "Your sign-in code"

_table = None
_cognito = None  # boto3 clients are created on first use; tests put fakes here
_ses = None


class AccountError(Exception):
    """A problem to show the user: `status` is the HTTP status, str(e) the message."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class EmailNotConfigured(Exception):
    """The step-up code could not be e-mailed. `reason` is one of:
    not_configured (SES_FROM empty), recipient_not_verified (SES sandbox refuses the address),
    send_failed (any other SES failure). The message never holds the address or SES's text."""

    def __init__(self, reason="not_configured"):
        super().__init__(reason)
        self.reason = reason


def table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(TABLE_NAME)
    return _table


def cognito():
    global _cognito
    if _cognito is None:
        import boto3
        _cognito = boto3.client("cognito-idp")
    return _cognito


def ses():
    global _ses
    if _ses is None:
        import boto3
        _ses = boto3.client("sesv2")
    return _ses


def normalize_username(name):
    """Lower-cased username, or None when it is not 3-32 characters of [a-z0-9_.-]."""
    if not isinstance(name, str):
        return None
    name = name.strip().lower()
    return name if USERNAME_RE.match(name) else None


def normalize_email(email):
    """E-mail address without surrounding spaces, or None when it does not look like one."""
    if not isinstance(email, str):
        return None
    email = email.strip()
    return email if len(email) <= 254 and EMAIL_RE.match(email) else None


def mask_email(email):
    """'omar@gmail.com' -> 'o***@gmail.com'"""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def user_id(username):
    return "site:" + username


def password_problem(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        return f"password must have at least {MIN_PASSWORD} characters"
    if len(password) > MAX_PASSWORD:
        return f"password must have at most {MAX_PASSWORD} characters"
    return None


def _code(e):
    return e.response.get("Error", {}).get("Code", "")


def _message(e, default):
    msg = e.response.get("Error", {}).get("Message") or default
    return msg.split(": ", 1)[-1] if msg.startswith("An error occurred") else msg


def signup(username, email, password):
    """Create the account in Cognito. Raises AccountError(409 | 400, message).

    We confirm the account ourselves (AdminConfirmSignUp) and skip Cognito's e-mail confirmation: the demo
    does not need it, and the address is only used for our own step-up codes.
    """
    c = cognito()
    try:
        c.sign_up(ClientId=os.environ["USER_POOL_CLIENT_ID"], Username=username, Password=password,
                  UserAttributes=[{"Name": "email", "Value": email}])
        c.admin_confirm_sign_up(UserPoolId=os.environ["USER_POOL_ID"], Username=username)
    except ClientError as e:
        code = _code(e)
        if code == "UsernameExistsException":
            raise AccountError(409, "this username is taken") from e
        if code in ("InvalidPasswordException", "InvalidParameterException"):
            raise AccountError(400, _message(e, "invalid sign-up data")) from e
        raise


def check_password(username, password):
    """'ok', 'wrong', 'unknown' (no such account) or 'cognito_locked' (Cognito's own lockout).

    Cognito hides whether an account exists (PreventUserExistenceErrors), so after a refusal we ask
    AdminGetUser: unknown users must not create risk-engine records.
    """
    if not username:
        return "unknown"
    if not isinstance(password, str) or not password:  # same answer as a wrong password, no Cognito call
        return "wrong" if get_email(username) is not None else "unknown"
    try:
        cognito().admin_initiate_auth(
            UserPoolId=os.environ["USER_POOL_ID"], ClientId=os.environ["USER_POOL_CLIENT_ID"],
            AuthFlow="ADMIN_USER_PASSWORD_AUTH", AuthParameters={"USERNAME": username, "PASSWORD": password})
        return "ok"  # the tokens in the answer are dropped on purpose
    except ClientError as e:
        code = _code(e)
        if code == "UserNotFoundException":
            return "unknown"
        if code == "NotAuthorizedException":
            if "attempts exceeded" in str(e.response.get("Error", {}).get("Message", "")).lower():
                return "cognito_locked"
            return "wrong" if get_email(username) is not None else "unknown"
        if code == "TooManyFailedAttemptsException":
            return "cognito_locked"  # TooManyRequestsException is API throttling, not a wrong password: re-raised
        if code in ("InvalidParameterException", "UserNotConfirmedException", "PasswordResetRequiredException"):
            return "wrong"
        raise


def get_email(username):
    """The account's e-mail address (AdminGetUser), or None when the account does not exist."""
    try:
        r = cognito().admin_get_user(UserPoolId=os.environ["USER_POOL_ID"], Username=username)
    except ClientError as e:
        if _code(e) == "UserNotFoundException":
            return None
        raise
    attrs = {a["Name"]: a["Value"] for a in r.get("UserAttributes", [])}
    return attrs.get("email") or ""


# ------------------------------------------------------------------ step-up code by e-mail (SES)
def _code_hash(code, salt):
    return hashlib.sha256(bytes.fromhex(salt) + code.encode()).hexdigest()


def get(username):
    return table().get_item(Key={"username": username}).get("Item")


def send_code_email(to, code):
    """E-mail the code with SES. Raises EmailNotConfigured when SES_FROM is empty or the send fails (see `reason`)."""
    sender = os.environ.get("SES_FROM", "")
    if not sender:
        raise EmailNotConfigured("not_configured")
    body = (f"Your sign-in code is {code}\n\nIt expires in {MFA_TTL_S // 60} minutes and can be used once.\n"
            "If you did not try to sign in, ignore this message.\n")
    try:
        ses().send_email(FromEmailAddress=sender, Destination={"ToAddresses": [to]},
                         Content={"Simple": {"Subject": {"Data": MAIL_SUBJECT, "Charset": "UTF-8"},
                                             "Body": {"Text": {"Data": body, "Charset": "UTF-8"}}}})
    except ClientError as e:
        err = e.response.get("Error", {})
        if err.get("Code") == "MessageRejected" and "not verified" in str(err.get("Message", "")).lower():
            raise EmailNotConfigured("recipient_not_verified") from None
        raise EmailNotConfigured("send_failed") from None
    except BotoCoreError:
        raise EmailNotConfigured("send_failed") from None


def start_mfa(username, event_id, email, now=None):
    """Open a step-up for this event and e-mail the 6-digit code to `email`.

    Returns the masked address ("o***@gmail.com") for the page. The code itself is never returned.
    Raises EmailNotConfigured when it cannot be sent; no step-up stays open in that case.
    """
    if not os.environ.get("SES_FROM"):
        raise EmailNotConfigured("not_configured")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    salt = secrets.token_hex(8)
    pending = {"code_hash": _code_hash(code, salt), "salt": salt, "event_id": event_id,
               "expires": int((now or time.time()) + MFA_TTL_S), "attempts": 0}
    table().update_item(Key={"username": username}, UpdateExpression="SET pending_mfa = :p",
                        ExpressionAttributeValues={":p": pending})
    try:
        send_code_email(email, code)
    except EmailNotConfigured:
        table().update_item(Key={"username": username}, UpdateExpression="REMOVE pending_mfa",
                            ConditionExpression="pending_mfa.event_id = :e",
                            ExpressionAttributeValues={":e": event_id})
        raise
    return mask_email(email)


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
