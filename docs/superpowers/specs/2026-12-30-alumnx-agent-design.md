# Alumnx agent: design

Status: approved 30 Dec 2026, with hosting changed the same day to Render and Neon.
Items marked **[call]** are choices made while writing this up, not decisions you gave. Correct any of them.

## Intent

A web chat that looks and feels like WhatsApp, where someone can ask about Alumnx AI Labs, upload a resume, and get jobs that fit. A dashboard shows Alumnx how the agent is doing and what it costs.

The aim is a top 2 finish. A small product that never breaks on the live link beats a larger one that sometimes does.

**Goals**
- All three must-have scopes work from start to finish on the live link.
- Answers come only from the knowledge base (KB), and the agent says so when something isn't there.
- Job results are visibly better than the raw MCP results.
- Every model call has a recorded token count and estimated cost.

**Non-goals:** real WhatsApp, user accounts, posting jobs, languages beyond what the model handles by itself.

**What would make it a failure:** a judge sees a rate-limit error, a slow first load, an invented fact, or a leaked key.

## Constraints found in the brief

1. **The KB link in the guide opens a trashed file.** The guide's Scope 1 link (`12lz4L7r…`) is an older copy in the owner's trash. The "About Alumnx" link (`1XV5_rqB…`) has the same title, is live, and was edited on 29 Dec. The only differences concern the Talent Hunt:

   | Fact | Trashed copy | Live copy |
   |---|---|---|
   | Hunt starts | 28 Dec, 8 PM | 29 Dec, 11 AM |
   | Winners announced | By 6 Jan | 7 Jan |
   | Participation steps | 7 | 6 |
   | Certificate for everyone | Not mentioned | Yes |

   The live copy matches the participant guide. **Decided:** use the live copy, saved as `kb/alumnx-kb-2026-12-29.txt` (confirmed with the organiser on 30 Dec). Later that day the guide's Scope 1 link was changed to this same doc, now titled "Alumnx-AI-Labs-Overview", with identical text.

2. **Groq's free plan is tight for a whole-KB prompt.** Its published limits for `gpt-oss-120b` and `gpt-oss-20b` are 10 requests a minute, 100 requests a day, 8K tokens a minute and 200K tokens a day, per model. The KB alone is roughly 7K tokens. Cached tokens don't count towards the limits, but a cache hit isn't guaranteed. This is why Gemini is the primary model and Groq the fallback.

3. **The MCP input format is unknown.** The guide doesn't say whether `search_jobs_by_resume` takes text or a file. It is checked on 31 Dec, a day before it is needed.

4. **The KB has a trap.** One alumni quote mentions a "5-week structure", while the current program is 6 weeks. The eval set covers this.

## Approaches

The main choices were already made. This records why, for the README.

| Choice | Alternative | Why this one |
|---|---|---|
| Search: the best 4 KB chunks in the prompt (changed 30 Dec) | Whole KB in the prompt | Vijender asked for only the relevant parts, to save tokens. Measured on the same 30 questions; numbers are in the README. |
| pgvector on the same Neon Postgres | A separate vector database | 44 chunks. One database to run, back up and secure, with vector and keyword search in one query. |
| Fixed pipeline with a classifier | Free-running agent that picks its own tools | There are only a few routes. A fixed flow is easier to test, cheaper, and cannot reach `post_job`. |
| One Docker deploy | Separate frontend and backend hosts | One URL, no cross-origin setup, one thing to keep running. |
| Own re-ranking | Raw MCP results | The guide says unchanged results earn only basic marks. |

## How it works

### Chat
- React (Vite) app served by FastAPI: conversation list, message bubbles, typing indicator, attachment button, feedback buttons under each reply.
- **[call]** No login. A random ID in a secure, HTTP-only cookie identifies the browser, so returning users see their old conversations. Judges can start at once.
- The model sees the last 8 messages. Full history stays in Postgres.

