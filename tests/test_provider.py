"""Exercise the real adapter's boundary using a stub transport, without contacting a model."""
import io
import json

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.model import LiveModel, ModelFailure


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "synthetic-test-token")
    monkeypatch.setenv("LLM_MODEL", "stubbed-transport")
    monkeypatch.setenv("LLM_BASE_URL", "https://model.example.invalid/v1")
    return LiveModel()


def transport(monkeypatch, replies):
    sent = []
    def open_request(req, timeout):
        assert req.full_url == "https://model.example.invalid/v1/chat/completions"
        assert req.get_header("Authorization") == "Bearer synthetic-test-token"
        assert timeout > 0
        body = json.loads(req.data)
        assert body["response_format"] == {"type":"json_object"}
        sent.append(body)
        content = next(replies)
        if isinstance(content, Exception):
            raise content
        return io.BytesIO(json.dumps({"choices":[{"message":{"content":content},"finish_reason":"stop"}]}).encode())
    monkeypatch.setattr("app.model.urlopen", open_request)
    return sent


def test_adapter_validates_grounded_extractive_answer(tmp_path, monkeypatch, live):
    excerpt = "tree pollen sensitivity"
    raw = {"reply":"recall","reply_evidence_ids":["rec_a_allergy"],"facts":[],
           "quotations":[{"source_id":"rec_a_allergy","excerpt":excerpt}]}
    sent = transport(monkeypatch, iter([json.dumps(raw), '{"candidates":[]}']))
    with TestClient(create_app(tmp_path/"demo.db", live, demo=True, auth="legacy")) as c:
        result = c.post("/v1/profiles/sarah/chat",json={"message":"What allergy was documented?","client_message_id":"1"})
        assert excerpt in result.json()["reply"]
        assert c.post("/v1/profiles/sarah/agent/review").json()["status"] == "no_op"
        assert c.get("/health").json()["llm_mode"] == "live"
        assert all("rec_b_wellness" not in str(req) for req in sent)
        assert c.get("/v1/profiles/sarah/agent/runs").json()[0]["model_mode"] == "live"


@pytest.mark.parametrize("failure", ["invalid JSON", '{"unexpected":"shape"}', TimeoutError(),
    json.dumps({"reply":"recall","reply_evidence_ids":["rec_a_allergy"],"facts":[],
                "quotations":[{"source_id":"rec_a_allergy","excerpt":"Invented diagnosis."}]})])
def test_adapter_errors_keep_raw_message_and_never_fallback(tmp_path, monkeypatch, live, failure):
    transport(monkeypatch, iter([failure]))
    with TestClient(create_app(tmp_path/"demo.db", live, demo=True, auth="legacy")) as c:
        response = c.post("/v1/profiles/sarah/chat",json={"message":"What is in my file?","client_message_id":"1"})
        assert response.status_code == 503
        assert c.get("/v1/profiles/sarah/messages").json()[-1]["processing_status"] == "failed"
        assert c.get("/v1/profiles/sarah/tasks").json() == []
        assert c.get("/health").json()["llm_mode"] == "live"


def test_missing_credentials(monkeypatch):
    for key in ("LLM_API_KEY","OPENAI_API_KEY","LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    live = LiveModel()
    assert not live.configured
    with pytest.raises(ModelFailure, match="configuration_missing"):
        live.chat("synthetic", {})


def test_empty_env_vars_use_defaults(tmp_path, monkeypatch):
    for key in ("DEMO_MODE", "LLM_MODE", "LLM_BASE_URL", "LLM_TIMEOUT", "WORKER_INTERVAL"):
        monkeypatch.setenv(key, "")
    live = LiveModel()
    assert live.url == "https://api.openai.com/v1/chat/completions"
    assert live.timeout == 25.0
    with TestClient(create_app(tmp_path / "defaults.db")) as c:
        health = c.get("/health").json()
        assert health["llm_mode"] == "mock" and health["demo_mode"] is True



def test_live_review_resolves_numbered_reports_to_their_exact_memories(tmp_path, monkeypatch, live):
    from app.context import retrieve
    from app.domain import ReviewSelections
    from app.store import connect
    from app.workflow import validate_candidate

    with TestClient(create_app(tmp_path / "grace.db", live, demo=True)) as client:
        with connect(client.app.state.service.path) as db:
            context = retrieve(db, "grace")
        report = next(f for f in context["facts"] if f["category"] == "observation")
        plan = context["plans"][0]

        def select(schema, prompt, data):
            assert schema is ReviewSelections
            item, = [r for r in data["citations"] if r["excerpt"] == report["source_excerpt"]]
            assert item["role"] == "patient_report" and item["author"].startswith("Caregiver conversation")
            return schema(candidates=[{"plan_item_id": plan["id"], "citation_numbers": [item["number"]],
                                       "recommendation": "Would you like help arranging the follow-up?"}])

        monkeypatch.setattr(live, "call", select)
        candidate, = live.review(context).candidates
        _, evidence = validate_candidate(candidate, context, verify=lambda *_: True)
        assert [e["id"] for e in evidence] == [plan["source_id"], report["source_id"]]
        assert evidence[1]["memory_id"] == report["id"]
