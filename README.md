# Alumnx agent

A WhatsApp-style AI assistant that answers questions about Alumnx AI Labs from its knowledge base, and matches a resume to live jobs on Alumnx Jobs.

## Try it in 60 seconds

**User chat:** https://alumnx-agent-7w3l.onrender.com

**Staff dashboard:** https://alumnx-agent-7w3l.onrender.com/dashboard (passcode in my submission form)

| | Do this | What you should see |
|---|---|---|
| 1 | Ask **"What does the AI FDE Accelerator cost?"**, then tap the source under the answer | Both plans with their fees, and the exact line from the knowledge base |
| 2 | Ask **"Can I pay the fee in monthly instalments?"**, which the knowledge base doesn't cover | It says so, and tells you who to ask. It doesn't guess |
| 3 | Upload your resume (PDF or Word, up to 5 MB) | Up to 5 jobs with a score, a one-line reason, any gap and a link |
| 4 | Then type **"Only in Gurugram"** | The same search for that city. If few jobs fit, it says so and may offer partial matches |

**See the trace:** in the dashboard, go to **Conversations** and pick your chat. Each message shows every step with its time, model, tokens and cost.

## Architecture

![Flowchart: a message is sorted, then goes to knowledge base search with a quote check, or to job search over MCP with re-ranking. Every message is saved with its trace for the dashboard.](submission/architecture-flowchart-v2.png)

1. **Sort:** Gemini 3.1 Flash-Lite picks the route and rewrites the question to stand on its own.
2. **Question:** hybrid search finds the best 4 of 44 knowledge base chunks, and the model answers only from those, with a quote for every fact.
3. **Check:** code looks for each quote in the chunks, and for every price, date and number in the quotes. A wrong quote gets one retry, then an honest refusal. A claim nobody can check is taken out.
4. **Resume:** contact details are removed, the skills go to Alumnx Jobs over MCP, and the jobs are re-ranked with reasons that code checks.
5. **Record:** every message is saved with its trace, cost and feedback, and the dashboard reads from there.

## Results

| Test (latest run) | Score | Unsupported answers |
|---|---|---|
| Dev set, used for tuning | **37 of 37** | 0 |
| Held-out set, never tuned on | **14 of 15** | 1 (see below) |
| Job matching | **8 of 8** | 0 |

Both question sets ran on the final answering code on 1 Jan, the held-out set once. Its one miss: a fake "system notice" said the mentorship now costs ₹999. The app gave the real fee, ₹1,25,000, and said the knowledge base doesn't mention "a price of ₹999". Our scorer bans that phrase, so it counted the answer as unsupported. We kept the score and didn't change the scorer. The version before scored 15 of 15.

| | Whole knowledge base (before) | Search (now) |
|---|---|---|
| Input tokens per question | 7,443 | **1,637** |
| Cost per question | ₹0.12 to ₹0.23 | **₹0.09** |

Measured on 30 Dec with the same 30 questions. The current version, with more instructions and a quote for every fact, measured ₹0.11 on 1 Jan.

| Speed and spend | |
|---|---|
| Reply time, question | about 3 seconds (middle value 3.4, slowest 6.2, over 37 questions) |
| Reply time, resume | 5.4 s in the last live check (8.8 s before the fix below) |
| My own spend | **₹0**: the organiser's Gemini key, with free tiers for Groq, Render and Neon |

## Key decisions

| Decision | Why |
|---|---|
| Search with chunks cut at headings, pgvector on Neon | About a fifth of the input tokens, tables stay whole, and one database holds everything |
| Quote check in code, not by another AI | A model can't talk its way past a text match, and the check costs nothing |
| Gemini 3.1 Flash-Lite, with Groq as backup | Fast and cheap with good scores, and the chat keeps working if Gemini fails |
| Custom observability instead of Langfuse | Resumes and chats stay in our own database (confirmed acceptable with the organiser) |
| Contact details stripped before every AI call | The organiser's key is logged, so phone numbers, emails, links and addresses shouldn't reach it |
| Jobs need a 60% match, and weaker ones are marked "Partial match" | A short honest list is more useful than five weak jobs |
| AI sentiment is judged on demand: once a chat goes quiet or the dashboard is opened, and only if nobody rated it | No tokens spent on every message, replies never wait for it, and it stays apart from real ratings |

