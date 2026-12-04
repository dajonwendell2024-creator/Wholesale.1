#!/usr/bin/env python3
"""
Responder Radio bridge: SDRTrunk recordings -> Fire Response Connect app.

Watches a folder for finished call recordings from SDRTrunk. For each new
call it:
  1. Transcribes the audio with faster-whisper (if installed).
  2. Posts audio + transcript to the app's /api/public/radio-traffic
     (lands on the app's Radio page).
  3. If the transcript has real speech, posts it to /api/public/cad-webhook
     (lands in the Calls pipeline -> dashboard, map, forwarding).

Config lives in a .env file next to this script (see .env.example).
Files already in the folder when the bridge starts are marked as seen and
are NOT posted - only calls that arrive after startup are bridged, so the
app never gets flooded with old recordings.
"""

import json
import os
import re
import subprocess
import sys
import time

import requests

try:
    from dotenv import load_dotenv
except ImportError:  # dotenv is a convenience, not a hard requirement
    def load_dotenv(path=None):
        if path and os.path.exists(path):
            for line in open(path):
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, ".env"))

WEBHOOK_URL = os.environ.get("CAD_WEBHOOK_URL", "").rstrip("/")
SECRET = os.environ.get("CAD_SECRET", "")
RADIO_URL = os.environ.get("RADIO_TRAFFIC_URL") or WEBHOOK_URL.replace(
    "/cad-webhook", "/radio-traffic"
)
WATCH_DIR = os.environ.get("WATCH_DIR", "")
CHANNEL_NAME = os.environ.get("CHANNEL_NAME", "Stockton Fire Dispatch")
FREQ_MHZ = os.environ.get("FREQ_MHZ", "453.2750")
FREQ_HZ = os.environ.get("FREQ_HZ", "453275000")
CITY = os.environ.get("CITY", "Stockton")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small.en")
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "3"))
STABLE_SECONDS = float(os.environ.get("STABLE_SECONDS", "6"))

STATE_FILE = os.path.join(BASE, "processed.json")
AUDIO_EXTS = {".mp3", ".wav", ".m4a"}
MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4"}

_model = None
_model_failed = False


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            return set(json.load(open(STATE_FILE)))
        except Exception:
            return set()
    return set()


def save_state(seen):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(seen), f)
    os.replace(tmp, STATE_FILE)


def get_model():
    """Load faster-whisper once. Returns None if unavailable."""
    global _model, _model_failed
    if _model is not None or _model_failed:
        return _model
    try:
        from faster_whisper import WhisperModel

        log(f"Loading Whisper model '{WHISPER_MODEL}' (first run downloads it)...")
        _model = WhisperModel(WHISPER_MODEL, compute_type="int8")
        log("Whisper ready.")
    except Exception as e:
        _model_failed = True
        log(f"Whisper unavailable ({e}); posting audio without transcripts.")
    return _model


def probe_duration(path):
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path,
            ],
            capture_output=True, text=True, timeout=15,
        )
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def transcribe(path):
    model = get_model()
    if model is None:
        return "", probe_duration(path)
    segments, info = model.transcribe(path, vad_filter=True, beam_size=5)
    text = " ".join(s.text.strip() for s in segments).strip()
    return text, float(getattr(info, "duration", 0.0) or 0.0)


def guess_address(text):
    m = re.search(
        r"\b\d{2,6}\s+(?:[NSEW]\.?\s+)?[A-Z][a-z]+(?:\s[A-Z][a-z]+)*\s"
        r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Dr|Drive|Ln|Lane|Way|Ct)\b",
        text,
    )
    return m.group(0) if m else ""


def post_with_retry(fn, label):
    for attempt in range(1, 4):
        try:
            return fn()
        except Exception as e:
            log(f"{label} attempt {attempt} failed: {e}")
            time.sleep(5 * attempt)
    return None


def process(path):
    name = os.path.basename(path)
    log(f"New call: {name}")
    text, duration = transcribe(path)
    if text:
        log(f'Transcript ({duration:.0f}s): "{text[:140]}"')
    else:
        log("No transcript (silent or Whisper unavailable).")

    ext = os.path.splitext(path)[1].lower()

    def send_radio():
        with open(path, "rb") as f:
            r = requests.post(
                RADIO_URL,
                headers={"x-cad-secret": SECRET},
                data={
                    "channel": CHANNEL_NAME,
                    "freq_mhz": FREQ_MHZ,
                    "transcript": text,
                    "duration_s": f"{duration:.1f}",
                },
                files={"audio": (name, f, MIME.get(ext, "audio/mpeg"))},
                timeout=60,
            )
        log(f"radio-traffic -> {r.status_code} {r.text[:120]}")
        return r

    r = post_with_retry(send_radio, "radio-traffic")
    if r is None or r.status_code >= 400:
        log("Radio post did not succeed; will retry on a later pass.")
        return False

    if len(text) >= 8:
        payload = {
            "incident_type": "Radio transcription",
            "description": text,
            "address": guess_address(text),
            "city": CITY,
            "source": f"sdr:{FREQ_HZ}",
        }

        def send_cad():
            resp = requests.post(
                WEBHOOK_URL,
                json=payload,
                headers={"x-cad-secret": SECRET},
                timeout=30,
            )
            log(f"cad-webhook -> {resp.status_code} {resp.text[:120]}")
            return resp

        post_with_retry(send_cad, "cad-webhook")
    return True


def main():
    if not WEBHOOK_URL or not SECRET:
        log("ERROR: CAD_WEBHOOK_URL and CAD_SECRET must be set in .env")
        sys.exit(1)
    if not WATCH_DIR or not os.path.isdir(WATCH_DIR):
        log(f"ERROR: WATCH_DIR '{WATCH_DIR}' is not a folder. Set it in .env")
        sys.exit(1)

    seen = load_state()
    # Mark everything already in the folder as seen: no flooding the app
    # with old calls. Only calls recorded after this moment get bridged.
    existing = {
        os.path.join(WATCH_DIR, f)
        for f in os.listdir(WATCH_DIR)
        if os.path.splitext(f)[1].lower() in AUDIO_EXTS
    }
    fresh = existing - seen
    if fresh:
        seen |= fresh
        save_state(seen)
        log(f"Marked {len(fresh)} existing recording(s) as already seen.")

    log(f"Watching {WATCH_DIR} for new calls. Ctrl+C to stop.")
    sizes = {}
    while True:
        try:
            for f in sorted(os.listdir(WATCH_DIR)):
                path = os.path.join(WATCH_DIR, f)
                if os.path.splitext(f)[1].lower() not in AUDIO_EXTS:
                    continue
                if path in seen:
                    continue
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                prev = sizes.get(path)
                sizes[path] = (size, time.time())
                # File is finished when its size stops changing.
                if prev and prev[0] == size and time.time() - prev[1] >= STABLE_SECONDS:
                    if process(path):
                        seen.add(path)
                        save_state(seen)
                    sizes.pop(path, None)
            time.sleep(POLL_SECONDS)
        except KeyboardInterrupt:
            log("Stopped.")
            break


if __name__ == "__main__":
    main()
