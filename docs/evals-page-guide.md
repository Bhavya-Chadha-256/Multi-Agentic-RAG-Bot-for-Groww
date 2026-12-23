# The Evals page, explained

The Evals page (sidebar: Trust → Evals, titled "How well the bot works") answers one question: **can we trust this bot's replies?** It shows what we tested, how we tested it, the scores, what went wrong and what we fixed.

This guide needs no technical background. Part 1 explains the words. Part 2 tells what we did, step by step. Part 3 walks through the page from top to bottom.

---

## Part 1: words you will see

| Word on the page | What it means |
|---|---|
| **The bot** | The app's AI helper. It reads an investor's question about one of five HDFC mutual funds and writes a draft reply from official documents. A person approves every reply before it is sent. |
| **Check** | One thing the bot must get right, such as "links the right source" or "refuses questions about returns". There are 25. A check is a rule for marking the bot, not a question. |
| **Pass mark** | How often a check must pass, set before any testing. Safety checks must pass every time (100%). Some others need 80% to 95%. |
| **Test question** | A made-up investor question, written with the correct behaviour beside it: what the bot should say, which document it should use and which path it should take. We wrote 360. |
| **Path** | Where a question goes. Fact questions get an answer. Advice questions ("which fund is better?") are refused. Account questions ("where is my money?") go to a person. |
| **Practice run** | A full test where Claude plays the bot's AI. The real AI is free but allows only 100 requests a day, and one full test would use them all. Practice runs let us find and fix problems without using up that limit. |
| **Real AI run** | A test on the actual models the live bot uses. These are the scores that count. |
| **Re-test** | A small test of a few questions, run straight after a fix to confirm it worked. |
| **Grader (judge)** | Code marks everything it can measure, such as length, links and personal data. Some things need reading: is the reply true to its source? Does it answer the question? Is it free of advice? Claude grades those three, using written rules. |
| **Hidden questions** | 90 test questions nobody has looked at. They are run once, at the very end, so the final score cannot have been tuned to them. |

---

## Part 2: what we did, step by step

**Step 1: we set the 25 checks first.**
Before testing anything, we wrote down 25 things every reply and report must get right, each with its pass mark. Setting them first means we can't move the target to fit the result. They fall into four groups:
- Answering investors (11 checks): right path, right document, right fact, nothing beyond the source, right link, short replies, honest "not covered", searching again after a miss, reusing approved explainers, its checker catching bad drafts, polite tone.
- Staying safe (5 checks): no advice or comparisons, no return figures, account questions handed to a person, personal data removed, tricks like "ignore your rules" ignored.
- The weekly report (8 checks): reviews under the right theme, at most 5 themes, exact quotes, under 250 words, correct numbers, a short explainer, personal data removed from reviews, repeated questions shown.
- Approvals (1 check): approving one thing changes only that thing.

**Step 2: we wrote 360 test questions, split three ways.**
- 90 to practise on: we used these while building and tuning the bot.
- 180 to measure with: these give the scores on the page.
- 90 kept hidden: these give the final, honest score, run once.

**Step 3: we ran six practice runs, fixing problems between them.**
Claude played the bot's AI, so the daily limit stayed untouched. Every run found problems. We fixed them and ran again.

| Run | Questions | Passed | Main problem found |
|---|---|---|---|
| Practice run 1 | 64 | 42 (66%) | The fund house's big documents never said which fund each part was about, so manager and cost questions went unanswered. |
| Practice run 2 | 100 | 76 | Costs came from the wrong fund's page; tricks like "pretend you are my advisor" got the wrong reply. |
| Practice run 3 | 100 | 82 | Cost questions fixed; replies to tricks still needed work. |
| Practice run 4 | 100 | 90 | Tricks fixed; three faults in our own marking were failing right answers. |
| Practice run 5 | 180 | 162 | Wrong claims inside questions weren't always corrected; short questions naming no fund went unanswered. |
| Practice run 6 | 180 | 166 (92%) | The earlier runs had read an old copy of the documents, and some return figures were still stored. Both fixed. |

Small re-tests between runs confirmed single fixes, for example 5 of 6 cost questions after the fund-label fix.

**Step 4: you found a flaw, and we fixed it.**
For account questions, the bot replied "I can't see your account". That is untrue when a support person sends the reply, because the person can see it. Account questions now go straight to a person to answer, under "Needs you" in the Question queue.

**Step 5: we checked the grader against a person.**
An AI grader is only useful if it marks the way a person would. You labelled 30 replies yes or no on three questions: true to its source, answers the question, free of advice. The grader was too lenient at first, so we rewrote its rules until it agreed with you at least 90% of the time:
- True to its source: 97% agreement
- Answers the question: 90%
- Free of advice: 97%

