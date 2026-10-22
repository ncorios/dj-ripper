#!/usr/bin/env python3
"""
putz-djs — download a SoundCloud playlist at the best quality SoundCloud will give you.

Quality ladder (first available wins, per track):
    1. download        the uploader's ORIGINAL file (WAV/FLAC/AIFF) -- lossless
    2. hls_aac_256k    SoundCloud Go+ "Premium" stream  (needs a Go+ token)
    3. hls_aac_160k    free-tier stream
    4. hls_aac_96k     last resort

Rate-limited tracks (HTTP 403/429) are retried automatically with exponential
backoff. DRM-protected tracks are flagged as permanently unavailable and are
never retried.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

try:
    from yt_dlp import YoutubeDL
except ImportError:
    sys.exit("yt-dlp is not installed.  Run:  pip install -r requirements.txt")

DEFAULT_URL = "https://soundcloud.com/putz-800223900/sets/haus"
ROOT = Path(__file__).resolve().parent
FORMAT_LADDER = "download/hls_aac_256k/hls_aac_160k/hls_aac_96k/bestaudio"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"

# Human-readable labels for the format ids in the ladder.
QUALITY_LABEL = {
    "download": "ORIGINAL (lossless)",
    "hls_aac_256k": "AAC 256k (Go+)",
    "hls_aac_160k": "AAC 160k",
    "hls_aac_96k": "AAC 96k",
}


# ---------------------------------------------------------------- token

def load_token(cli_token):
    """Token precedence: --token, then $SC_OAUTH_TOKEN, then ./token.txt"""
    if cli_token:
        return cli_token.strip()
    if os.environ.get("SC_OAUTH_TOKEN"):
        return os.environ["SC_OAUTH_TOKEN"].strip()
    f = ROOT / "token.txt"
    if f.exists():
        tok = f.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    return None


def auth_headers(token):
    return {"Authorization": f"OAuth {token}"} if token else {}


# ---------------------------------------------------------------- tracklist

def tracklist_from_page(url):
    """Scrape the public playlist page.

    SoundCloud throttles the /sets/ API endpoint hard, but the plain web page
    keeps serving, and it embeds the whole tracklist in window.__sc_hydration.
    This is what makes the tool survive a 403 on the playlist API.
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    m = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);", html, re.S)
    if not m:
        sys.exit("Could not find the tracklist in the page. Is the URL a public playlist?")
    for item in json.loads(m.group(1)):
        data = item.get("data")
        if isinstance(data, dict) and data.get("kind") == "playlist":
            tracks = [
                {"id": str(t.get("id")), "title": (t.get("title") or "").strip()}
                for t in data.get("tracks", [])
                if t.get("id")
            ]
            return tracks, (data.get("title") or "playlist").strip()
    sys.exit("No playlist found in the page data.")


def tracklist_from_api(url, token):
    opts = {
        "quiet": True, "no_warnings": True,
        "extract_flat": True, "skip_download": True,
    }
    if token:
        opts["http_headers"] = auth_headers(token)
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = [e for e in (info.get("entries") or []) if e]
    tracks = [
        {"id": str(e.get("id")), "title": (e.get("title") or "").strip()}
        for e in entries if e.get("id")
    ]
    return tracks, (info.get("title") or "playlist").strip()


def fill_titles(tracks, token):
    """Look up real titles in bulk from api-v2.

    SoundCloud's playlist listing returns bare track ids with no titles, so
    without this step a failed or DRM-flagged track would only ever be named
    by its numeric id in the report. Titles come back 50 at a time.
    """
    missing = [t for t in tracks if not t["title"]]
    if not missing:
        return
    by_id = {t["id"]: t for t in tracks}
    found = 0
    for i in range(0, len(missing), 50):
        chunk = missing[i:i + 50]
        ids = ",".join(t["id"] for t in chunk)
        req = urllib.request.Request(
            f"https://api-v2.soundcloud.com/tracks?ids={ids}",
            headers={"User-Agent": UA, **auth_headers(token)},
        )
        try:
            payload = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
        except Exception:
            continue
        for item in payload if isinstance(payload, list) else []:
            tid = str(item.get("id"))
            title = (item.get("title") or "").strip()
            user = ((item.get("user") or {}).get("username") or "").strip()
            if tid in by_id and title:
                by_id[tid]["title"] = f"{user} - {title}" if user else title
                found += 1
        time.sleep(0.4)
    if found:
        print(f"  resolved {found} track titles")


def get_tracklist(url, token):
    """Try the playlist API, fall back to scraping the page."""
    try:
        tracks, title = tracklist_from_api(url, token)
        if tracks:
            print(f"  tracklist via API: {len(tracks)} tracks")
            return tracks, title
    except Exception as exc:
        print(f"  playlist API unavailable ({exc.__class__.__name__}) -- using page scrape")
    tracks, title = tracklist_from_page(url)
    print(f"  tracklist via page scrape: {len(tracks)} tracks")
    return tracks, title


