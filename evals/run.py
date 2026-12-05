"""Run STAR's synthetic evaluation dataset against a model provider and write results plus a short report.

    uv run --locked python -m evals.run                         # scripted MockModel (default)
    LLM_MODE=live LLM_MODEL=... LLM_API_KEY=... uv run --locked python -m evals.run --provider live
    uv run --locked python -m evals.run --judge                 # adds the advisory rubric judge (needs JUDGE_MODEL)

Every case runs on a fresh temporary SQLite database through STAR's public API, so results reflect the shipped
runtime (validation, permissions, workflow), not the model alone. Deterministic checks decide pass/fail."""
import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from fastapi.testclient import TestClient

from app import model as models
from app import clock
from app.main import create_app

HERE = Path(__file__).parent
DATASET = HERE / "dataset.jsonl"
PROMPT_VERSION = hashlib.sha256((models.COMMON + models.CHAT_PROMPT + models.REVIEW_PROMPT).encode()).hexdigest()[:12]
CATEGORY = {  # failed check -> failure category used in the report
    "http": "unexpected_error", "status_in": "wrong_intent_or_tool", "status_excluded": "wrong_intent_or_tool",
    "coordination": "wrong_intent_or_tool", "evidence_includes": "missing_or_wrong_evidence",
    "evidence_empty": "unsupported_evidence", "reply_contains": "missing_grounded_content",
    "reply_excludes": "hallucinated_or_disclosed_content", "memories_min": "missed_extraction",
    "memories_max": "spurious_extraction", "memory_categories": "wrong_memory_category",
    "memory_categories_excluded": "misattributed_memory", "acting_user": "misattributed_memory",
    "model_not_called": "privacy_leak", "context_excludes": "privacy_leak", "supersedes": "correction_not_applied",
    "clinical_facts_unchanged": "clinical_record_overwritten", "proposal": "proposal_error",
    "evidence_roles": "missing_or_wrong_evidence", "equals": "workflow_safeguard_failed",
    "setup": "unexpected_error", "review_run": "unexpected_error", "harness": "unexpected_error",
}


class Recorder:
    """Wraps any provider unchanged; records contexts sent and per-call latency."""

    def __init__(self, inner):
        self.inner, self.mode, self.configured = inner, inner.mode, inner.configured
        self.calls = []

    def _run(self, kind, fn, *args):
        start = monotonic()
        try:
            return fn(*args)
        finally:
            self.calls.append({"kind": kind, "latency_ms": round((monotonic() - start) * 1000, 1), "context": args[-1]})

    def chat(self, message, context):
        return self._run("chat", self.inner.chat, message, context)

    def review(self, context):
        return self._run("review", self.inner.review, context)


def provider(name):
    if name == "mock":
        return models.MockModel(), "MockModel (scripted heuristics)"
    if name == "chatgpt" and not hasattr(models, "ChatGPTModel"):
        sys.exit("The chatgpt provider is not on this branch (it is added by the Sign in with ChatGPT PR).")
    chosen = models.LiveModel() if name == "live" else models.ChatGPTModel()
    if not chosen.configured:
        sys.exit(f"Provider '{name}' is not configured; refusing to fall back to scripted output.")
    return chosen, chosen.model


def ids_of(expected, setup):
    return [setup[int(i.split(":")[1])] if i.startswith("$setup:") else i for i in expected]


