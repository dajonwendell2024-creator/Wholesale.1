# Responder Radio Bridge (Pi side)

Connects Dajon's SDRTrunk rig to the Fire Response Connect app
(fire-watch-radio, Lovable project ca82ff1a-aa0b-440b-a991-bfef45012bb9).

## How it works

SDRTrunk records each Stockton Fire Dispatch call (453.275, P25) to a
recordings folder on the Pi. `bridge.py` watches that folder. When a new
call file finishes, it:

1. Transcribes the audio on the Pi (faster-whisper, small.en, int8).
2. POSTs audio + transcript to the app's `/api/public/radio-traffic`
   (shows on the app's Radio page).
3. If there is real speech, POSTs the transcript to
   `/api/public/cad-webhook` (shows in the Calls pipeline / dashboard,
   with a best-guess street address pulled from the transcript).

Both endpoints check the shared secret in the `x-cad-secret` header.
The payload shapes match the app's own `sdr/sdr-kit/transcribe.py` exactly;
this bridge only changes where the audio comes from (SDRTrunk recordings
instead of trunk-recorder).

Files already in the folder at startup are marked as seen and are never
posted - only new calls are bridged. Processed files are remembered in
`processed.json` next to the script.

## Setup (on the Pi, one time)

1. Put this folder on the Pi (e.g. `~/rdio-bridge`).
2. `./setup.sh` - creates a Python venv and installs faster-whisper,
   requests, python-dotenv.
3. `cp .env.example .env` and fill in:
   - `CAD_SECRET` - from Lovable project Settings -> Environment
     Variables -> `CAD_WEBHOOK_SECRET`. Dajon copies it himself; the
     value is never shared in chat or stored anywhere else.
   - `WATCH_DIR` - SDRTrunk's recordings folder on the Pi (to be
     confirmed on the machine; SDRTrunk keeps recordings under its
     install folder).
4. `./run.sh` - leave the terminal open. New calls appear in the app
   within ~30 seconds of the call ending (transcription time).

## Notes

- If the webhook URL 404s, swap the host for
  `https://fire-watch-radio.lovable.app` (same paths) - the project
  domain from the app's kit is the default because that is what the
  app itself ships.
- No tunnel is required for this path: the Pi pushes out to the app.
  The Cloudflare tunnel is only for listening to Rdio from anywhere.
- Adding Command/Tactical later (second dongle) means one bridge
  instance per recordings source, or per-file frequency parsing -
  future work, not needed for the Stockton Dispatch demo.

## Expansion list (parked 2026-12-04, Dajon's question)

- **159.4800 - JRUG Control 1**: the county's ANALOG FMN dispatch
  (PL 110.9), verified in the 2026-11-28 research sheet. Not P25 -
  SDRTrunk's P25 channels won't decode it; the analog path is rtl_fm.
  Needs a second dongle to run alongside UHF dispatch (one tuner
  hears one ~2.4 MHz window; VHF and 453.275 can't be heard at once).
- **153.9200 - "Stockton Fire Tac 4"**: appears ONLY in the app's old
  sdr-kit config; NOT in the verified research sheet. Unverified -
  do not build on it until confirmed against a reliable listing.
- UHF tactical trio (460.5500 / 460.5750 / 460.6250, P25) also waits
  on the second dongle for simultaneous-with-dispatch coverage.
  All of this is Eddie-funds-the-expansion territory, post-demo.