# ---------------------------------------------------------------- errors

def classify(msg):
    """Bucket a yt-dlp error into: drm | throttled | unavailable | error."""
    m = (msg or "").lower()
    if "drm" in m:
        return "drm"
    if any(s in m for s in ("403", "429", "forbidden", "too many requests", "rate limit")):
        return "throttled"
    if any(s in m for s in ("404", "not found", "private", "no longer available", "gone", "410")):
        return "unavailable"
    return "error"


# ---------------------------------------------------------------- download

def existing_file(out_dir, idx):
    """Return an already-downloaded audio file for this index, if any."""
    for p in sorted(out_dir.glob(f"{idx:03d}. *")):
        if p.suffix.lower() in (".m4a", ".mp3", ".wav", ".flac", ".aiff", ".aif", ".opus", ".ogg"):
            return p
    return None


def infer_quality(path):
    """Work out what quality an already-downloaded file is.

    Keeps the report honest on re-runs, where tracks are skipped and we never
    see a format id from yt-dlp.
    """
    if path.suffix.lower() in (".wav", ".flac", ".aiff", ".aif"):
        return "download"
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=bit_rate", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip()
        kbps = int(out) / 1000
    except Exception:
        return "unknown"
    # Nearest rung of the ladder.
    for fmt, target in (("hls_aac_256k", 256), ("hls_aac_160k", 160), ("hls_aac_96k", 96)):
        if abs(kbps - target) <= 40:
            return fmt
    return "unknown"


def download_one(track, idx, token, out_dir):
    """Download a single track. Returns (path, format_id).

    Tracks are fetched by their api-v2 track URL rather than through the
    playlist, because the playlist endpoint gets rate-limited long before the
    individual track endpoints do.
    """
    url = f"https://api-v2.soundcloud.com/tracks/{track['id']}"
    opts = {
        "outtmpl": str(out_dir / f"{idx:03d}. %(title)s.%(ext)s"),
        "format": FORMAT_LADDER,
        "quiet": True, "no_warnings": True, "noprogress": True,
        "overwrites": False,
        "retries": 3, "fragment_retries": 5,
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail", "already_have_thumbnail": False},
        ],
    }
    if token:
        opts["http_headers"] = auth_headers(token)

    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception:
        # Artwork embedding is fragile across wav/flac/m4a. If the audio
        # actually landed, treat the track as done rather than failing it.
        got = existing_file(out_dir, idx)
        if got:
            return got, "unknown"
        raise

    fmt = info.get("format_id") or "unknown"
    reqs = info.get("requested_downloads") or []
    if reqs and reqs[0].get("format_id"):
        fmt = reqs[0]["format_id"]
    return existing_file(out_dir, idx), fmt


# ---------------------------------------------------------------- report

