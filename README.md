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

Just run it and it walks you through it:

```bash
./venv/bin/python putz_djs.py
```

It asks for a URL (a playlist/set **or** a single track), then asks for an optional token — with instructions on screen for finding it. Leave the token blank to skip, and it tells you what you give up (160kbps).

Files land in `downloads/`, and a `REPORT.md` is written next to it.

**Already know what you want?** Skip the prompts by passing them:

```bash
# a playlist / set
./venv/bin/python putz_djs.py "https://soundcloud.com/someone/sets/whatever" --token "2-xxx..."

# a single track
./venv/bin/python putz_djs.py "https://soundcloud.com/someone/some-track"
```

## Get better quality (recommended)

Without a token you're capped at **160kbps AAC**. With a SoundCloud account you unlock the uploader's **original lossless files**, and with **Go+** you also get **256kbps AAC**.

Finding your token:

1. Log into soundcloud.com in a browser
2. Open DevTools (`Cmd+Opt+I` on mac, `F12` on windows) → **Application** → **Cookies** → `https://soundcloud.com`
3. Copy the **`oauth_token`** value (looks like `2-123456-...`)

Paste it at the prompt. Input is hidden as you type.

> **The token is never stored.** The script deliberately won't read it from a file or write it anywhere, because an `oauth_token` grants full access to your account. Pasting at the prompt also keeps it out of your shell history, which `--token` does not. Log out of SoundCloud to revoke it.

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
<url>           a playlist/set URL or a single track URL (omit to be prompted)
--token TOKEN    your oauth_token (never stored; prompted for if omitted)
--out DIR        output folder (default: ./downloads)
--pace SECONDS   delay between tracks (default 2) — raise this if you keep getting 403s
--rounds N       retry rounds for rate-limited tracks (default 4)
--backoff SECS   base backoff, doubles each round (default 90)
--limit N        only do the first N tracks (good for a test run)
--no-numbers     name files by title only, dropping the NNN. position prefix
```

**Use `--no-numbers` when putting several playlists in one folder.** Playlist
positions restart at `001.` for every playlist, so without it a second playlist
collides with the first — and the skip-existing check would match those old files
and silently skip almost everything.

## Notes

- **Rate limiting is the main thing you'll hit.** SoundCloud throttles the playlist endpoint hard. If that happens the script falls back to reading the tracklist off the public web page and fetches tracks individually — which keeps working when the playlist API is blocked.
- Bump `--pace` to 3–5 if you're getting a lot of 403s.
- **A lot of tracks can be DRM-locked** — on some playlists it's a third or more. Those are encrypted by SoundCloud and no tool can get them. The report lists them separately so you're not left guessing.
- Downloaded audio is gitignored, so only the code gets committed.
