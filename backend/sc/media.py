"""yt-dlp wrappers. A stream is fetched as audio first; video only for the seconds that
become clips, so a 6-hour stream costs a few hundred MB instead of many GB."""

import shutil
import time
from pathlib import Path

from .common import Problem, read_json, run, say, write_json

META_KEYS = ("id", "title", "channel", "uploader", "duration", "view_count", "live_status",
             "is_live", "was_live", "webpage_url", "extractor_key", "timestamp",
             "release_timestamp", "upload_date", "description", "tags")


def ytdlp_args(url, cookies=None):
    """Options every yt-dlp call for this URL needs."""
    args = ["--no-playlist", "--no-warnings"]
    youtube = "youtu" in url
    if youtube and not shutil.which("deno"):
        for runtime in ("node", "bun"):
            path = shutil.which(runtime)
            if path:
                args += ["--js-runtimes", f"{runtime}:{path}"]
                break
    if youtube:
        import os
        from . import warp
        proxy = os.environ.get("YTDLP_PROXY", "").strip() or warp.proxy_url()
        if proxy:
            args += ["--proxy", proxy]
    if cookies:
        args += ["--cookies-from-browser", cookies]
    else:
        jar = _server_cookie_file()
        if jar:
            args += ["--cookies", str(jar)]
    return args


def _server_cookie_file():
    """On a server there is no browser to read cookies from. If the YTDLP_COOKIES
    secret holds a Netscape cookies.txt export, write it to a private file for yt-dlp."""
    import os
    import tempfile
    text = os.environ.get("YTDLP_COOKIES", "").strip()
    if not text:
        return None
    jar = Path(tempfile.gettempdir()) / "ytdlp_cookies.txt"
    if not jar.exists():
        jar.write_text(text.replace("\\n", "\n") + "\n", encoding="utf-8")
        try:
            jar.chmod(0o600)
        except OSError:
            pass
    return jar


def friendly(exc, url):
    """Turn common yt-dlp failures into the fix the user needs."""
    text = str(exc)
    low = text.lower()
    # Checked first: YouTube's bot wall also starts "Sign in to confirm", which the
    # age-restriction check below would otherwise misreport.
    if "not a bot" in low:
        import os
        if os.environ.get("YTDLP_COOKIES", "").strip():
            return Problem("YouTube blocked this server even with the YTDLP_COOKIES cookies "
                           "set (\"confirm you're not a bot\"). They may be expired or the "
                           "account flagged: export fresh cookies, or upload the video file.")
        return Problem("YouTube blocked this server (\"confirm you're not a bot\"), and no "
                       "YouTube cookies are set on it. Upload the video file instead, or add "
                       "a YTDLP_COOKIES secret on the server. (Command line: --cookies chrome.)")
    if "confirm your age" in low or "sign in to confirm" in low or "age-restricted" in low:
        return Problem("YouTube needs a login for this video (age-restricted). Run again with "
                       "--cookies chrome (or the browser you are signed in with).")
    if "kick" in url and ("403" in text or "forbidden" in low):
        return Problem("Kick blocked the download. Run again with --cookies chrome.")
    if "subscriber" in low or "sub-only" in low or "only available to" in low:
        return Problem("This VOD is subscriber-only. Run again with --cookies <browser> from an "
                       "account that can watch it.")
    return exc if isinstance(exc, Problem) else Problem(text)


def metadata(url, args, work, refresh=False):
    cached = work / "meta.json"
    meta = read_json(cached)
    stale = meta and meta.get("live_status") == "is_live" and time.time() - meta.get("_at", 0) > 300
    if meta and not refresh and not stale:
        return meta
    import json
    try:
        full = json.loads(run(["yt-dlp", "-J", *args, url], timeout=240))
    except Problem as exc:
        raise friendly(exc, url) from None
    meta = {k: full.get(k) for k in META_KEYS}
    meta["name"] = meta.get("channel") or meta.get("uploader") or "creator"
    meta["_at"] = time.time()
    write_json(cached, meta)
    return meta


def _finished(folder, stem):
    return [p for p in folder.glob(stem + ".*")
            if not p.name.endswith((".part", ".ytdl", ".json", ".tmp")) and ".part-" not in p.name]


def audio(url, args, work, live=False):
    """The full audio track of the stream (reused between runs unless the stream is live)."""
    have = _finished(work, "audio")
    if have and not live:
        say(f"reusing downloaded audio ({have[0].stat().st_size / 1e6:.0f} MB)", "good")
        return have[0]
    for old in work.glob("audio.*"):
        old.unlink(missing_ok=True)
    say("downloading the audio track (video comes later, only for the clips)...", "step")
    extra = ["--live-from-start"] if live and "youtu" in url else []
    try:
        run(["yt-dlp", *args, *extra, "-f", "ba/b", "-N", "4",
             "-o", str(work / "audio.%(ext)s"), url], timeout=4 * 3600)
    except Problem as exc:
        raise friendly(exc, url) from None
    have = _finished(work, "audio")
    if not have:
        raise Problem("the download finished but no audio file appeared")
    say(f"audio ready ({have[0].stat().st_size / 1e6:.0f} MB)", "good")
    return have[0]


def local_slice(path, start, end, dest: Path, max_height):
    """Only [start, end] seconds of a video file already on disk, as an mp4 (no yt-dlp)."""
    if dest.exists() and dest.stat().st_size > 50_000:
        return dest
    start = max(0.0, start)
    run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", str(path),
         "-t", f"{max(0.1, end - start):.3f}", "-map", "0:v:0", "-map", "0:a:0?",
         "-vf", f"scale=-2:'min({max_height},ih)'", "-c:v", "libx264", "-preset", "ultrafast",
         "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(dest)], timeout=1800)
    if not dest.exists() or dest.stat().st_size == 0:
        raise Problem(f"could not cut {start:.0f}-{end:.0f}s from the uploaded video")
    return dest


def video_slice(url, args, start, end, dest: Path, max_height):
    """Only [start, end] seconds of the video, as an mp4."""
    if dest.exists() and dest.stat().st_size > 50_000:
        return dest
    for old in dest.parent.glob(dest.stem + ".*"):
        old.unlink(missing_ok=True)
    fmt = (f"bv*[height<={max_height}][vcodec^=avc1]+ba/bv*[height<={max_height}]+ba/"
           f"b[height<={max_height}]/bv*+ba/b")
    try:
        run(["yt-dlp", *args, "-f", fmt, "--merge-output-format", "mp4",
             "--download-sections", f"*{max(0, start):.2f}-{end:.2f}",
             "-o", str(dest.with_suffix(".%(ext)s")), url], timeout=1800)
    except Problem as exc:
        raise friendly(exc, url) from None
    got = _finished(dest.parent, dest.stem)
    if not got:
        raise Problem(f"no video came back for {start:.0f}-{end:.0f}s")
    if got[0] != dest:
        got[0].replace(dest)
    return dest
