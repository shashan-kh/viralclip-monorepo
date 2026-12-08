"""Turn the transcript + signals into a short list of clip-worthy moments.

The transcript is split into overlapping windows. Each window becomes one prompt for the
chosen brain (see brains.py). Answers are cached per window, so a stopped run resumes and
agent mode can answer the windows one by one."""

import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import brains
from .common import Problem, read_json, say, write_json

PROMPT = """You are an editor who cuts short vertical clips (TikTok, Instagram Reels, YouTube \
Shorts) out of long videos. You are paid by views, so you only pick moments that grab a \
stranger in the first second and keep them to the end.

Video: "<<TITLE>>" by <<CREATOR>>
Topic: <<TOPIC>><<FOCUS>>

Below is part of the transcript. Each line starts with its time in seconds. Some lines \
carry signals:
  <<VOLUME +N dB>>  the audio got N dB louder than the minutes around it (shouting, laughing, hype)
  <<CHAT Nx>>       the live chat moved N times faster than usual right then (the audience reacted)
Signals are hints, not proof: gunshots, music and explosions are loud too. The transcript \
can include other voices (game characters, a video being watched), so judge who is talking \
from context.

Moment types that do well for <<TOPIC>>:
  reaction  a big emotional reaction: shock, rage, screaming, laughing fit, speechless
  skill     an impressive play, clutch, outplay or win, together with the reaction to it
  funny     a fail, a chaotic accident, a joke or roast people send to a friend
  reveal    seeing, finding or learning something new or surprising for the first time
  take      a bold opinion or prediction people will argue about in the comments
  tip       a specific, useful tip or insight a viewer can use right away
  story     a short story with a clear punchline

Pick <<K>> best moments from this part. Each moment must:
  - start just before its hook, never on filler ("uh", "anyway", "so yeah", "okay so")
  - make sense with zero context and pay off before it ends
  - be <<MIN>>-<<MAX>> seconds long, lie inside <<LO>>-<<HI>>, and not overlap another pick
Skip sponsor reads, reading donations or subs, menus, loading screens, silence, and \
anything whose payoff falls outside this part. An empty list [] is a fine answer when \
nothing is strong.

Reply with a JSON array and nothing else (no prose, no markdown fence). Example shape:
[{"start": 1204.0, "end": 1239.5, "type": "reaction", "title": "...", "seo_title": "...", "caption": "...", \
"hashtags": ["#..."], "score": 72, "why": "..."}]

title: plain-text stylized English clip title (3-6 words) describing WHAT IS ACTUALLY HAPPENING in this clip (e.g. PIYUSH GETS A HAIRCUT; NO emojis, NO symbols, never copy source video title).\
seo_title: a DIFFERENT viral English SEO title (6-11 words) for YouTube Shorts/Reels based on the clip's transcript (never identical to title, NO emojis).
words that carry the drama, teases the payoff without giving it away, at most one emoji.
caption: SEO-optimized video description (1-2 sentences) summarizing what happens in the clip for search & discovery, ending with a question.
hashtags: 4-6 high-ranking SEO tags/hashtags relevant to the exact moment, topic, and creator.
score: 1-100, how likely a viewer watches to the end. Be strict: 80+ only for clips you \
would bet money on.
why: one short sentence.<<LANG_NOTE>>

TRANSCRIPT <<LO>>-<<HI>>:
<<TEXT>>
"""




def _parse_obj(raw):
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    obj = json.loads(m.group(0))
    return obj if isinstance(obj, dict) else None

def _plain_title(text):
    cleaned = re.sub(r"[^A-Za-z0-9\s'\-]", "", str(text or "")).strip()
    return re.sub(r"\s+", " ", cleaned)

def _fill(**values):
    text = PROMPT
    for key, value in values.items():
        text = text.replace(f"<<{key}>>", str(value))
    return text


