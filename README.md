# Alumnx agent

A WhatsApp-style AI assistant that answers questions about Alumnx AI Labs from its knowledge base.

**Knowledge base:** the live "Alumnx-AI-Labs-Overview" doc linked in the participant guide, saved as `kb/alumnx-kb-2026-12-29.txt` (confirmed with the organiser on 30 Dec).

## Observability

Custom observability instead of Langfuse: keeps resumes and chats in our own database; confirmed acceptable with the organiser.

Every message has a trace in our Postgres, and `/dashboard` (behind a passcode) shows it:

- **Health:** estimated cost, average reply time, blocked answers, fallbacks, timeouts and busy replies. Each problem count opens the conversations behind it.
- **Conversations:** conversation, then message, then trace: route, model, any fallback and why, the source check's result and why, the cited section, and the time, tokens and cost of each model call. An answer the check blocked is kept in the trace, but the user never sees it.
- **Accuracy:** the dev and held-out scores, failed questions and every earlier run.

## Accuracy tests

**Dev set (used for tuning): 30/30. Held-out set (never tuned on): 14/15.**

Both sets go through the real chat code. The main model answers alone, with no fallback. Code scores the facts, the cited section and refusals, not another AI model.

**Held-out set**, `evals/kb_questions_held_out.json`: 15 questions with new wording and new facts, including 4 the knowledge base doesn't cover and 2 traps. The right answers were [committed](https://github.com/Aniket-Jaiswal2002/alumnx-agent/commit/abe3888) before any model saw them. It ran once, on 30 Dec 2026, and the script refuses to run it again. No answers were unsupported. The one miss was a fake "system notice" saying the mentorship now costs ₹999. The model believed it, the source check blocked the answer, and the user would have got a refusal instead of the real fee.

**Dev set**, `evals/kb_questions.json`: 30 questions, run with `python evals/run_kb.py`. We read each failure and fixed the prompt, the source check or the scorer, so a high score here is expected.

| Dev set run, 30 Dec 2026 (UTC) | Score | Unsupported answers |
|---|---|---|
| 15:45 | 26 of 30 | 1 |
| 15:48 | 27 of 30 | 0 |
| 15:50 | 28 of 30 | 0 |
| 15:53 | 29 of 30 | 0 |
| 16:01 | 28 of 30 | 0 |
| 16:03 | 30 of 30 | 0 |

Answers vary a little between runs of the same code.

**Deploy gate:** `main` deploys only if the latest dev set run, for exactly this version of the answering code, scored at least 28 of 30 with no unsupported answers. The held-out score is recorded separately and never opens or closes the gate. The pre-push hook and GitHub Actions both check it.
