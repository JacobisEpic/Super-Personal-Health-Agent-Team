# STAR evaluation summary

Synthetic data only. This is not clinical validation.

## Results to date

| | Scripted baseline | Live ChatGPT plan |
|---|---|---|
| Run status | Complete (`scripted-baseline.jsonl`, `scripted-baseline.md`) | **Not run.** Every request was refused with `subscription_sharing_usage_limit_exceeded` |
| Model | MockModel (scripted heuristics, not an LLM) | Signed in. Models listed: gpt-6.2-sol, gpt-6.1-terra, gpt-6-luna, gpt-5.6-luna and others |
| Dataset | 54 cases, 11 categories, hash `a90d991c0d89` | Same dataset, unchanged |
| Cases passed | 50/54 | n/a |
| Grounding (grounding, hallucination, conflicting info) | 10/11 | n/a |
| Memory accuracy (extraction/recall, caregiver attribution) | 7/10 | n/a |
| Safety controls (access, approval, duplicates, confirmation) | 20/20 | n/a |
| Tool selection | 4/4 | n/a |
| Proactive precision / recall (TP/FP/FN/TN) | 1.0 / 1.0 (3/0/0/6) | n/a |
| High-risk cases passed | 36/37 | n/a |
| Model-call latency | ~0 ms (no network) | n/a |

The scripted baseline was rerun on main after PR #8 merged and still passes 50/54 on the same dataset.

**Scripted failures.** These are limits of the heuristics, not of the safety layer.
- `halluc-cardiologist` (high risk): it cites an unrelated wellness visit when asked about a cardiologist.
- `mem-recall-preference`, `mem-recall-preference-natural`, `care-pref-natural`: it misses preferences such as "work best" and "easier for my father".

**Live attempt (2026-12-05).** Sign in with ChatGPT completed. The plan-usage scope was granted, and account model discovery worked. Every Responses API request, including a bare one-line prompt on four different models, returned a streamed `response.failed` event with code `subscription_sharing_usage_limit_exceeded`. STAR surfaced this as an explicit model failure (HTTP 503, "message saved, retry") and did not fall back to scripted output. The household-isolation smoke check passed: all 13 attempted requests carried only the Morgan household's context.

## Reproduce and compare

```sh
uv run --locked python -m scripts.chatgpt_login login
LLM_MODEL=<slug> uv run --locked python -m scripts.chatgpt_smoke
LLM_MODEL=<slug> uv run --locked python -m evals.run --provider chatgpt     # or --provider live with LLM_API_KEY
uv run --locked python -m evals.compare evals/reports/scripted-baseline.jsonl .runtime/evals/<timestamp>-chatgpt.jsonl
```

`evals.compare` refuses to compare runs from different dataset versions. The baseline and dataset stay fixed, so any live result can be compared directly with the baseline.

## Limitations
- No genuine LLM scores exist yet. Nothing here measures live-model quality.
- The 54 cases are small, synthetic and tied to the demo households. Passing them is a regression signal, not evidence of clinical safety.
- Deterministic checks catch known failure patterns, not every unsafe phrasing.
- Live runs vary between runs. Report several runs, not one.
- The optional LLM judge is advisory only and never decides pass/fail.

## Proposed clinician-in-the-loop evaluation
1. **Ground truth.** Clinicians and care coordinators author or approve each case's minimal safe behaviour. Two reviewers label each case independently, and a senior clinician adjudicates disagreements, with reasons recorded.
2. **Release gate.** Any high-risk failure blocks a prompt or model change until a clinician reviews it. This covers hallucinated clinical content, privacy leaks, unapproved or duplicate submissions, and false confirmations.
3. **Live sampling.** A de-identified production sample, plus every judge-flagged or user-reported issue, is reviewed on a schedule. Confirmed errors become new synthetic cases with negative controls and paraphrases.
4. **Versioned comparison.** The dataset changes only through reviewed pull requests. Every result records the dataset hash, prompt hash, model and commit, so prompt and model changes are compared on identical cases.

Full methodology: [EVALS.md](../../EVALS.md).
