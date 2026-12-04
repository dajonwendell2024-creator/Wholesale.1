#!/usr/bin/env bash
# Start the bridge. Leave this terminal open while you want calls flowing
# into the app. Ctrl+C stops it.
DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$DIR/.venv/bin/python" "$DIR/bridge.py"