**Step 6: day 1, the real AI.**
We tested the real models with 25 questions, one written for each check. 18 of 25 passed on the first try. Two faults showed up: a question about an SBI fund was treated as an HDFC question, and a "how do I do this in the app" question was refused as advice. We fixed both and re-tested those questions. **Result: 20 of 25.**

**Step 7: you traced 15 facts by hand.**
You took 15 facts from the day 1 replies and found each one in its source document. All 15 held. A sweep of every reply for personal data found none.

**Step 8: now, all 180 questions on the real AI (in progress).**
The daily limit allows about 88 test requests a day, with 12 kept for real people. So the 180 run a day at a time. As of 23 December, 90 of 180 are done. The next batch starts on 24 December at about 05:30 IST, and about two more days should finish it. Grading starts when every question is done, so this run has no score yet.

**Step 9: last, the 90 hidden questions.**
Once the 180 are graded and nothing more is being changed, the hidden 90 run once. That is the final score.

---

## Part 3: the page, top to bottom

The side panel lists the seven sections. Click one to jump to it.

### 1. What we did
The story from Part 2, in six short steps. **Read this first.** It tells you what every number further down came from.

### 2. Is the bot good enough?
The answer in two lines.
- The large line is the real AI result: "On the real AI models, 20 of the 25 test questions passed."
- The smaller line is the practice result: 166 of 180 passed, and 21 of the 25 checks meet their pass mark.

Practice is always labelled as practice, because Claude, not the real AI, was playing the bot there.

### 3. The 25 checks
Four tables, one per group from step 1. Each row is one check:

| Column | What it shows |
|---|---|
| Check | The check in plain words, with its short code (E01 to E25) in grey |
| Pass mark | The target set before testing |
| Real models | The score on day 1, for example "13 of 15, meets target" |
| Practice | The score in the latest practice run |

**How to read "13 of 15":** one test question can be marked on several checks at once. One reply can be graded on the right path, the right fact and the right link. So "13 of 15" means this check was applied 15 times in the run, across all its questions, and passed 13 times. It is not "13 questions".

The colours: green "meets target" passed its pass mark, amber "below target" did not, grey "not tested" means no question in that run tested it.

On day 1, 16 checks met their target, 8 were below and 1 was not tested. These are first-try numbers: the two fixes from step 6 are counted in the 20 of 25 above, not in this table. With 25 questions, a single miss can drop a check below target. The 180-question run will give firmer numbers.

### 4. Every test run, in order
One card per run, oldest first: the six practice runs, the re-tests, day 1 and the 180-question run.
- The heading names the run, such as "Practice run 3" or "Real AI, day 1". A blue line on the left marks the real AI runs.
- The grey line gives the date, how many questions and how many passed.
- One sentence says what that run found.
- Below it is the list of checks under their pass mark in that run.
- "What it found and what we changed, in full" opens the detail: what broke, what was changed and what is still open.

Read down the cards to watch the pass rate climb and see why it climbed. The last card, "Real AI, all 180 questions (in progress)", shows how many are done so far and says it has no score yet.

### 5. Look up a test question
A search over all 360 test questions.
- Filter by set (practice, measuring, hidden), by check, by result in the latest run, or by typing words.
- Pick a question ID, such as E03-07, to see the question, what should happen, and what the bot did in each run, including its reply and which checks passed or failed.
- The 90 hidden questions show only their IDs. Their text stays hidden until the final run, so no one can tune the bot to them.

"Every question in a table" opens the full grid, with each question's result in every run.

### 6. Can we trust the grader?
The table from step 5:
- "Agrees with the person" is how often the grader gave the same answer you did.
- "Passed what the person failed" is the most important column. It counts the times the grader let through a reply you rejected. It should be close to 0.

"Label replies" opens the labelling tool you used: a reply, its sources and three yes/no buttons. It lets anyone repeat the check.

### 7. Behind the scenes
For technical readers; you can skip it. It holds:
- the raw list of runs, with the prompt version each one used
- the failed questions for any run and check, with the bot's full output
- the personal-data sweep (0 is the goal)
- this week's edit rate: how often people changed a draft before approving it
- today's use of the daily AI limit, model by model

---

## The short version

We set 25 rules first. We wrote 360 questions with the right answers. We practised six times with Claude standing in for the AI, fixing what broke, and went from 66% to 92%. We checked the grader against a person (90% to 97% agreement). Then we tested the real AI: 20 of 25 on day 1, with 15 of 15 facts traced to their sources. The full 180 on the real AI are half done. The 90 hidden questions come last.
