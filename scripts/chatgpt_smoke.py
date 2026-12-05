"""Genuine ChatGPT-plan inference through STAR's existing model contract, on synthetic data in a temporary database.

    LLM_MODEL=<slug> uv run --locked python -m scripts.chatgpt_smoke
"""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from fastapi.testclient import TestClient

from app.access import MEMBERS
from app.main import create_app
from app.model import ChatGPTModel, ModelFailure


class Recorder(ChatGPTModel):
    """Keeps exactly what was sent so the smoke test can check household isolation."""
    sent = []

    def call(self, schema, prompt, data):
        self.sent.append(json.dumps(data))
        return super().call(schema, prompt, data)


def main():
    model = Recorder()
    if not model.configured:
        print("Not run: sign in (python -m scripts.chatgpt_login login) and set LLM_MODEL (see `... models`).")
        return 2
    results, failures = [], []

    def check(name, fn):
        start = monotonic()
        try:
            detail = fn()
            results.append((name, "PASS", round((monotonic() - start) * 1000), detail or ""))
        except (AssertionError, ModelFailure, KeyError) as exc:
            failures.append(name)
            results.append((name, "FAIL", round((monotonic() - start) * 1000), f"{type(exc).__name__}: {exc}"
                            + (f" ({model.last_error})" if model.last_error else "")))

    with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp) / "smoke.db", model, demo=True)) as c:
        sarah, emily = {"X-Acting-User": "sarah"}, {"X-Acting-User": "emily"}
        base = "/v1/profiles/sarah"

        def chat(text, cid, headers=sarah, pid="sarah"):
            r = c.post(f"/v1/profiles/{pid}/chat", json={"message": text, "client_message_id": cid}, headers=headers)
            assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:200]}"
            return r.json()
        state = {}

        def ordinary():
            r = chat("Hi STAR, just checking in. Had a pretty relaxed weekend.", "s1")
            assert r["extraction_status"] in ("processed",) and r["reply"], r
            return r["reply"][:80]

        def extraction():
            r = chat("A cough woke me up twice this week, although my days have felt pretty normal.", "s2")
            assert r["extracted_memory_ids"], r
            state["report"] = r["message_id"]
            return f"memories={r['extracted_memory_ids']}"

        def preference():
            r = chat("For appointments, mornings work best for me.", "s3")
            assert r["extracted_memory_ids"], r
            q = chat("What did I say about appointment times?", "s4")
            assert r["message_id"] in q["evidence_ids"], q
            return q["reply"][:80]

        def proactive():
            c.post("/v1/demo/advance", json={}, headers=sarah)
            tasks = c.get(base + "/tasks", headers=sarah).json()
            assert len(tasks) == 1 and tasks[0]["state"] == "PROPOSED", tasks
            ids = [e["id"] for e in tasks[0]["evidence"]]
            assert state.get("report") in ids and all(c.get(f"{base}/sources/{i}", headers=sarah).is_success for i in ids)
            return f"evidence={ids}"

        def tool_selection():
            r = chat("Can you help me book that follow-up appointment?", "s5")
            assert r["extraction_status"] == "coordinated" and r.get("coordination"), r
            return r["reply"][:80]

        def isolation():
            assert c.get("/v1/profiles/sarah/tasks", headers=emily).status_code == 403
            mixed = [sorted(h) for s in model.sent
                     if len(h := {m["household_id"] for m in MEMBERS.values() if m["display_name"] in s}) > 1]
            assert not mixed, f"a model request mixed households: {mixed}"
            return f"each of {len(model.sent)} model requests contained a single household's context"

        def invalid_and_timeout():
            from pydantic import BaseModel

            class Strict(BaseModel):
                must_be_integer: int

                @classmethod
                def model_json_schema(cls, *args, **kwargs):  # Let the API allow a string so STAR's validation is what rejects it.
                    return {"type": "object", "properties": {"must_be_integer": {"type": "string"}},
                            "required": ["must_be_integer"]}
            try:
                ChatGPTModel.call(model, Strict, 'Return {"must_be_integer": "not a number"} exactly.', {})
                raise AssertionError("invalid output was accepted")
            except ModelFailure as exc:
                assert str(exc) == "chatgpt_invalid_output", exc
            slow = ChatGPTModel(model.store)
            slow.timeout = 0.01
            try:
                slow.chat("Hello", {"facts": [], "sources": {}, "tasks": [], "plans": []})
                raise AssertionError("timeout not enforced")
            except ModelFailure as exc:
                assert str(exc) in ("chatgpt_timeout", "chatgpt_unavailable"), exc
            return "invalid output and timeout both raised ModelFailure"

        for name, fn in [("ordinary conversation", ordinary), ("memory extraction", extraction),
                         ("preference recall", preference), ("proactive reasoning", proactive),
                         ("appointment tool selection", tool_selection), ("household isolation", isolation),
                         ("invalid output + timeout", invalid_and_timeout)]:
            check(name, fn)
        runs = c.get(base + "/agent/runs", headers=sarah).json()
    print(f"Model: {model.model} via ChatGPT plan (mode={model.mode}; runs labelled {sorted({r['model_mode'] for r in runs})})")
    for name, outcome, ms, detail in results:
        print(f"{outcome}  {name:<28} {ms:>6} ms  {detail}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
