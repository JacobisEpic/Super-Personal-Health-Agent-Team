"""Sign in with ChatGPT and the ChatGPT-plan model adapter, with stubbed HTTP. No test contacts OpenAI."""
import io
import json
import os
import random
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

import pytest
from fastapi.testclient import TestClient

from app import chatgpt_auth as auth
from app.domain import ChatOutput
from app.main import create_app
from app.model import ChatGPTModel, ModelFailure


def _prime(bits, rng):
    while True:
        n = rng.getrandbits(bits) | (1 << bits - 1) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)):
            return n


RNG = random.Random(7)
P, Q, E = _prime(512, RNG), _prime(512, RNG), 65537
N, D = P * Q, pow(E, -1, (P - 1) * (Q - 1))
JWKS = {"keys": [{"kty": "RSA", "kid": "k1", "n": auth.b64url(N.to_bytes(128, "big")), "e": auth.b64url(E.to_bytes(3, "big"))}]}


def sign(claims, kid="k1"):
    head = auth.b64url(json.dumps({"alg": "RS256", "kid": kid}).encode())
    body = auth.b64url(json.dumps(claims).encode())
    digest = __import__("hashlib").sha256(f"{head}.{body}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (128 - 19 - 32 - 3) + b"\x00" + auth.SHA256_PREFIX + digest
    return f"{head}.{body}.{auth.b64url(pow(int.from_bytes(em, 'big'), D, N).to_bytes(128, 'big'))}"


def claims(**over):
    return {"iss": auth.ISSUER, "aud": "oaiapp_1", "sub": "user_1", "email": "demo@example.com",
            "exp": time.time() + 3600, "nonce": "n", **over}


def test_id_token_validation():
    assert auth.validate_id_token(sign(claims()), "oaiapp_1", "n", JWKS)["sub"] == "user_1"
    for bad, kw in [(claims(iss="https://evil"), {}), (claims(aud="other"), {}), (claims(exp=1), {}),
                    (claims(nonce="x"), {}), (claims(), {"kid": "k2"})]:
        with pytest.raises(auth.ChatGPTAuthError):
            auth.validate_id_token(sign(bad, **kw), "oaiapp_1", "n", JWKS)
    head, body, sig = sign(claims()).split(".")
    tampered = auth.b64url(json.dumps(claims(sub="attacker")).encode())
    with pytest.raises(auth.ChatGPTAuthError):
        auth.validate_id_token(f"{head}.{tampered}.{sig}", "oaiapp_1", "n", JWKS)


class Http:
    def __init__(self, tokens=None, refresh=None):
        self.calls = []
        self.tokens, self.refresh = tokens, refresh

    def __call__(self, url, form=None, token=None, timeout=20):
        self.calls.append((url, form, token))
        if url == auth.DISCOVERY_URL:
            return 200, {"jwks_uri": "https://auth.openai.com/jwks", "revocation_endpoint": "https://auth.openai.com/revoke"}, None
        if url.endswith("/jwks"):
            return 200, JWKS, None
        if url.endswith("/revoke"):
            return 200, None, None
        if url == auth.TOKEN_URL and form["grant_type"] == "authorization_code":
            return self.tokens() if callable(self.tokens) else self.tokens
        if url == auth.TOKEN_URL:
            return self.refresh
        raise AssertionError(url)


def run_login(tmp_path, callback, tokens, existing=None, timeout=5):
    store = auth.CredentialStore(tmp_path / "cfg", http=None)
    if existing:
        store.save(existing)
    http, seen = Http(tokens), {}

    def browser(url):
        params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        seen.update(params)
        auth.NONCE_FOR_TEST = params["nonce"]
        query = callback(params)
        def deliver():
            try:
                with urlopen(params["redirect_uri"] + "?" + query, timeout=5) as response:
                    response.read()
            except HTTPError as exc:
                with exc:
                    seen["callback_status"] = exc.code
        threading.Thread(target=deliver, daemon=True).start()
    return store, http, seen, (lambda: auth.login(store, browser, port=0, timeout=timeout, http=http))


def good_tokens(scope=auth.SCOPES):
    def make():
        return 200, {"access_token": "at_1", "refresh_token": "rt_1", "id_token": sign(claims(nonce=auth.NONCE_FOR_TEST)),
                     "expires_in": 3600, "scope": scope, "token_type": "Bearer"}, None
    return make


def ok_callback(params, client_id="oaiapp_1"):
    from urllib.parse import urlencode
    return urlencode({"code": "c1", "state": params["state"], "client_id": client_id})


def test_first_login_registers_client_and_stores_protected_credentials(tmp_path):
    store, http, seen, go = run_login(tmp_path, ok_callback, good_tokens())
    status = go()
    assert status["signed_in"] and status["plan_usage"] and status["client_id"] == "oaiapp_1"
    assert seen["client_id"] == "dynamic_agent_client" and seen["agent_name_hint"] == auth.APP_NAME
    assert seen["scope"] == auth.SCOPES and seen["resource"] == auth.RESOURCE and seen["code_challenge_method"] == "S256"
    assert seen["ext_agent_host_id"].startswith("urn:uuid:") and seen["redirect_uri"].startswith("http://127.0.0.1:")
    exchange = next(f for u, f, _ in http.calls if u == auth.TOKEN_URL)
    assert exchange["client_id"] == "oaiapp_1" and exchange["redirect_uri"] == seen["redirect_uri"] and exchange["code_verifier"]
    assert os.stat(store.path).st_mode & 0o777 == 0o600
    saved = store.load()
    assert saved["subject"] == "user_1" and saved["refresh_token"] == "rt_1" and saved["ext_agent_host_id"] == seen["ext_agent_host_id"]


@pytest.mark.parametrize("callback,code", [
    (lambda p: f"error=access_denied&state={p['state']}", "consent_declined"),
    (lambda p: "code=c1&state=forged&client_id=oaiapp_1", "login_timeout"),
    (lambda p: f"code=c1&state={p['state']}", "registration_incomplete"),
])
def test_login_rejects_declined_forged_or_incomplete_callbacks(tmp_path, callback, code):
    store, http, _, go = run_login(tmp_path, callback, None, timeout=1.5)
    with pytest.raises(auth.ChatGPTAuthError) as exc:
        go()
    assert exc.value.code == code and store.load() is None
    assert not any(u == auth.TOKEN_URL for u, *_ in http.calls)


def test_login_without_plan_scope_disables_plan_usage(tmp_path):
    store, http, _, go = run_login(tmp_path, ok_callback, good_tokens("openid profile email offline_access"))
    with pytest.raises(auth.ChatGPTAuthError, match="plan usage") as exc:
        go()
    assert exc.value.code == "plan_usage_not_granted" and not store.status()["plan_usage"]
    with pytest.raises(auth.ChatGPTAuthError):
        store.access_token()


def record(**over):
    return {"client_id": "oaiapp_1", "subject": "user_1", "email": "demo@example.com", "access_token": "at_old",
            "refresh_token": "rt_old", "expires_at": 0, "scopes": sorted(auth.SCOPES.split()), **over}


def test_refresh_rotates_tokens_with_issued_client(tmp_path):
    http = Http(refresh=(200, {"access_token": "at_new", "refresh_token": "rt_new", "expires_in": 3600}, None))
    store = auth.CredentialStore(tmp_path, http=http)
    store.save(record())
    assert store.access_token() == "at_new"
    form = http.calls[-1][1]
    assert form == {"grant_type": "refresh_token", "client_id": "oaiapp_1", "refresh_token": "rt_old", "resource": auth.RESOURCE}
    assert store.load()["refresh_token"] == "rt_new" and store.access_token() == "at_new" and len(http.calls) == 1


def test_terminal_refresh_requires_sign_in_but_temporary_failure_keeps_tokens(tmp_path):
    store = auth.CredentialStore(tmp_path, http=Http(refresh=(503, None, None)))
    store.save(record())
    with pytest.raises(auth.ChatGPTAuthError, match="HTTP 503"):
        store.access_token()
    assert store.load()["refresh_token"] == "rt_old"
    store.http = Http(refresh=(400, {"error": "refresh_token_reused"}, None))
    with pytest.raises(auth.ChatGPTAuthError) as exc:
        store.access_token()
    assert exc.value.code == "reauth_required" and "refresh_token" not in store.load()
    assert store.load()["client_id"] == "oaiapp_1"


def test_logout_revokes_refresh_token(tmp_path):
    http = Http()
    store = auth.CredentialStore(tmp_path, http=http)
    store.save(record())
    assert store.logout() == "revoked"
    assert http.calls[-1][1] == {"token": "rt_old", "token_type_hint": "refresh_token", "client_id": "oaiapp_1"}
    assert not store.status()["signed_in"] and store.load()["client_id"] == "oaiapp_1"


def test_model_discovery_keeps_listed_models():
    http = lambda url, token=None, **kw: (200, {"models": [{"slug": "a", "display_name": "A", "visibility": "list"},
                                                           {"slug": "h", "display_name": "H", "visibility": "hide"}]}, None)
    assert auth.list_models("at", http=http) == [{"slug": "a", "display_name": "A"}]


# Responses API adapter

def sse(*events):
    return io.BytesIO("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode())


def text_events(text):
    return [{"type": "response.created"}, *({"type": "response.output_text.delta", "delta": text[i:i + 7]}
            for i in range(0, len(text), 7)), {"type": "response.completed", "response": {"status": "completed"}}]


@pytest.fixture
def chatgpt(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gpt-test")
    store = auth.CredentialStore(tmp_path / "cfg", http=None)
    store.save(record(access_token="at_live", expires_at=time.time() + 3600))
    return ChatGPTModel(store)


def stream(monkeypatch, *replies):
    sent = []

    def fake(req, timeout):
        assert req.full_url == "https://api.openai.com/v1/responses" and timeout > 0
        assert req.get_header("Authorization") == "Bearer at_live"
        sent.append(json.loads(req.data))
        reply = replies[len(sent) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr("app.model.urlopen", fake)
    return sent


def test_streaming_structured_request(chatgpt, monkeypatch):
    out = {"facts": [], "reply": "acknowledge", "reply_evidence_ids": []}
    sent = stream(monkeypatch, sse(*text_events(json.dumps(out))))
    assert chatgpt.chat("hello", {"facts": []}) == ChatOutput(**out)
    body = sent[0]
    assert body["store"] is False and body["stream"] is True and body["model"] == "gpt-test"
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["name"] == "ChatOutput"
    assert body["instructions"] and [i["role"] for i in body["input"]] == ["user"]
    assert not {"temperature", "max_output_tokens", "metadata", "previous_response_id", "user", "top_p"} & body.keys()
    assert chatgpt.last_latency_ms is not None


@pytest.mark.parametrize("reply,code", [
    (sse(*text_events("not json")), "chatgpt_invalid_output"),
    (sse(*text_events('{"reply": "nonsense"}')), "chatgpt_invalid_output"),
    (sse({"type": "response.output_text.delta", "delta": "{"}), "chatgpt_stream_incomplete"),
    (sse({"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}}),
     "chatgpt_subscription_sharing_usage_limit_exceeded"),
    (sse({"type": "response.incomplete", "response": {}}), "chatgpt_incomplete"),
    (HTTPError("u", 429, "", {}, io.BytesIO(b'{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}')),
     "chatgpt_subscription_sharing_usage_limit_exceeded"),
    (HTTPError("u", 401, "", {}, io.BytesIO(b'{"detail":"denied"}')), "chatgpt_unauthorized"),
    (HTTPError("u", 403, "", {}, io.BytesIO(b'{"error":{"code":"subscription_sharing_user_not_eligible"}}')),
     "chatgpt_subscription_sharing_user_not_eligible"),
    (TimeoutError("timed out"), "chatgpt_timeout"),
])
def test_failures_are_explicit(chatgpt, monkeypatch, reply, code):
    stream(monkeypatch, reply)
    with pytest.raises(ModelFailure, match=f"^{code}$"):
        chatgpt.chat("hello", {})


def test_not_signed_in_or_no_model_is_unconfigured(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gpt-test")
    model = ChatGPTModel(auth.CredentialStore(tmp_path, http=None))
    assert not model.configured
    with pytest.raises(ModelFailure, match="chatgpt_not_signed_in"):
        model.chat("hi", {})


def test_app_labels_chatgpt_mode_and_never_falls_back(tmp_path, monkeypatch, chatgpt):
    stream(monkeypatch, sse(*text_events("garbage")))
    with TestClient(create_app(tmp_path / "demo.db", chatgpt, demo=True, auth="legacy")) as c:
        assert c.get("/health").json()["llm_mode"] == "chatgpt"
        r = c.post("/v1/profiles/sarah/chat", json={"message": "What is in my file?", "client_message_id": "1"})
        assert r.status_code == 503 and c.get("/v1/profiles/sarah/messages").json()[-1]["processing_status"] == "failed"


def test_llm_mode_chatgpt_selects_adapter(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "chatgpt")
    monkeypatch.setenv("STAR_CHATGPT_HOME", str(tmp_path / "cfg"))
    with TestClient(create_app(tmp_path / "demo.db", demo=True)) as c:
        health = c.get("/health").json()
        assert health["llm_mode"] == "chatgpt" and health["configured"] is False


def test_rejected_client_registers_again_on_next_login(tmp_path):
    store = auth.CredentialStore(tmp_path, http=Http(refresh=(401, {"error": "invalid_client"}, None)))
    store.save(record())
    with pytest.raises(auth.ChatGPTAuthError) as exc:
        store.access_token()
    assert exc.value.code == "invalid_client" and "client_id" not in store.load()
