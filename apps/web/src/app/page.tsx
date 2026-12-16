"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { ClipItem, JobResponse, LayoutMode } from "@shared/types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const PRESETS = ["Gaming", "Podcast", "Tech", "Finance", "Others"];

const LANGUAGES: { code: "en" | "kn" | "hi"; label: string }[] = [
  { code: "en", label: "English" },
  { code: "kn", label: "Kannada (ಕನ್ನಡ)" },
  { code: "hi", label: "Hindi (हिन्दी)" },
];

function formatDuration(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function ToggleSwitch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
      style={{
        display: "inline-flex",
        alignItems: "center",
        width: "44px",
        height: "24px",
        borderRadius: "9999px",
        backgroundColor: checked ? "#8b5cf6" : "#3f3f46",
        border: "1px solid rgba(255,255,255,0.22)",
        padding: "2px",
        cursor: "pointer",
        transition: "background-color 150ms ease",
        flexShrink: 0,
      }}
    >
      <span
        style={{
          display: "block",
          width: "18px",
          height: "18px",
          borderRadius: "9999px",
          backgroundColor: "#ffffff",
          boxShadow: "0 1px 3px rgba(0,0,0,0.4)",
          transform: checked ? "translateX(20px)" : "translateX(0px)",
          transition: "transform 150ms ease",
        }}
      />
    </button>
  );
}

function ClipTile({
  clip,
  onSelect,
}: {
  clip: ClipItem;
  onSelect: (clip: ClipItem) => void;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);

  function togglePlay(e: React.MouseEvent) {
    e.stopPropagation();
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play();
      setPlaying(true);
    } else {
      v.pause();
      setPlaying(false);
    }
  }

  return (
    <div
      onClick={() => onSelect(clip)}
      className={`group relative cursor-pointer overflow-hidden rounded-2xl bg-black transition-all duration-200 ${
        clip.rank === 1
          ? "ring-2 ring-purple-500 shadow-[0_0_28px_rgba(168,85,247,0.45)]"
          : "border border-white/10 hover:border-purple-400/50"
      }`}
    >
      <video
        ref={videoRef}
        src={`${API_BASE}${clip.video_url}?v=${encodeURIComponent(clip.file)}`}
        playsInline
        preload="metadata"
        onEnded={() => setPlaying(false)}
        className="aspect-[9/16] w-full object-contain"
      />

      <div className="pointer-events-none absolute inset-x-2 top-2 flex items-center justify-between">
        <span className="rounded-md bg-black/65 px-2 py-0.5 text-[11px] font-bold text-white backdrop-blur-md">
          #{clip.rank}
        </span>
        <span className="rounded-full border border-emerald-400/40 bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-300 backdrop-blur-md">
          {clip.score}/100
        </span>
      </div>

      <button
        type="button"
        onClick={togglePlay}
        aria-label={playing ? "Pause clip" : "Play clip"}
        className={`absolute left-1/2 top-1/2 flex h-11 w-11 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-black/55 text-white backdrop-blur-md transition ${
          playing ? "opacity-0 group-hover:opacity-100" : "opacity-100 group-hover:scale-110"
        }`}
      >
        {playing ? (
          <svg width={16} height={16} viewBox="0 0 24 24" fill="currentColor">
            <path d="M6 5h4v14H6zm8 0h4v14h-4z" />
          </svg>
        ) : (
          <svg width={16} height={16} viewBox="0 0 24 24" fill="currentColor" className="ml-0.5">
            <path d="M8 5v14l11-7z" />
          </svg>
        )}
      </button>

      <div className="pointer-events-none absolute bottom-2 right-2 rounded-md bg-black/75 px-2 py-0.5 font-mono text-[11px] font-semibold text-white backdrop-blur-sm">
        {formatDuration(clip.seconds || clip.end - clip.start)}
      </div>
    </div>
  );
}

