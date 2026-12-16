"""Build one finished clip: fetch its video, sync it to the stream audio, caption it,
frame it 9:16, put the title bar on, encode, and save a check image."""

import json
import subprocess
from functools import lru_cache

import numpy as np

from . import frame, listen, media, subs, titlecard
from .common import Problem, decode, probe, run, say, slug

PAD = 5.0          # extra seconds fetched on each side; trimmed after syncing
ENV_RATE = 100     # envelope samples per second used for syncing


def _envelope(samples, rate=8000):
    hop = rate // ENV_RATE
    n = len(samples) // hop
    if not n:
        return np.zeros(0, np.float32)
    e = np.log(np.sqrt(np.mean(samples[: n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-4)
    k = ENV_RATE                                   # remove the slow trend (1 s mean)
    trend = np.convolve(np.pad(e, k // 2, mode="edge"), np.ones(k) / k, mode="valid")[: len(e)]
    return (e - trend).astype(np.float32)


def sync(part, audio, guess, reach=25.0):
    """Stream time of the part's first frame, by matching its sound to the stream audio.
    Returns (seconds, confidence 0-1)."""
    probe_len = 20.0
    a = _envelope(decode(part, 8000, 0.5, probe_len))
    lo = max(0.0, guess + 0.5 - reach)
    b = _envelope(decode(audio, 8000, lo, probe_len + 2 * reach))
    if len(a) < ENV_RATE * 5 or len(b) <= len(a):
        return guess, 0.0
    a = (a - a.mean()) / (a.std() + 1e-6)
    win = np.lib.stride_tricks.sliding_window_view(b, len(a))
    mu, sd = win.mean(axis=1), win.std(axis=1) + 1e-6
    score = (win @ a - mu * a.sum()) / (len(a) * sd)
    k = int(np.argmax(score))
    return lo + k / ENV_RATE - 0.5, float(score[k])


@lru_cache(maxsize=1)
def video_encoder(fast):
    """libx264, or a hardware encoder that actually works on this machine when fast=True."""
    if not fast:
        return "libx264"
    for enc in ("h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"):
        test = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                "color=c=black:s=256x256:d=0.2", "-c:v", enc, "-f", "null", "-"]
        if subprocess.run(test, capture_output=True).returncode == 0:
            return enc
    return "libx264"


def _encode_args(enc, cfg):
    if enc == "libx264":
        return ["-c:v", "libx264", "-crf", str(cfg["crf"]), "-preset", cfg["x264_preset"],
                "-profile:v", "high", "-pix_fmt", "yuv420p"]
    return ["-c:v", enc, "-b:v", "10M", "-maxrate", "14M", "-bufsize", "20M", "-pix_fmt", "yuv420p"]


def check_image(clip, length, dest):
    """Three frames side by side, so a person (or an agent that can see images) can check
    the framing, the title and the captions without playing the video."""
    from PIL import Image
    shots = []
    for i, f in enumerate((0.2, 0.5, 0.8)):
        tmp = dest.with_name(dest.stem + f"_{i}.jpg")
        run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{length * f:.2f}", "-i", str(clip),
             "-frames:v", "1", "-vf", "scale=360:-2", str(tmp)])
        with Image.open(tmp) as im:
            shots.append(im.convert("RGB"))
        tmp.unlink(missing_ok=True)
    sheet = Image.new("RGB", (sum(s.width for s in shots) + 20, shots[0].height), (20, 20, 20))
    x = 0
    for s in shots:
        sheet.paste(s, (x, 0))
        x += s.width + 10
    sheet.save(dest, quality=85)
    return dest



def _translate_words_if_needed(words, src_lang, target_lang, brain="gemini_api"):
    """Translate/clean timed phrases into target_lang ('en', 'kn', 'hi') locked to exact speech pauses."""
    if not words or not target_lang:
        return words
    if src_lang == target_lang and target_lang not in ("hi", "kn"):
        return words
    lang_names = {"en": "English", "kn": "Kannada (ಕನ್ನಡ script)", "hi": "Hindi (Devanagari script)"}
    target_name = lang_names.get(target_lang, target_lang)

    # Group by natural speech pauses (>=0.32s) or max 4 words (~1.5-2.5s) so each caption stays synced with voice
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1]["s"] - w["e"] if i + 1 < len(words) else 9.0
        span = w["e"] - cur[0]["s"]
        if len(cur) >= 4 or gap >= 0.32 or span >= 2.4:
            chunks.append({"s": cur[0]["s"], "e": cur[-1]["e"], "text": " ".join(x["w"] for x in cur)})
            cur = []
    if cur:
        chunks.append({"s": cur[0]["s"], "e": cur[-1]["e"], "text": " ".join(x["w"] for x in cur)})

    prompt = (
        f"Translate or clean up each short spoken phrase into natural, properly spelled {target_name} "
        "(fixing any speech-to-text typos or broken matras). Keep each phrase concise (2-5 words) so it stays synced to audio. "
        "Return ONLY a JSON array of strings in the exact same order and length.\n\n"
        + json.dumps([c["text"] for c in chunks], ensure_ascii=False)
    )
    try:
        from . import brains
        chosen = brains.choose("gemini_api") if brain == "auto" else brain
        raw = brains.ask(chosen, prompt)
        translated = json.loads(raw)
        if not isinstance(translated, list) or len(translated) != len(chunks):
            return words
        out = []
        for chunk, tr_text in zip(chunks, translated):
            parts = [p for p in str(tr_text).strip().split() if p]
            if not parts:
                continue
            span = max(0.2, chunk["e"] - chunk["s"])
            step = span / len(parts)
            for idx, token in enumerate(parts):
                out.append({
                    "s": round(chunk["s"] + idx * step, 2),
                    "e": round(chunk["s"] + (idx + 1) * step, 2),
                    "w": token,
                })
        return out or words
    except Exception:
        return words


def _clip_frames_jpeg(part, offset, length):
    """Grab 3 lightweight JPEG frames (20%, 50%, 80%) so Gemini sees what happens in the clip."""
    out = []
    for frac in (0.10, 0.30, 0.50, 0.70, 0.90):
        t = max(0.0, offset + length * frac)
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", str(part),
             "-frames:v", "1", "-vf", "scale=480:-2", "-f", "image2", "-vcodec", "mjpeg", "pipe:1"],
            capture_output=True,
        )
        if proc.returncode == 0 and proc.stdout:
            out.append(proc.stdout)
    return out


