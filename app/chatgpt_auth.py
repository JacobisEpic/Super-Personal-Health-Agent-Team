"""Sign in with ChatGPT for open-source/local apps: OAuth (PKCE, dynamic client registration), protected local
credential storage, token renewal and model discovery. Follows developers.openai.com/siwc/token-sharing-open-source."""
import base64
import fcntl
import hashlib
import json
import os
import secrets
import tempfile
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = ISSUER + "/api/accounts/authorize"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
DISCOVERY_URL = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
APP_NAME = "STAR Health Agent"
CALLBACK_PATH = "/auth/callback"
DEFAULT_PORT = 1455
REFRESH_MARGIN = 300
TERMINAL_REFRESH = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                    "refresh_token_invalidated", "refresh_token_reused"}
# SHA-256 DigestInfo prefix for RSASSA-PKCS1-v1_5 (RFC 8017 section 9.2).
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class ChatGPTAuthError(Exception):
    """`code` is stable and safe to show; the message never contains a token."""
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def pkce_pair():
    verifier = b64url(secrets.token_bytes(48))
    return verifier, b64url(hashlib.sha256(verifier.encode()).digest())


def http_json(url, form=None, token=None, timeout=20):
    """Returns (status, parsed body or None, request id). Form posts are urlencoded; tokens go only in headers."""
    headers = {"Accept": "application/json"}
    data = None
    if form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = Request(url, data=data, headers=headers)
    if token:
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urlopen(req, timeout=timeout) as res:
            raw, status, rid = res.read(1_000_000), res.status, res.headers.get("x-request-id")
    except HTTPError as exc:
        raw, status, rid = exc.read(100_000), exc.code, exc.headers.get("x-request-id") if exc.headers else None
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = None
    return status, body, rid


def error_code(body):
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return err.get("code") or err.get("type")
        if isinstance(err, str):
            return err
    return None


def verify_rs256(token, jwks):
    """Verify a JWT's RS256 signature against a JWKS without third-party crypto. Returns (header, claims)."""
    try:
        head_b64, body_b64, sig_b64 = token.split(".")
        header, claims = json.loads(unb64url(head_b64)), json.loads(unb64url(body_b64))
    except ValueError as exc:
        raise ChatGPTAuthError("invalid_id_token", "ID token is malformed") from exc
    if header.get("alg") != "RS256":
        raise ChatGPTAuthError("invalid_id_token", "Unexpected ID token algorithm")
    key = next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid") and k.get("kty") == "RSA"), None)
    if not key:
        raise ChatGPTAuthError("invalid_id_token", "No published key matches the ID token")
    n, e = int.from_bytes(unb64url(key["n"]), "big"), int.from_bytes(unb64url(key["e"]), "big")
    size = (n.bit_length() + 7) // 8
    signature = int.from_bytes(unb64url(sig_b64), "big")
    if signature >= n:
        raise ChatGPTAuthError("invalid_id_token", "ID token signature is invalid")
    digest = hashlib.sha256(f"{head_b64}.{body_b64}".encode()).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(SHA256_PREFIX) - len(digest) - 3) + b"\x00" + SHA256_PREFIX + digest
    if not secrets.compare_digest(pow(signature, e, n).to_bytes(size, "big"), expected):
        raise ChatGPTAuthError("invalid_id_token", "ID token signature is invalid")
    return header, claims


def validate_id_token(id_token, client_id, nonce, jwks, now=None):
    _, claims = verify_rs256(id_token, jwks)
    now = time.time() if now is None else now
    aud = claims.get("aud")
    if claims.get("iss") != ISSUER:
        raise ChatGPTAuthError("invalid_id_token", "ID token issuer mismatch")
    if client_id not in (aud if isinstance(aud, list) else [aud]):
        raise ChatGPTAuthError("invalid_id_token", "ID token audience mismatch")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - 60:
        raise ChatGPTAuthError("invalid_id_token", "ID token expired")
    if nonce is not None and claims.get("nonce") != nonce:
        raise ChatGPTAuthError("invalid_id_token", "ID token nonce mismatch")
    if not claims.get("sub"):
        raise ChatGPTAuthError("invalid_id_token", "ID token has no subject")
    return claims