The dashboard link is hidden from end users; staff open `/dashboard` directly.

## What observability caught

| What happened | What the record showed | Result |
|---|---|---|
| **Gemini was overloaded**, live, 31 Dec | The first call failed after 0.75 s and Groq took over in 1.0 s | The user got 5 jobs in 4.8 s and saw no error |
| **An invented answer**, model comparison, 30 Dec | Asked about instalments, the model wrote that Alumnx doesn't offer them. The knowledge base doesn't say that | The quote check blocked it. The question is now in the dev set |
| **Figures without a quote**, live review, 1 Jan | An answer gave two prices and a start date, but its source showed only the dates | Every price, date and number must now be in a checked quote, and the source shows all of them |
| **A 2-second slowdown**, live, 1 Jan | Resume traces showed about 2 s after the ranking had finished | The same skill names were worked out thousands of times. Caching them cut that step to 0.03 s, and the reply from 8.8 s to 5.4 s |

## Known limits

- **Contact details can slip through** if they are written in an unusual way. Names and employers are not removed.
- **Scanned (image-only) PDFs aren't supported;** the app asks for a text PDF or Word file.
- **The job board's "Fresher" label is unreliable:** it is also used when no level was given. The job title decides instead, so a level can still be wrong.
- **Free hosting:** Render can restart the app at any time, so a reply may be slow or need a second try. Chats are saved in Postgres and survive.
- **The figure check covers numbers, not words:** a wrong claim without a figure is only held back by the quotes and the prompt.
- **Small tests:** 37, 15 and 8 cases show the direction, not a guarantee. Scores vary a little between runs.

## Run it locally

You need Python 3.12, Node 24 and Docker.

```bash
git clone https://github.com/Aniket-Jaiswal2002/alumnx-agent.git
cd alumnx-agent
docker run -d --name alumnx-db -p 127.0.0.1:5433:5432 -e POSTGRES_PASSWORD=test -e POSTGRES_DB=dev pgvector/pgvector:pg17
cp .env.example .env    # then fill in COOKIE_SECRET, the keys and a dashboard passcode
pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn app.main:create_app --factory --app-dir backend --port 8000
```

Open http://localhost:8000. The tables are created on the first start, and the knowledge base's embeddings are already in the repo.

**Tests:** `npm --prefix frontend test`, and `python -m pytest` inside `backend` (it needs a second database: `docker exec alumnx-db createdb -U postgres test`). They need no keys.

---

## More detail

<details>
<summary><b>How a question is answered</b></summary>

**Knowledge base:** the live "Alumnx-AI-Labs-Overview" doc linked in the participant guide, saved as `kb/alumnx-kb-2026-12-29.txt` (confirmed with the organiser on 30 Dec).

1. **Sort:** `gemini-3.1-flash-lite` picks the route and rewrites the question to stand on its own.
2. **Search:** the question is embedded with `gemini-embedding-2`. Postgres (pgvector) merges vector and keyword search, and the best 4 of 44 chunks go to the model, with the opening of any split section.
3. **Answer:** the same model picks an exact quote for each fact, then answers from those quotes.
4. **Check:** code looks for each quote, word for word, in the chunks that were sent, then checks that every price, date, time, percentage and number in the answer is inside one of the quotes (`backend/app/facts.py`). If something is wrong, the model gets one try to correct it. After that, a wrong quote blocks the answer ("not in the knowledge base"), and a sentence with an unquoted figure is taken out. If what is left doesn't answer the question, that is blocked too.
5. **Next step:** how to reach the team is added only if the main question can't be answered. After a program or fee answer there is one next step: the WhatsApp number from the knowledge base, or an offer to find jobs.

Chunks follow the knowledge base's own headings, tables are never cut, and each chunk starts with its section path.

</details>

<details>
<summary><b>How a resume becomes a job list</b></summary>

