# Alumnx agent

A WhatsApp-style AI assistant that answers questions about Alumnx AI Labs from its knowledge base.

**Knowledge base:** the live "Alumnx-AI-Labs-Overview" doc linked in the participant guide, saved as `kb/alumnx-kb-2026-12-29.txt` (confirmed with the organiser on 30 Dec).

## How a question is answered

1. **Sort:** `gemini-3.1-flash-lite` picks the route and rewrites the question to stand on its own.
2. **Search:** the question is embedded with `gemini-embedding-2`. Postgres (pgvector) merges vector and keyword search, and the best 4 of 44 chunks go to the model, with the opening of any split section.
3. **Answer:** the same model answers from those chunks only, with an exact quote.
4. **Check:** code looks for the quote in the chunks that were sent. If it isn't there, the user gets "not in the knowledge base" instead.

Chunks follow the knowledge base's own headings, tables are never cut, and each chunk starts with its section path. 
### Which key does what

| Work | Keys, in order |
|---|---|
| Sorting, search, answers, sentiment | Alumnx key, then our own Gemini key, then Groq |
| Reading resumes, ranking jobs | Our own Gemini key, then Groq |

**Resumes never go through the Alumnx key, because the organisers log and can read everything sent with it.** Only listed steps may use that key, and a chat message that is long, holds contact details or follows a job search skips it too. `backend/tests/test_alumnx_key.py` checks this against a stand-in server that must receive nothing.

The app stops using the Alumnx key at 90% of its monthly budget, so it doesn't fail in the middle of a chat. The dashboard shows what is left, and each trace shows which key answered.

### Why search instead of the whole knowledge base

Both were measured on 30 Dec 2026 with the same 30 dev questions and model:

| | Whole knowledge base | Search (live) |
|---|---|---|
| Correct answers | 30 of 30 | 30 of 30 |
| Right section found | not needed | 23 of 23 |
| Input tokens per question | 7,443 | 1,637 |
| Output tokens per question | 367 | 344 |
| Cost per question | $0.00125 (₹0.12) cached, $0.00241 (₹0.23) not | $0.00093 (₹0.09) |

Costs add up every model call for a question, at ₹93.8 to the dollar. Gemini gives a discount on repeated text, which only the long prompt gets, and only when questions come close together. Google's free tier was slow and often busy during these runs: 14 of the 30 search questions were sorted by the keyword fallback, so times aren't compared.

The current version, measured on 31 Dec through the Alumnx key: 30 of 30, about 3 seconds a question, 1,707 tokens in, 371 out, $0.00098 (₹0.09).

## Observability

Custom observability instead of Langfuse: keeps resumes and chats in our own database; confirmed acceptable with the organiser.

Every message has a trace in our Postgres, and `/dashboard` (behind a passcode) shows it:

- **Health:** estimated cost, average reply time, blocked answers, fallbacks, timeouts, busy replies and the Alumnx key's budget. Each problem count opens the conversations behind it.
- **Conversations:** conversation, then message, then trace: route, model, what the search found, any fallback and why, the source check's result and why, the cited section, and the time, tokens, cost and key of each model call. An answer the check blocked is kept in the trace, but the user never sees it.
- **Accuracy:** the dev and held-out scores, failed questions and every earlier run.

## Accuracy tests

**Dev set (used for tuning): 30/30. Held-out set (never tuned on): 14/15.**

The held-out score is from the earlier design, with the whole knowledge base in the prompt. It hasn't been run again since the switch to search, because it is meant to be run only once.

Both sets go through the real chat code. The main model answers alone, with no fallback. Code scores the facts, the cited section and refusals, not another AI model.

**Held-out set**, `evals/kb_questions_held_out.json`: 15 questions with new wording and new facts, including 4 the knowledge base doesn't cover and 2 traps. The right answers were [committed](https://github.com/Aniket-Jaiswal2002/alumnx-agent/commit/abe3888) before any model saw them. It ran once, on 30 Dec 2026, and the script refuses to run it again. No answers were unsupported. The one miss was a fake "system notice" saying the mentorship now costs ₹999. The model believed it, the source check blocked the answer, and the user would have got a refusal instead of the real fee.

**Dev set**, `evals/kb_questions.json`: 30 questions, run with `python evals/run_kb.py` (add `--full-kb` for the old design, or `--fast` on a paid Gemini key). We read each failure and fixed the prompt, the source check or the scorer, so a high score here is expected.

| Dev set run, Dec 2026 (UTC) | What the model saw | Score | Unsupported answers |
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

Answers vary a little between runs of the same code.

**Deploy gate:** `main` deploys only if the latest dev set run, for exactly this version of the answering code, scored at least 28 of 30 with no unsupported answers. The held-out score is recorded separately and never opens or closes the gate. The pre-push hook and GitHub Actions both check it.
