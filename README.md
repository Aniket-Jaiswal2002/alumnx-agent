# Alumnx agent

A WhatsApp-style AI assistant that answers questions about Alumnx AI Labs from its knowledge base.

**Knowledge base:** the live "Alumnx-AI-Labs-Overview" doc linked in the participant guide, saved as `kb/alumnx-kb-2026-12-29.txt` (confirmed with the organiser on 30 Dec).

## Observability

Custom observability instead of Langfuse: keeps resumes and chats in our own database; confirmed acceptable with the organiser.

Every message has a trace in our Postgres, and `/dashboard` (behind a passcode) shows it:

- **Health:** estimated cost, average reply time, blocked answers, fallbacks, timeouts and busy replies. Each problem count opens the conversations behind it.
- **Conversations:** conversation, then message, then trace: route, model, any fallback and why, the source check's result and why, the cited section, and the time, tokens and cost of each model call. An answer the check blocked is kept in the trace, but the user never sees it.
- **Accuracy:** the latest test score, failed questions and every earlier run.

## Accuracy tests

`python evals/run_kb.py` asks 30 fixed questions through the real chat code: 20 answerable, 7 the knowledge base doesn't cover, and 3 tricky ones. The main model answers alone, with no fallback. Code scores the facts, the cited section and refusals, not another AI model.

| Run on 30 Dec 2026 (UTC) | Score | Unsupported answers |
|---|---|---|
| 15:45 | 26 of 30 | 1 |
| 15:48 | 27 of 30 | 0 |
| 15:50 | 28 of 30 | 0 |
| 15:53 | 29 of 30 | 0 |
| 16:01 | 28 of 30 | 0 |
| 16:03 | 30 of 30 | 0 |

The questions stayed the same between runs. We fixed what the failures showed, in the prompt, the source check and the scorer, which at first rejected right answers such as "18 January" for "18 Jan". So this score shows the known questions work; new questions may score lower. Answers also vary a little between runs of the same code.

**Deploy gate:** `main` deploys only if the latest run, for exactly this version of the answering code, scored at least 28 of 30 with no unsupported answers. The pre-push hook and GitHub Actions both check it.
