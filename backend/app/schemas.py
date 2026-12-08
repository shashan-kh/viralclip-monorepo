from typing import List, Literal, Optional
from pydantic import BaseModel, Field

JobStatus = Literal["queued", "processing", "completed", "failed"]
LayoutMode = Literal["auto", "stack", "crop", "blur"]


class CreateJobRequest(BaseModel):
    url: str = Field(..., description="YouTube, Twitch, Kick, or direct video URL")
    topic: str = Field(default="general", description="Topic or niche for moment selection")
    focus: Optional[str] = Field(default=None, description="Extra guidance for the AI picker")
    clips: int = Field(default=5, ge=1, le=50)
    min_len: int = Field(default=15, ge=5, le=90)
    max_len: int = Field(default=59, ge=15, le=180)
    layout: LayoutMode = "auto"
    language: Optional[str] = None
    include_captions: bool = True
    include_title: bool = True
    custom_title: Optional[str] = None
    custom_description: Optional[str] = None


class ClipItem(BaseModel):
    rank: int
    file: str
    title: str
    seo_title: Optional[str] = None
    type: str
    seconds: float
    start: float
    end: float
    score: int
    why: str
    caption: str
    hashtags: List[str]
    look: str
    video_url: str


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    stage: str
    progress: int
    source_url: Optional[str] = None
    source_title: Optional[str] = None
    creator: Optional[str] = None
    error: Optional[str] = None
    clips: List[ClipItem] = []
    created_at: str