class CredentialStore:
    """One ChatGPT account record (issued client ID, verified identity, tokens) plus this host's stable ID.
    Files are written atomically with 0600 permissions; refreshes are serialized across processes."""

    def __init__(self, home=None, http=http_json, clock=time.time):
        self.home = Path(home or os.getenv("STAR_CHATGPT_HOME") or Path.home() / ".config" / "star-health-agent")
        self.path = self.home / "chatgpt_credentials.json"
        self.http, self.clock = http, clock

    def _write(self, path, data):
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.home, prefix=".credentials-")  # fresh 0600 file, never reused
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(data, handle, indent=2)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise

    @contextmanager
    def locked(self):
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.home / ".lock", "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def host_id(self):
        path = self.home / "host_id"
        if path.exists():
            return path.read_text().strip()
        value = f"urn:uuid:{uuid.uuid4()}"
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(value)
        return value

    def load(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None

    def save(self, record):
        self._write(self.path, record)

    def status(self):
        record = self.load() or {}
        return {"signed_in": bool(record.get("access_token")), "email": record.get("email"),
                "client_id": record.get("client_id"), "plan_usage": PLAN_SCOPE in record.get("scopes", []),
                "expires_at": record.get("expires_at"), "credentials": str(self.path)}

    def _apply_tokens(self, record, tokens):
        record.update(access_token=tokens["access_token"], token_type=tokens.get("token_type", "Bearer"),
                      expires_in=tokens.get("expires_in"), saved_at=self.clock(),
                      expires_at=self.clock() + float(tokens.get("expires_in") or 3600),
                      scopes=sorted((tokens.get("scope") or " ".join(record.get("scopes", []))).split()))
        if tokens.get("refresh_token"):
            record["refresh_token"] = tokens["refresh_token"]
        if tokens.get("id_token"):
            record["id_token"] = tokens["id_token"]
        return record

    def access_token(self):
        """A current access token authorized for ChatGPT plan usage, refreshing near expiry."""
        record = self.load()
        if not record or not record.get("access_token"):
            raise ChatGPTAuthError("not_signed_in", "Run: uv run --locked python -m scripts.chatgpt_login login")
        if PLAN_SCOPE not in record.get("scopes", []):
            raise ChatGPTAuthError("plan_usage_not_granted", "ChatGPT plan usage was not authorized; sign in again")
        if record.get("expires_at", 0) - REFRESH_MARGIN > self.clock():
            return record["access_token"]
        with self.locked():
            record = self.load()  # another process may have refreshed while we waited
            if record.get("expires_at", 0) - REFRESH_MARGIN > self.clock():
                return record["access_token"]
            return self._refresh(record)["access_token"]

    def _refresh(self, record):
        if not record.get("refresh_token"):
            raise ChatGPTAuthError("reauth_required", "No refresh token; sign in again")
        try:
            status, body, _ = self.http(TOKEN_URL, form={"grant_type": "refresh_token", "client_id": record["client_id"],
                                                         "refresh_token": record["refresh_token"], "resource": RESOURCE})
        except (URLError, OSError) as exc:
            raise ChatGPTAuthError("refresh_unavailable", f"Token refresh failed ({type(exc).__name__})") from exc
        code = error_code(body)
        if status == 200 and isinstance(body, dict) and body.get("access_token"):
            self.save(self._apply_tokens(record, body))
            return record
        if code in TERMINAL_REFRESH or (status in (400, 401) and code != "invalid_client"):
            for key in ("access_token", "refresh_token", "expires_at"):
                record.pop(key, None)
            self.save(record)
            raise ChatGPTAuthError("reauth_required", f"Refresh rejected ({code or status}); sign in again")
        if code == "invalid_client":
            for key in ("client_id", "access_token", "refresh_token", "expires_at"):
                record.pop(key, None)
            self.save(record)  # next login registers a new client
            raise ChatGPTAuthError("invalid_client", "OAuth client rejected; sign in again to re-register")
        raise ChatGPTAuthError("refresh_unavailable", f"Token refresh failed (HTTP {status})")

    def logout(self):
        """Revoke the renewable session, then clear tokens. Keeps the client registration and host ID."""
        record = self.load()
        if not record:
            return "not_signed_in"
        confirmed = False
        if record.get("refresh_token"):
            try:
                _, config, _ = self.http(DISCOVERY_URL)
                status, _, _ = self.http(config["revocation_endpoint"], form={
                    "token": record["refresh_token"], "token_type_hint": "refresh_token", "client_id": record["client_id"]})
                confirmed = status == 200
            except (URLError, OSError, KeyError, TypeError):
                confirmed = False
        for key in ("access_token", "refresh_token", "id_token", "expires_at"):
            record.pop(key, None)
        self.save(record)
        return "revoked" if confirmed else "cleared_locally_revocation_unconfirmed"


def authorize_url(*, client_id, host_id, redirect_uri, state, nonce, challenge, login_hint=None):
    params = {"client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri, "scope": SCOPES,
              "resource": RESOURCE, "state": state, "nonce": nonce, "code_challenge_method": "S256",
              "code_challenge": challenge, "ext_agent_host_id": host_id}
    if client_id == "dynamic_agent_client":
        params["agent_name_hint"] = APP_NAME
    elif login_hint:
        params["login_hint"] = login_hint
    return AUTHORIZE_URL + "?" + urlencode(params)


def wait_for_callback(server, timeout, state):
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            # Callbacks without this attempt's state are ignored so they cannot end the sign-in.
            if parsed.path != CALLBACK_PATH or not secrets.compare_digest(params.get("state", ""), state):
                self.send_error(400)
                return
            result.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"STAR received the sign-in result. You can close this tab.")

        timeout = 5  # an idle pre-opened browser connection must not block the real callback

        def log_message(self, *args):  # never log the query string (it carries the code)
            pass

    server.RequestHandlerClass = Handler
    server.timeout = 1
    deadline = time.monotonic() + timeout
    while not result and time.monotonic() < deadline:
        server.handle_request()
    server.server_close()
    if not result:
        raise ChatGPTAuthError("login_timeout", "No sign-in callback received")
    return result