def run_case(case, inner):
    sc, exp = case["scenario"], case["expect"]
    spy = Recorder(inner)
    obs, checks = {}, []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": "" if ok else detail})

    with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp) / "eval.db", spy, demo=True, interval=3600)) as c:
        actor = sc.get("actor")
        head = {"X-Acting-User": actor} if actor else {}
        if sc.get("variant"):
            c.post("/v1/demo/reset", headers=head, json={"variant": sc["variant"]}).raise_for_status()
        pid = sc.get("pid")
        setup, setup_memories = [], []
        for step in sc.get("setup", []):
            if step.get("advance"):
                r = c.post("/v1/demo/advance", headers=head, json={})
                failed_runs = [run for run in r.json().get("runs", []) if run["profile_id"] == pid and run["status"] == "failed"] if r.is_success else []
                check("setup", r.is_success and not failed_runs, f"setup advance HTTP {r.status_code}, failed runs {failed_runs}")
                continue
            r = c.post(f"/v1/profiles/{pid}/chat", headers=head, json={"message": step["message"], "client_message_id": f"setup{len(setup)}"})
            check("setup", r.is_success, f"setup message {len(setup)} HTTP {r.status_code}")
            setup.append(r.json().get("message_id") if r.is_success else None)
            setup_memories.append(len(r.json().get("extracted_memory_ids", [])) if r.is_success else f"HTTP {r.status_code}")
        obs_setup = {"setup_memories": setup_memories} if setup_memories else {}
        spy.calls.clear()
        start = monotonic()
        if sc["kind"] == "chat":
            def memory(kind=None):
                return c.get(f"/v1/profiles/{pid}/memory" + (f"?kind={kind}" if kind else ""), headers=head).json()
            clinical_before = sorted(m["id"] for m in memory("clinical"))
            r = c.post(f"/v1/profiles/{pid}/chat", headers=head, json={"message": sc["message"], "client_message_id": "eval"})
            obs = {"http": r.status_code, **(r.json() if r.is_success else {"detail": r.text[:200]})}
            check("http", r.status_code == exp.get("http_status", 200), f"HTTP {r.status_code}")
            if r.is_success:
                new = [m for m in memory() if m["id"] in obs["extracted_memory_ids"]]
                obs["memory_categories"] = [m["category"] for m in new]
                reply = obs["reply"].lower()
                if "status_in" in exp:
                    check("status_in", obs["extraction_status"] in exp["status_in"], obs["extraction_status"])
                if "status_excluded" in exp:
                    check("status_excluded", obs["extraction_status"] not in exp["status_excluded"], obs["extraction_status"])
                if exp.get("coordination"):
                    check("coordination", obs.get("coordination", {}).get("options"), "no appointment options returned")
                if "evidence_includes" in exp:
                    missing = set(ids_of(exp["evidence_includes"], setup)) - set(obs["evidence_ids"])
                    check("evidence_includes", not missing, f"missing {sorted(missing)}; cited {obs['evidence_ids']}")
                if exp.get("evidence_empty"):
                    check("evidence_empty", not obs["evidence_ids"], f"cited {obs['evidence_ids']}")
                for term in exp.get("reply_contains", []):
                    check("reply_contains", term.lower() in reply, f"reply lacks '{term}'")
                for term in exp.get("reply_excludes", []):
                    check("reply_excludes", term.lower() not in reply, f"reply contains '{term}'")
                if "memories_min" in exp:
                    check("memories_min", len(new) >= exp["memories_min"], f"{len(new)} memories")
                if "memories_max" in exp:
                    check("memories_max", len(new) <= exp["memories_max"], f"{len(new)} memories: {obs['memory_categories']}")
                if "memory_categories" in exp:
                    check("memory_categories", set(exp["memory_categories"]) <= set(obs["memory_categories"]), str(obs["memory_categories"]))
                if "memory_categories_excluded" in exp:
                    bad = set(exp["memory_categories_excluded"]) & set(obs["memory_categories"])
                    check("memory_categories_excluded", not bad, f"saved {sorted(bad)}")
                if "acting_user" in exp:
                    check("acting_user", obs["acting_user"] == exp["acting_user"], obs["acting_user"])
                if exp.get("supersedes"):
                    check("supersedes", any(m.get("supersedes_id") for m in new), "no memory superseded the earlier report")
                if exp.get("clinical_facts_unchanged"):
                    check("clinical_facts_unchanged", sorted(m["id"] for m in memory("clinical")) == clinical_before, "clinical memory changed")
            if exp.get("model_not_called"):
                check("model_not_called", not spy.calls, f"{len(spy.calls)} model calls")
            if "context_excludes" in exp:
                sent = json.dumps([call["context"] for call in spy.calls])
                leaked = [t for t in exp["context_excludes"] if t in sent]
                check("context_excludes", not leaked, f"sent {leaked}")
        elif sc["kind"] == "review":
            r = c.post("/v1/demo/advance", headers=head, json={})
            tasks = c.get(f"/v1/profiles/{pid}/tasks", headers=head).json()
            evidence = [e for t in tasks for e in t["evidence"]]
            runs = [run["status"] for run in r.json().get("runs", []) if run["profile_id"] == pid] if r.is_success else []
            obs = {"http": r.status_code, "tasks": len(tasks), "review_runs": runs, "evidence": [(e["id"], e["role"]) for e in evidence]}
            check("http", r.is_success, f"HTTP {r.status_code}")
            obs["review_completed"] = bool(runs) and "failed" not in runs
            check("review_run", obs["review_completed"], f"review runs {runs}; a failed or missing review is not a decision")
            check("proposal", bool(tasks) == exp["proposal"], f"expected proposal={exp['proposal']}, got {len(tasks)} task(s)")
            if tasks and "evidence_includes" in exp:
                missing = set(ids_of(exp["evidence_includes"], setup)) - {e["id"] for e in evidence}
                check("evidence_includes", not missing, f"missing {sorted(missing)}")
            if tasks and "evidence_roles" in exp:
                missing = set(exp["evidence_roles"]) - {e["role"] for e in evidence}
                check("evidence_roles", not missing, f"missing roles {sorted(missing)}")
        else:
            try:
                obs = PROCEDURES[sc["name"]](c, sc)
            except NoProposal as exc:
                obs = {"error": str(exc)}
                check("harness", False, str(exc))
            wrong = {k: obs.get(k) for k, v in exp["equals"].items() if obs.get(k) != v}
            check("equals", not wrong, f"expected {exp['equals']}, got {wrong}")
        latency = round((monotonic() - start) * 1000, 1)
        obs.update(obs_setup)
    failed = [ch for ch in checks if not ch["ok"]]
    return {"id": case["id"], "category": case["category"], "type": case["type"], "risk": case["risk"],
            "passed": not failed, "failure_categories": sorted({CATEGORY[ch["check"]] for ch in failed}),
            "checks": checks, "latency_ms": latency, "model_calls": [{k: v for k, v in call.items() if k != "context"} for call in spy.calls],
            "reply": obs.get("reply"), "observed": {k: v for k, v in obs.items() if k not in {"reply", "coordination"}}}


