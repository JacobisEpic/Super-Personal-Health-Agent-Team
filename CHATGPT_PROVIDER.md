# ChatGPT plan provider (`LLM_MODE=chatgpt`)

This provider runs STAR's existing model contract (`ChatOutput` for chat, extraction, recall and appointment tool selection; `ReviewOutput` for proactive review) on the signed-in user's ChatGPT plan. It uses the documented [Sign in with ChatGPT open-source flow](https://developers.openai.com/siwc/token-sharing-open-source) and the public Responses API. It never reads browser cookies or calls ChatGPT backend endpoints. The `mock` and `live` (API key) providers are unchanged.

## How it works
- `app/chatgpt_auth.py` handles sign-in:
  - Loopback OAuth with PKCE on `127.0.0.1:1455/auth/callback`, starting with `client_id=dynamic_agent_client`.
  - Sends `agent_name_hint` and a persisted `ext_agent_host_id` (`urn:uuid:`).
  - Requests the scopes `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`, with `resource=https://api.openai.com/v1`.
  - Saves the client ID issued at registration and reuses it on later sign-ins.
  - Validates the ID token's RS256 signature against OpenAI's published keys, plus issuer, audience, expiry and nonce. It refuses inference unless `chatgpt.tokens.use.direct` was granted.
  - Stores credentials atomically with `0600` permissions under `~/.config/star-health-agent/` (override with `STAR_CHATGPT_HOME`).
  - Refreshes the token 5 minutes before expiry, serialized with a file lock. A refresh error that means the token is dead clears the tokens and asks you to sign in again.
  - `logout` revokes the refresh token.
  - `models` lists the models your account can use.
- `ChatGPTModel` in `app/model.py` subclasses `LiveModel`:
  - Calls `POST /v1/responses` with `store:false`, `stream:true`, the system prompt in `instructions`, the user content in `input`, and `text.format=json_schema` built from the Pydantic contract.
  - Only `response.completed` counts as success. The streamed text is validated with Pydantic.
  - Every failure raises `ModelFailure("chatgpt_<code>")`. This includes usage limits (`subscription_sharing_usage_limit_exceeded`), ineligible accounts, 401/403, `response.failed`/`response.incomplete`, a truncated stream, invalid output and timeouts.
  - STAR's existing handling then marks the message `failed` and returns 503. Nothing falls back to scripted output.
- The run label (`model_mode`) and `/health` show `chatgpt`, and the UI shows "LIVE · using ChatGPT plan".
- SQLite stays authoritative. The model only proposes; the runtime validates everything and the patient approves. Context sent to the model is the same household-scoped `retrieve()` output that `live` already uses.

## Setup and verification (on your own machine)
The browser callback goes to 127.0.0.1, so sign in on the computer running the browser. Never paste tokens into chat or GitHub.
```sh
uv sync --locked
uv run --locked python -m scripts.chatgpt_login login     # approve "use your ChatGPT plan"
uv run --locked python -m scripts.chatgpt_login models    # pick a slug
LLM_MODEL=<slug> uv run --locked python -m scripts.chatgpt_smoke
LLM_MODE=chatgpt LLM_MODEL=<slug> uv run --locked python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
The smoke test uses a temporary database and synthetic data. It prints PASS/FAIL and latency for:
- ordinary conversation
- memory extraction
- preference recall
- evidence-backed proactive proposal
- appointment tool selection (`coordinate`)
- household isolation (403 across households, no other-household names in model input)
- invalid output and timeout handling

Manage usage at ChatGPT Settings → Usage. Plus plans share a 5-hour limit across apps.

## Verification status
- Offline: `uv run --locked python -m pytest -q -W error` passes. `tests/test_chatgpt.py` uses stubbed HTTP and covers the OAuth parameters, callback rejection, ID-token signature checks, 0600 storage, refresh rotation, terminal refresh errors, revocation, model listing, the streaming request shape and each error path.
- **Live: not yet verified.** It needs your interactive sign-in.

## Known limitations
- Stores one ChatGPT account per host; there is no account picker.
- `strict:false` JSON schema; Pydantic is the enforcing validator.
- Server-side preview limits apply (see the [preview limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)).
- Uses `fcntl`, so it runs on macOS and Linux, not native Windows.
