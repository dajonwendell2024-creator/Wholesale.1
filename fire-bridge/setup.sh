#!/usr/bin/env bash
# One-time setup for the Responder Radio bridge on the Pi.
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install faster-whisper requests python-dotenv
echo "Setup done. Next: copy .env.example to .env, fill it in, then ./run.sh"