### Message flow
1. **Classify** the message: KB question, job search, small talk, or off-topic. KB questions also get a dashboard category: programs and fees, schedule and curriculum, founder and company, career advice, success stories, Talent Hunt, other.
2. **KB question:** the sorting step also rewrites the question to stand on its own. It is embedded with `gemini-embedding-2`, and Postgres merges vector and keyword search by rank. The best 4 chunks go into the prompt after the rules, with the opening of any split section, then recent chat. If embedding fails, keywords alone do the search. The quote check runs against the chunks that were sent. The model returns JSON: `answer`, `section_ids`, `answerable`.
3. **Check:** code confirms that every cited section ID exists. With no valid citation, or `answerable: false`, the user gets "That's not in the knowledge base", with the Alumnx contact details.
4. **Small talk** gets a short reply that makes no claims about Alumnx. **Off-topic** gets a polite redirect.

**[call]** An ID check proves the section exists, not that it supports the answer. The model will also return a short exact quote, and code will check that the quote appears in the cited section. It is a cheap string comparison that catches more invented answers.

### Resume and jobs
1. Accept PDF or DOCX up to 5 MB. Check the real file type, extract the text in memory, and never write the file to disk.
2. Remove email addresses, phone numbers and links before any model sees the text.
3. Extract skills, years of experience, roles and qualifications as JSON. Store only this. **[call]** This is a fifth logged stage, `resume_extract`.
4. Call `search_jobs_by_resume` once and `search_jobs_by_keyword` for the top 2 or 3 role or skill terms. Merge and remove duplicates. The extracted profile is sent, never the full resume.
5. Re-rank with one model call: a score, the matching skills, any gap, and a one-line reason. Code checks that every returned job came from the MCP results, and takes titles and links from there, never from the model.
6. Show the top 5 as cards. If nothing fits well, say so.
7. A typed job search works without a resume. It uses both tools, because only the resume tool returns company and skills.

The MCP client has a hard-coded allow-list of the two search tools. Any other tool name raises an error, and a test proves `post_job` is refused.

### Feedback and sentiment
- **Human:** Happy, Neutral or Not happy, on each reply.
- **AI:** for conversations with no human feedback, a background job judges sentiment from the chat. **[call]** It runs after each reply, for chats that have been quiet for 10 minutes, and when the dashboard opens, for every waiting chat. At most 5 chats at a time. A chat is judged again only after new messages. There is no timer, so Neon can sleep.
- If someone gives feedback after the AI has judged their chat, the AI's view stays in the trace but leaves the counts.
- They are stored in separate tables and shown in separate charts labelled "Human provided" and "AI evaluated". They are never added together.

### Chunking
- Split at the KB's numbered headings. A section over 1,200 characters is split again at its subheadings, which are listed in `retrieval.py` because the file doesn't mark them.
- Tables are never cut, so a price stays with its plan. No overlap, because no chunk starts mid-thought.
- Each chunk starts with its path, such as "Our programs and curriculum > AI FDE Accelerator > The two plans".
- Result: 44 chunks, 163 tokens on average, 689 at most (the curriculum table).
- Vectors are saved in `kb/embeddings.json` by `scripts/embed_kb.py`, so a deploy makes no embedding calls and runs exactly what was tested.

### Observability
Custom, in our own Postgres. No outside tracing service, so chats and resume details stay with us. The organiser confirmed on 30 Dec that this is fine if it is good enough. Every reply stores its route, model, fallbacks and reasons, source check result and reason, cited section, and time, tokens and cost per stage. The dashboard opens conversation, then message, then trace, and counts blocked answers, fallbacks, timeouts and busy replies.

### Dashboard
Question categories, human feedback, AI sentiment, tokens and cost by stage, a conversation list with a detail view (messages, tokens and cost per query), and the latest eval results.

**[call]** It sits behind a passcode, because it shows other people's chats. The passcode goes in the submission form.

### Model use
One interface, `complete(stage, messages, schema)`, with Gemini and Groq versions behind it. The primary and fallback are environment settings.

