"""Margret backend.

Serves the web UI, routes every AI request through one provider router (Anthropic by
default, Ollama or Google Gemini as alternatives), runs and checks the student's Python,
and logs every event so the voice and text conditions can be compared afterwards.
"""
import csv
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

BASE = Path(__file__).parent


def load_env():
    """Tiny .env reader so nobody has to type environment variables."""
    f = BASE / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if v and k not in os.environ:
            os.environ[k] = v


load_env()

LOG_DIR = BASE / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "sessions.jsonl"

PORT = int(os.environ.get("PORT", "5000"))
PUBLIC_MODE = bool(os.environ.get("RENDER") or os.environ.get("MARGRET_PUBLIC") == "1")
HOST = os.environ.get("HOST", "0.0.0.0" if PUBLIC_MODE else "127.0.0.1")
ALLOW_PUBLIC_EXECUTION = os.environ.get("ALLOW_PUBLIC_EXECUTION") == "1"
ADMIN_TOKEN = os.environ.get("MARGRET_ADMIN_TOKEN", "").strip()
SETTINGS_FILE = BASE / "settings.json"  # non-secret preferences only: provider, models, Ollama address
ENV_FILE = BASE / ".env"
FEEDBACK_FILE = LOG_DIR / "feedback.jsonl"
SESSION_DB = Path(os.environ.get("MARGRET_SESSION_DB") or Path(tempfile.gettempdir()) / "margret_sessions.db")
SESSION_COOKIE = "margret_sid"
SESSION_TTL = 12 * 3600
MAX_CODE_CHARS = 50000
MAX_OUTPUT_CHARS = 32768

# Developer-only overrides, used to point the tests at a mock server.
ANTHROPIC_BASE = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
GEMINI_BASE = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")

DEFAULT_PROVIDER = "anthropic"
PROVIDERS = {
    "anthropic": {
        "label": "Anthropic (Claude)", "needs_key": True, "env_key": "ANTHROPIC_API_KEY",
        "default_model": os.environ.get("ANTHROPIC_MODEL", ""),
        "models": [],
    },
    "ollama": {
        "label": "Ollama (local)", "needs_key": False, "env_key": None,
        "default_model": os.environ.get("OLLAMA_MODEL", "llama3.1"),
        "models": ["llama3.1", "llama3.2", "qwen2.5-coder", "codellama"],
    },
    "gemini": {
        "label": "Google Gemini", "needs_key": True, "env_key": "GEMINI_API_KEY",
        "default_model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        "models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite", "gemini-2.0-flash"],
    },
}


def clean_key(v):
    v = (v or "").strip()
    return "" if (not v or "your_key" in v.lower() or v.endswith("...")) else v


def valid_model(m):
    return isinstance(m, str) and re.fullmatch(r"[A-Za-z0-9._:/\-]{1,100}", m) is not None


