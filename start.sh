#!/usr/bin/env bash
# Margret launcher for macOS and Linux:  bash start.sh
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
[ -f .env ] || { cp .env.example .env; echo "Created .env. Add your Anthropic key there, or leave it empty to use Ollama."; }
( sleep 2; (xdg-open http://localhost:5000 || open http://localhost:5000) >/dev/null 2>&1 ) &
python3 app.py
