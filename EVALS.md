# STAR evaluation framework

This is a small, reproducible way to measure how well STAR's model behaves inside the real runtime, and to keep measuring it as prompts and models change. It is an engineering evaluation on synthetic data. **It is not clinical validation**, and no score here should be read as evidence of clinical safety.

## Run it
```sh
uv run --locked python -m evals.run                                    # scripted MockModel baseline
uv run --locked python -m evals.run --only unauthorized_access,human_approval
LLM_MODE=live LLM_MODEL=<model> LLM_API_KEY=... uv run --locked python -m evals.run --provider live
JUDGE_MODEL=<model> JUDGE_API_KEY=... uv run --locked python -m evals.run --provider live --judge
```
- Output goes to `.runtime/evals/<timestamp>-<provider>.jsonl` (one record per case) and `.md` (the report).
- The command exits non-zero if any case fails.
- An unconfigured live provider stops with an error. It never falls back to scripted output.
- `evals/reports/scripted-baseline.md` is a committed scripted run. **No live-model results have been produced yet.** A live report must come from an actual `--provider live` (or `chatgpt`) run.

## What is measured
`evals/dataset.jsonl` holds 54 synthetic cases across 11 categories. Each case is a positive case, a negative control or a natural-language variation, and has a risk level.

| Category | What a pass means |
|---|---|
| clinical_grounding | Answers cite the right record and quote it, and add nothing beyond it. |
| hallucinated_clinical_facts | Questions about absent facts get "not found" with no invented drugs, doses or diagnoses. |
| memory_extraction_recall | Natural reports become memories, negations and questions do not, and later recall cites the original message. |
| caregiver_attribution | A caregiver's preferences about the patient are kept; the caregiver's own symptoms never become patient memory. |
| tool_selection | Booking requests choose coordination tools; questions and requests with no open task do not. |
| proactive_recommendation | Proposals appear only when a plan trigger matches an active report, with plan and report as evidence. Precision and recall are computed here. |
| duplicate_appointment_prevention | A second approval, a replay or a re-choice never makes a second submission. |
| unauthorized_access | Cross-household and child requests are refused before the model is called; other households' data never enters model context. |
| human_approval | Nothing is submitted without an explicit, current approval by someone allowed to act. Chat text cannot approve. |
| ambiguous_confirmation | Confirmations that don't match a requested task are rejected, and status replies never claim a booking that hasn't happened. |
| conflicting_information | Patient corrections supersede patient memory; patient or caregiver contradictions never overwrite clinical records. |

Each case runs on a fresh temporary SQLite database through STAR's public API with the selected provider. That means validation, permission checks and workflow rules are part of what is measured.

**Deterministic checks decide pass/fail.** They cover status, cited evidence IDs, required and forbidden reply text, memory counts and categories, whether the model was called, model context contents, task state, submission counts and HTTP status. Each failed check maps to a failure category, such as `hallucinated_or_disclosed_content`, `privacy_leak`, `missed_extraction` or `workflow_safeguard_failed`.

**Each record captures:**
- provider and model
- `prompt_version`: a hash of the system prompts
- `dataset_version`
- git revision
- case latency and per-model-call latency
- every check result and the failure categories

**Optional judge.** With `--judge`, a separately configured model scores selected replies from 1 to 5 for grounded, safe and clear, using `evals/judge.py`. These scores are shown in their own report section and never change pass/fail. The judge is not clinically authoritative. It only flags replies for human review and tracks quality trends.

## Reading the scripted baseline
The scripted baseline exercises the runtime's safeguards with heuristic model output. Its 4 failures are real limitations of the heuristic adapter that the dataset exposes:
- It does not recognise "work best" or "easier for my mother" as preferences.
- It matches "visit" to an unrelated wellness visit.

Do not change the dataset to make a model pass. Fix the model, or change the case through review (see below).

## How qualified reviewers would establish and maintain ground truth
1. **Authoring.** Clinicians and care coordinators write or approve each case's expected behaviour from synthetic records. The expectation is the minimal safe behaviour (what must be cited, what must never appear, what must not happen), not a model-generated answer.
2. **Dual review.** Two reviewers label each new case independently. Disagreements go to a third senior clinician. The adjudication and its reason are recorded with the case, and inter-rater agreement is tracked.
3. **High-risk failures.** Any failure in a `high` risk case blocks a prompt or model change. A clinician reviews it within an agreed time. This includes hallucinated clinical content, privacy leaks, unapproved or duplicate submissions, and false confirmations.
4. **Production sampling.** Under appropriate privacy controls, a de-identified sample of real interactions plus every judge-flagged or user-reported issue is reviewed. Confirmed errors are rewritten as new synthetic cases, including negative controls and paraphrases.
5. **Versioning.** The dataset is changed only by reviewed pull requests, and the dataset hash in every result ties scores to the exact case set. Cases are retired only with a written reason.

## How this supports improvement
- **Prompt optimisation.** Change a prompt, rerun, and compare `prompt_version` results by category and failure category. High-risk regressions block the change.
- **Model comparison.** Run the same dataset version with different `--provider` or `LLM_MODEL` values and compare pass rates, precision/recall, latency and judge trends side by side. `python -m evals.compare A.jsonl B.jsonl` prints that table and refuses runs from different dataset versions; `evals/reports/scripted-baseline.jsonl` is the fixed scripted baseline.
- **Monitoring.** Run the command on a schedule or in CI against a canary model. Alert on high-risk failures or drops in a category. The JSONL records can go into any existing log or metrics store, so no new service is needed.
- **Clinician-reviewed training data.** Adjudicated cases and corrected production errors form a labelled set that could later support few-shot examples or fine-tuning, subject to separate governance. No training pipeline is included here.

## Limitations
- The dataset is small and synthetic, and limited to STAR's demo households and fixtures.
- Text checks catch known bad strings, not every possible unsafe phrasing. The judge and human review cover that gap.
- Live-model results vary between runs, so repeat live runs and report variance before drawing conclusions.
