# putz-djs

Downloads a SoundCloud playlist at the **best quality SoundCloud will actually give you**, tells you exactly what worked and what didn't, and automatically retries anything that got rate-limited.

## Setup

You need **Python 3.9+** and **ffmpeg**.

```bash
# ffmpeg (macOS)
brew install ffmpeg

# then, in this folder:
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## Run it

Pass a playlist URL or a single track URL:

```bash
# a playlist / set
./venv/bin/python putz_djs.py "https://soundcloud.com/someone/sets/whatever"

# a single track
./venv/bin/python putz_djs.py "https://soundcloud.com/someone/some-track"
```

Files land in `downloads/`, and a `REPORT.md` is written next to it.

## Get better quality (recommended)

Without a token you're capped at 160kbps AAC. With a SoundCloud account you unlock the uploader's **original lossless files**, and with **Go+** you also get 256kbps AAC.

Grab your token:

1. Log into soundcloud.com in a browser
2. Open DevTools (`Cmd+Opt+I` / `F12`) → **Application** → **Cookies** → `https://soundcloud.com`
3. Copy the **`oauth_token`** value

Pass it with `--token`:

```bash
./venv/bin/python putz_djs.py "<url>" --token "2-xxxxxx-xxxxxxxxxx-xxxxxxxxxxxxx"
```

> **The token is never stored.** It's used for that run only — the script deliberately won't read it from a file or write it anywhere, because an `oauth_token` grants full access to your account. Don't commit it or paste it into chats, and log out of SoundCloud to revoke it.

## Quality ladder

Per track, it takes the best thing available:

| Priority | What you get | Needs |
|---|---|---|
| 1 | **Original file** (WAV/FLAC/AIFF) — lossless | any logged-in account |
| 2 | **AAC 256k** | Go+ subscription |
| 3 | **AAC 160k** | nothing |
| 4 | AAC 96k | last resort |

## The report

`REPORT.md` breaks every track into:

- **Downloaded** — with the quality each one got
- **DRM** — SoundCloud encrypts these at the source. No tool can ever download them. Don't bother retrying.
- **Deleted / private** — gone from SoundCloud
- **Failed but retryable** — rate-limited; just run the script again

## Re-running

Safe to run as many times as you like. Tracks already on disk are skipped, so re-running the same command only fetches what's missing:

```bash
./venv/bin/python putz_djs.py "<same url>" --token "<token>"
```

If SoundCloud rate-limits you mid-run, the script waits and retries on its own (4 rounds, backing off 90s → 180s → 360s). If tracks are *still* missing afterwards, wait a bit and run it again.

## Options

```
<url>           required — a playlist/set URL or a single track URL
--token TOKEN    your oauth_token (never stored)
--out DIR        output folder (default: ./downloads)
--pace SECONDS   delay between tracks (default 2) — raise this if you keep getting 403s
--rounds N       retry rounds for rate-limited tracks (default 4)
--backoff SECS   base backoff, doubles each round (default 90)
--limit N        only do the first N tracks (good for a test run)
```

## Notes

- **Rate limiting is the main thing you'll hit.** SoundCloud throttles the playlist endpoint hard. If that happens the script falls back to reading the tracklist off the public web page and fetches tracks individually — which keeps working when the playlist API is blocked.
- Bump `--pace` to 3–5 if you're getting a lot of 403s.
- **A lot of tracks can be DRM-locked** — on some playlists it's a third or more. Those are encrypted by SoundCloud and no tool can get them. The report lists them separately so you're not left guessing.
- Downloaded audio is gitignored, so only the code gets committed.
