<<<<<<< HEAD
# Margaret

**Margaret** is a dark-themed Python coding workspace with Voice and Text AI assistance, supporting **Anthropic (Claude)**, **Google Gemini**, and **Ollama (local)**. It is built for both everyday Python practice and controlled Voice vs. Text programming studies.

## Features

- **Code Editor:** Python syntax highlighting, line numbers, auto-indentation, bracket matching, Find & Replace (`Ctrl+F`), Undo/Redo, fullscreen mode, auto-save, and `.py` download.
- **AI Chat & Voice:** Markdown rendering with syntax-highlighted code blocks, copy/regenerate controls, stop generation, Web Speech API voice input (`Alt+M`), local navigation commands, voice selection, and speech speed control.
- **AI Providers:**
  - **Anthropic (Claude):** Dynamic model loading via `GET /v1/models` with friendly names, key validation, and separated billing vs. model errors.
  - **Google Gemini:** Header-based `x-goog-api-key` authentication and `generateContent` model discovery.
  - **Ollama:** Local model execution via `/api/tags` and `/api/chat`.
- **Study & Admin Dashboard:** Balanced Voice/Text task flow, participant consent, anonymized event logging, and an admin-gated Results & Feedback dashboard with CSV export.

## Technology Stack

- **Backend:** Python 3.9+, Flask 3, Requests, Gunicorn, SQLite (session metadata & rate limits)
- **Frontend:** Vanilla HTML, CSS, JavaScript (zero build step)

## Local Installation & Running

```bash
cd margret
pip install -r requirements.txt
cp .env.example .env   # optional: or enter keys in the UI
python app.py
```

Open `http://localhost:5000` in **Chrome** or **Edge** (required for Web Speech API voice recognition). On Windows/macOS/Linux you can also use `start.bat` or `bash start.sh`.

## Provider Configuration

1. Select **Anthropic (Claude)**, **Ollama**, or **Google Gemini** in the top AI provider bar.
2. Paste your API key (Anthropic/Gemini) or verify the Ollama address (`http://127.0.0.1:11434`).
3. Press **Save & test**. Anthropic and Gemini models are fetched dynamically from the provider API.
4. Margaret never silently switches providers when a provider fails.

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `PORT` | HTTP port | `5000` |
| `MARGRET_PUBLIC` | Enable public deployment protections (`1` on Render) | unset |
| `SECRET_KEY` | Flask session secret (required in production) | random |
| `MARGRET_ADMIN_TOKEN` | Admin token for `/api/metrics`, `/api/export`, `/api/feedback` | unset |
| `ALLOWED_ORIGIN` | Optional extra allowed CORS origin | unset |
| `ANTHROPIC_API_KEY` | Optional default Anthropic key | unset |
| `GEMINI_API_KEY` | Optional default Gemini key | unset |
| `OLLAMA_URL` | Server-side Ollama base URL | `http://127.0.0.1:11434` |
| `MARGRET_SESSION_DB` | Path to SQLite session/rate-limit DB | `<tmp>/margret_sessions.db` |

## Render Deployment

Included files: `render.yaml` and `Procfile`.

- **Root Directory:** `margret`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn -w 1 --threads 8 --bind 0.0.0.0:$PORT app:app`
- **Health Check:** `/health`
- **Required Env Vars:** `MARGRET_PUBLIC=1`, `SECRET_KEY`, `MARGRET_ADMIN_TOKEN`

## Public-Mode Behavior & Security Limitations

- **API Key Isolation:** User-submitted API keys are kept strictly in short-lived server memory (`_MEMORY_KEYS`), isolated per `HttpOnly` session cookie, and are **never** written to SQLite, `.env`, logs, or API responses. Because keys stay in process memory, Render must run **1 Gunicorn worker with threads (`-w 1 --threads 8`)** unless an encrypted shared store (e.g. Redis) is added.
- **Public Python Execution Disabled:** `/api/run` and `/api/check` return `403` in `MARGRET_PUBLIC=1` mode because container-per-run sandboxing is not available on standard Render web dynos. Local mode retains isolated `python -I` execution.
- **SSRF & CSRF Protection:** Custom user `ollama_url` values and private/metadata IPs are blocked in public mode, redirects are disabled on outbound provider requests, and cross-origin `POST` requests are rejected.
- **Ephemeral Filesystem:** Render's local disk is ephemeral; SQLite sessions, rate limits, and `logs/sessions.jsonl` do not persist across redeploys unless a persistent disk or external DB is attached.

## Study Participant & Administrator Guide

- **Participants:** Click **Session** (or **Study Session** on the landing page), enter a participant ID (e.g., `P1`, `P2`), tick the consent checkbox, and complete the 4 tasks.
- **Administrators:** Click **Results**, enter `MARGRET_ADMIN_TOKEN` to view Voice vs. Text metrics, download CSVs (`/api/export`), and review user feedback.

## Tests

```bash
python tests/run_tests.py
```

Runs 86 automated API and security checks against local mock providers (`tests/mock_providers.py`). Browser UI tests (`tests/test_ui.py`) require `pip install playwright && playwright install chromium`.
=======
# Margaret
>>>>>>> 04623a8bf55833d3cf3231d797ce233f136ed332