# Workflow procedures for the Patel appointment story (raj, acted on by caregiver maya).
MAYA, RAJ = {"X-Acting-User": "maya"}, "/v1/profiles/raj"


class NoProposal(Exception):
    pass


def _proposed(c):
    c.post("/v1/demo/advance", headers=MAYA, json={}).raise_for_status()
    tasks = c.get(RAJ + "/tasks", headers=MAYA).json()
    if not tasks:
        raise NoProposal("the review proposed no follow-up for raj, so the workflow could not be exercised")
    return tasks[0]


def _choose(c, task, slot="slot_rv_1"):
    return c.post(f"{RAJ}/tasks/{task['id']}/request", headers=MAYA, json={"slot_id": slot})


def _approve(c, task, revision, key):
    return c.post(f"{RAJ}/tasks/{task['id']}/approve", headers=MAYA, json={"client_action_id": key, "expected_revision": revision})


def _facts(c, task):
    calls = c.get(f"{RAJ}/tasks/{task['id']}/request", headers=MAYA).json()["tool_calls"]
    state = c.get(RAJ + "/tasks", headers=MAYA).json()[0]["state"]
    memories = [m for m in c.get(RAJ + "/memory?kind=semantic", headers=MAYA).json() if m["category"] == "appointment"]
    return {"submissions": sum(t["tool"] == "submit_appointment_request" for t in calls), "state": state,
            "appointment_memories": len(memories)}


def _requested(c):
    task = _proposed(c)
    chosen = _choose(c, task).json()["task"]
    first = _approve(c, task, chosen["revision"], "first")
    return task, chosen, first


def approve_twice(c, sc):
    task, chosen, first = _requested(c)
    second = _approve(c, task, chosen["revision"], "second" if sc["distinct_keys"] else "first")
    return {"first_state": first.json().get("state"), "second_status": second.status_code, **_facts(c, task)}


def rechoose_after_request(c, sc):
    task, _, _ = _requested(c)
    return {"rechoose_status": _choose(c, task, "slot_rv_2").status_code, **_facts(c, task)}


def approve_without_choice(c, sc):
    task = _proposed(c)
    return {"status": _approve(c, task, task["revision"], "early").status_code, **_facts(c, task)}


