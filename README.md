# dj-ripper

Needs Python 3.9+ and ffmpeg.

## Setup

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## Run

```bash
# prompts for a URL and an optional token
./venv/bin/python putz_djs.py

# or pass them directly (playlist or single track)
./venv/bin/python putz_djs.py "<url>"
./venv/bin/python putz_djs.py "<url>" --token "<token>"
```

Files land in `downloads/`, with a `REPORT.md` of what worked. Re-running skips what's already there.

## Token (optional)

Without one you get 160k. With your `oauth_token` you get the best your account allows. Find it in your browser: soundcloud.com → DevTools → Application → Cookies → `oauth_token`. It is never stored.

## Options

```
--out DIR        output folder (default: ./downloads)
--pace SECONDS   delay between tracks (default 2)
--limit N        only the first N tracks
--no-numbers     name files by title only
```
