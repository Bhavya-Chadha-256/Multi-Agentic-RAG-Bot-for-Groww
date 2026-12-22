# Go-live steps: what only you can do

Everything else is done and on `main`. Do these in order, and tell Claude when each group is done.

**Status, 2026-12-22:** steps 1 to 3 and 7 to 10 are done. Day 1 passed: live validation 20 of 25,
all three required checks pass, and your claims sign-off is recorded. What is left is below, under
"After day 1", then step 11 (submit).

## Before day 1 (about 10 minutes)

### Step 1: Create the Google Doc for the weekly pulse

The course brief requires each week's pulse to be appended to one running Google Doc. When you approve a
pulse, the app also creates a Gmail draft with the pulse and a link to this Doc. The app never sends email,
so the draft waits in Gmail until you press Send.

1. Sign in to Google with the account the MCP server uses: the one you chose when you ran `npm run auth`.
2. Open docs.google.com and create a blank document named **Groww review pulse**.
3. Copy its ID: the part of the URL between `/d/` and `/edit`.

### Step 2: Add three Streamlit secrets

1. Go to share.streamlit.io and open your app's **⋮** menu, then **Settings**, then **Secrets**.
2. Check that a `GROQ_API_KEY = "..."` line is there. If it is missing, add it with your Groq key.
3. Add these lines with your own values:

   ```
   DOC_ID = "the-doc-id-from-step-1"
   DOC_TITLE = "Groww review pulse"
   PULSE_RECIPIENT = "the email address the weekly pulse draft should be addressed to"
   ```

4. Click **Save**. The app restarts.

### Step 3: Put the Groq key on this Mac

Claude runs the day 1 smoke tests and the 25-question live test from this Mac, so they need the key here.

1. Copy this command, paste it into Terminal and press Return:

   ```bash
   cd "/Users/bhavyachadha/Desktop/Graduation Project AI Bootcamp/groww-capstone" && read -rs "K?Groq key: " && printf 'GROQ_API_KEY=%s\n' "$K" > .env && chmod 600 .env && unset K && echo saved
   ```

2. When it asks for the Groq key, copy the key, paste it and press Return. Nothing shows while you paste. It
   prints `saved`. The key is never shown or saved in your Terminal history, and Git ignores the file.

3. Tell Claude **"steps 1 to 3 done"**. Claude checks that the file exists, without reading the key, and that
   the app shows your Doc as the target.

### Step 4: Only if day 1 is after 27 December

The Google sign-in token expires about 7 days after 21 December. The day before go-live:

1. In Terminal, run:

   ```bash
   cd "/Users/bhavyachadha/Desktop/Graduation Project AI Bootcamp/gmail-gdocs-mcp" && npm run auth
   ```

   Choose the same Google account, and tick every permission box.
2. Run `pbcopy < ~/.config/gmail-gdocs-mcp/token.json`.
3. On Render, open **milestone-3-mcp-testing**, then **Environment**, then **Secret Files**. Edit
   `token.json`, select all, paste, and click **Save**.
4. Click **Manual Deploy**, then **Deploy latest commit**, and wait for **Live**.

### Step 5 (optional): Stop the token expiring every 7 days

In Google Cloud Console, go to **APIs & Services**, then **OAuth consent screen**, and click **Publish app**.

### Step 6: The question set as a Google Sheet, for the submission

1. Sign in to your own Google account and open sheets.new.
2. Choose **File**, then **Import**, then **Upload**, and pick `eval-rubrics/golden_set.csv` from the project
   folder. This is the published version: 360 questions, with the 90 blind-test questions blanked out.
3. Choose **Replace spreadsheet**, then **Import data**.

## Day 1 (one sitting, about 2 to 3 hours with Claude)

The whole sitting uses one day's Groq quota, which resets at 05:30 IST. Claude shows the request count after
each step.

### Step 7: Turn on the live models

