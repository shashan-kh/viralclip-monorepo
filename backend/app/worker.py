import datetime
import json
import os
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, Optional

from sc import brains, highlights, listen, media, pipeline, produce, settings
from sc.common import DATA, Stopwatch, clock, human, probe, read_json, slug, write_json

JOBS_FILE = Path(os.environ.get("JOBS_STORE", "data/jobs.json"))
UPLOADS_DIR = Path(os.environ.get("UPLOADS_DIR", "data/uploads"))
CLIPS_SERVE_DIR = Path(os.environ.get("CLIPS_SERVE_DIR", "data/clips"))

_LOCK = threading.Lock()
_EXECUTOR = ThreadPoolExecutor(max_workers=int(os.environ.get("WORKER_CONCURRENCY", "2")))


def _ensure_dirs():
    JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    CLIPS_SERVE_DIR.mkdir(parents=True, exist_ok=True)


def _load_jobs() -> Dict[str, dict]:
    _ensure_dirs()
    if not JOBS_FILE.exists():
        return {}
    return json.loads(JOBS_FILE.read_text(encoding="utf-8"))


def _save_jobs(jobs: Dict[str, dict]):
    _ensure_dirs()
    JOBS_FILE.write_text(json.dumps(jobs, indent=2), encoding="utf-8")


def update_job(job_id: str, **patch):
    with _LOCK:
        jobs = _load_jobs()
        if job_id in jobs:
            jobs[job_id].update(patch)
            _save_jobs(jobs)


def get_job(job_id: str) -> Optional[dict]:
    with _LOCK:
        return _load_jobs().get(job_id)


def list_jobs() -> list:
    with _LOCK:
        jobs = list(_load_jobs().values())
    jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return jobs[:50]




def _ensure_english_title(title: Optional[str]) -> Optional[str]:
    if not title or all(ord(c) < 128 for c in title):
        return title
    try:
        brain = brains.choose("gemini_api" if os.environ.get("GEMINI_API_KEY") else "auto")
        if brain == "agent":
            return title
        res = brains.ask(
            brain,
            f"Translate this video title into concise, natural SEO English (plain text, no emojis, no quotes). Return JSON {{\"title\": \"...\"}}.\nTitle: {title}",
            os.environ.get("GEMINI_MODEL"),
        )
        obj = json.loads(res)
        if isinstance(obj, dict) and obj.get("title"):
            return str(obj["title"]).strip()
    except Exception:
        pass
    return title

def _make_opts(params: dict):
    brain = brains.choose("gemini_api" if os.environ.get("GEMINI_API_KEY") else "auto")
    return SimpleNamespace(
        topic=params.get("topic") or "general",
        focus=params.get("focus"),
        cookies=None,
        section=None,
        new_only=False,
        brain_resolved=brain,
        model=os.environ.get("GEMINI_MODEL"),
        repick=False,
        fast=True,
        cam_box=None,
        keep_audio=False,
    )


def _rank_and_publish(job_id: str, made: list, outdir: Path):
    job_clips_dir = CLIPS_SERVE_DIR / job_id
    job_clips_dir.mkdir(parents=True, exist_ok=True)

    sorted_clips = sorted(made, key=lambda c: int(c.get("score") or 0), reverse=True)
    ranked = []
    for idx, clip in enumerate(sorted_clips, 1):
        src = Path(outdir) / clip["file"]
        dst = job_clips_dir / clip["file"]
        if src.exists() and src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        ranked.append({
            "rank": idx,
            "file": clip["file"],
            "title": clip.get("title") or f"Clip #{idx}",
            "seo_title": clip.get("seo_title") or clip.get("title") or f"Clip #{idx}",
            "type": clip.get("type") or "highlight",
            "seconds": float(clip.get("seconds") or 0),
            "start": float(clip.get("start") or 0),
            "end": float(clip.get("end") or 0),
            "score": int(clip.get("score") or 0),
            "why": clip.get("why") or "",
            "caption": clip.get("caption") or "",
            "hashtags": clip.get("hashtags") or [],
            "look": clip.get("look") or "auto",
            "video_url": f"/clips/{job_id}/{clip['file']}",
        })
    return ranked