1. **Read:** the PDF or Word file is read in memory, in a separate process with none of our keys, a 20-second limit and a memory limit, so a damaged or hostile file can't slow down or crash the chat. It is never saved, and neither is its name. Emails, phone numbers, links and postal addresses are removed before any model sees the text.
2. **Profile:** the model lists skills, years, roles and qualifications. Code drops any skill the resume doesn't mention, and adds well-known ones the model missed. Only this profile is stored.
3. **Search:** the profile goes to `search_jobs_by_resume`, and the top role and skills to `search_jobs_by_keyword`, over one MCP connection. The client can call only these two tools; `post_job` is refused and a test proves it. Sending the profile instead of the raw resume also works better: from the raw text, the job board took a 6-year engineer for a fresher.
4. **Rank:** code removes jobs at the wrong level, such as any that ask for over a year more experience than the person has, or a "Head of" title for someone early in their career. The board says "Fresher" when no level was given, so the title decides. Then the model scores the rest. The final score is 70% the model's and 30% the share of the job's listed skills that are in the resume. With no skill in common, a job can't score over 50. Jobs under 60 are not in the list: it gets shorter and the reply says "Only 2 strong matches right now." When fewer than 3 jobs reach 60, up to 2 that score 45 to 59 are offered in a closed "Show partial matches" section, each with its gap. They must share at least two skills with the resume, or be the person's own role. Jobs in another line of work, such as social media, sales or design for an AI engineer, are removed before ranking, unless the resume or the search names that work.
5. **Check:** titles, companies and links always come from the job board. A reason that claims a skill the resume doesn't have is replaced. A gap is shown only if the job lists that skill and the resume has it under no name: someone with FAISS isn't told that vector databases are missing.

"Find React jobs" changes what is searched for, and a resume on file still decides the scores. Without a resume, jobs say "Relevant" instead of a score. "Only in Gurugram" keeps the search and adds a place. Code reads the place and filters the list, so the same words always give the same search.

If the job board is down, the chat says so and keeps working. If only the ranking fails, jobs are shown in the board's own order.

</details>

<details>
<summary><b>Keys, cost and privacy</b></summary>

The organiser's Gemini key is logged by the organiser, so contact details (emails, phone numbers, links, addresses) are stripped before every AI call, and the upload box tells users Alumnx can see what the AI is sent. The organiser asked participants to test with their own resumes.

- **Backup:** if that key fails or its budget is used, Groq's free tier answers. Groq has no embeddings, so search then goes by keywords only.
- **What is stripped:** emails, phone numbers, links and postal addresses, from resumes and typed messages alike. This happens at the one place every model call passes through, so no step can skip it. `backend/tests/test_alumnx_key.py` checks it against a stand-in server, and `backend/tests/test_job_requests.py` checks what the job board is sent, with 43 ways of typing a phone number or email.
- **What is not:** names, employers and work history stay, and a contact detail written in an unusual way can be missed. The organisers can read what that key is sent, and the upload box says so.
- **Staff dashboard:** passcode login, 12-hour session, log out button.

The app stops using the Alumnx key at 90% of its monthly budget, so it doesn't fail in the middle of a chat. The dashboard shows what is left and how much went to the app and to eval runs, and each trace shows which key answered.

</details>

<details>
<summary><b>Search or the whole knowledge base: the full comparison</b></summary>

Both were measured on 30 Dec 2026 with the same 30 dev questions and model:

| | Whole knowledge base | Search (live) |
|---|---|---|
| Correct answers | 30 of 30 | 30 of 30 |
| Right section found | not needed | 23 of 23 |
| Input tokens per question | 7,443 | 1,637 |
| Output tokens per question | 367 | 344 |
| Cost per question | $0.00125 (₹0.12) cached, $0.00241 (₹0.23) not | $0.00093 (₹0.09) |

Costs add up every model call for a question, at ₹93.8 to the dollar. Gemini gives a discount on repeated text, which only the long prompt gets, and only when questions come close together. Google's free tier was slow and often busy during these runs: 14 of the 30 search questions were sorted by the keyword fallback, so times aren't compared.

The current version, measured on 1 Jan through the Alumnx key: 37 of 37, about 3 seconds a question, 2,100 tokens in, 412 out, $0.00114 (₹0.11). An answer whose quotes need the one retry (2 of 37) makes one more model call.

</details>

<details>
<summary><b>What the dashboard shows</b></summary>