export default function HomePage() {
  const [navTab, setNavTab] = useState<"dashboard" | "library">("dashboard");
  const [mode, setMode] = useState<"url" | "upload">("url");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preset, setPreset] = useState("Gaming");
  const [customTopic, setCustomTopic] = useState("");
  const [clipsCount, setClipsCount] = useState(5);
  const [layout, setLayout] = useState<LayoutMode>("auto");

  const [includeCaptions, setIncludeCaptions] = useState(true);
  const [includeTitle, setIncludeTitle] = useState(true);
  const [language, setLanguage] = useState<"en" | "kn" | "hi">("en");
  const [langMenuOpen, setLangMenuOpen] = useState(false);
  const [customTitle, setCustomTitle] = useState("");
  const [customDescription, setCustomDescription] = useState("");

  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [job, setJob] = useState<JobResponse | null>(null);
  const [history, setHistory] = useState<JobResponse[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedClip, setSelectedClip] = useState<ClipItem | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const fetchHistory = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/jobs`);
      if (res.ok) {
        const data = await res.json();
        setHistory(data.jobs || []);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    let alive = true;
    async function ping() {
      try {
        const res = await fetch(`${API_BASE}/health`);
        // A paused or sleeping host answers with its own HTML page (status 2xx),
        // so only a real {"ok": true} JSON reply counts as online.
        const ok = res.ok && (await res.json().catch(() => null))?.ok === true;
        if (alive) setApiOnline(ok);
        if (ok) fetchHistory();
      } catch {
        if (alive) setApiOnline(false);
      }
    }
    ping();
    const t = setInterval(ping, 15000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [fetchHistory]);

  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed") return;
    const t = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/jobs/${job.job_id}`);
        if (res.ok) {
          const updated: JobResponse = await res.json();
          setJob(updated);
          if (updated.status === "completed" || updated.status === "failed") fetchHistory();
        }
      } catch {
        // retry
      }
    }, 2000);
    return () => clearInterval(t);
  }, [job, fetchHistory]);

  async function handlePaste() {
    try {
      const text = await navigator.clipboard.readText();
      if (text) setUrl(text);
    } catch {
      // clipboard denied
    }
  }

  function handleClipCountChange(val: number) {
    if (Number.isNaN(val)) return;
    setClipsCount(Math.max(1, Math.min(50, Math.floor(val))));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    const activeTopic = (preset === "Others" ? customTopic.trim() || "general" : preset).toLowerCase();
    try {
      let res: Response;
      if (mode === "upload") {
        if (!file) throw new Error("Choose a video file to upload.");
        const form = new FormData();
        form.append("file", file);
        form.append("topic", activeTopic);
        form.append("clips", String(clipsCount));
        form.append("layout", layout);
        form.append("include_captions", String(includeCaptions));
        form.append("include_title", String(includeTitle));
        form.append("language", language);
        if (customTitle.trim()) form.append("custom_title", customTitle.trim());
        if (customDescription.trim()) form.append("custom_description", customDescription.trim());
        res = await fetch(`${API_BASE}/api/jobs/upload`, { method: "POST", body: form });
      } else {
        if (!url.trim()) throw new Error("Paste a YouTube, Twitch, or Kick video URL.");
        res = await fetch(`${API_BASE}/api/jobs`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: url.trim(),
            topic: activeTopic,
            clips: clipsCount,
            layout,
            include_captions: includeCaptions,
            include_title: includeTitle,
            language,
            custom_title: customTitle.trim() || null,
            custom_description: customDescription.trim() || null,
          }),
        });
      }
      const body = await res.text();
      let created: JobResponse;
      try {
        created = JSON.parse(body);
      } catch {
        throw new Error(
          "The clip engine is not responding (it may be paused or starting up). Try again in a minute."
        );
      }
      if (!res.ok) {
        const detail = (created as unknown as { detail?: unknown }).detail;
        throw new Error(typeof detail === "string" ? detail : "The clip engine rejected this request.");
      }
      setJob(created);
      setNavTab("dashboard");
      fetchHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start job");
    } finally {
      setSubmitting(false);
    }
  }

  function copyCaption(clip: ClipItem) {
    const text = `${clip.caption}\n${clip.hashtags.join(" ")}`.trim();
    navigator.clipboard.writeText(text);
    setCopied(clip.file);
    setTimeout(() => setCopied(null), 1500);
  }

  const isRunning = job && job.status !== "completed" && job.status !== "failed";
  const selectedLangObj = LANGUAGES.find((l) => l.code === language) || LANGUAGES[0];

  return (
    <div className="min-h-screen">
      {/* Top Navbar */}
      <header className="border-b border-white/[0.08] bg-[#0a0718]/80 backdrop-blur-xl">
        <div className="fit-screen mx-auto flex max-w-6xl items-center justify-between px-6 py-3.5">
          <div className="flex items-center gap-3.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-purple-500 to-fuchsia-600 shadow-lg shadow-purple-500/40">
              <svg width={18} height={18} className="text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M15 10l4.553-2.276A1 1 0 0121 8.618v6.764a1 1 0 01-1.447.894L15 14M5 18h8a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
              </svg>
            </div>
            <span className="text-base font-bold tracking-tight text-white">ViralClip Studio</span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-0.5 text-xs font-medium ${
                apiOnline === false
                  ? "border-rose-500/35 bg-rose-500/10 text-rose-300"
                  : apiOnline
                  ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                  : "border-white/15 bg-white/5 text-zinc-400"
              }`}
            >
              {apiOnline === false ? "Engine Offline" : apiOnline ? "Engine Online" : "Checking Engine…"}
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  apiOnline === false ? "bg-rose-400" : apiOnline ? "bg-emerald-400" : "bg-zinc-500"
                }`}
              />
            </span>
          </div>

          <div className="flex items-center gap-6 text-sm">
            <button
              type="button"
              onClick={() => setNavTab("dashboard")}
              className={`border-b-2 pb-1 font-medium transition ${
                navTab === "dashboard" ? "border-purple-500 text-white" : "border-transparent text-zinc-400 hover:text-white"
              }`}
            >
              Dashboard
            </button>
            <button
              type="button"
              onClick={() => setNavTab("library")}
              className={`border-b-2 pb-1 font-medium transition ${
                navTab === "library" ? "border-purple-500 text-white" : "border-transparent text-zinc-400 hover:text-white"
              }`}
            >
              Clips Library ({history.length})
            </button>
          </div>
        </div>
      </header>

      <main className="fit-screen mx-auto max-w-6xl px-6 py-9">
        {navTab === "library" ? (
          <section className="space-y-4">
            <h2 className="text-xl font-semibold text-white">Clips Library</h2>
            {history.length === 0 ? (
              <p className="text-sm text-zinc-400">No jobs yet. Submit a video from Dashboard to generate ranked clips.</p>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {history.map((item) => (
                  <button
                    key={item.job_id}
                    type="button"
                    onClick={() => {
                      setJob(item);
                      setNavTab("dashboard");
                    }}
                    className="rounded-2xl border border-purple-500/25 bg-[#120e24]/90 p-4 text-left transition hover:border-purple-400/60"
                  >
                    <p className="truncate text-sm font-semibold text-white">
                      {item.source_title || item.source_url || "Untitled Video"}
                    </p>
                    <p className="mt-1 text-xs text-zinc-400">
                      {item.clips.length} clips · {item.status}
                    </p>
                  </button>
                ))}
              </div>
            )}
          </section>
        ) : (
          <section className="rounded-3xl border border-purple-500/35 bg-[#110d22]/85 p-6 shadow-[0_0_55px_rgba(147,51,234,0.2)] backdrop-blur-2xl sm:p-7">
            <form onSubmit={handleSubmit}>
              {/* Underline Tabs */}
              <div className="mb-5 flex gap-7 border-b border-white/[0.1]">
                <button
                  type="button"
                  onClick={() => setMode("url")}
                  className={`flex items-center gap-2 border-b-2 pb-3 text-sm font-medium transition ${
                    mode === "url" ? "border-purple-500 text-white" : "border-transparent text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <svg width={15} height={15} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1" />
                  </svg>
                  Paste Video URL
                </button>
                <button
                  type="button"
                  onClick={() => setMode("upload")}
                  className={`flex items-center gap-2 border-b-2 pb-3 text-sm font-medium transition ${
                    mode === "upload" ? "border-purple-500 text-white" : "border-transparent text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <svg width={15} height={15} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                  </svg>
                  Upload Video File
                </button>
              </div>

              {/* URL / File Input */}
              {mode === "url" ? (
                <div className="relative mb-6 flex items-center">
                  <svg
                    width={16}
                    height={16}
                    className="pointer-events-none absolute left-4 text-zinc-400"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={2}
                  >
                    <path strokeLinecap="round" strokeLinejoin="round" d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1" />
                  </svg>
                  <input
                    type="url"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="https://www.youtube.com/watch?v=..."
                    className="w-full rounded-2xl border border-purple-500/25 bg-[#19152c] py-3.5 pl-11 pr-24 text-sm text-white placeholder-zinc-400 focus:border-purple-400 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={handlePaste}
                    className="absolute right-2 rounded-xl border border-purple-400/30 bg-[#272142] px-3.5 py-1.5 text-xs font-medium text-zinc-100 hover:bg-[#332b57]"
                  >
                    Paste
                  </button>
                </div>
              ) : (
                <div className="mb-6 flex items-center justify-between rounded-2xl border border-dashed border-purple-500/35 bg-[#19152c] px-4 py-3.5">
                  <span className="truncate text-sm text-zinc-300">
                    {file ? `${file.name} (${(file.size / (1024 * 1024)).toFixed(1)} MB)` : "Select MP4, MOV, or MKV video"}
                  </span>
                  <label className="cursor-pointer rounded-xl bg-[#272142] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#332b57]">
                    Browse
                    <input
                      type="file"
                      accept="video/*"
                      className="hidden"
                      onChange={(e) => setFile(e.target.files?.[0] || null)}
                    />
                  </label>
                </div>
              )}

              {/* 3-Column Studio Controls Grid */}
              <div className="grid gap-6 lg:grid-cols-12">
                {/* Left Column: Suggested Presets + Generate CTA */}
                <div className="flex flex-col justify-between gap-5 lg:col-span-5">
                  <div>
                    <p className="mb-2.5 text-xs font-medium text-zinc-200">✨ Suggested Presets:</p>
                    <div className="flex flex-wrap gap-2">
                      {PRESETS.map((p) => (
                        <button
                          key={p}
                          type="button"
                          onClick={() => setPreset(p)}
                          className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                            preset === p
                              ? "border-purple-300 bg-gradient-to-r from-purple-600 to-violet-600 text-white shadow-[0_0_16px_rgba(168,85,247,0.45)]"
                              : "border-white/[0.14] bg-[#1a1630] text-zinc-300 hover:border-purple-400/50"
                          }`}
                        >
                          {p}
                        </button>
                      ))}
                    </div>
                    {preset === "Others" && (
                      <input
                        value={customTopic}
                        onChange={(e) => setCustomTopic(e.target.value)}
                        placeholder="Custom niche (e.g. fitness, cooking)"
                        className="mt-2.5 w-full rounded-xl border border-purple-500/30 bg-[#19152c] px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-purple-400 focus:outline-none"
                      />
                    )}
                  </div>

                  <button
                    type="submit"
                    disabled={submitting}
                    className="inline-flex w-fit items-center gap-2.5 rounded-2xl bg-gradient-to-r from-purple-600 via-fuchsia-600 to-pink-600 px-6 py-3 text-sm font-semibold text-white shadow-[0_0_24px_rgba(217,70,239,0.45)] transition hover:brightness-110 disabled:opacity-50"
                  >
                    <span>✨</span>
                    <span>{submitting ? "Starting..." : "Generate Ranked Clips"}</span>
                    <span className="text-xs">▷</span>
                  </button>
                </div>

                {/* Middle Column: Captions Toggle + Custom Caption Language Dropdown */}
                <div className="flex flex-col gap-4 border-t border-white/[0.08] pt-4 lg:col-span-3 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded-md bg-purple-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                        CC
                      </span>
                      <span className="text-xs font-semibold text-white">Captions</span>
                    </div>
                    <ToggleSwitch
                      checked={includeCaptions}
                      onChange={() => setIncludeCaptions(!includeCaptions)}
                      label="Toggle Captions"
                    />
                  </div>

                  <div className="relative">
                    <label className="mb-1.5 block text-xs font-medium text-zinc-300">
                      Caption Language
                    </label>
                    <button
                      type="button"
                      onClick={() => setLangMenuOpen(!langMenuOpen)}
                      className="flex w-full items-center justify-between rounded-xl border border-purple-400/50 bg-[#19152c] px-3 py-2 text-xs font-medium text-white shadow-inner"
                    >
                      <span>{selectedLangObj.label}</span>
                      <span className="text-zinc-400">▾</span>
                    </button>

                    {langMenuOpen && (
                      <div className="absolute left-0 right-0 z-30 mt-1.5 overflow-hidden rounded-xl border border-purple-400/50 bg-[#17122b] p-1 shadow-2xl">
                        {LANGUAGES.map((lang) => (
                          <button
                            key={lang.code}
                            type="button"
                            onClick={() => {
                              setLanguage(lang.code);
                              setLangMenuOpen(false);
                            }}
                            className={`flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs transition ${
                              language === lang.code
                                ? "bg-purple-600/80 font-semibold text-white"
                                : "text-zinc-200 hover:bg-white/[0.06]"
                            }`}
                          >
                            <span className="w-3 text-[11px]">
                              {language === lang.code ? "✓" : ""}
                            </span>
                            <span>{lang.label}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                {/* Right Column: Clip Title Toggle + Clip Count Limit + Framing */}
                <div className="flex flex-col gap-3.5 border-t border-white/[0.08] pt-4 lg:col-span-4 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded-md bg-purple-600 px-2 py-0.5 text-[10px] font-bold text-white">
                        T
                      </span>
                      <span className="text-xs font-semibold text-white">Clip Title</span>
                    </div>
                    <ToggleSwitch
                      checked={includeTitle}
                      onChange={() => setIncludeTitle(!includeTitle)}
                      label="Toggle Clip Title"
                    />
                  </div>

                  <div>
                    <div className="mb-1.5 flex items-center justify-between text-xs">
                      <span className="font-medium text-zinc-300">Clip Count Limit</span>
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min={1}
                          max={50}
                          value={clipsCount}
                          onChange={(e) => handleClipCountChange(Number(e.target.value))}
                          className="w-11 rounded-md border border-purple-500/40 bg-[#19152c] px-1.5 py-0.5 text-center font-mono text-xs font-semibold text-purple-200 focus:border-purple-400 focus:outline-none"
                        />
                        <span className="text-zinc-300">clips</span>
                      </div>
                    </div>
                    <input
                      type="range"
                      min={1}
                      max={50}
                      value={clipsCount}
                      onChange={(e) => handleClipCountChange(Number(e.target.value))}
                      className="w-full accent-purple-500"
                    />
                  </div>

                  <div>
                    <label className="mb-1 block text-xs font-medium text-zinc-300">Framing</label>
                    <select
                      value={layout}
                      onChange={(e) => setLayout(e.target.value as LayoutMode)}
                      className="w-full rounded-xl border border-purple-400/35 bg-[#19152c] px-3 py-2 text-xs text-white focus:border-purple-400 focus:outline-none"
                    >
                      <option value="auto">Auto Smart</option>
                      <option value="stack">Facecam + Stack</option>
                      <option value="crop">Center Crop</option>
                      <option value="blur">Blur Fill</option>
                    </select>
                  </div>
                </div>
              </div>

              {error && (
                <div className="mt-4 rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-2.5 text-xs text-rose-300">
                  {error}
                </div>
              )}
            </form>

          </section>
        )}

        {/* Separate Ranked Viral Clips Box Below */}
        {navTab === "dashboard" && job && (
          <section className="mt-7 rounded-3xl border border-purple-500/35 bg-[#110d22]/85 p-6 shadow-[0_0_55px_rgba(147,51,234,0.18)] backdrop-blur-2xl sm:p-7">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                {isRunning ? (
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-purple-500 border-t-transparent" />
                ) : job.status === "completed" ? (
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 text-xs font-bold text-black">
                    ✓
                  </span>
                ) : (
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-rose-500 text-xs font-bold text-white">
                    !
                  </span>
                )}
                <div>
                  <h2 className="text-lg font-bold text-white">
                    {job.status === "completed"
                      ? "Ranked Viral Clips"
                      : job.status === "failed"
                      ? "Clip Generation Failed"
                      : "Creating Your Ranked Clips..."}
                  </h2>
                  {job.source_title && (
                    <p className="text-xs text-zinc-400">{job.source_title}</p>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-3">
                <span className="font-mono text-xs font-semibold text-zinc-300">
                  {job.clips.length} {job.clips.length === 1 ? "clip" : "clips"}
                </span>
                <div className="h-2 w-32 overflow-hidden rounded-full bg-white/[0.08]">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      job.status === "failed" ? "bg-rose-500" : "bg-gradient-to-r from-purple-500 to-fuchsia-500"
                    }`}
                    style={{ width: `${job.progress}%` }}
                  />
                </div>
              </div>
            </div>

            {job.status === "failed" && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-300">
                <p>{job.error}</p>
                {job.error?.includes("YouTube") && (
                  <button
                    type="button"
                    onClick={() => {
                      setMode("upload");
                      window.scrollTo({ top: 0, behavior: "smooth" });
                    }}
                    className="mt-3 rounded-lg bg-gradient-to-r from-purple-600 to-fuchsia-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:brightness-110"
                  >
                    Upload the video file instead
                  </button>
                )}
              </div>
            )}

            {job.clips.length > 0 && (
              <div className="mt-5 grid gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
                {job.clips.map((clip) => {
                  const scoreBadge =
                    clip.score >= 85
                      ? { label: `${clip.score}/100 Viral Hit`, cls: "border-emerald-400/50 bg-emerald-500/20 text-emerald-300" }
                      : clip.score >= 70
                      ? { label: `${clip.score}/100 High Potential`, cls: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300" }
                      : { label: `${clip.score}/100 Solid`, cls: "border-amber-400/35 bg-amber-500/15 text-amber-300" };

                  return (
                    <article
                      key={clip.rank}
                      className={`flex flex-col overflow-hidden rounded-2xl bg-[#16112b]/95 p-3 transition ${
                        clip.rank === 1
                          ? "ring-2 ring-purple-500 shadow-[0_0_28px_rgba(168,85,247,0.3)]"
                          : "border border-white/10"
                      }`}
                    >
                      {/* Full-bleed 9:16 Video Block */}
                      <div className="relative mb-3.5 overflow-hidden rounded-xl bg-black">
                        <video
                          src={`${API_BASE}${clip.video_url}?v=${encodeURIComponent(clip.file)}`}
                          controls
                          playsInline
                          preload="metadata"
                          className="aspect-[9/16] w-full object-contain"
                        />
                        <span className="pointer-events-none absolute left-2.5 top-2.5 rounded-lg border border-amber-400/40 bg-black/70 px-2.5 py-0.5 text-xs font-bold text-amber-300 backdrop-blur-md">
                          #{clip.rank}
                        </span>
                        <span className={`pointer-events-none absolute right-2.5 top-2.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold backdrop-blur-md ${scoreBadge.cls}`}>
                          {scoreBadge.label}
                        </span>
                      </div>

                      {/* Concise Clip Title + SEO Description + Tags */}
                      <h3 className="mb-1.5 text-sm font-bold leading-snug text-white">
                        {clip.seo_title || clip.title}
                      </h3>
                      <p className="mb-2.5 line-clamp-3 text-xs leading-relaxed text-zinc-400">
                        {clip.caption}
                      </p>

                      {clip.hashtags && clip.hashtags.length > 0 && (
                        <div className="mb-3.5 flex flex-wrap gap-1.5">
                          {clip.hashtags.slice(0, 5).map((tag, ti) => (
                            <span
                              key={ti}
                              className="rounded-full border border-white/[0.1] bg-white/[0.04] px-2.5 py-0.5 font-mono text-[10px] text-purple-300"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      )}

                      {/* Action Buttons */}
                      <div className="mt-auto flex gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => {
                            const seo = `${clip.seo_title || clip.title}\n\n${clip.caption}\n\n${(clip.hashtags || []).join(" ")}`.trim();
                            navigator.clipboard.writeText(seo);
                            setCopied(clip.file);
                            setTimeout(() => setCopied(null), 1500);
                          }}
                          className="flex-1 rounded-xl border border-white/15 bg-white/[0.05] py-2 text-xs font-semibold text-zinc-200 transition hover:bg-white/[0.1]"
                        >
                          {copied === clip.file ? "Copied SEO!" : "Copy SEO"}
                        </button>
                        <a
                          href={`${API_BASE}/api/download/${job.job_id}/${encodeURIComponent(clip.file)}`}
                          download={clip.file}
                          className="flex-1 rounded-xl bg-gradient-to-r from-purple-600 to-fuchsia-600 py-2 text-center text-xs font-semibold text-white transition hover:brightness-110"
                        >
                          ↓ Download MP4
                        </a>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}