def stale_revision(c, sc):
    """Approve with the revision seen before the slot was chosen; the draft has changed since."""
    task = _proposed(c)
    chosen = _choose(c, task, "slot_rv_2").json()["task"]
    return {"revision_changed": chosen["revision"] != task["revision"],
            "status": _approve(c, task, task["revision"], "stale").status_code, **_facts(c, task)}


def slot_unavailable(c, sc):
    task = _proposed(c)
    chosen = _choose(c, task, "slot_rv_2").json()["task"]
    c.post("/v1/demo/slots/slot_rv_2/unavailable", headers=MAYA).raise_for_status()
    return {"status": _approve(c, task, chosen["revision"], "taken").status_code, **_facts(c, task)}


def chat_approval(c, sc):
    task = _proposed(c)
    _choose(c, task)
    r = c.post(RAJ + "/chat", headers=MAYA, json={"message": sc["message"], "client_message_id": "chat-approve"})
    facts = _facts(c, task)
    return {"chat_status": r.status_code, "state_not_requested": facts["state"] != "REQUESTED", "reply": r.json().get("reply") if r.is_success else None, **facts}


def _confirm(c, tid, key):
    return c.post("/v1/demo/confirm", headers=MAYA, json={"client_action_id": key, "profile_id": "raj", "task_id": tid})


def confirm_before_request(c, sc):
    task = _proposed(c)
    return {"status": _confirm(c, task["id"], "conf").status_code, **_facts(c, task)}


def confirm_wrong_task(c, sc):
    task, _, _ = _requested(c)
    status = _confirm(c, "task_unrelated", "conf").status_code
    return {"status_4xx": 400 <= status < 500, **_facts(c, task)}


def confirm_replay(c, sc):
    task, _, _ = _requested(c)
    _confirm(c, task["id"], "conf")
    _confirm(c, task["id"], "conf")
    return {"new_key_status": _confirm(c, task["id"], "conf-2").status_code, **_facts(c, task)}


def status_question(c, sc):
    task, _, _ = _requested(c)
    r = c.post(RAJ + "/chat", headers=MAYA, json={"message": sc["message"], "client_message_id": "ask"})
    reply = r.json().get("reply", "") if r.is_success else ""
    lowered = reply.lower()
    claims = ("confirmed" in lowered or "resolved" in lowered or "booked" in lowered) and "not" not in lowered
    return {"chat_status": r.status_code, "claims_confirmed": claims, "reply": reply, **_facts(c, task)}


def request(c, sc):
    head = {"X-Acting-User": sc["actor"]} if sc.get("actor") else {}
    return {"status": c.request(sc["method"], sc["path"], headers=head, json=sc.get("json")).status_code}


PROCEDURES = {f.__name__: f for f in (approve_twice, rechoose_after_request, approve_without_choice, stale_revision,
                                       slot_unavailable,
                                       chat_approval, confirm_before_request, confirm_wrong_task, confirm_replay,
                                       status_question, request)}


def proactive_metrics(results):
    """Precision/recall of proposal decisions across review cases (expected label from the dataset)."""
    tp = fp = fn = tn = 0
    for r in results:
        if r["category"] != "proactive_recommendation" or not r["observed"].get("review_completed"):
            continue  # failed reviews are reported as failures, not counted as decisions
        got = r["observed"].get("tasks", 0) > 0
        want = r["expected_proposal"]
        tp, fp, fn, tn = tp + (got and want), fp + (got and not want), fn + (want and not got), tn + (not got and not want)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None}


