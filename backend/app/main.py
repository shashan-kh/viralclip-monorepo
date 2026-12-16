import os
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .schemas import CreateJobRequest, JobResponse, LayoutMode
from .worker import CLIPS_SERVE_DIR, enqueue_upload_job, enqueue_url_job, get_job, list_jobs

from sc import warp

CLIPS_SERVE_DIR.mkdir(parents=True, exist_ok=True)
warp.start()  # free Cloudflare WARP proxy for YouTube on cloud hosts (see sc/warp.py)

app = FastAPI(title="ViralClip API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/clips", StaticFiles(directory=str(CLIPS_SERVE_DIR)), name="clips")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/jobs", response_model=JobResponse)
def create_job(req: CreateJobRequest):
    return enqueue_url_job(req.model_dump())


@app.post("/api/jobs/upload", response_model=JobResponse)
async def upload_job(
    file: UploadFile = File(...),
    topic: str = Form("general"),
    focus: Optional[str] = Form(None),
    clips: int = Form(5),
    min_len: int = Form(15),
    max_len: int = Form(59),
    layout: LayoutMode = Form("auto"),
    include_captions: bool = Form(True),
    include_title: bool = Form(True),
    language: Optional[str] = Form(None),
    custom_title: Optional[str] = Form(None),
    custom_description: Optional[str] = Form(None),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty video file")
    params = {
        "topic": topic,
        "focus": focus,
        "clips": clips,
        "min_len": min_len,
        "max_len": max_len,
        "layout": layout,
        "include_captions": include_captions,
        "include_title": include_title,
        "language": language,
        "custom_title": custom_title,
        "custom_description": custom_description,
    }
    return enqueue_upload_job(file.filename or "video.mp4", data, params)


@app.get("/api/jobs/{job_id}", response_model=JobResponse)
def read_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/jobs")
def read_jobs():
    return {"jobs": list_jobs()}


@app.get("/api/download/{job_id}/{filename}")
def download_clip(job_id: str, filename: str):
    file_path = (CLIPS_SERVE_DIR / job_id / filename).resolve()
    if not str(file_path).startswith(str(CLIPS_SERVE_DIR.resolve())) or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Clip not found")
    return FileResponse(
        path=str(file_path),
        media_type="video/mp4",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