def valid_url(u):
    if not isinstance(u, str):
        return False
    u = u.strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?", u):
        return False
    parsed = urlparse(u)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    # Always block cloud metadata / link-local addresses
    if host in ("169.254.169.254", "metadata.google.internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local:
            return False
        if PUBLIC_MODE and (ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False
    except ValueError:
        if PUBLIC_MODE:
            if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal", ".localhost")):
                return False
            try:
                for info in socket.getaddrinfo(host, None):
                    rip = ipaddress.ip_address(info[4][0])
                    if rip.is_private or rip.is_loopback or rip.is_link_local or rip.is_reserved or rip.is_multicast or rip.is_unspecified:
                        return False
            except OSError:
                return False
    return True


_lock = threading.RLock()
_SESSIONS = {}
_MEMORY_KEYS = {}  # API keys stay strictly in short-lived server memory, NEVER written to SQLite
_RATE_BUCKETS = {}


def _init_session_db():
    with sqlite3.connect(SESSION_DB, timeout=5) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, data TEXT NOT NULL, last_seen REAL NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS rate_limits (bucket_ip TEXT PRIMARY KEY, timestamps TEXT NOT NULL)")


try:
    _init_session_db()
except Exception as e:
    print(f"[margret] warning: session DB init failed ({type(e).__name__})", file=sys.stderr)


def _db_load_session(sid):
    try:
        with sqlite3.connect(SESSION_DB, timeout=5) as conn:
            row = conn.execute("SELECT data FROM sessions WHERE sid = ?", (sid,)).fetchone()
            if not row:
                return None
            st = json.loads(row[0])
            # Re-attach in-memory keys (or env defaults), never read keys from SQLite
            env_keys = {k: clean_key(os.environ.get(v["env_key"], "")) if v["env_key"] else "" for k, v in PROVIDERS.items()}
            mem = _MEMORY_KEYS.get(sid, {})
            st["keys"] = {k: mem.get(k, env_keys[k]) for k in PROVIDERS}
            st["key_source"] = {k: ("session" if mem.get(k) else ("env" if env_keys[k] else None)) for k in PROVIDERS}
            return st
    except Exception as e:
        print(f"[margret] session DB load error: {type(e).__name__}", file=sys.stderr)
        return None


def _db_save_session(sid, st):
    try:
        # Strip plaintext API keys before persisting non-sensitive session metadata to SQLite
        safe = {k: v for k, v in st.items() if k != "keys"}
        safe["key_source"] = {k: ("env" if (k in PROVIDERS and PROVIDERS[k]["env_key"] and clean_key(os.environ.get(PROVIDERS[k]["env_key"], ""))) else None) for k in PROVIDERS}
        if sid in _MEMORY_KEYS:
            _MEMORY_KEYS[sid] = dict(st.get("keys", {}))
        elif any(st.get("keys", {}).get(k) and st.get("key_source", {}).get(k) == "session" for k in PROVIDERS):
            _MEMORY_KEYS[sid] = dict(st.get("keys", {}))
        with sqlite3.connect(SESSION_DB, timeout=5) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions (sid, data, last_seen) VALUES (?, ?, ?)",
                (sid, json.dumps(safe), st.get("last_seen", time.time())),
            )
    except Exception as e:
        print(f"[margret] session DB save error: {type(e).__name__}", file=sys.stderr)


def _db_delete_session(sid):
    _MEMORY_KEYS.pop(sid, None)
    try:
        with sqlite3.connect(SESSION_DB, timeout=5) as conn:
            conn.execute("DELETE FROM sessions WHERE sid = ?", (sid,))
    except Exception as e:
        print(f"[margret] session DB delete error: {type(e).__name__}", file=sys.stderr)


def _db_prune_sessions(cutoff):
    try:
        with sqlite3.connect(SESSION_DB, timeout=5) as conn:
            rows = conn.execute("SELECT sid FROM sessions WHERE last_seen < ?", (cutoff,)).fetchall()
            for (old_sid,) in rows:
                _MEMORY_KEYS.pop(old_sid, None)
            conn.execute("DELETE FROM sessions WHERE last_seen < ?", (cutoff,))
    except Exception as e:
        print(f"[margret] session DB prune error: {type(e).__name__}", file=sys.stderr)


def new_session_state():
    keys = {k: clean_key(os.environ.get(v["env_key"], "")) if v["env_key"] else "" for k, v in PROVIDERS.items()}
    s = {
        "provider": DEFAULT_PROVIDER,
        "models": {k: v["default_model"] for k, v in PROVIDERS.items()},
        "user_models": {},  # only models the user chose on purpose; these are the only ones saved to disk
        "fetched_models": {},  # dynamically fetched model IDs per provider
        "model_names": {},  # friendly display names keyed by model ID per provider
        "ollama_url": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        # API keys live only in this process's memory / isolated session store.
        # They are never written to settings.json, never logged, never sent to the browser.
        "keys": keys,
        "key_source": {k: ("env" if keys[k] else None) for k in PROVIDERS},
        "is_admin": False,
        "last_seen": time.time(),
    }
    if not PUBLIC_MODE:
        load_settings_into(s)
    return s


def load_settings_into(st):
    """Saved preferences win over built-in defaults, so a user's choice is never overwritten."""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    if data.get("provider") in PROVIDERS:
        st["provider"] = data["provider"]
    for k, m in (data.get("models") or {}).items():
        if k in PROVIDERS and valid_model(m):
            st["models"][k] = m
            st["user_models"][k] = m
    if valid_url(data.get("ollama_url")):
        st["ollama_url"] = data["ollama_url"].rstrip("/")


def current_state():
    try:
        st = getattr(g, "margret_state", None)
        if st is not None:
            return st
    except RuntimeError:
        pass
    with _lock:
        if "__local__" not in _SESSIONS:
            _SESSIONS["__local__"] = new_session_state()
        return _SESSIONS["__local__"]


def save_settings(st=None):
    if PUBLIC_MODE:
        return
    st = st or current_state()
    with _lock:
        data = {"provider": st["provider"], "models": st["user_models"], "ollama_url": st["ollama_url"]}
    SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def persist_env(name, value):
    """Write NAME=value into .env (local, git-ignored). Used only when the user ticks the box."""
    if PUBLIC_MODE:
        raise PermissionError("Disabled in public deployment mode")
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    out, done = [], False
    for ln in lines:
        if re.match(rf"\s*{re.escape(name)}\s*=", ln):
            if not done:
                out.append(f"{name}={value}")
                done = True
        else:
            out.append(ln)
    if not done:
        out.append(f"{name}={value}")
    tmp = ENV_FILE.with_name(".env.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    tmp.replace(ENV_FILE)


def client_ip():
    """Trusted client IP (ProxyFix normalizes remote_addr behind Render's proxy)."""
    return str(request.remote_addr or "local").strip()


def rate_limited(bucket, limit=60, window=60):
    ip = client_ip()
    key = f"{bucket}:{ip}"
    now = time.time()
    try:
        with sqlite3.connect(SESSION_DB, timeout=5) as conn:
            row = conn.execute("SELECT timestamps FROM rate_limits WHERE bucket_ip = ?", (key,)).fetchone()
            ts = [t for t in (json.loads(row[0]) if row else []) if now - t < window]
            if len(ts) >= limit:
                return True
            ts.append(now)
            conn.execute("INSERT OR REPLACE INTO rate_limits (bucket_ip, timestamps) VALUES (?, ?)", (key, json.dumps(ts)))
            return False
    except Exception as e:
        print(f"[margret] rate limit DB fallback: {type(e).__name__}", file=sys.stderr)
        with _lock:
            ts = [t for t in _RATE_BUCKETS.get(key, []) if now - t < window]
            if len(ts) >= limit:
                return True
            ts.append(now)
            _RATE_BUCKETS[key] = ts
        return False


def is_admin():
    """Check whether the caller is authenticated as an administrator."""
    if not PUBLIC_MODE and not ADMIN_TOKEN:
        return True
    if not ADMIN_TOKEN:
        return False
    auth = request.headers.get("Authorization", "")
    token = auth[7:].strip() if auth.startswith("Bearer ") else request.headers.get("X-Admin-Token", "").strip()
    if token and secrets.compare_digest(token, ADMIN_TOKEN):
        return True
    return bool(current_state().get("is_admin"))


with _lock:
    _SESSIONS["__local__"] = new_session_state()

app = Flask(__name__, static_folder="static", static_url_path="")
if PUBLIC_MODE:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
if PUBLIC_MODE and not os.environ.get("SECRET_KEY"):
    print("[margret] warning: SECRET_KEY is not set in public mode", file=sys.stderr)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0  # always serve the newest JS/CSS
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024  # 512 KB max request payload


LOCAL_ORIGIN = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "").strip()


@app.before_request
def attach_session():
    if request.method == "OPTIONS":
        return
    if PUBLIC_MODE and request.method == "POST" and request.path.startswith("/api/"):
        origin = request.headers.get("Origin", "").strip()
        if origin:
            host_origin = f"{request.scheme}://{request.host}"
            if origin != host_origin and not LOCAL_ORIGIN.match(origin) and (not ALLOWED_ORIGIN or origin != ALLOWED_ORIGIN):
                return jsonify({"error": "Cross-origin request blocked.", "code": "csrf_blocked"}), 403
    now = time.time()
    sid = request.cookies.get(SESSION_COOKIE, "")
    valid_sid = bool(re.fullmatch(r"[A-Za-z0-9_\-]{16,128}", sid))
    is_local_cli = (not PUBLIC_MODE and not sid
                    and request.remote_addr in ("127.0.0.1", "::1", None)
                    and "Mozilla" not in request.headers.get("User-Agent", ""))
    with _lock:
        if len(_SESSIONS) > 200:
            stale = [k for k, v in _SESSIONS.items() if k != "__local__" and now - v.get("last_seen", now) > SESSION_TTL]
            for k in stale:
                _SESSIONS.pop(k, None)
            _db_prune_sessions(now - SESSION_TTL)
        if valid_sid:
            st = _SESSIONS.get(sid) or _db_load_session(sid)
            if st is None:
                st = new_session_state()
            _SESSIONS[sid] = st
            st["last_seen"] = now
            g.margret_state = st
            g.margret_sid = sid
            g.new_sid = None
        elif is_local_cli:
            st = _SESSIONS.setdefault("__local__", new_session_state())
            st["last_seen"] = now
            g.margret_state = st
            g.margret_sid = "__local__"
            g.new_sid = None
        else:
            new_sid = secrets.token_urlsafe(24)
            st = new_session_state()
            _SESSIONS[new_sid] = st
            g.margret_state = st
            g.margret_sid = new_sid
            g.new_sid = new_sid


@app.after_request
def allow_local_pages(resp):
    # Persist session state for multi-worker deployments
    sid = getattr(g, "margret_sid", None)
    st = getattr(g, "margret_state", None)
    if sid and sid != "__local__" and st is not None:
        _db_save_session(sid, st)
    # lets the UI work when opened from VS Code Live Server (port 5500); other websites are not allowed
    origin = request.headers.get("Origin", "")
    if LOCAL_ORIGIN.match(origin) or (ALLOWED_ORIGIN and origin == ALLOWED_ORIGIN):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Admin-Token"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Credentials"] = "true"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if getattr(g, "new_sid", None):
        resp.set_cookie(
            SESSION_COOKIE, g.new_sid,
            httponly=True, samesite="Lax", secure=request.is_secure, max_age=SESSION_TTL,
        )
    return resp