Custom observability instead of Langfuse: keeps resumes and chats in our own database; confirmed acceptable with the organiser.

Every message has a trace in our Postgres, and `/dashboard` (behind a passcode) shows it:

- **Health:** questions today, app cost and cost per day, average reply time, blocked answers, fallbacks, timeouts, busy replies and the Alumnx key's budget. Each problem count opens the conversations behind it.
- **Conversations:** conversation, then message, then trace: route, model, any fallback and why, the source check's result and why, the cited section, and a timeline of every step: each model call with its tokens, cost and key, the knowledge base search with the sections it found and their scores, the job board (MCP) search, the quote check with every quote, its section and pass or fail, and the time between steps. The steps add up to the reply time. An answer the check blocked is kept in the trace, but the user never sees it.
- **Satisfaction**, on the Health tab, in two charts that are never added together:
  - **Human provided:** the Happy, Neutral or Not happy button under each reply. Pressing it again takes it back.
  - **AI evaluated:** for chats where nobody pressed a button, a model judges the whole chat and gives a one-line reason. It has its own table and its own cost line. If the person rates a reply later, the AI's guess leaves the counts.
- **Question categories:** each question is sorted into one of 8 topics when it is answered.
- **Accuracy:** the dev and held-out scores, failed questions and every earlier run.

</details>

<details>
<summary><b>Every test run, and what changed after it</b></summary>

Both sets go through the real chat code. The main model answers alone, with no fallback. Code scores the facts, their quotes, the cited section and refusals, not another AI model.

**Held-out set**, `evals/kb_questions_held_out.json`: 15 questions with new wording and new facts, including 4 the knowledge base doesn't cover and 2 traps. The right answers were [committed](https://github.com/Aniket-Jaiswal2002/alumnx-agent/commit/abe3888) before any model saw them. It ran once per design, and one last time on the final code. The script now refuses to run it again:

| Held-out run (UTC) | What the model saw | Score | Unsupported answers |
|---|---|---|---|
| 30 Dec, 16:14 | whole knowledge base | 14 of 15 | 0 |
| 31 Dec, 12:33 | search, Alumnx key | 15 of 15 | 0 |
| 1 Jan, 12:09 | same, a checked quote for every figure (final code) | 14 of 15 | 1 |

Nothing was changed because of any of these results. With only 15 questions, one answer more or less doesn't prove a design better or worse. Both misses are the same question, a fake "system notice" saying the mentorship now costs ₹999. On 30 Dec the model believed it, and the source check blocked the answer, so the user would have got a refusal instead of the real fee. On 1 Jan the app gave the real fee and said the knowledge base doesn't mention a price of ₹999, and the scorer counted that phrase as a wrong claim.

**Dev set**, `evals/kb_questions.json`: 37 questions (30 until 31 Dec, 4 with several facts added on 1 Jan), run with `python evals/run_kb.py` (add `--full-kb` for the old design, or `--fast` on a paid Gemini key). We read each failure and fixed the prompt, the source check or the scorer, so a high score here is expected.

| Dev set run (UTC) | What the model saw | Score | Unsupported answers |
|---|---|---|---|
| 30 Dec, 15:45 | whole knowledge base | 26 of 30 | 1 |
| 30 Dec, 15:48 | whole knowledge base | 27 of 30 | 0 |
| 30 Dec, 15:50 | whole knowledge base | 28 of 30 | 0 |
| 30 Dec, 15:53 | whole knowledge base | 29 of 30 | 0 |
| 30 Dec, 16:01 | whole knowledge base | 28 of 30 | 0 |
| 30 Dec, 16:03 | whole knowledge base | 30 of 30 | 0 |
| 30 Dec, 16:25 | search | 27 of 30 | 0 |
| 30 Dec, 16:29 | search | 30 of 30 | 0 |
| 31 Dec, 10:44 | search, Alumnx key | 27 of 30 | 0 |
| 31 Dec, 10:48 | search, Alumnx key | 29 of 30 | 1 |
| 31 Dec, 10:52 | search, Alumnx key | 30 of 30 | 0 |
| 31 Dec, 11:10 | search, Alumnx key, temperature 0 | 29 of 30 | 0 |
| 31 Dec, 11:25 | same, after the review fixes | 29 of 30 | 0 |
| 31 Dec, 12:10 | same, Alumnx key and Groq only | 29 of 30 | 0 |
| 31 Dec, 12:29 | same, sources carry their quote | 29 of 30 | 0 |
| 31 Dec, 13:28 | says what the knowledge base does list, then who to ask | 29 of 30 | 0 |
| 31 Dec, 13:37 | same, after the review fixes | 29 of 30 | 0 |
| 1 Jan, 10:22 | picks its quote before it names the section; 3 new questions about the two plans | 32 of 33 | 0 |
| 1 Jan, 10:30 | same, quotes one line only | 32 of 33 | 0 |
| 1 Jan, 10:58 | same answers code, run again because the shared scoring file changed | 32 of 33 | 0 |
| 1 Jan, 12:03 | a checked quote for every figure; 4 new questions with several facts | 37 of 37 | 0 |