def login(store, open_browser, port=DEFAULT_PORT, timeout=300, http=http_json):
    """Interactive local sign-in. Returns the saved status. Raises ChatGPTAuthError on decline or invalid result."""
    existing = store.load() or {}
    host_id = store.host_id()
    client_id = existing.get("client_id") or "dynamic_agent_client"
    try:
        server = HTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError:
        if client_id == "dynamic_agent_client" and port == DEFAULT_PORT:
            raise ChatGPTAuthError("port_in_use", f"127.0.0.1:{port} is busy; free it or pass --port")
        server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    redirect_uri = f"http://127.0.0.1:{server.server_address[1]}{CALLBACK_PATH}"
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier, challenge = pkce_pair()
    open_browser(authorize_url(client_id=client_id, host_id=host_id, redirect_uri=redirect_uri, state=state,
                               nonce=nonce, challenge=challenge, login_hint=existing.get("email")))
    callback = wait_for_callback(server, timeout, state)
    if not secrets.compare_digest(callback.get("state", ""), state):
        raise ChatGPTAuthError("state_mismatch", "Sign-in callback state did not match; nothing was saved")
    if callback.get("error"):
        code = "consent_declined" if callback["error"] == "access_denied" else callback["error"]
        raise ChatGPTAuthError(code, "Sign-in was not completed")
    issued = callback.get("client_id")
    if client_id == "dynamic_agent_client":
        if not issued or issued == "dynamic_agent_client":
            raise ChatGPTAuthError("registration_incomplete", "Callback did not include an issued client ID")
        client_id = issued
    elif issued and issued != client_id:
        raise ChatGPTAuthError("client_mismatch", "Callback returned a different client ID; nothing was saved")
    status, tokens, _ = http(TOKEN_URL, form={"grant_type": "authorization_code", "client_id": client_id,
                                              "code": callback.get("code", ""), "code_verifier": verifier,
                                              "redirect_uri": redirect_uri, "resource": RESOURCE})
    if status != 200 or not isinstance(tokens, dict) or not tokens.get("access_token") or not tokens.get("id_token"):
        raise ChatGPTAuthError(error_code(tokens) or "token_exchange_failed", f"Code exchange failed (HTTP {status})")
    _, config, _ = http(DISCOVERY_URL)
    _, jwks, _ = http(config["jwks_uri"])
    claims = validate_id_token(tokens["id_token"], client_id, nonce, jwks)
    if existing.get("subject") and existing.get("client_id") == client_id and existing["subject"] != claims["sub"]:
        raise ChatGPTAuthError("account_mismatch", "Signed in as a different account than the saved registration")
    record = {"email": claims.get("email"), "issuer": ISSUER, "subject": claims["sub"], "client_id": client_id,
              "ext_agent_host_id": host_id}
    store._apply_tokens(record, tokens)
    with store.locked():  # an in-flight refresh of the old session must not overwrite this sign-in
        store.save(record)
    if PLAN_SCOPE not in record["scopes"]:
        raise ChatGPTAuthError("plan_usage_not_granted", "Signed in, but ChatGPT plan usage was not authorized")
    return store.status()


def list_models(token, http=http_json):
    """The signed-in account's model catalog, keeping display models in server order."""
    status, body, rid = http(RESOURCE + "/models", token=token)
    if status != 200 or not isinstance(body, dict):
        raise ChatGPTAuthError(error_code(body) or f"http_{status}", f"Model listing failed (HTTP {status}, request {rid})")
    return [{"slug": m.get("slug"), "display_name": m.get("display_name")}
            for m in body.get("models", []) if m.get("visibility") == "list"]
