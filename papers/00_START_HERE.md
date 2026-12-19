# The papers in our report

The number of each file is its number in the report. Read the first page (the "Abstract") of 1 and 3 first.

| No. | File | In simple words | Why we use it |
|---|---|---|---|
| 1 | 01_Freeman_2016_Who_Are_You.pdf | Compares each login with what is normal for that user and asks for extra proof only if it looks strange. Tested on LinkedIn logins. | **The main idea behind our smart guard** |
| 2 | 02_Wiefling_2019_Is_This_Really_You.pdf | Tested 8 popular websites to find out how they check risky logins. | Shows that companies keep their methods secret |
| 3 | 03_Wiefling_2023_Pump_Up_Password_Security.pdf | Studied 31.3 million login attempts by 3.3 million users. | **The paper that our public data comes from** |
| 4 | 04_NIST_2020_Zero_Trust_Architecture.pdf | The US government guide to zero trust: check every request. | Explains the "zero trust" part of our topic |
| 5 | 05_Google_2014_BeyondCorp.pdf | How Google stopped trusting people only because they are inside the office network. | A real example of zero trust |
| 6 | No PDF: it is a website. https://docs.aws.amazon.com/cognito/ | Amazon's own sign-in service, which can also check risk. | We compare our idea with it |
| 7 | No PDF: it is data. https://doi.org/10.5281/zenodo.6782156 | The public login data made by the authors of paper 3. | **The public data we tested on** |
| 8 | 08_Makowski_2023_Complexity_Wins.pdf | Tested Google, Amazon and Facebook again in 2023. | A recent paper; the methods are still not published |
| 9 | 09_Unsel_2023_OpenStack.pdf | Put the idea of paper 1 into a real cloud product called OpenStack. | Close to our work; ours runs on AWS |
| 10 | 10_Sasikumar_2026_Hybrid_ML.pdf | Mixes several machine-learning methods to find stolen accounts. Uses the same public data as we do (see the note below). | A new 2026 paper on the same problem |
| 11 | 11_Ombiro_2026_Friction_Control.pdf | Shows that keeping the number of extra checks fixed does not prove the system is safe. Not yet reviewed by other experts (a "preprint"). | Uses the same public data; this is why we report attacks caught and false checks together |

Papers 2, 3, 8 and 9 are the authors' free copies from arXiv, so their page numbers can differ from the published versions.

Note on paper 10: its best result (99.41% precision, 98.04% recall, 98.72% F1) is on the same public data. The paper defines these as macro averages, which count the normal logins and the takeovers as equal classes. It tests on a random 80/20 split (stratified) and does not give the number of takeovers. We report the takeover class on its own, on a split by date, with the counts. So the numbers are not comparable with ours.

## Free download links

On GitHub there are only 3 PDFs (3, 4 and 10), because their rules allow sharing copies. Download the others here, free:

- 1: https://www.ndss-symposium.org/wp-content/uploads/2017/09/who-are-you-statistical-approach-measuring-user-authenticity.pdf
- 2: https://arxiv.org/pdf/2003.07622
- 3: https://arxiv.org/pdf/2206.15139 (licence CC BY 4.0)
- 4: https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207.pdf (free US government publication)
- 5: https://www.usenix.org/system/files/login/articles/login_dec14_02_ward.pdf
- 8: https://arxiv.org/pdf/2308.15156
- 9: https://arxiv.org/pdf/2303.12361
- 10: https://doi.org/10.1371/journal.pone.0349095 (licence CC BY)
- 11: https://arxiv.org/pdf/2612.09077