def _enrich_clip_metadata(pick, ctx, part, offset, length, words):
    """Ground Clip Title, SEO Title, Description, Hashtags, and Score in actual video frames + YouTube metadata + transcript."""
    import re as _re
    transcript = " ".join(w["w"] for w in (words or []))[:900]
    frames = _clip_frames_jpeg(part, offset, length)
    if not frames and not transcript:
        return pick
    prompt = (
        "You are an expert English YouTube Shorts & Reels editor. First understand the WHOLE video from the YouTube Title, "
        "Creator, Description, and Full Video Context below. THEN inspect the 5 frames and the Exact Clip Transcript to "
        "identify ONLY what is specifically happening inside THIS cut clip (do not invent actions not seen in the frames or heard in the clip). "
        "Even if the video/transcript is in Hindi or Kannada, write ALL output fields 100% in natural English.\n\n"
        f"Whole Video Title: {ctx.get('video_title') or 'Unknown'}\n"
        f"Creator: {ctx.get('creator') or 'Unknown'}\n"
        f"Whole Video Description: {ctx.get('video_desc') or ''}\n"
        f"Whole Video Context: {ctx.get('whole_context') or ''}\n\n"
        f"--- THIS SPECIFIC CLIP ({length:.0f}s) ---\n"
        f"Clip Transcript: {transcript or '(no speech)'}\n\n"
        "Return ONLY a JSON object with keys:\n"
        "- title: 3-6 plain English words accurately describing WHAT HAPPENS IN THIS SPECIFIC CLIP "
        "(e.g. PIYUSH GETS A HAIRCUT). Plain text ONLY: NO emojis, NO symbols, and NEVER copy the whole video title.\n"
        "- seo_title: a DIFFERENT viral 6-10 word English YouTube Shorts SEO title tailored specifically to this clip and its topic (NO emojis).\n"
        "- caption: concise, accurate 1-2 sentence English SEO description of what happens in THIS clip.\n"
        "- hashtags: array of 4-6 high-intent English SEO hashtags specific to this clip and creator.\n"
        "- score: integer 1-100 realistic virality score based on hook, visual action, and viewer retention."
    )
    try:
        from . import brains
        brain = brains.choose("gemini_api")
        raw = brains.ask(brain, prompt, images=frames)
        text = str(raw or "").strip()
        if text.startswith("```"):
            text = _re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=_re.S).strip()
        m = _re.search(r"\{[\s\S]*\}", text)
        if m:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                out = dict(pick)
                t_clean = _re.sub(r"\s+", " ", _re.sub(r"[^A-Za-z0-9\s'\-]", "", str(obj.get("title") or ""))).strip()
                s_clean = _re.sub(r"\s+", " ", _re.sub(r"[^A-Za-z0-9\s'\-]", "", str(obj.get("seo_title") or ""))).strip()
                if t_clean:
                    out["title"] = t_clean
                if s_clean:
                    out["seo_title"] = s_clean
                if obj.get("caption"):
                    out["caption"] = str(obj["caption"]).strip()
                if isinstance(obj.get("hashtags"), list) and obj["hashtags"]:
                    out["hashtags"] = [h if str(h).startswith("#") else f"#{h}" for h in obj["hashtags"] if str(h).strip()][:6]
                if obj.get("score") is not None:
                    out["score"] = max(1, min(100, int(float(obj["score"]))))
                return out
    except Exception:
        pass
    return pick