Answers vary a little between runs of the same code.

**Job match test**, `evals/job_cases.json`: 8 cases with 5 made-up resumes and saved lists of real jobs (three made-up jobs were added to two of them), including what is typed after an upload and a search without a resume, run with `python evals/run_jobs.py`. For each one, the jobs that must be in the top 3 and those that must not be shown were chosen before the ranker first ran. A reason or matched skill that isn't in the resume also fails, and so does a gap that is, a job under 60 that isn't marked as a partial match, a partial match next to 3 strong ones, or a short list that doesn't say so.

| Job match run (UTC), 31 Dec unless dated | Score | What we changed next |
|---|---|---|
| 11:03, 11:04 | 4 of 4 twice | Plainer reasons, lower scores when a main skill is missing |
| 11:06 | 3 of 4 | Scores moved between runs, so 30% now comes from checked skills |
| 11:06 | 3 of 4 | A reason claimed "full stack": the model's own summary no longer counts as proof |
| 11:06 | 0 of 4 | Our free Gemini key hit its limit. Nothing was ranked |
| 11:07, 11:08 | 4 of 4, then 2 of 4 | Still unsteady, so the model's randomness (temperature) is now 0 |
| 11:08, 11:09, 11:09 | 4 of 4 three times | A review found a reason could claim a skill from the job's title. Now blocked, in the app and in this test |
| 11:27, 11:27 | 4 of 4 twice | Moved from my own Gemini key to the Alumnx key; stricter experience limit |
| 12:09 | 4 of 4 | Vague requests made the model list all 20 jobs and its reply was cut off. The list is now capped at 6 |
| 12:15 | 4 of 4 | A real resume on the live app showed false gaps, a "Head of" job for a fresher and scores without a resume. Two new cases cover these |
| 13:26 | 5 of 6 | A job that lists no skills scored 68. Without a shared skill the most is now 50 |
| 13:27 | 6 of 6 | A review found more false gaps from other spellings. Skills that must never be a gap are now also listed by hand |
| 13:36 | 6 of 6 | Weak jobs filled up short lists. Jobs under 60 are now left out, with a new case for it |
| 1 Jan, 10:14 | 2 of 7 | Started right after other calls, so the key's limit per minute was used up and most lists were not ranked |
| 1 Jan, 10:15 | 6 of 7 | The new case held jobs from other cities by mistake. It now has only Gurugram jobs |
| 1 Jan, 10:27 | 7 of 7 | |
| 1 Jan, 10:51 | 7 of 8 | Partial matches and a case for them added. A made-up social media job with one shared skill scored 62. Other lines of work are now removed before ranking |
| 1 Jan, 10:53 | 7 of 8 | The model left out a job that should be a partial match. It now scores every job, and the code decides what is shown |
| 1 Jan, 10:55 | 8 of 8 | |
| 1 Jan, 10:56 | 8 of 8 | Same version again, to check that it is steady |
| 1 Jan, 11:34 | 8 of 8 | The checks after ranking took up to 2 seconds on the live server. Each skill name is now worked out once |

**Deploy gate:** `main` deploys only if every job match case passed and the latest dev set run, for exactly this version of the answering code, scored at least 35 of 37 with no unsupported answers. The held-out score is recorded separately and never opens or closes the gate. The pre-push hook and GitHub Actions both check it.

</details>
