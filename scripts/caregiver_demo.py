"""Launch the pre-reviewed Maya and Grace demo from the integrated checkout.

    uv run --env-file /path/to/your/.env python -m scripts.caregiver_demo

Open http://127.0.0.1:18420/?actor=maya&patient=grace.
"""
import os
from pathlib import Path

import uvicorn

from app.main import create_app
from app.model import ChatGPTModel
from app.service import Service


def main():
    if not os.getenv("LLM_MODEL"):
        os.environ["LLM_MODEL"] = "gpt-6.2-sol"
    model = ChatGPTModel()
    if not model.configured:
        print("ChatGPT plan sign-in not found: Health chat replies are unavailable until it is configured.", flush=True)
    path = Path(".runtime/caregiver/star.sqlite3")
    # Grace's follow-up is prepared once and stored in SQLite; later launches reuse it without any model call.
    outcome = Service(path, model, demo=True, calendar="real", prepare=("grace",)).prepare("grace")
    print(f"Grace’s follow-up: {outcome['status']}", flush=True)
    uvicorn.run(create_app(path, model, demo=True, calendar="real", auth="required", prepared=("grace",)),
                host="127.0.0.1", port=18420)


if __name__ == "__main__":
    main()