def make(index, pick, ctx, cfg, memory):
    """ctx: url, args, audio, work, outdir, language, fast, cam. Returns the clip record."""
    start, end = pick["start"], pick["end"]
    length = end - start
    name = f"{index:02d}_{slug(pick.get('title') or pick.get('type'), 48)}"
    say(f"clip {index}: {pick.get('title') or pick.get('type')}  ({length:.0f}s at "
        f"{int(start // 3600)}:{int(start // 60 % 60):02d}:{int(start % 60):02d})", "step")
    clips_dir = ctx["work"] / "clips"
    clips_dir.mkdir(exist_ok=True)
    if ctx.get("local_video"):
        part = media.local_slice(ctx["local_video"], start - PAD, end + PAD,
                                 clips_dir / f"{name}.src.mp4", cfg["video_height"])
    else:
        part = media.video_slice(ctx["url"], ctx["args"], start - PAD, end + PAD,
                                 clips_dir / f"{name}.src.mp4", cfg["video_height"])
    info = probe(part)
    if not info["width"]:
        raise Problem("the downloaded video has no picture")

    at, conf = sync(part, ctx["audio"], start - PAD)
    offset = start - at if conf >= 0.45 else min(PAD, max(0.0, start))
    offset = min(max(0.0, offset), max(0.0, info["duration"] - length))
    if conf < 0.45:
        say(f"  weak sound match ({conf:.2f}); using the requested times, may be off by ~1 s", "warn")

    graph, look, seam = frame.plan(part, offset, length, info, cfg, memory, ctx.get("cam"))

    inputs = ["-ss", f"{offset:.3f}", "-t", f"{length:.3f}", "-i", str(part)]
    chain = graph
    out_label = "framed"
    raw_words = []
    if cfg.get("include_captions", True):
        target_lang = ctx.get("language") or cfg.get("language") or "en"
        samples_clip = decode(part, 16000, offset, length)
        raw_words, detected_lang = listen.transcribe(cfg["caption_model"], samples_clip, None)
        words = raw_words
        if target_lang and (target_lang != detected_lang or target_lang in ("hi", "kn")):
            words = _translate_words_if_needed(raw_words, detected_lang, target_lang)
        cap_cfg = dict(cfg)
        if target_lang in ("kn", "hi"):
            cap_cfg["cap_font"] = "Nirmala UI"
        if target_lang == "hi":
            cap_cfg["cap_size"] = int(round(cfg["cap_size"] * 1.5))
            cap_cfg["cap_outline"] = max(6, int(round(cfg["cap_outline"] * 1.4)))
        ass = subs.write(words, length, clips_dir / f"{name}.ass", cap_cfg)
        chain += f";[{out_label}]ass={ass.name}[subbed]"
        out_label = "subbed"
    else:
        try:
            raw_words, _ = listen.transcribe(cfg["scan_model"], decode(part, 16000, offset, length), None)
        except Exception:
            raw_words = []

    pick = _enrich_clip_metadata(pick, ctx, part, offset, length, raw_words)
    title = cfg.get("custom_title") or pick.get("title")
    if cfg.get("include_title", True) and title:
        try:
            png, _, th = titlecard.render(title, cfg, clips_dir / f"{name}.title.png")
            y = int(seam - th / 2) if seam else int(cfg["height"] * cfg["title_top"])
            inputs += ["-i", str(png)]
            chain += f";[{out_label}][1:v]overlay=(W-w)/2:{max(0, y)}[titled]"
            out_label = "titled"
        except (OSError, ValueError) as exc:
            say(f"  title bar skipped ({exc})", "warn")
    if cfg["loudness"] is not None:
        chain += f";[0:a]loudnorm=I={cfg['loudness']}:TP=-1.5:LRA=11,aresample=48000[aud]"
    else:
        chain += ";[0:a]aresample=48000[aud]"

    ctx["outdir"].mkdir(parents=True, exist_ok=True)
    dest = ctx["outdir"] / f"{name}.mp4"
    enc = video_encoder(ctx.get("fast", False))
    run(["ffmpeg", "-y", "-v", "error", "-nostdin", *inputs, "-filter_complex", chain,
         "-map", f"[{out_label}]", "-map", "[aud]", *_encode_args(enc, cfg),
         "-r", f"{min(60.0, info['fps']):.3f}", "-c:a", "aac", "-b:a", f"{cfg['audio_kbps']}k",
         "-movflags", "+faststart", dest.name], timeout=3600, cwd=str(clips_dir))
    # ffmpeg ran inside clips_dir (so the .ass path needs no escaping); move the result out
    produced = clips_dir / dest.name
    produced.replace(dest)
    checks = ctx["outdir"] / "checks"
    checks.mkdir(exist_ok=True)
    try:
        check_image(dest, length, checks / f"{name}.jpg")
    except Problem:
        pass
    part.unlink(missing_ok=True)
    say(f"  saved {dest.name} ({look})", "good")
    return {"file": dest.name, "type": pick.get("type"), "title": title, "seo_title": pick.get("seo_title") or title,
            "caption": cfg.get("custom_description") or pick.get("caption"), "hashtags": pick.get("hashtags", []),
            "score": pick.get("score"), "why": pick.get("why"), "look": look,
            "start": round(start, 1), "end": round(end, 1), "seconds": round(length, 1),
            "sync": round(conf, 2)}