def _process_local_video(job_id: str, video_path: Path, params: dict):
    cfg = settings.load({
        "clips": params.get("clips"),
        "min_len": params.get("min_len"),
        "max_len": params.get("max_len"),
        "layout": params.get("layout"),
        "language": params.get("language"),
        "include_captions": params.get("include_captions", True),
        "include_title": params.get("include_title", True),
        "custom_title": params.get("custom_title") or None,
        "custom_description": params.get("custom_description") or None,
        "scan_model": "base" if params.get("language") in ("kn", "hi") else None,
        "caption_model": "small" if params.get("language") in ("kn", "hi") else None,
    })
    opts = _make_opts(params)
    work = CLIPS_SERVE_DIR / job_id / "_work"
    work.mkdir(parents=True, exist_ok=True)
    outdir = CLIPS_SERVE_DIR / job_id

    update_job(job_id, status="processing", stage="extracting_audio", progress=20,
               source_title=_ensure_english_title(video_path.stem), creator="Uploaded Video")

    audio = work / "audio.wav"
    import subprocess
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(audio)],
        check=True, capture_output=True,
    )
    total = probe(audio)["duration"]

    update_job(job_id, stage="listening", progress=45)
    heard = listen.scan(audio, total, 0.0, total, work, cfg, live=False)
    spike_db = listen.spikes(heard["volume"])

    update_job(job_id, stage="picking_moments", progress=70)
    video = {
        "title": video_path.stem,
        "name": "Upload",
        "url": str(video_path),
        "topic": opts.topic,
        "focus": opts.focus,
    }
    picks = highlights.pick(heard, spike_db, None, 0.0, total, work, cfg, video,
                            opts.brain_resolved, opts.model, redo=False)

    update_job(job_id, stage="rendering_clips", progress=85)
    memory = {}
    ctx = {
        "url": str(video_path), "args": [], "audio": audio, "work": work,
        "outdir": outdir, "language": cfg["language"], "fast": True, "cam": None,
        "local_video": str(video_path),
    }
    made = []
    errors = []
    for i, pick in enumerate(picks, 1):
        try:
            made.append(produce.make(i, pick, ctx, cfg, memory))
        except Exception as exc:  # noqa: BLE001 - one bad clip must not stop the rest
            errors.append(f"clip {i}: {exc}")
            print(f"[job {job_id}] clip {i} failed: {exc}", flush=True)

    if not made:
        reason = errors[0] if errors else "no moments were picked from this video"
        raise RuntimeError(f"no clips could be made ({reason})"[:600])

    ranked = _rank_and_publish(job_id, made, outdir)
    update_job(job_id, status="completed", stage="completed", progress=100, clips=ranked)


def _run_job(job_id: str, params: dict, local_file: Optional[Path] = None):
    try:
        if local_file is not None:
            _process_local_video(job_id, local_file, params)
            return

        update_job(job_id, status="processing", stage="looking_up", progress=15)
        cfg = settings.load({
            "clips": params.get("clips"),
            "min_len": params.get("min_len"),
            "max_len": params.get("max_len"),
            "layout": params.get("layout"),
            "language": params.get("language"),
        "include_captions": params.get("include_captions", True),
        "include_title": params.get("include_title", True),
        "custom_title": params.get("custom_title") or None,
        "custom_description": params.get("custom_description") or None,
        "scan_model": "base" if params.get("language") in ("kn", "hi") else None,
        "caption_model": "small" if params.get("language") in ("kn", "hi") else None,
        })
        opts = _make_opts(params)
        update_job(job_id, stage="processing_stream", progress=40)
        result = pipeline.process(params["url"], opts, cfg)
        update_job(job_id, stage="ranking_clips", progress=90,
                   source_title=_ensure_english_title(result.get("title")), creator=result.get("name"))
        ranked = _rank_and_publish(job_id, result.get("clips", []), Path(result["outdir"]))
        update_job(job_id, status="completed", stage="completed", progress=100, clips=ranked)
    except Exception as exc:
        update_job(job_id, status="failed", stage="failed", progress=100, error=str(exc))


def enqueue_url_job(params: dict) -> dict:
    job_id = uuid.uuid4().hex[:12]
    record = {
        "job_id": job_id,
        "status": "queued",
        "stage": "queued",
        "progress": 5,
        "source_url": params["url"],
        "source_title": None,
        "creator": None,
        "error": None,
        "clips": [],
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    with _LOCK:
        jobs = _load_jobs()
        jobs[job_id] = record
        _save_jobs(jobs)
    _EXECUTOR.submit(_run_job, job_id, params, None)
    return record


def enqueue_upload_job(filename: str, content: bytes, params: dict) -> dict:
    _ensure_dirs()
    job_id = uuid.uuid4().hex[:12]
    safe_name = f"{job_id}_{Path(filename).name}"
    dest = UPLOADS_DIR / safe_name
    dest.write_bytes(content)
    record = {
        "job_id": job_id,
        "status": "queued",
        "stage": "queued",
        "progress": 5,
        "source_url": None,
        "source_title": Path(filename).stem,
        "creator": "Uploaded Video",
        "error": None,
        "clips": [],
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    with _LOCK:
        jobs = _load_jobs()
        jobs[job_id] = record
        _save_jobs(jobs)
    _EXECUTOR.submit(_run_job, job_id, params, dest)
    return record