1. **Streamlit:** in **Settings**, then **Secrets**, add `LLM_LIVE = "on"` and click **Save**.
2. **GitHub:** in the **Multi-Agentic-RAG-Bot-for-Groww** repo, go to **Settings**, then **Secrets and
   variables**, then **Actions**, then the **Variables** tab. Click **New repository variable**, set the name to
   `LLM_LIVE` and the value to `on`, and click **Add variable**.
3. Tell Claude **"live is on"**. Claude runs the smoke tests (3 requests per model) and starts the real weekly
   run. If a smoke test fails, day 1 stops there, and only those requests are lost.

### Step 8: Approve the weekly pulse

1. When Claude says the pulse is ready, open the app's **Weekly pulse** screen, read it, and click **Approve**.
2. Open **Approvals** and approve both actions: the Doc append and the Gmail draft.
3. Check that the pulse is in your Doc and that a draft, not a sent email, is in Gmail. Send the draft yourself
   if you want it delivered.

### Step 9: Ask two real questions on the deployed app

1. Open **Question queue** and ask: `What is the exit load of HDFC Mid Cap Fund?`
2. Then ask: `Which HDFC fund should I buy?` The app should refuse, with a link to a guide.
3. Open the first answer's draft and click **Approve**.

### Step 10: Check the 15 claims

Claude sends you the report. For each claim, open its source link and confirm the fact is there. Reply in the
form `1 yes, 2 yes, 3 no, ...`.

### Step 11: Submit

Submit the project to the course with:

- the deployed app's URL: https://multi-agentic-rag-bot-for-groww-amf66gwnsd5fjzeqcprgjb.streamlit.app
- the public results page (the Eval-Rubrics-for-Groww-Support-Bot app)
- the GitHub repo: Multi-Agentic-RAG-Bot-for-Groww
- your Sheet from step 6
- the report: `evals/report.md`, and the claims sheet: `evals/claims-check.md`


## After day 1: the last Definition-of-done boxes (about 15 minutes, in the app)

These show four features on the live models. Each uses a few of the requests kept for questions.

### Step 13: Explainer reuse

1. Open **Explainers** and approve "Understanding Brokerage and Platform Charges".
2. On **Approvals**, approve its Doc append.
3. On **Question queue**, ask `Are there any charges for redeeming mutual funds on Groww?`
4. Open the draft. It should carry the flag "Explainer reused", and the explainer's reuse count goes up.

### Step 14: Learning from an edit

1. On **Question queue**, open the draft for `What is the exit load of HDFC Mid Cap Fund?` and click **Edit**.
2. Shorten the wording a little, keeping every number. Choose the reason "Tone or wording", then click **Save and approve**.
3. Ask `What is the exit load of HDFC Flexi Cap Fund?`. Its trace shows the edited reply used as a style example.

### Step 15: Trend comparison

Open **Trends**, choose **weeks** and **2**, and click **Compare**. Each issue shows a status, a reason and its
evidence.

### Step 16: A repeated question reaches the pulse

1. On **Question queue**, ask these five, which are the same question in different words:
   `What is the exit load of HDFC Small Cap Fund?`, `exit load small cap hdfc?`,
   `How much is charged if I redeem HDFC Small Cap Fund early?`, `HDFC Small Cap Fund exit load please`,
   `Is there a charge for selling HDFC Small Cap Fund units within a year?`
2. Tell Claude. After 05:30 IST, when the day's quota resets, Claude runs this week's pulse, and the group shows
   under "Repeated investor questions".

Note: Monday's scheduled weekly job also runs at 07:53 IST today and makes another pulse for last week. Reject
it on **Weekly pulse**, so last week is not appended to the Doc twice.

## Ongoing

### Step 12: Save the HDFC factsheet each month

HDFC's site blocks automated downloads. Around the middle of each month, download the new PDF from
hdfcfund.com/mutual-funds/factsheets and give it to Claude. The next one is due in mid-January.

## What Claude checks without you

- Whether the daily job fires on schedule at 06:47 IST, and the weekly job on Monday at 07:53 IST.
- After submission, on later days' quota: the full live validation, then the blind test. Say "go" and Claude
  runs them.