@app.errorhandler(413)
def payload_too_large(_e):
    return bad("Request payload is too large.", "payload_too_large", 413)


@app.errorhandler(500)
def internal_error(_e):
    return jsonify({"error": "Internal server error.", "code": "internal_error"}), 500


@app.route("/api/<path:_any>", methods=["OPTIONS"])
def preflight(_any):
    return ("", 204)


# ---------------------------------------------------------------- LLM

SYSTEM_PROMPT = """You are Margret, a patient and friendly programming tutor inside a voice-enabled code editor. If the student greets you, answer as Margret.
The student talks to you, so keep spoken replies short (1-3 sentences), plain, and free of markdown.
You are given the student's current code (with line numbers), the line their cursor is on, the last run output or error, and the conversation.

Always answer with a single JSON object and nothing else:
{
  "speech": "what you say to the student, conversational, no code blocks",
  "new_code": null or the COMPLETE updated file if the student asked for a change or a fix,
  "goto_line": null or an integer line number worth pointing the student to,
  "explanation": null or a slightly longer written explanation for the chat panel
}
Rules: only set new_code when a change was requested or clearly needed. Never include line numbers inside new_code.
When explaining an error, name the line, say what went wrong in plain words, then say how to fix it."""


def numbered(code: str) -> str:
    return "\n".join(f"{i + 1}: {line}" for i, line in enumerate(code.split("\n")))


def build_user_block(code, last_run, message, cursor_line):
    parts = [f"CURRENT CODE:\n{numbered(code)}"]
    if cursor_line:
        parts.append(f"The student's cursor is on line {cursor_line}.")
    if last_run:
        parts.append(f"LAST RUN ({last_run.get('status')}):\n{str(last_run.get('output', ''))[:1500]}")
    parts.append(f"STUDENT SAYS: {message}")
    return "\n\n".join(parts)


