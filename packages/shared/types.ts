export type JobStatus = "queued" | "processing" | "completed" | "failed";
export type LayoutMode = "auto" | "stack" | "crop" | "blur";

export interface ClipItem {
  rank: number;
  file: string;
  title: string;
  seo_title?: string | null;
  type: string;
  seconds: number;
  start: number;
  end: number;
  score: number;
  why: string;
  caption: string;
  hashtags: string[];
  look: string;
  video_url: string;
}

export interface JobResponse {
  job_id: string;
  status: JobStatus;
  stage: string;
  progress: number;
  source_url?: string | null;
  source_title?: string | null;
  creator?: string | null;
  error?: string | null;
  clips: ClipItem[];
  created_at: string;
}
