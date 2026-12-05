"""Explicit, isolated smoke test. Uses genuine configured model requests and synthetic data only."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.main import create_app
from app.model import LiveModel


def main():
    model = LiveModel()
    if os.getenv("LLM_MODE") != "live" or not model.configured:
        print("Live smoke not run. Set LLM_MODE=live, LLM_MODEL and LLM_API_KEY or OPENAI_API_KEY.")
        return 2
    with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp)/"smoke.db", model, demo=True)) as client:
        base = "/v1/profiles/sarah"
        def post(route, body):
            response = client.post(route, json=body)
            if not response.is_success:
                raise RuntimeError(f"{route} returned HTTP {response.status_code}")
            return response.json()

        message = "A cough woke me up twice this week, although my days have felt pretty normal."
        extraction = post(base+"/chat", {"message":message, "client_message_id":"live-report"})
        if not extraction["extracted_memory_ids"]:
            raise RuntimeError("Live extraction returned no memories")
        recall = post(base+"/chat", {"message":"What did I tell you about my sleep?", "client_message_id":"live-recall"})
        if extraction["message_id"] not in recall["evidence_ids"]:
            raise RuntimeError("Live recall did not cite the stored report")
        result = post("/v1/demo/advance", {})
        tasks = client.get(base+"/tasks").json()
        if len(tasks) != 1 or tasks[0]["state"] != "PROPOSED":
            raise RuntimeError(f"Expected one proposal, got review statuses {[r['status'] for r in result['runs']]}")
        ids = [r["id"] for r in tasks[0]["evidence"]]
        if not all(client.get(f"{base}/sources/{sid}").is_success for sid in ids):
            raise RuntimeError("Evidence lookup failed")
        print("Verified live extraction, contextual recall and proactive proposal.")
        print("Model:", model.model, "Evidence IDs:", ", ".join(ids))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        sys.exit(str(exc))