class ProviderError(Exception):
    """A problem with the AI provider, already worded for a student."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message


def redact(text):
    text = str(text)
    st = current_state()
    for k in st["keys"].values():
        if k:
            text = text.replace(k, "***")
    return text


def active():
    st = current_state()
    with _lock:
        p = st["provider"]
        return p, st["models"][p]


def get_key(provider):
    st = current_state()
    with _lock:
        return st["keys"].get(provider, "")


SETUP_HINT = {
    "anthropic": ("Anthropic (the default provider) has no API key yet. Paste your key into the AI provider bar "
                  "above and press Save & test, or add ANTHROPIC_API_KEY=... to the .env file and restart. "
                  "Margret will not switch to another provider by herself."),
    "gemini": ("Google Gemini is selected but has no API key yet. Paste your Gemini key into the AI provider bar "
               "above and press Save & test, or add GEMINI_API_KEY=... to the .env file and restart."),
}


def validate(provider, model):
    """Check the configuration before any request is sent."""
    if PROVIDERS[provider]["needs_key"] and not get_key(provider):
        raise ProviderError("not_configured", SETUP_HINT[provider])
    if not model:
        raise ProviderError("no_model", "No model is selected. Choose one in the AI provider bar.")


def network_message(provider):
    if provider == "ollama":
        return (f"Ollama is not running at {current_state()['ollama_url']}. Start Ollama (or run `ollama serve`) "
                "and try again.")
    return f"Could not reach {PROVIDERS[provider]['label']}. Check the internet connection."


def api_message(resp):
    try:
        j = resp.json()
    except ValueError:
        return resp.text[:200]
    err = j.get("error", j) if isinstance(j, dict) else j
    if isinstance(err, dict):
        return str(err.get("message") or err)[:300]
    return str(err)[:300]


def http_error(provider, model, resp):
    code, label = resp.status_code, PROVIDERS[provider]["label"]
    detail = redact(api_message(resp))
    low = detail.lower()
    if provider == "ollama":
        if code == 404:
            return ProviderError("model_missing", f"Ollama does not have the model '{model}' installed. Run:  ollama pull {model}")
        return ProviderError("provider_error", f"Ollama returned an error ({code}): {detail}")
    is_billing = code == 402 or any(
        w in low for w in ("credit", "billing", "insufficient_quota", "insufficient funds", "purchase credits", "plans & billing")
    )
    if is_billing:
        if provider == "anthropic":
            return ProviderError(
                "billing",
                "Anthropic (Claude) billing is not configured or your account has insufficient credits. "
                "Please configure Anthropic billing and add credits at platform.claude.com (Plans & Billing), then try again.",
            )
        return ProviderError("billing", f"{label} billing is not configured or the account has insufficient credits: {detail}")
    bad_key = code in (401, 403) or (provider == "gemini" and code == 400 and ("api key" in low or "api_key" in low))
    if bad_key:
        return ProviderError("invalid_key", f"{label} rejected the API key (it may be wrong, revoked, or not allowed to "
                                            "use this model). Check it and press Save & test.")
    if code == 429:
        return ProviderError("rate_limit", f"{label} rate limit or quota reached. Wait a little and try again.")
    if code in (500, 502, 503, 504, 529):
        return ProviderError("unavailable", f"{label} is temporarily unavailable or overloaded. Try again in a moment.")
    if code == 404 or ("model" in low and any(w in low for w in ("not found", "not supported", "invalid", "does not exist"))):
        return ProviderError("bad_model", f"{label} does not support the model '{model}'. Pick another model in the AI provider bar.")
    return ProviderError("provider_error", f"{label} returned an error ({code}): {detail}")


def http(provider, method, url, model=None, **kw):
    label = PROVIDERS[provider]["label"]
    if provider == "ollama":
        p = urlparse(url)
        if not valid_url(f"{p.scheme}://{p.netloc}"):
            raise ProviderError("network", "Blocked unsafe Ollama address.")
    try:
        r = requests.request(method, url, timeout=kw.pop("timeout", 120), allow_redirects=False, **kw)
    except requests.exceptions.ConnectionError:
        raise ProviderError("network", network_message(provider)) from None
    except requests.exceptions.Timeout:
        raise ProviderError("timeout", f"{label} took too long to answer. Try again.") from None
    except requests.exceptions.RequestException as e:
        raise ProviderError("network", f"The request to {label} failed ({type(e).__name__}).") from None
    if r.status_code >= 400:
        raise http_error(provider, model, r)
    return r


def prepare_history(raw):
    """Shared by Voice and Text: same cleaning, same window, same shape for every provider."""
    out = []
    for m in raw if isinstance(raw, list) else []:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant"):
            out.append({"role": m["role"], "content": str(m.get("content") or "").strip()[:4000] or "(no reply)"})
    out = out[-8:]
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def call_anthropic(model, history, user_block):
    r = http("anthropic", "POST", f"{ANTHROPIC_BASE}/v1/messages", model=model,
             headers={"x-api-key": get_key("anthropic"), "anthropic-version": "2023-06-01",
                      "content-type": "application/json"},
             json={"model": model, "max_tokens": 2000, "system": SYSTEM_PROMPT,
                   "messages": history + [{"role": "user", "content": user_block}]})
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise ProviderError("empty_reply", "Claude returned an empty answer. Try again.")
    return text


def call_gemini(model, history, user_block):
    contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
                for m in history]
    contents.append({"role": "user", "parts": [{"text": user_block}]})
    r = http("gemini", "POST", f"{GEMINI_BASE}/v1beta/models/{quote(model, safe='')}:generateContent", model=model,
             headers={"x-goog-api-key": get_key("gemini"), "content-type": "application/json"},
             json={"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]}, "contents": contents,
                   "generationConfig": {"maxOutputTokens": 4096, "responseMimeType": "application/json"}})
    cands = r.json().get("candidates") or []
    parts = (cands[0].get("content") or {}).get("parts", []) if cands else []
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise ProviderError("empty_reply", "Gemini returned no answer (it may have been blocked or cut off). Try again.")
    return text


def call_ollama(model, history, user_block):
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + history + [{"role": "user", "content": user_block}]
    r = http("ollama", "POST", f"{current_state()['ollama_url']}/api/chat", model=model, timeout=180,
             json={"model": model, "messages": msgs, "stream": False, "format": "json"})
    text = ((r.json().get("message") or {}).get("content") or "").strip()
    if not text:
        raise ProviderError("empty_reply", "Ollama returned an empty answer. Try again.")
    return text


CALLERS = {"anthropic": call_anthropic, "ollama": call_ollama, "gemini": call_gemini}


def ask_model(provider, model, history, user_block):
    """The one place a request goes out. Voice and Text both end up here."""
    return CALLERS[provider](model, history, user_block)


def ollama_models(timeout=3):
    r = http("ollama", "GET", f"{current_state()['ollama_url']}/api/tags", timeout=timeout)
    return [m.get("name", "") for m in r.json().get("models", [])]


def anthropic_models(timeout=20):
    """Fetch available Claude models dynamically from Anthropic's GET /v1/models endpoint."""
    key = get_key("anthropic")
    items, seen, after_id = [], set(), None
    for _ in range(5):
        params = {"limit": 1000}
        if after_id:
            params["after_id"] = after_id
        r = http("anthropic", "GET", f"{ANTHROPIC_BASE}/v1/models", timeout=timeout, params=params,
                 headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            data = r.json()
        except ValueError:
            raise ProviderError("provider_error", "Anthropic (Claude) returned an unreadable model list.") from None
        for m in data.get("data", []):
            mid = (m.get("id") or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                items.append({"id": mid, "display_name": (m.get("display_name") or "").strip()})
        if not data.get("has_more") or not data.get("last_id"):
            break
        after_id = data["last_id"]
    return items


def ollama_has(model, names):
    return any(n == model or n == f"{model}:latest" or n.split(":")[0] == model for n in names)


def parse_reply(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[4:] if text.startswith("json") else text
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[start: end + 1])
        except Exception:
            data = {"speech": text[:400]}
    if not isinstance(data, dict):
        data = {"speech": str(data)[:400]}
    return {
        "speech": data.get("speech") or "",
        "new_code": data.get("new_code"),
        "goto_line": data.get("goto_line"),
        "explanation": data.get("explanation"),
    }


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/status")
def status():
    provider, model = active()
    cfg = PROVIDERS[provider]
    info = {"provider": provider, "label": cfg["label"], "model": model, "configured": True,
            "reachable": None, "message": ""}
    if cfg["needs_key"] and not get_key(provider):
        info.update(configured=False, message="API key needed")
    elif not model:
        info.update(configured=False, message="model needed")
    elif provider == "ollama":
        try:
            if not ollama_has(model, ollama_models(timeout=1.5)):
                info.update(configured=False, reachable=True, message=f"model {model} not installed")
            else:
                info["reachable"] = True
        except ProviderError:
            info.update(configured=False, reachable=False, message="Ollama is not running")
    return jsonify(info)


def config_view():
    st = current_state()
    with _lock:
        return {
            "provider": st["provider"],
            "default_provider": DEFAULT_PROVIDER,
            "public_mode": PUBLIC_MODE,
            "execution_enabled": not PUBLIC_MODE or ALLOW_PUBLIC_EXECUTION,
            "admin_required": PUBLIC_MODE or bool(ADMIN_TOKEN),
            "is_admin": is_admin(),
            "settings_saved": SETTINGS_FILE.exists() and not PUBLIC_MODE,
            "providers": {
                k: {"label": v["label"], "model": st["models"][k],
                    "models": st["fetched_models"].get(k) or v["models"],
                    "model_names": st["model_names"].get(k, {}),
                    "needs_key": v["needs_key"], "configured": bool(st["keys"][k]) if v["needs_key"] else True,
                    "key_source": st["key_source"].get(k), "url": st["ollama_url"] if k == "ollama" else None}
                for k, v in PROVIDERS.items()
            },
        }


def bad(message, kind="bad_request", status=400):
    return jsonify({"error": message, "code": kind}), status


@app.get("/api/config")
def get_config():
    return jsonify(config_view())


@app.post("/api/config")
def set_config():
    """Switch provider and/or change its model, key or address. Keys are never echoed back."""
    st = current_state()
    b = request.get_json(force=True, silent=True) or {}
    provider = b.get("provider") or active()[0]
    if provider not in PROVIDERS:
        return bad("Unknown provider.")
    model, key, url = b.get("model"), b.get("api_key"), b.get("ollama_url")
    if model is not None:
        model = str(model).strip()
        if provider == "gemini":
            model = model[len("models/"):] if model.startswith("models/") else model
        if model and (not valid_model(model) or (provider == "gemini" and "/" in model)):
            return bad("That model name contains characters that are not allowed.", "bad_model")
    if key:
        key = str(key).strip()
        if not PROVIDERS[provider]["needs_key"]:
            key = None
        elif re.fullmatch(r"[A-Za-z0-9_\-.]{20,300}", key) is None:
            return bad("That does not look like an API key. Check for spaces, quotes or a cut-off paste.", "bad_key")
    if url:
        if PUBLIC_MODE and os.environ.get("MARGRET_ALLOW_USER_OLLAMA") != "1":
            return bad("Custom Ollama addresses are disabled in public mode. Use the configured server endpoint.", "bad_url")
        if provider != "ollama" or not valid_url(str(url).strip()):
            return bad("The Ollama address must look like http://127.0.0.1:11434", "bad_url")
        url = str(url).strip().rstrip("/")
    with _lock:
        st["provider"] = provider
        if model:
            st["models"][provider] = model
            st["user_models"][provider] = model
        if key:
            st["keys"][provider] = key
            st["key_source"][provider] = "session"
        if url:
            st["ollama_url"] = url
    try:
        save_settings(st)
    except OSError:
        pass
    saved_to_env = False
    if key and b.get("save_to_env") and not PUBLIC_MODE:
        try:
            persist_env(PROVIDERS[provider]["env_key"], key)
            st["key_source"][provider] = "env"
            saved_to_env = True
        except OSError:
            pass
    view = config_view()
    view["saved_to_env"] = saved_to_env
    return jsonify(view)


@app.post("/api/config/test")
def test_config():
    """Validate the selected provider for real: key accepted, service reachable, model available."""
    if rate_limited("config_test", limit=40, window=60):
        return bad("Too many connection tests. Please wait a moment.", "rate_limit", 429)
    st = current_state()
    b = request.get_json(force=True, silent=True) or {}
    provider = b.get("provider") or active()[0]
    if provider not in PROVIDERS:
        return bad("Unknown provider.")
    with _lock:
        model = st["models"][provider]
    try:
        if PROVIDERS[provider]["needs_key"] and not get_key(provider):
            raise ProviderError("not_configured", SETUP_HINT[provider])
        if provider == "ollama":
            validate(provider, model)
            names = ollama_models()
            with _lock:
                st["fetched_models"]["ollama"] = names
            ok = ollama_has(model, names)
            msg = (f"Ollama is running and '{model}' is installed." if ok else
                   f"Ollama is running, but '{model}' is not installed. Run:  ollama pull {model}")
            return jsonify({"ok": ok, "model": model, "message": msg, "models": names, "model_names": {}})
        label_map = {}
        if provider == "anthropic":
            items = anthropic_models()
            names = [m["id"] for m in items]
            label_map = {m["id"]: m["display_name"] for m in items if m["display_name"]}
            more = False
            with _lock:
                st["fetched_models"]["anthropic"] = names
                st["model_names"]["anthropic"] = label_map
                if not model and names:
                    model = names[0]
                    st["models"]["anthropic"] = model
        else:
            validate(provider, model)
            r = http("gemini", "GET", f"{GEMINI_BASE}/v1beta/models", model=model, timeout=20, params={"pageSize": 1000},
                     headers={"x-goog-api-key": get_key("gemini")})
            data = r.json()
            names = [m.get("name", "").split("/", 1)[-1] for m in data.get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            label_map = {m.get("name", "").split("/", 1)[-1]: m.get("displayName", "")
                         for m in data.get("models", [])
                         if "generateContent" in m.get("supportedGenerationMethods", []) and m.get("displayName")}
            more = bool(data.get("nextPageToken"))
            with _lock:
                st["fetched_models"]["gemini"] = names
                st["model_names"]["gemini"] = label_map
        if not model:
            raise ProviderError("no_model", "No model is selected. Choose one in the AI provider bar.")
        label = PROVIDERS[provider]["label"]
        if names and model not in names and not more:
            return jsonify({"ok": False, "code": "bad_model", "model": model, "models": names, "model_names": label_map,
                            "message": f"The key works, but {label} does not offer a model called '{model}'. Pick one from the list."})
        return jsonify({"ok": True, "model": model, "models": names, "model_names": label_map,
                        "message": f"Connected to {label}. The key is accepted and '{model}' is available."})
    except ProviderError as e:
        return jsonify({"ok": False, "message": e.message, "models": [], "model_names": {}, "code": e.kind})


@app.post("/api/chat")
def chat():
    if rate_limited("chat", limit=60, window=60):
        return bad("Too many AI requests. Please wait a moment.", "rate_limit", 429)
    body = request.get_json(force=True, silent=True) or {}
    message = str(body.get("message") or "").strip()
    if not message:
        return bad("Say or type a question first.", "empty")
    history = prepare_history(body.get("history"))
    user_block = build_user_block(str(body.get("code", "")), body.get("last_run"), message, body.get("cursor_line"))
    provider, model = active()
    try:
        validate(provider, model)
        t0 = time.time()  # latency = the provider call only, identical for Voice and Text
        raw = ask_model(provider, model, history, user_block)
        latency_ms = int((time.time() - t0) * 1000)
    except ProviderError as e:
        status_code = 400 if e.kind in ("not_configured", "no_model") else 502
        return jsonify({"error": e.message, "code": e.kind, "provider": provider, "model": model}), status_code
    except Exception as e:  # never show a stack trace to a student
        print(f"[margret] unexpected error talking to {provider}: {type(e).__name__}", file=sys.stderr)
        return jsonify({"error": "Something unexpected went wrong while asking the AI. Try again.",
                        "code": "unexpected", "provider": provider, "model": model}), 500
    result = parse_reply(raw)
    result.update(provider=provider, model=model, label=PROVIDERS[provider]["label"], latency_ms=latency_ms)
    return jsonify(result)


# ---------------------------------------------------------------- running and checking code

def _limit_resources():
    """Apply POSIX CPU/memory/file limits inside the child execution process."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:
        pass


def run_python(src, timeout=8):
    """Run Python source in an isolated throwaway folder. Returns (returncode, stdout, stderr, duration_ms)."""
    src = str(src or "")
    if len(src) > MAX_CODE_CHARS:
        return -1, "", f"Code exceeds the {MAX_CODE_CHARS} character limit.", 0
    t0 = time.time()
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "main.py"
        path.write_text(src, encoding="utf-8")
        # Strip all app secrets/keys from the child environment
        env = {"PYTHONIOENCODING": "utf-8"}
        for k in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        kw = {}
        if os.name == "posix":
            kw["preexec_fn"] = _limit_resources
        try:
            p = subprocess.run(
                [sys.executable, "-I", str(path)], capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, cwd=d, stdin=subprocess.DEVNULL, env=env, **kw,
            )
        except subprocess.TimeoutExpired:
            return -1, "", f"Timed out after {timeout} seconds.", int((time.time() - t0) * 1000)
        duration_ms = int((time.time() - t0) * 1000)
        clean = lambda s: s.replace(str(path), "main.py")[:MAX_OUTPUT_CHARS]
        return p.returncode, clean(p.stdout), clean(p.stderr), duration_ms


@app.get("/health")
@app.get("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "public_mode": PUBLIC_MODE,
        "execution_enabled": not PUBLIC_MODE or ALLOW_PUBLIC_EXECUTION,
    })


@app.get("/api/admin/status")
def admin_status():
    return jsonify({"authenticated": is_admin(), "admin_required": PUBLIC_MODE or bool(ADMIN_TOKEN)})


@app.post("/api/admin/login")
def admin_login():
    if rate_limited("admin_login", limit=15, window=60):
        return bad("Too many login attempts. Wait a minute.", "rate_limit", 429)
    if not ADMIN_TOKEN:
        if not PUBLIC_MODE:
            return jsonify({"authenticated": True})
        return bad("Administrator authentication is not configured on this server.", "admin_not_configured", 403)
    b = request.get_json(force=True, silent=True) or {}
    token = str(b.get("token") or "").strip()
    if not token or not secrets.compare_digest(token, ADMIN_TOKEN):
        return bad("Invalid administrator token.", "unauthorized", 401)
    # Rotate session ID after authentication
    st = current_state()
    old_sid = getattr(g, "margret_sid", None)
    st["is_admin"] = True
    if old_sid and old_sid != "__local__":
        new_sid = secrets.token_urlsafe(32)
        with _lock:
            _SESSIONS.pop(old_sid, None)
            _SESSIONS[new_sid] = st
            if old_sid in _MEMORY_KEYS:
                _MEMORY_KEYS[new_sid] = _MEMORY_KEYS.pop(old_sid)
        _db_delete_session(old_sid)
        g.margret_sid = new_sid
        g.new_sid = new_sid
    return jsonify({"authenticated": True})


@app.post("/api/admin/logout")
def admin_logout():
    current_state()["is_admin"] = False
    return jsonify({"authenticated": False})


@app.get("/api/feedback")
def get_feedback():
    if not is_admin():
        return bad("Administrator authentication required.", "unauthorized", 401)
    items = []
    if FEEDBACK_FILE.exists():
        for ln in FEEDBACK_FILE.read_text(encoding="utf-8").splitlines():
            try:
                items.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return jsonify({"feedback": items[-100:]})


@app.post("/api/feedback")
def submit_feedback():
    if rate_limited("feedback", limit=10, window=60):
        return bad("Too many feedback submissions. Wait a moment.", "rate_limit", 429)
    b = request.get_json(force=True, silent=True) or {}
    msg = str(b.get("message") or "").strip()
    if not msg:
        return bad("Please enter your feedback first.", "empty")
    entry = {
        "ts": time.time(),
        "category": str(b.get("category") or "general")[:40],
        "message": redact(msg[:2000]),
    }
    with FEEDBACK_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return jsonify({"ok": True})


@app.post("/api/run")
def run_code():
    if PUBLIC_MODE and not ALLOW_PUBLIC_EXECUTION:
        return jsonify({
            "status": "error",
            "code": "execution_disabled",
            "error": "Server-side Python execution is disabled in public mode for security.",
            "output": "Server-side Python execution is disabled in public mode. Use AI chat to review or explain your code, or run Margaret locally for code execution.",
            "stdout": "",
            "stderr": "Server-side Python execution is disabled in public mode for security.",
            "returncode": -1,
            "duration_ms": 0,
        }), 403
    if rate_limited("run", limit=60, window=60):
        return bad("Too many code runs. Please wait a moment.", "rate_limit", 429)
    body = request.get_json(force=True, silent=True) or {}
    code = str(body.get("code") or "")
    rc, out, err, duration_ms = run_python(code)
    text = (out + ("\n" + err if err else "")).strip()
    return jsonify({
        "status": "ok" if rc == 0 else "error",
        "output": text,
        "stdout": out.rstrip(),
        "stderr": err.rstrip(),
        "returncode": rc,
        "duration_ms": duration_ms,
    })


# Hidden tests for the study tasks. Students never see these.
TESTS = {
    "t1": "assert abs(average([70, 80, 90]) - 80) < 1e-9\nassert abs(average([2, 4]) - 3) < 1e-9\n",
    "t2": "assert first_word('hello') == 'hello'\nassert first_word('good morning') == 'good'\n",
    "t3": "assert count_vowels('education') == 5\nassert count_vowels('sky') == 0\nassert count_vowels('Banana') == 3\n",
    "t4": "assert count_even([1, 2, 3, 4, 6]) == 3\nassert count_even([]) == 0\nassert count_even([1, 3]) == 0\n",
}
PASS_MARK = "__MARGRET_PASS__"


@app.post("/api/check")
def check_task():
    if PUBLIC_MODE and not ALLOW_PUBLIC_EXECUTION:
        return bad("Server-side Python execution is disabled in public mode.", "execution_disabled", 403)
    if rate_limited("check", limit=60, window=60):
        return bad("Too many checks. Please wait a moment.", "rate_limit", 429)
    body = request.get_json(force=True, silent=True) or {}
    test = TESTS.get(body.get("task"))
    if test is None:
        return jsonify({"passed": False, "detail": "unknown task"})
    src = str(body.get("code") or "") + "\n\n" + test + f"print('{PASS_MARK}')\n"
    rc, out, _, _ = run_python(src)
    return jsonify({"passed": rc == 0 and PASS_MARK in out})


# ---------------------------------------------------------------- logging and metrics

VALID_LOG_TYPES = {
    "session_start", "task_start", "task_end", "task_abandoned",
    "ask", "local_command", "run", "fix_applied", "identified",
    "recognition_error", "ai_error", "config_changed",
}


@app.post("/api/log")
def log_event():
    if rate_limited("log", limit=120, window=60):
        return bad("Too many log events.", "rate_limit", 429)
    event = request.get_json(force=True, silent=True)
    if not isinstance(event, dict) or event.get("type") not in VALID_LOG_TYPES:
        return bad("Invalid log event.", "bad_request")
    participant = str(event.get("participant") or "").strip()
    if PUBLIC_MODE and not is_admin():
        # Allow authorized study participants (e.g., P1, P2) to submit study events, but ignore practice/anonymous noise
        if not re.fullmatch(r"P\d{1,4}", participant, re.IGNORECASE):
            return jsonify({"ok": True, "ignored": True})
    clean_event = {}
    for k, v in event.items():
        if isinstance(k, str) and len(k) <= 40:
            clean_event[k] = redact(v)[:500] if isinstance(v, str) else v
    clean_event["server_ts"] = time.time()
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(clean_event) + "\n")
    return jsonify({"ok": True})


def load_events():
    if not LOG_FILE.exists():
        return []
    out = []
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def is_study(e):
    p = str(e.get("participant", "")).strip().lower()
    return bool(p) and p != "practice"


def num(e, key):
    try:
        return float(e.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def mean(xs):
    return round(statistics.mean(xs), 1) if xs else None


@app.get("/api/metrics")
def metrics():
    if not is_admin():
        return bad("Administrator authentication required.", "unauthorized", 401)
    rows = [e for e in load_events() if e.get("type") == "task_end" and is_study(e)]
    configs = sorted({f"{r.get('provider') or '?'}:{r.get('model') or '?'}" for r in rows})
    out = {"participants": len({r["participant"] for r in rows}), "configs": configs, "mixed_configs": len(configs) > 1}
    for mode in ("voice", "text"):
        ts = [r for r in rows if r.get("mode") == mode]
        solved = [r for r in ts if r.get("completed")]
        total = lambda k: sum(num(r, k) for r in ts)
        questions, local = total("questions"), total("local_commands")
        msgs = questions + local
        out[mode] = {
            "tasks_attempted": len(ts),
            "tasks_solved": len(solved),
            "solve_rate_pct": round(100 * len(solved) / len(ts)) if ts else None,
            "avg_seconds_to_solve": mean([num(r, "seconds") for r in solved]),
            "avg_questions_per_task": round(questions / len(ts), 1) if ts else None,
            "avg_runs_per_task": round(total("runs") / len(ts), 1) if ts else None,
            "avg_words_per_message": round(total("words") / msgs, 1) if msgs else None,
            "avg_seconds_to_say_or_type": round(total("input_seconds") / msgs, 1) if msgs else None,
            "avg_ai_latency_ms": round(total("latency_ms") / questions) if questions else None,
            "avg_roundtrip_ms": round(total("roundtrip_ms") / questions) if questions else None,
            "identified_pct": round(100 * sum(1 for r in ts if r.get("identified")) / len(ts)) if ts else None,
            "avg_seconds_to_identify": mean([num(r, "identified_seconds") for r in ts if r.get("identified")]),
            "recognition_errors": int(total("recognition_errors")),
            "corrections": int(total("corrections")),
            "local_commands": int(local),
            "fixes_applied": int(total("applied_fixes")),
        }
    return jsonify(out)


TASK_COLS = ["participant", "order", "provider", "model", "round", "step", "mode", "task", "completed", "ended",
             "seconds", "identified", "identified_seconds", "questions", "local_commands", "runs", "applied_fixes",
             "words", "input_seconds", "latency_ms", "roundtrip_ms", "recognition_errors", "corrections"]
EVENT_COLS = ["server_ts", "participant", "order", "provider", "model", "round", "step", "mode", "task", "type",
              "status", "words", "input_seconds", "latency_ms", "roundtrip_ms", "was_correction", "error"]


@app.get("/api/export")
def export_csv():
    if not is_admin():
        return bad("Administrator authentication required.", "unauthorized", 401)
    kind = request.args.get("kind", "tasks")
    events = [e for e in load_events() if is_study(e)]
    if kind == "tasks":
        events, cols = [e for e in events if e.get("type") == "task_end"], TASK_COLS
    else:
        cols = EVENT_COLS
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", restval="")
    w.writeheader()
    w.writerows(events)
    return app.response_class(
        buf.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=margret_{kind}.csv"},
    )


if __name__ == "__main__":
    prov, mdl = active()
    note = "" if (not PROVIDERS[prov]["needs_key"] or get_key(prov)) else "  (no API key yet: add it in the page or in .env)"
    print(f"\nMargret is running.  Open  http://localhost:{PORT}  in Chrome or Edge.")
    print(f"AI provider: {PROVIDERS[prov]['label']} / {mdl}{note}\n")
    app.run(host=HOST, port=PORT, debug=False)