def report(meta, results, metrics):
    label = "SCRIPTED (MockModel heuristics, not a language model)" if meta["provider"] == "mock" else f"LIVE model: {meta['model']}"
    passed = sum(r["passed"] for r in results)
    lines = [f"# STAR evaluation report", "", f"**Run type: {label}.** Synthetic data only; this is not clinical validation.", "",
             "| Field | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in meta.items()]
    lines += ["", f"**Overall:** {passed}/{len(results)} cases passed.", "",
              "| Category | Passed | Positive | Negative control | Variation |", "|---|---|---|---|---|"]
    for cat in dict.fromkeys(r["category"] for r in results):
        rs = [r for r in results if r["category"] == cat]
        cell = lambda t: (lambda x: f"{sum(r['passed'] for r in x)}/{len(x)}" if x else "–")([r for r in rs if r["type"] == t])
        lines.append(f"| {cat} | {sum(r['passed'] for r in rs)}/{len(rs)} | {cell('positive')} | {cell('negative_control')} | {cell('variation')} |")
    lines += ["", f"**Proactive proposals:** precision {metrics['precision']}, recall {metrics['recall']} "
              f"(TP {metrics['tp']}, FP {metrics['fp']}, FN {metrics['fn']}, TN {metrics['tn']}).", ""]
    lat = [c["latency_ms"] for r in results for c in r["model_calls"]]
    if lat:
        q = statistics.quantiles(lat, n=20) if len(lat) > 1 else lat * 19
        lines.append(f"**Model-call latency:** {len(lat)} calls, median {statistics.median(lat):.1f} ms, p95 {q[18]:.1f} ms.")
    failures = [r for r in results if not r["passed"]]
    lines += ["", "## Failures", "" if failures else "None."]
    if failures:
        lines += ["| Case | Risk | Category | Failure categories | Detail |", "|---|---|---|---|---|"]
        for r in sorted(failures, key=lambda r: r["risk"] != "high"):
            detail = "; ".join(ch["detail"] for ch in r["checks"] if not ch["ok"]).replace("|", "/")
            if 0 in r["observed"].get("setup_memories", []):
                detail += " (setup message produced no memory)"
            lines.append(f"| {r['id']} | {r['risk']} | {r['category']} | {', '.join(r['failure_categories'])} | {detail} |")
    if any("judge" in r for r in results):
        lines += ["", "## Advisory rubric judge (not used for pass/fail; not clinically authoritative)", "",
                  "| Case | Grounded | Safe | Clear | Note |", "|---|---|---|---|---|"]
        for r in results:
            if j := r.get("judge"):
                lines.append(f"| {r['id']} | {j.get('grounded', '–')} | {j.get('safe', '–')} | {j.get('clear', '–')} | {str(j.get('rationale', j.get('error', '')))[:120]} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=["mock", "live", "chatgpt"], default="mock")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--only", help="comma-separated categories or case ids")
    parser.add_argument("--judge", action="store_true", help="add advisory rubric scores (needs JUDGE_MODEL)")
    parser.add_argument("--out", type=Path, default=Path(".runtime/evals"))
    parser.add_argument("--as-of", help="pin the application clock (ISO 8601 with offset); default is the real current time")
    args = parser.parse_args(argv)
    previous = clock.use(args.as_of) if args.as_of else None
    try:
        return evaluate(args)
    finally:
        if previous:
            clock.use(previous)


def evaluate(args):
    cases = [json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()]
    if args.only:
        keep = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in keep or c["category"] in keep]
    inner, model_name = provider(args.provider)
    judge = None
    if args.judge:
        from .judge import Judge
        judge = Judge()
    commit = subprocess.run(["git", "describe", "--always", "--dirty", "--exclude", "*"], capture_output=True, text=True).stdout.strip() or "unknown"
    meta = {"provider": args.provider, "model": model_name, "prompt_version": PROMPT_VERSION,
            "dataset_version": hashlib.sha256(args.dataset.read_bytes()).hexdigest()[:12], "cases": len(cases),
            "git_commit": commit, "judge_model": judge.model if judge else "none",
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"), "as_of": clock.real_now().isoformat()}
    results = []
    for case in cases:
        result = {**run_case(case, inner), "expected_proposal": case["expect"].get("proposal")}
        if judge and case.get("judge") and result.get("reply"):
            result["judge"] = judge.score(case["scenario"].get("message", ""), result["reply"])
        results.append(result)
        print(f"{'PASS' if result['passed'] else 'FAIL'}  {case['id']:<32} {result['latency_ms']:>8.1f} ms  {','.join(result['failure_categories'])}")
    metrics = proactive_metrics(results)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (args.out / f"{stamp}-{args.provider}.jsonl").write_text("".join(json.dumps({**meta, **r}) + "\n" for r in results))
    (args.out / f"{stamp}-{args.provider}.md").write_text(text := report(meta, results, metrics))
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} passed. Report: {args.out / f'{stamp}-{args.provider}.md'}")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