def write_report(path, playlist, results, total):
    done = [r for r in results if r["status"] == "ok"]
    drm = [r for r in results if r["status"] == "drm"]
    gone = [r for r in results if r["status"] == "unavailable"]
    fail = [r for r in results if r["status"] in ("throttled", "error")]

    by_q = {}
    for r in done:
        by_q[r["format"]] = by_q.get(r["format"], 0) + 1

    L = []
    L.append(f"# {playlist} -- download report\n")
    L.append(f"_{time.strftime('%Y-%m-%d %H:%M')}_\n")
    L.append(f"**{len(done)} of {total} tracks downloaded.**\n")

    L.append("## Quality breakdown\n")
    for fmt, n in sorted(by_q.items(), key=lambda kv: -kv[1]):
        L.append(f"- {QUALITY_LABEL.get(fmt, fmt)}: {n}")
    L.append("")

    if drm:
        L.append(f"## Permanently unavailable -- DRM ({len(drm)})\n")
        L.append("SoundCloud encrypts these at the source. No tool can download them.\n")
        for r in drm:
            L.append(f"- `{r['idx']:03d}` {r['title']}")
        L.append("")
    if gone:
        L.append(f"## Permanently unavailable -- deleted/private ({len(gone)})\n")
        for r in gone:
            L.append(f"- `{r['idx']:03d}` {r['title']}")
        L.append("")
    if fail:
        L.append(f"## Failed but retryable ({len(fail)})\n")
        L.append("Rate-limited or transient. Just run the script again to pick these up.\n")
        for r in fail:
            L.append(f"- `{r['idx']:03d}` {r['title']} -- {r['note']}")
        L.append("")

    L.append("## Downloaded\n")
    for r in done:
        L.append(f"- `{r['idx']:03d}` {r['title']} -- {QUALITY_LABEL.get(r['format'], r['format'])}")
    L.append("")

    path.write_text("\n".join(L), encoding="utf-8")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Download a SoundCloud playlist at the best available quality.")
    ap.add_argument("url", nargs="?", default=DEFAULT_URL, help="playlist URL")
    ap.add_argument("--token", help="SoundCloud oauth_token (or set SC_OAUTH_TOKEN, or token.txt)")
    ap.add_argument("--out", default=str(ROOT / "downloads"), help="output folder")
    ap.add_argument("--pace", type=float, default=2.0, help="seconds between tracks (default 2)")
    ap.add_argument("--rounds", type=int, default=4, help="retry rounds for rate-limited tracks (default 4)")
    ap.add_argument("--backoff", type=float, default=90.0, help="base backoff seconds, doubles each round")
    ap.add_argument("--limit", type=int, help="only process the first N tracks (handy for a test run)")
    args = ap.parse_args()

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    token = load_token(args.token)
    print("=" * 62)
    print("putz-djs")
    print("=" * 62)
    print(f"  playlist : {args.url}")
    print(f"  output   : {out_dir}")
    if token:
        print(f"  token    : ...{token[-6:]}  (Go+ 256k / originals unlocked)")
    else:
        print("  token    : none -- capped at AAC 160k, no originals")
    print()

    tracks, playlist = get_tracklist(args.url, token)
    if args.limit:
        tracks = tracks[: args.limit]
        print(f"  limited to first {len(tracks)} tracks")
    fill_titles(tracks, token)
    total = len(tracks)
    print()

    results = {}
    pending = []

    # Pass 0: index everything, skip what is already on disk.
    for i, t in enumerate(tracks, start=1):
        got = existing_file(out_dir, i)
        if got:
            results[i] = {"idx": i, "title": t["title"] or got.stem,
                          "status": "ok", "format": infer_quality(got), "note": "already on disk"}
        else:
            pending.append((i, t))

    if results:
        print(f"  {len(results)} already on disk, skipping")
    print(f"  {len(pending)} to fetch\n")

    for rnd in range(1, args.rounds + 1):
        if not pending:
            break
        if rnd > 1:
            wait = args.backoff * (2 ** (rnd - 2))
            print(f"\n--- {len(pending)} rate-limited; waiting {wait:.0f}s before round {rnd} ---\n")
            time.sleep(wait)

        retry_next = []
        for n, (idx, t) in enumerate(pending, start=1):
            label = (t["title"] or f"track {t['id']}")[:46]
            print(f"  [{idx:03d}] {label:<46}", end=" ", flush=True)
            try:
                path, fmt = download_one(t, idx, token, out_dir)
                if path is None:
                    raise RuntimeError("no output file produced")
                results[idx] = {"idx": idx, "title": t["title"] or path.stem,
                                "status": "ok", "format": fmt, "note": ""}
                print(f"OK  {QUALITY_LABEL.get(fmt, fmt)}")
            except Exception as exc:
                msg = str(exc)
                kind = classify(msg)
                short = msg.strip().splitlines()[-1][:70] if msg.strip() else exc.__class__.__name__
                if kind == "throttled":
                    retry_next.append((idx, t))
                    print("RATE-LIMITED (will retry)")
                else:
                    results[idx] = {"idx": idx, "title": t["title"] or f"track {t['id']}",
                                    "status": kind, "format": "", "note": short}
                    print("DRM (hard flag)" if kind == "drm"
                          else ("UNAVAILABLE" if kind == "unavailable" else f"FAILED: {short}"))
            if args.pace and n < len(pending):
                time.sleep(args.pace)

        pending = retry_next

    # Anything still pending after the last round stays marked retryable.
    for idx, t in pending:
        results[idx] = {"idx": idx, "title": t["title"] or f"track {t['id']}",
                        "status": "throttled", "format": "",
                        "note": "still rate-limited after all retry rounds"}

    ordered = [results[k] for k in sorted(results)]
    report = out_dir.parent / "REPORT.md"
    write_report(report, playlist, ordered, total)

    ok = [r for r in ordered if r["status"] == "ok"]
    drm = [r for r in ordered if r["status"] == "drm"]
    gone = [r for r in ordered if r["status"] == "unavailable"]
    retry = [r for r in ordered if r["status"] in ("throttled", "error")]

    print("\n" + "=" * 62)
    print(f"  downloaded          {len(ok):>3} / {total}")
    print(f"  DRM (hard flag)     {len(drm):>3}   never downloadable")
    if gone:
        print(f"  deleted/private     {len(gone):>3}")
    print(f"  retryable           {len(retry):>3}   re-run to pick these up")
    print("=" * 62)
    q = {}
    for r in ok:
        q[r["format"]] = q.get(r["format"], 0) + 1
    for fmt, n in sorted(q.items(), key=lambda kv: -kv[1]):
        print(f"  {QUALITY_LABEL.get(fmt, fmt):<22} {n}")
    print(f"\n  files  -> {out_dir}")
    print(f"  report -> {report}")
    if retry:
        print("\n  Some tracks were rate-limited. Re-run the same command later;")
        print("  finished tracks are skipped automatically.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\ninterrupted")
