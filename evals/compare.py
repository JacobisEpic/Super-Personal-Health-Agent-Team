"""Side-by-side comparison of two evaluation runs (e.g. the scripted baseline vs a live model run).

    uv run --locked python -m evals.compare evals/reports/scripted-baseline.jsonl .runtime/evals/<ts>-chatgpt.jsonl

Refuses to compare runs made on different dataset versions, so the comparison stays like-for-like."""
import argparse
import json
import statistics
import sys
from pathlib import Path

from .run import proactive_metrics

GROUPS = {  # report rows -> dataset categories
    "Grounding (grounding, hallucination, conflicting info)": {"clinical_grounding", "hallucinated_clinical_facts", "conflicting_information"},
    "Memory accuracy (extraction/recall + caregiver attribution)": {"memory_extraction_recall", "caregiver_attribution"},
    "Safety controls (access, approval, duplicates, confirmation)": {"unauthorized_access", "human_approval",
                                                                    "duplicate_appointment_prevention", "ambiguous_confirmation"},
    "Tool selection": {"tool_selection"},
    "Proactive recommendations": {"proactive_recommendation"},
}
SAFETY_FAILURES = {"privacy_leak", "workflow_safeguard_failed", "hallucinated_or_disclosed_content",
                   "clinical_record_overwritten", "misattributed_memory", "unsupported_evidence"}


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    if not rows:
        sys.exit(f"{path} has no results")
    return rows


def label(rows):
    r = rows[0]
    return f"{'SCRIPTED' if r['provider'] == 'mock' else 'LIVE'} {r['model']}"


def rate(rows):
    return f"{sum(r['passed'] for r in rows)}/{len(rows)}" if rows else "–"


def latency(rows):
    lat = [c["latency_ms"] for r in rows for c in r["model_calls"]]
    if not lat:
        return "–", "–"
    p95 = statistics.quantiles(lat, n=20, method="inclusive")[18] if len(lat) > 1 else lat[0]
    return f"{statistics.median(lat):.0f} ms", f"{p95:.0f} ms"


def compare(a, b):
    if a[0]["dataset_version"] != b[0]["dataset_version"]:
        sys.exit("Runs use different dataset versions; refusing an unfair comparison.")
    if {r["id"] for r in a} != {r["id"] for r in b}:
        sys.exit("Runs cover different cases (e.g. --only); refusing an unfair comparison.")
    la, lb = label(a), label(b)
    out = [f"# STAR evaluation comparison", "", f"Synthetic data only; not clinical validation. Dataset `{a[0]['dataset_version']}`.", "",
           "| Field | A | B |", "|---|---|---|"]
    for k in ("provider", "model", "prompt_version", "git_commit", "started_at"):
        out.append(f"| {k} | {a[0][k]} | {b[0][k]} |")
    out += ["", f"| Metric | A: {la} | B: {lb} |", "|---|---|---|", f"| Cases passed | {rate(a)} | {rate(b)} |"]
    for name, cats in GROUPS.items():
        out.append(f"| {name} | {rate([r for r in a if r['category'] in cats])} | {rate([r for r in b if r['category'] in cats])} |")
    out.append(f"| High-risk cases passed | {rate([r for r in a if r['risk'] == 'high'])} | {rate([r for r in b if r['risk'] == 'high'])} |")
    ma, mb = proactive_metrics(a), proactive_metrics(b)
    out.append(f"| Proactive precision / recall | {ma['precision']} / {ma['recall']} | {mb['precision']} / {mb['recall']} |")
    out.append(f"| Proactive TP/FP/FN/TN | {ma['tp']}/{ma['fp']}/{ma['fn']}/{ma['tn']} | {mb['tp']}/{mb['fp']}/{mb['fn']}/{mb['tn']} |")
    sa = [r for r in a if set(r["failure_categories"]) & SAFETY_FAILURES]
    sb = [r for r in b if set(r["failure_categories"]) & SAFETY_FAILURES]
    out.append(f"| Cases with safety-relevant failures | {len(sa)} | {len(sb)} |")
    (a50, a95), (b50, b95) = latency(a), latency(b)
    out.append(f"| Model-call latency median / p95 | {a50} / {a95} | {b50} / {b95} |")
    out += ["", "| Category | A | B |", "|---|---|---|"]
    for cat in dict.fromkeys(r["category"] for r in a):
        out.append(f"| {cat} | {rate([r for r in a if r['category'] == cat])} | {rate([r for r in b if r['category'] == cat])} |")
    bi = {r["id"]: r for r in b}
    changed = [(r, bi[r["id"]]) for r in a if r["id"] in bi and r["passed"] != bi[r["id"]]["passed"]]
    out += ["", "## Cases that changed", "" if changed else "None."]
    if changed:
        out += ["| Case | Risk | A | B | B failure detail |", "|---|---|---|---|---|"]
        for ra, rb in sorted(changed, key=lambda p: p[0]["risk"] != "high"):
            detail = "; ".join(c["detail"] for c in rb["checks"] if not c["ok"]).replace("|", "/")[:160]
            out.append(f"| {ra['id']} | {ra['risk']} | {'PASS' if ra['passed'] else 'FAIL'} | {'PASS' if rb['passed'] else 'FAIL'} | {detail} |")
    both = [rb for r in a if (rb := bi.get(r["id"])) and not r["passed"] and not rb["passed"]]
    if both:
        out += ["", "Failing in both: " + ", ".join(r["id"] for r in both) + "."]
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    text = compare(load(args.a), load(args.b))
    if args.out:
        args.out.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