def transcript_lines(words, spike_db, chat, cfg):
    """Group words into short lines (~7 s, broken at pauses) and attach signals."""
    chat_base = float(np.median([c for c in chat if c > 0])) if chat and any(chat) else 0.0
    lines, cur = [], []

    def close():
        if not cur:
            return
        t0, t1 = cur[0]["s"], cur[-1]["e"]
        marks = []
        if len(spike_db):
            a = min(int(t0), len(spike_db) - 1)
            b = max(a + 1, min(int(np.ceil(t1)) + 1, len(spike_db)))
            peak = float(np.max(spike_db[a:b]))
            if peak >= cfg["volume_jump_db"]:
                marks.append(f"<<VOLUME +{peak:.0f} dB>>")
        if chat_base:
            seg = chat[int(t0 // 10): int(t1 // 10) + 2]  # chat trails the moment
            if seg and max(seg) / chat_base >= cfg["chat_jump"]:
                marks.append(f"<<CHAT {max(seg) / chat_base:.0f}x>>")
        text = " ".join(w["w"] for w in cur)
        lines.append((t0, (" ".join(marks) + " " if marks else "") + text))
        cur.clear()

    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1]["s"] - w["e"] if i + 1 < len(words) else 99
        span = w["e"] - cur[0]["s"]
        if span >= 7 or (gap > 1.2 and span >= 2) or gap > 3:
            close()
    close()
    return lines


def windows(lines, lo, hi, cfg):
    size, overlap = cfg["part_minutes"] * 60, cfg["part_overlap"]
    out, start = [], lo
    while start < hi:
        end = min(hi, start + size)
        if hi - end < 120:          # don't leave a tiny leftover window at the end
            end = hi
        body = [f"[{t:.1f}] {text}" for t, text in lines if start <= t < end]
        if sum(len(b.split()) for b in body) >= 40:
            out.append((start, end, "\n".join(body)))
        if end >= hi:
            break
        start = end - overlap
    return out


def parse_reply(raw):
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("["):
        found = re.search(r"\[\s*(?:\{.*\})?\s*\]", text, re.S)
        if not found:
            return None
        text = found.group(0)
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def tidy(pick, words, cfg):
    """Move the AI's times onto clean word boundaries and keep the length in range."""
    try:
        s, e = float(pick["start"]), float(pick["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if e <= s:
        return None
    pool = [w for w in words if s - 4 <= w["s"] <= e + 4]
    if not pool:
        return None

    where = {id(w): i for i, w in enumerate(words)}

    def gap_before(w):
        i = where[id(w)]
        return w["s"] - words[i - 1]["e"] if i else 9.0

    def gap_after(w):
        i = where[id(w)]
        return words[i + 1]["s"] - w["e"] if i + 1 < len(words) else 9.0

    # start: the nearest word within 2 s, preferring one that follows a pause
    near = [w for w in pool if abs(w["s"] - s) <= 2.0] or [min(pool, key=lambda w: abs(w["s"] - s))]
    first = min(near, key=lambda w: abs(w["s"] - s) - (0.8 if gap_before(w) > 0.35 else 0))
    # end: the nearest word end within 2.5 s, preferring a sentence end or a pause
    tail = [w for w in pool if w["s"] >= first["s"] and abs(w["e"] - e) <= 2.5]
    if not tail:
        tail = [w for w in pool if w["s"] >= first["s"]]
    last = min(tail, key=lambda w: abs(w["e"] - e)
               - (0.9 if w["w"].endswith((".", "!", "?")) else 0)
               - (0.6 if gap_after(w) > 0.5 else 0))
    lo_len, hi_len = cfg["min_len"], cfg["max_len"]
    if last["e"] - first["s"] > hi_len:
        fits = [w for w in words if first["s"] <= w["s"] and w["e"] - first["s"] <= hi_len - 1]
        if not fits:
            return None
        enders = [w for w in fits if w["w"].endswith((".", "!", "?"))
                  and w["e"] - first["s"] >= lo_len]
        last = enders[-1] if enders else fits[-1]
    if last["e"] - first["s"] < lo_len:
        more = [w for w in words if w["e"] > last["e"] and lo_len <= w["e"] - first["s"] <= hi_len - 1]
        if not more:
            return None
        last = more[0]
    # Snap end to the nearest sentence-ending punctuation or natural speech pause (>=0.38s)
    end_idx = words.index(last)
    best_end = last
    for j in range(max(0, end_idx - 12), min(len(words), end_idx + 18)):
        cand = words[j]
        dur = cand["e"] - first["s"]
        if dur < lo_len or dur > hi_len - 0.5:
            continue
        gap = words[j + 1]["s"] - cand["e"] if j + 1 < len(words) else 1.0
        ends_sentence = cand["w"].rstrip().endswith((".", "!", "?", "।", "॥"))
        if ends_sentence or gap >= 0.38:
            if abs(cand["e"] - last["e"]) <= abs(best_end["e"] - last["e"]) or best_end is last:
                best_end = cand
                if ends_sentence and cand["e"] >= last["e"] - 1.5:
                    break
    last = best_end

    out = dict(pick)
    out["start"] = round(max(0.0, first["s"] - 0.35), 2)
    out["end"] = round(min(last["e"] + 0.55, out["start"] + hi_len), 2)
    try:
        out["score"] = int(float(pick.get("score", 50)))
    except (TypeError, ValueError):
        out["score"] = 50
    out["type"] = str(pick.get("type") or "moment")
    out["title"] = _plain_title(pick.get("title"))
    out["seo_title"] = _plain_title(pick.get("seo_title")) or out["title"]
    out["caption"] = str(pick.get("caption") or "").strip()
    tags = pick.get("hashtags") or []
    out["hashtags"] = [t if str(t).startswith("#") else f"#{t}" for t in tags if str(t).strip()][:6]
    return out


def best(cands, n, min_score):
    """Highest scores first; no two picks share more than a sliver of time."""
    chosen = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if c["score"] < min_score:
            continue
        if all(min(c["end"], k["end"]) - max(c["start"], k["start"]) < 2.0 for k in chosen):
            chosen.append(c)
        if len(chosen) >= n:
            break
    return sorted(chosen, key=lambda c: c["start"])


def pick(heard, spike_db, chat, lo, hi, work, cfg, video, brain, model=None, redo=False):
    folder = work / "picks"
    folder.mkdir(exist_ok=True)
    sig = hashlib.sha1(f"{cfg['clips']}_{cfg.get('language')}_{video.get('topic')}_{video.get('focus')}".encode()).hexdigest()[:8]
    final = folder / f"chosen_v4_{int(lo)}_{int(hi)}_{sig}.json"
    if redo:
        for f in folder.glob("*"):
            if f.suffix == ".json" or f.name.endswith(".prompt.txt"):
                f.unlink(missing_ok=True)
    if final.exists():
        chosen = read_json(final, [])
        if len(chosen) >= cfg["clips"]:
            say(f"reusing {cfg['clips']} picked moment(s)", "good")
            return chosen[: cfg["clips"]]

    words = heard["words"]
    parts = windows(transcript_lines(words, spike_db, chat, cfg), lo, hi, cfg)
    if not parts:
        raise Problem("there's not enough talking in this stream to clip")

    lang_map = {"en": "English", "kn": "Kannada (ಕನ್ನಡ script)", "hi": "Hindi (Devanagari script)"}
    lang_code = cfg.get("language") or "en"
    lang_name = lang_map.get(lang_code, lang_code)
    lang_note = "\nIMPORTANT: Even if the transcript or video is in Hindi or Kannada, TRANSLATE the meaning and ALWAYS write title, caption, hashtags, and why 100% in natural, SEO-optimized English. Clip title must be plain English text with ZERO emojis or symbols, distinct from the source video title. Never cut a clip mid-sentence."

    def prompt_for(a, b, body):
        return _fill(TITLE=video["title"], CREATOR=video["name"], TOPIC=video["topic"],
                     FOCUS=f"\nWhat the clipper wants: {video['focus']}" if video.get("focus") else "",
                     LANG_NOTE=lang_note,
                     K=max(cfg["picks_per_part"], min(12, math.ceil(cfg["clips"] / max(1, len(parts))) + 2)), MIN=cfg["min_len"], MAX=cfg["max_len"],
                     LO=f"{a:.0f}", HI=f"{b:.0f}", TEXT=body)

    def answer_file(a):
        return folder / f"part_{int(a):06d}.answer.json"

    if brain == "agent":
        waiting = []
        for a, b, body in parts:
            ans = answer_file(a)
            if not ans.exists():
                q = folder / f"part_{int(a):06d}.prompt.txt"
                q.write_text(prompt_for(a, b, body), encoding="utf-8")
                waiting.append((q, ans))
        if waiting:
            raise brains.NeedAgent(waiting)
    else:
        say(f"{brain} is reading {len(parts)} part(s) of the transcript, "
            f"{cfg['brain_parallel']} at a time...", "step")

    def work_on(part):
        a, b, body = part
        ans = answer_file(a)
        got = read_json(ans) if ans.exists() else None
        if got == []:
            got = None
        if got is None and brain != "agent":
            reply = None
            for attempt in range(2):
                try:
                    reply = parse_reply(brains.ask(brain, prompt_for(a, b, body), model, folder))
                except brains.SignedOut:
                    raise
                except Problem as exc:
                    say(f"  part at {a / 60:.0f} min: {str(exc)[:160]}", "warn")
                    reply = None
                if reply is not None:
                    break
            if reply is None:
                return []
            got = reply
            write_json(ans, got)
        if not isinstance(got, list):
            return []
        good = []
        for m in got:
            if isinstance(m, dict):
                t = tidy(m, words, cfg)
                if t and a - 5 <= t["start"] < b + 5:
                    good.append(t)
        return good

    cands = []
    with ThreadPoolExecutor(max_workers=max(1, int(cfg["brain_parallel"]))) as pool:
        for got in pool.map(work_on, parts):
            cands += got
    chosen = best(cands, cfg["clips"], cfg["min_score"])
    if len(chosen) < cfg["clips"] and cands:
        chosen = best(cands, cfg["clips"], 0)
    if len(chosen) < cfg["clips"] and words:
        # Top up remaining requested slots from non-overlapping speech windows
        total_span = max(1.0, words[-1]["e"] - words[0]["s"])
        want_n = cfg["clips"]
        target_len = min(cfg["max_len"], max(10, int(total_span / max(1, want_n + 1))))
        step = total_span / max(1, want_n)
        for idx in range(want_n * 2):
            if len(chosen) >= want_n:
                break
            t_start = words[0]["s"] + (idx % want_n) * step + (idx // want_n) * 4.0
            seg_words = [w for w in words if w["s"] >= t_start]
            if not seg_words:
                continue
            s0 = seg_words[0]["s"]
            e0 = min(words[-1]["e"], s0 + target_len)
            if e0 - s0 < 8:
                continue
            if any(min(e0, k["end"]) - max(s0, k["start"]) >= 2.0 for k in chosen):
                continue
            snippet = " ".join(w["w"] for w in seg_words if w["e"] <= e0)[:600]
            meta_title = f"Highlight {len(chosen) + 1}"
            meta_seo_title = meta_title
            meta_cap = f"Watch this moment from {video['name']}"
            meta_why = "Engaging spoken segment."
            meta_score = max(45, 75 - len(chosen) * 6)
            meta_tags = ["#shorts", "#viral"]
            if brain != "agent" and snippet:
                try:
                    q = (
                        f"You are an expert English YouTube Shorts SEO editor. Even if the transcript is in Hindi or Kannada, "
                        f"TRANSLATE and write ALL fields 100% in English. Return ONLY a JSON object with keys: "
                        f"title (3-6 plain English words describing what is actually happening in this clip, NO emojis or symbols, e.g. PIYUSH GETS A HAIRCUT), "
                        f"seo_title (a DIFFERENT viral 6-10 word English SEO title based on what happens in the clip, NO emojis), "
                        f"caption (concise 1-2 sentence English SEO description of what happens in this clip), "
                        f"hashtags (array of 4-6 English SEO hashtags), "
                        f"why (1 short English sentence), "
                        f"score (integer 1-100 realistic virality score).\n\nTranscript: {snippet}"
                    )
                    ans_obj = _parse_obj(brains.ask(brain, q, model, folder))
                    if isinstance(ans_obj, dict):
                        meta_title = _plain_title(ans_obj.get("title")) or meta_title
                        meta_seo_title = _plain_title(ans_obj.get("seo_title")) or meta_title
                        meta_cap = str(ans_obj.get("caption") or meta_cap).strip()
                        meta_why = str(ans_obj.get("why") or meta_why).strip()
                        meta_score = int(float(ans_obj.get("score") or meta_score))
                        raw_tags = ans_obj.get("hashtags") or []
                        if isinstance(raw_tags, list) and raw_tags:
                            meta_tags = [t if str(t).startswith("#") else f"#{t}" for t in raw_tags if str(t).strip()][:6]
                except Exception:
                    pass
            chosen.append({
                "start": round(s0, 2),
                "end": round(e0, 2),
                "type": "highlight",
                "title": meta_title,
                "seo_title": meta_seo_title,
                "caption": meta_cap,
                "hashtags": meta_tags,
                "score": max(1, min(100, meta_score)),
                "why": meta_why,
            })
    write_json(folder / f"candidates_{int(lo)}_{int(hi)}.json", cands)
    if not chosen and words:
        # Fallback: sample speech segments and ask Gemini to title what happens + score virality
        total_span = max(1.0, words[-1]["e"] - words[0]["s"])
        want_n = cfg["clips"]
        target_len = min(cfg["max_len"], max(cfg["min_len"], 32))
        step = total_span / max(1, want_n)
        for idx in range(want_n):
            t_start = words[0]["s"] + idx * step
            seg_words = [w for w in words if w["s"] >= t_start]
            if not seg_words:
                continue
            s0 = seg_words[0]["s"]
            e0 = min(words[-1]["e"], s0 + target_len)
            snippet = " ".join(w["w"] for w in seg_words if w["e"] <= e0)[:600]
            meta_title = f"Moment {idx + 1}"
            meta_cap = f"Watch this moment from {video['name']}"
            meta_why = "Strong spoken segment with high viewer retention potential."
            meta_score = max(45, 78 - idx * 7)
            meta_tags = ["#shorts", "#viral", "#vlog"]
            if brain != "agent" and snippet:
                try:
                    q = (
                        f"Based on this short video transcript excerpt, write JSON with keys: "
                        f"title (translate if Hindi/Kannada; 3-6 plain English words describing what happens in this clip, NO emojis or symbols, NEVER copy the source video title), "
                        f"caption (translate if Hindi/Kannada; SEO-optimized 1-2 sentence English description based on what happens in this clip), "
                        f"hashtags (array of 4-6 SEO hashtags for this clip), "
                        f"why (1 short sentence explaining why viewers will watch), "
                        f"score (integer 1-100 realistic virality score).\n\nTranscript: {snippet}"
                    )
                    ans_obj = json.loads(brains.ask(brain, q, model, folder))
                    if isinstance(ans_obj, dict):
                        meta_title = _plain_title(ans_obj.get("title")) or meta_title
                        meta_cap = str(ans_obj.get("caption") or meta_cap).strip()
                        meta_why = str(ans_obj.get("why") or meta_why).strip()
                        meta_score = int(float(ans_obj.get("score") or meta_score))
                        raw_tags = ans_obj.get("hashtags") or []
                        if isinstance(raw_tags, list) and raw_tags:
                            meta_tags = [t if str(t).startswith("#") else f"#{t}" for t in raw_tags if str(t).strip()][:6]
                except Exception:
                    pass
            chosen.append({
                "start": round(s0, 2),
                "end": round(e0, 2),
                "type": "highlight",
                "title": meta_title,
                "seo_title": meta_seo_title,
                "caption": meta_cap,
                "hashtags": meta_tags,
                "score": max(1, min(100, meta_score)),
                "why": meta_why,
            })
        chosen = sorted(chosen[:want_n], key=lambda c: -c["score"])
    if not chosen:
        raise Problem("the AI found nothing strong enough to clip in this stream "
                      "(try another stream, or lower min_score in settings.json)")
    write_json(final, chosen)
    say(f"picked {len(chosen)} of {len(cands)} candidate moments", "good")
    return chosen