- **Gemini `gemini-3.1-flash-lite` is the primary** for every stage and for evals. On 30 Dec it got 10 of 10 test questions right in a median 3.7 seconds, at about a sixth of the cost of `gemini-helium`.
- **Keys (31 Dec, final):** the Alumnx key does every step, resumes included, and Groq's free tier is the only backup. No other Gemini key is used. The organisers can read everything sent with their key, so emails, phone numbers, links and postal addresses are stripped before every model call. It stops at 90% of its $0.55 monthly budget.
- **Groq is the fallback:** `gpt-oss-20b` for `classify` and `sentiment`, `gpt-oss-120b` for the rest. Its free limits cover only about 26 uncached answers a day, so it is a backup, not a second main provider.
- On a rate limit, retry once and then use the other provider. If no model is available, reply with the closest KB section word for word and its source, chosen by keyword match, and show jobs in portal order.
- Contact details are removed from resumes before any model sees them.
- Cost is estimated from each provider's list price, even when the call was free, and labelled as an estimate.

### Protecting the daily allowance
- A quota guard counts every model call and its tokens, including retries, against each provider's real daily and per-minute limits before the call is made.
- When a model nears its limit, calls move to the other provider. Each switch is logged and shown on the dashboard.
- There is one per-browser limit: 20 messages every 10 minutes.
- Development, evals and the live app share one Gemini project.
- If the prepaid balance runs out, calls fall back to Groq, and then to the closest-section reply.

### Data (Postgres)
`conversations`, `messages`, `llm_calls` (stage, model, input, cached and output tokens, cost, latency), `feedback`, `sentiment`, `resume_profiles` (extracted fields only), `job_results`, `eval_runs`, `provider_events` (each switch between providers), `kb_chunks` (section path, text, 768-number vector, keyword index).

### Security
- MCP link and keys only in environment variables. `.env` is ignored by git, and a secret scan runs before each push.
- The MCP link contains a personal token, so it is stripped from logs and error messages.
- KB, resume and job text are treated as data, not instructions.
- Per-browser message limits and the quota guard protect the allowance.

### Hosting
FastAPI serves the built React app from one container on Render's free plan, with Postgres on Neon's free plan. Both are in Singapore. UptimeRobot requests `/health` every 5 minutes.

## Checks

- **KB eval:** 30 questions: 20 answerable, 7 unanswerable, 3 tricky (the 5-week quote, a follow-up that needs context, an instruction to ignore the rules). Scored on correct facts, correct section and correct refusal. The model used is recorded with the results.
- **Job-match eval:** 4 made-up resumes, each with jobs that must rank high and jobs that must rank low, scored by code on saved job lists.
- **Unit tests:** citation check, `post_job` refusal, resume clean-up, cost calculation.
- Evals run on Gemini, the same model as the live app, with fallback turned off. Runs are saved in `evals/results/`, so the live dashboard shows them.
- **Held-out set:** 15 separate questions, run once per design: 14 of 15 with the whole knowledge base (30 Dec), 15 of 15 with search (31 Dec). Never tuned on, no third run, and not part of the gate. The 30 questions above are the dev set.
- **Deploy gate:** `main` deploys only when the latest eval passed for exactly this version of the answering code.

## Schedule

| Day | Done when |
|---|---|
| 31 Dec | Architecture form submitted (done 30 Dec). Chat, KB answers and token log live. MCP connection tried once. |
| 1 Jan | Resume upload, job search, re-ranking and the job-match eval live. Trace view and eval tab live (built 30 Dec). |
| 2 Jan | Feedback, sentiment and dashboard polish live. |
| 3 Jan | Polish, README, video. Submitted by evening. |

If time runs short, cut in this order: charts over time, typing indicator, dashboard polish. Traces and evals stay: the organiser said on 30 Dec that judges will look for them. Never cut a must-have scope.

## Hosting decision

**Chosen 30 Dec: Render free for the app and Neon free for Postgres, $0 a month.**
- Render sleeps after 15 minutes without a request and takes about a minute to wake. UptimeRobot's free plan requests `/health` every 5 minutes so that doesn't happen.
- `/health` touches neither the database nor a model. Neon can still sleep after 5 idle minutes, and pings use no compute hours or model quota. `/api/health` does check the database and is for manual use only.
- Render gives 750 free hours a month per workspace. One service running all of January needs 744, so no second free service can run in that workspace.
- Render may restart a free service at any time. Chats are in Neon, so they survive.
- **Not chosen:** Railway Hobby, $5 a month, always on. Hugging Face Spaces: Docker needs a paid plan, and Neon's port is blocked.
