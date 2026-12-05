"""Launch the pre-reviewed Emily and Grace demo from the integrated checkout.

    uv run --env-file /path/to/your/.env python -m scripts.caregiver_demo

Open http://127.0.0.1:18420/?actor=emily&patient=grace.
"""
import os
from pathlib import Path

import uvicorn

from app.main import create_app
from app.model import ChatGPTModel
from app.service import Service
from app.store import connect, one


def main():
    if not os.getenv("LLM_MODEL"):
        os.environ["LLM_MODEL"] = "gpt-6.2-sol"
    model = ChatGPTModel()
    if not model.configured:
        raise SystemExit("STAR needs its ChatGPT plan sign-in before this demo can start.")
    path = Path(".runtime/caregiver/star.sqlite3")
    service = Service(path, model, demo=True, calendar="real")
    with connect(path) as db:
        prepared = one(db, "SELECT id FROM tasks WHERE profile_id='grace' LIMIT 1")
    if not prepared:
        # The live model's answer varies between runs; one that fails the evidence check is asked again.
        for attempt in range(4):
            outcome = service.review("grace", "scheduled", "demo_preparation")
            if outcome["status"] == "accepted":
                break
            print(f"Review attempt {attempt + 1} returned {outcome['status']}: {outcome['summary']}", flush=True)
        if outcome["status"] != "accepted":
            raise SystemExit(f"Grace’s review returned {outcome['status']}: {model.last_error or outcome['summary']}")
    uvicorn.run(create_app(path, model, demo=True, calendar="real", auth="required"), host="127.0.0.1", port=18420)


if __name__ == "__main__":
    main()
