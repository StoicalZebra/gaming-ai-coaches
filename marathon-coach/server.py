#!/usr/bin/env python3
"""
Marathon AI Video Coach — Local Server (Zero external Python dependencies)

Features:
  - Hosts the VOD Coach web UI at http://127.0.0.1:8766
  - Accepts drag-and-drop video uploads OR local paths / watched-folder clips
    (Xbox OneDrive auto-uploads, 60-min Xbox USB recordings, OBS / GeForce NOW)
  - Auto-compresses oversized (>1.5GB) clips with ffmpeg, uploads via Gemini
    Files API (resumable), and analyzes with Gemini 4 Agentic Video Understanding
    (background execution + polling so long 60-min VODs never time out)
  - Extracts crisp keyframes at coaching timestamps with ffmpeg
  - Streams local videos with HTTP 206 Range requests for instant timeline seeking
  - Supports follow-up Q&A on any reviewed video via previous_interaction_id
  - Tracks recurring habits & grades locally in data/reviews.json
  - Posts formatted Fight / Run Breakdowns + annotated keyframes to Discord (Brothers / Solo)
"""

import asyncio
import base64
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
DATA_DIR = ROOT_DIR / "data"
UPLOADS_DIR = ROOT_DIR / "uploads"
FRAMES_DIR = DATA_DIR / "frames"
REVIEWS_FILE = DATA_DIR / "reviews.json"
ENV_PATH = ROOT_DIR / ".env"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
FRAMES_DIR.mkdir(parents=True, exist_ok=True)

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"
FILES_UPLOAD_URL = "https://generativelanguage.googleapis.com/upload/v1beta/files"
FILES_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

MARATHON_COACH_SYSTEM = """You are an elite, constructive FPS & extraction-shooter video coach (covering Bungie's Marathon, Destiny 2, Apex Legends, Call of Duty, THE FINALS, Halo, and any other first-person shooter).
Identify the game from the HUD/visuals and analyze the gameplay video (visuals, HUD, shields/health, ammo, abilities, minimap/radar, positioning, crosshair placement, peek timing, cover usage, team spacing, objective/loot/extraction decisions, and any audio/comms).

Guidelines:
- Always respond in English.
- Be specific, direct, and actionable — cite exact MM:SS timestamps from the video.
- Focus on high-impact habits that win fights and matches: cover discipline, crosshair height, off-angles, shield/health/reload timing, ability usage, audio cues, third-party awareness, and squad spacing.
- Give honest praise for good plays AND concrete fixes for mistakes.
- For each key coaching moment, include an optional bounding box [ymin, xmin, ymax, xmax] (0-1000 scale) pointing to the key visual detail at that exact timestamp (enemy, cover, angle, HUD shield/ammo, radar ping) so the app can annotate the extracted freeze-frame.

Return ONLY a single JSON object (no prose outside JSON) with this exact shape:
{
  "title": "Short 3-7 word title for this fight or match",
  "grade": "Letter grade e.g. A-, B+, B, C+",
  "summary": "2-3 crisp sentences summarizing what went right and the #1 turning point.",
  "strengths": ["Short strength 1", "Short strength 2"],
  "top_fixes": ["Actionable fix 1", "Actionable fix 2", "Actionable fix 3"],
  "habit_tags": ["short_snake_case_tag_1", "short_snake_case_tag_2"],
  "moments": [
    {
      "timestamp": "MM:SS",
      "seconds": 18,
      "category": "Positioning | Aim & Peeks | Shields & Reloads | Comms & Team | Objective & Extract | Great Play",
      "severity": "mistake | tip | highlight",
      "headline": "Short 4-8 word headline",
      "detail": "1-2 concise sentences explaining what happened and what to do instead.",
      "callout": {
        "label": "Short 1-4 word callout label",
        "box_2d": [ymin, xmin, ymax, xmax]
      }
    }
  ]
}
Include 3-8 of the most important moments (3-5 for short 30-90s clips, 5-10 for full matches). Omit "callout" on a moment if nothing specific needs circling."""


# ---------------------------------------------------------------------------
# .env & Storage Helpers
# ---------------------------------------------------------------------------

def load_env_file() -> Dict[str, str]:
    data: Dict[str, str] = {}
    if ENV_PATH.exists():
        for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    for key in (
        "GEMINI_API_KEY",
        "DISCORD_WEBHOOK_URL",
        "DISCORD_WEBHOOK_SOLO",
        "DISCORD_LABEL_1",
        "DISCORD_LABEL_2",
        "DEFAULT_MODEL",
        "DEFAULT_THINKING",
        "WATCH_FOLDER",
        "AUTO_WATCH",
        "AUTO_WATCH_DISCORD",
        "PLAYER_NAME",
        "PORT",
    ):
        if os.environ.get(key):
            data[key] = os.environ[key]
    return data


def save_env_values(updates: Dict[str, str]) -> Dict[str, str]:
    existing: Dict[str, str] = {}
    if ENV_PATH.exists():
        for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            existing[k.strip()] = v.strip().strip('"').strip("'")

    for k, v in updates.items():
        if v is None:
            continue
        cleaned = v.strip()
        if k in ("DISCORD_WEBHOOK_URL", "DISCORD_WEBHOOK_SOLO") and cleaned:
            m = re.search(r"https://\S+", cleaned)
            if m:
                cleaned = m.group(0)
        existing[k] = cleaned

    lines = [
        "# FPS AI Coach local configuration (do not commit)",
        f"GEMINI_API_KEY={existing.get('GEMINI_API_KEY', '')}",
        f"DISCORD_WEBHOOK_URL={existing.get('DISCORD_WEBHOOK_URL', '')}",
        f"DISCORD_WEBHOOK_SOLO={existing.get('DISCORD_WEBHOOK_SOLO', '')}",
        f"DISCORD_LABEL_1={existing.get('DISCORD_LABEL_1', 'Brothers')}",
        f"DISCORD_LABEL_2={existing.get('DISCORD_LABEL_2', 'Solo')}",
        f"DEFAULT_MODEL={existing.get('DEFAULT_MODEL', 'gemini-4-hydrogen')}",
        f"DEFAULT_THINKING={existing.get('DEFAULT_THINKING', 'high')}",
        f"WATCH_FOLDER={existing.get('WATCH_FOLDER', '')}",
        f"AUTO_WATCH={existing.get('AUTO_WATCH', 'true')}",
        f"AUTO_WATCH_DISCORD={existing.get('AUTO_WATCH_DISCORD', 'solo')}",
        f"PLAYER_NAME={existing.get('PLAYER_NAME', '')}",
        f"PORT={existing.get('PORT', '8766')}",
        "",
    ]
    ENV_PATH.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass
    return load_env_file()


reviews_lock = threading.Lock()


def load_reviews() -> List[Dict[str, Any]]:
    with reviews_lock:
        if not REVIEWS_FILE.exists():
            return []
        try:
            data = json.loads(REVIEWS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save_reviews(reviews: List[Dict[str, Any]]) -> None:
    with reviews_lock:
        REVIEWS_FILE.write_text(json.dumps(reviews, indent=2), encoding="utf-8")


def upsert_review(review: Dict[str, Any]) -> None:
    reviews = load_reviews()
    idx = next((i for i, r in enumerate(reviews) if r.get("id") == review.get("id")), None)
    if idx is not None:
        reviews[idx] = review
    else:
        reviews.insert(0, review)
    save_reviews(reviews[:60])


GRADE_ORDER = [
    "F", "D-", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+",
]
GRADE_SCORE_MAP = {g: idx for idx, g in enumerate(GRADE_ORDER)}


def grade_to_score(grade: Any) -> Optional[int]:
    if not grade:
        return None
    g = str(grade).strip().upper()
    return GRADE_SCORE_MAP.get(g)


def detect_game_name(file_name: str = "", title: str = "") -> str:
    hay = f"{file_name} {title}".lower()
    checks = [
        ("Marathon", ("marathon",)),
        ("Apex Legends", ("apex legends", "apex")),
        ("Destiny 2", ("destiny 2", "destiny")),
        ("Call of Duty", ("call of duty", "warzone", "black ops", "modern warfare", "cod")),
        ("THE FINALS", ("the finals",)),
        ("Halo", ("halo",)),
        ("Fortnite", ("fortnite",)),
        ("Battlefield", ("battlefield",)),
        ("Valorant", ("valorant",)),
        ("Counter-Strike", ("counter-strike", "cs2", "csgo")),
        ("Overwatch", ("overwatch",)),
    ]
    for label, needles in checks:
        if any(n in hay for n in needles):
            return label
    return "Other FPS"


def enrich_review(review: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(review)
    if not out.get("game"):
        out["game"] = detect_game_name(str(out.get("fileName") or ""), str(out.get("title") or ""))
    out["gradeScore"] = grade_to_score(out.get("grade"))
    return out


def compute_habit_summary() -> Dict[str, Any]:
    reviews = load_reviews()
    tag_counts: Counter = Counter()
    category_counts: Counter = Counter()
    grades: List[str] = []
    recent_fixes: List[str] = []

    for r in reviews:
        if r.get("grade"):
            grades.append(str(r["grade"]))
        for tag in r.get("habitTags") or []:
            tag_counts[str(tag).strip().lower()] += 1
        for m in r.get("moments") or []:
            if m.get("severity") == "mistake" and m.get("category"):
                category_counts[str(m["category"])] += 1
        for fix in (r.get("topFixes") or [])[:2]:
            if len(recent_fixes) < 8:
                recent_fixes.append(str(fix))

    return {
        "totalReviews": len(reviews),
        "recentGrades": grades[:10],
        "topHabits": [{"tag": k, "count": v} for k, v in tag_counts.most_common(10)],
        "mistakeCategories": [{"category": k, "count": v} for k, v in category_counts.most_common(6)],
        "recentFixes": recent_fixes,
    }


# ---------------------------------------------------------------------------
# ffmpeg Helpers (auto-detect Homebrew / PATH)
# ---------------------------------------------------------------------------

def find_binary(name: str) -> Optional[str]:
    for candidate in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", shutil.which(name)):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


FFMPEG_BIN = find_binary("ffmpeg")
FFPROBE_BIN = find_binary("ffprobe")


def probe_video_duration(path: Path) -> float:
    if not FFPROBE_BIN:
        return 0.0
    try:
        res = subprocess.run(
            [
                FFPROBE_BIN,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and res.stdout.strip():
            return float(res.stdout.strip())
    except Exception:
        pass
    return 0.0


def maybe_compress_video(src_path: Path, force_720p: bool = False) -> Tuple[Path, bool]:
    """
    If a recording is larger than 1.5 GB (e.g., 60-min 4K Xbox USB file) or user
    enabled fast 720p mode, re-encode cleanly with ffmpeg so it uploads quickly
    and stays well under Gemini's 2 GB Files API limit.
    Returns (path_to_upload, was_temp_created).
    """
    size_mb = src_path.stat().st_size / (1024 * 1024)
    needs_compress = (size_mb > 1500) or (force_720p and size_mb > 40)
    if not needs_compress or not FFMPEG_BIN:
        return src_path, False

    out_path = Path(tempfile.gettempdir()) / f"marathon_opt_{uuid.uuid4().hex}.mp4"
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        str(src_path),
        "-vf",
        "scale='min(1280,iw)':-2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "26",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
        return out_path, True
    try:
        if out_path.exists():
            out_path.unlink()
    except OSError:
        pass
    return src_path, False


def extract_keyframe(video_path: Path, seconds: float, out_jpg: Path) -> bool:
    if not FFMPEG_BIN or not video_path.exists():
        return False
    sec = max(0.0, float(seconds))
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-ss",
        f"{sec:.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale='min(1440,iw)':-2",
        "-q:v",
        "3",
        str(out_jpg),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=15)
        return res.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Gemini Files API (Resumable Upload) + Interactions API (Agentic Video)
# ---------------------------------------------------------------------------

def upload_video_to_gemini(api_key: str, file_path: Path, display_name: str, progress_cb=None) -> Dict[str, Any]:
    num_bytes = file_path.stat().st_size
    mime_type = mimetypes.guess_type(str(file_path))[0] or "video/mp4"
    if not mime_type.startswith("video/"):
        mime_type = "video/mp4"

    # 1. Start resumable upload session
    start_body = json.dumps({"file": {"display_name": display_name[:120]}}).encode("utf-8")
    start_req = urllib.request.Request(
        FILES_UPLOAD_URL,
        data=start_body,
        headers={
            "x-goog-api-key": api_key,
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(num_bytes),
            "X-Goog-Upload-Header-Content-Type": mime_type,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(start_req, timeout=30) as resp:
        upload_url = resp.headers.get("x-goog-upload-url") or resp.headers.get("X-Goog-Upload-URL")
    if not upload_url:
        raise RuntimeError("Gemini Files API did not return an upload URL.")

    # 2. Stream file in 8MB chunks so multi-GB Xbox clips never blow RAM
    chunk_size = 8 * 1024 * 1024
    offset = 0
    file_info = None
    with open(file_path, "rb") as fh:
        while offset < num_bytes:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            is_last = (offset + len(chunk)) >= num_bytes
            cmd_hdr = "upload, finalize" if is_last else "upload"
            put_req = urllib.request.Request(
                upload_url,
                data=chunk,
                headers={
                    "Content-Length": str(len(chunk)),
                    "X-Goog-Upload-Offset": str(offset),
                    "X-Goog-Upload-Command": cmd_hdr,
                },
                method="POST",
            )
            with urllib.request.urlopen(put_req, timeout=180) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                if is_last:
                    file_info = json.loads(raw).get("file") or json.loads(raw)
            offset += len(chunk)
            if progress_cb:
                pct = int(min(100, (offset / max(1, num_bytes)) * 100))
                progress_cb(f"Uploading video to Gemini ({pct}%)…")

    if not file_info or not file_info.get("uri"):
        raise RuntimeError("Gemini Files API upload finalized without file URI.")

    # 3. Poll until file state == ACTIVE
    file_name = file_info.get("name", "")
    state = file_info.get("state", "ACTIVE")
    if progress_cb and state == "PROCESSING":
        progress_cb("Waiting for Gemini to index video…")
    deadline = time.time() + 300
    while state == "PROCESSING" and time.time() < deadline:
        time.sleep(2.5)
        get_req = urllib.request.Request(
            f"{FILES_BASE_URL}/{file_name}",
            headers={"x-goog-api-key": api_key},
            method="GET",
        )
        with urllib.request.urlopen(get_req, timeout=20) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        state = info.get("state", "ACTIVE")
        file_info = info
        if state == "FAILED":
            raise RuntimeError(f"Gemini video indexing failed: {info.get('error', 'unknown error')}")

    return {
        "name": file_info.get("name"),
        "uri": file_info.get("uri"),
        "mime_type": file_info.get("mimeType") or mime_type,
    }


def extract_interaction_text(resp: Dict[str, Any]) -> Tuple[str, bool]:
    text_parts: List[str] = []
    used_agentic = False
    steps = resp.get("steps") or []
    for step in steps:
        if step.get("type") in ("processing_call", "processing_result"):
            used_agentic = True

    trailing_outputs: List[Dict[str, Any]] = []
    for step in reversed(steps):
        if step.get("type") == "model_output":
            trailing_outputs.append(step)
        elif trailing_outputs:
            break
    trailing_outputs.reverse()

    for step in trailing_outputs:
        for block in step.get("content") or []:
            if block.get("type") == "text" and block.get("text"):
                text_parts.append(block["text"])

    return "".join(text_parts).strip(), used_agentic


def parse_timestamp_to_seconds(ts: str, fallback: float = 0.0) -> float:
    if not ts:
        return fallback
    parts = [p for p in str(ts).strip().split(":") if p.isdigit()]
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        pass
    return fallback


def parse_coach_json(raw_text: str, default_title: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    candidate = fence.group(1) if fence else cleaned
    if not candidate.startswith("{"):
        a, b = candidate.find("{"), candidate.rfind("}")
        if a != -1 and b > a:
            candidate = candidate[a : b + 1]

    try:
        obj = json.loads(candidate)
        if isinstance(obj, dict) and ("summary" in obj or "moments" in obj):
            moments = []
            for m in obj.get("moments") or []:
                if not isinstance(m, dict):
                    continue
                ts = str(m.get("timestamp") or "00:00")
                secs = m.get("seconds")
                try:
                    sec_val = float(secs) if secs is not None else parse_timestamp_to_seconds(ts, 0.0)
                except (TypeError, ValueError):
                    sec_val = parse_timestamp_to_seconds(ts, 0.0)
                callout = None
                c = m.get("callout")
                if isinstance(c, dict) and isinstance(c.get("box_2d"), list) and len(c["box_2d"]) == 4:
                    try:
                        box = [max(0, min(1000, float(v))) for v in c["box_2d"]]
                        callout = {"label": str(c.get("label") or "")[:40], "box_2d": box}
                    except (TypeError, ValueError):
                        callout = None
                moments.append({
                    "timestamp": ts,
                    "seconds": sec_val,
                    "category": str(m.get("category") or "Gameplay"),
                    "severity": str(m.get("severity") or "tip").lower(),
                    "headline": str(m.get("headline") or "Key Moment"),
                    "detail": str(m.get("detail") or ""),
                    "callout": callout,
                })
            return {
                "title": str(obj.get("title") or default_title)[:180],
                "grade": str(obj.get("grade") or "—")[:10],
                "summary": str(obj.get("summary") or ""),
                "strengths": [str(s) for s in (obj.get("strengths") or [])[:5]],
                "topFixes": [str(s) for s in (obj.get("top_fixes") or [])[:5]],
                "habitTags": [str(s) for s in (obj.get("habit_tags") or [])[:6]],
                "moments": moments[:12],
            }
    except json.JSONDecodeError:
        pass

    return {
        "title": default_title,
        "grade": "—",
        "summary": raw_text.strip() or "(Empty response from Gemini)",
        "strengths": [],
        "topFixes": [],
        "habitTags": [],
        "moments": [],
    }


def run_gemini_video_review(
    api_key: str,
    model: str,
    video_info: Dict[str, Any],
    focus_prompt: str,
    processing_mode: str,
    thinking_level: str,
    enable_search: bool,
    progress_cb=None,
) -> Dict[str, Any]:
    video_block: Dict[str, Any] = {
        "type": "video",
        "uri": video_info["uri"],
        "mime_type": video_info["mime_type"],
    }
    if processing_mode == "agentic":
        video_block["processing"] = "agentic"

    user_text = (
        "Review this FPS gameplay recording and return the structured JSON coaching breakdown."
    )
    if focus_prompt and focus_prompt.strip():
        user_text += f"\nPlayer's specific focus / question: {focus_prompt.strip()}"

    body: Dict[str, Any] = {
        "model": model or "gemini-4-hydrogen",
        "system_instruction": MARATHON_COACH_SYSTEM,
        "input": [
            {
                "type": "user_input",
                "content": [
                    video_block,
                    {"type": "text", "text": user_text},
                ],
            }
        ],
        "background": True,
    }
    if enable_search:
        body["tools"] = [{"type": "google_search"}]
    if thinking_level in ("low", "medium", "high"):
        body["generation_config"] = {"thinking_level": thinking_level}

    req = urllib.request.Request(
        INTERACTIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            interaction = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Gemini API HTTP {err.code}: {raw[:400]}")

    iid = interaction.get("id")
    status = interaction.get("status")
    started = time.time()

    while status == "in_progress":
        elapsed = int(time.time() - started)
        if progress_cb:
            mode_label = "Agentic Video" if processing_mode == "agentic" else "Video"
            progress_cb(f"Gemini 4 ({mode_label}) analyzing gameplay… ({elapsed}s)")
        time.sleep(3)
        poll_req = urllib.request.Request(
            f"{INTERACTIONS_URL}/{iid}",
            headers={"x-goog-api-key": api_key},
            method="GET",
        )
        with urllib.request.urlopen(poll_req, timeout=30) as resp:
            interaction = json.loads(resp.read().decode("utf-8"))
        status = interaction.get("status")
        if time.time() - started > 600:
            raise RuntimeError("Gemini video analysis timed out after 10 minutes.")

    if status not in ("completed", "requires_action", None):
        raise RuntimeError(f"Gemini interaction ended with status '{status}': {interaction.get('error')}")

    raw_text, used_agentic = extract_interaction_text(interaction)
    return {
        "interactionId": iid,
        "rawText": raw_text,
        "usedAgentic": used_agentic,
        "model": interaction.get("model") or model,
    }


def run_coach_briefing_sync(
    api_key: str,
    model: str,
    reviews: List[Dict[str, Any]],
    game_filter: str = "all",
) -> Dict[str, Any]:
    if not api_key:
        return {"ok": False, "error": "No Gemini API key configured."}
    if not reviews:
        return {"ok": False, "error": "No reviewed clips available yet."}

    compact_runs = []
    # Chronological oldest -> newest so Gemini sees trajectory clearly
    for idx, r in enumerate(reversed(reviews), 1):
        mistakes = [
            f"{m.get('category', 'General')}: {m.get('headline', '')}"
            for m in (r.get("moments") or [])
            if m.get("severity") == "mistake"
        ][:4]
        compact_runs.append({
            "run": idx,
            "date": r.get("createdAt", ""),
            "game": r.get("game", ""),
            "grade": r.get("grade", ""),
            "title": r.get("title", ""),
            "strengths": (r.get("strengths") or [])[:3],
            "top_fixes": (r.get("topFixes") or [])[:3],
            "habit_tags": (r.get("habitTags") or [])[:5],
            "mistakes": mistakes,
        })

    scope_label = "all FPS games" if game_filter == "all" else game_filter
    system_inst = (
        "You are an elite FPS performance coach reviewing a player's recent clip history in chronological order "
        "(run 1 = oldest, last run = most recent). Identify whether they are improving or slipping, what habits "
        "are getting better, what is still getting them killed, and give ONE sharp drill for their very next match. "
        "Return ONLY a single JSON object with keys: "
        '{"trend": "improving|steady|slumping", "verdict": "1-2 crisp sentences", '
        '"improving": ["bullet 1", "bullet 2"], "watch_out": ["bullet 1", "bullet 2"], '
        '"next_match_drill": "One specific, actionable cue for next match"}'
    )
    user_text = (
        f"Analyze these {len(compact_runs)} recent runs ({scope_label}) in chronological order:\n"
        + json.dumps(compact_runs, indent=2)
    )
    body: Dict[str, Any] = {
        "model": model or "gemini-4-hydrogen",
        "system_instruction": system_inst,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": user_text}]}],
        "generation_config": {"thinking_level": "low"},
    }
    req = urllib.request.Request(
        INTERACTIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")
        return {"ok": False, "error": f"Gemini API HTTP {err.code}: {raw[:300]}"}
    except Exception as exc:
        return {"ok": False, "error": f"Briefing failed: {exc}"}

    raw_text, _ = extract_interaction_text(data)
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    candidate = fence.group(1) if fence else cleaned
    if not candidate.startswith("{"):
        a, b = candidate.find("{"), candidate.rfind("}")
        if a != -1 and b > a:
            candidate = candidate[a : b + 1]
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict) and parsed.get("verdict"):
            return {
                "ok": True,
                "trend": str(parsed.get("trend") or "steady").lower(),
                "verdict": str(parsed.get("verdict") or "").strip(),
                "improving": [str(x) for x in (parsed.get("improving") or [])][:3],
                "watchOut": [str(x) for x in (parsed.get("watch_out") or [])][:3],
                "nextMatchDrill": str(parsed.get("next_match_drill") or "").strip(),
                "runsAnalyzed": len(compact_runs),
            }
    except json.JSONDecodeError:
        pass
    return {
        "ok": True,
        "trend": "steady",
        "verdict": raw_text.strip() or "No briefing generated.",
        "improving": [],
        "watchOut": [],
        "nextMatchDrill": "",
        "runsAnalyzed": len(compact_runs),
    }


def run_gemini_followup(
    api_key: str,
    model: str,
    previous_interaction_id: str,
    question: str,
    enable_search: bool = True,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "model": model or "gemini-4-hydrogen",
        "previous_interaction_id": previous_interaction_id,
        "system_instruction": (
            "You are the player's FPS AI Coach answering a follow-up question about the gameplay "
            "video you just reviewed. Respond in crisp, direct English Markdown with exact MM:SS timestamps where helpful."
        ),
        "input": [
            {
                "type": "user_input",
                "content": [{"type": "text", "text": question}],
            }
        ],
    }
    if enable_search:
        body["tools"] = [{"type": "google_search"}]

    req = urllib.request.Request(
        INTERACTIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")
        return {"ok": False, "error": f"Gemini API HTTP {err.code}: {raw[:350]}"}
    except Exception as exc:
        return {"ok": False, "error": f"Follow-up failed: {exc}"}

    text, _ = extract_interaction_text(data)
    return {
        "ok": True,
        "answer": text or "(No response)",
        "interactionId": data.get("id") or previous_interaction_id,
    }


# ---------------------------------------------------------------------------
# Discord Webhook Rich Coaching Card Poster
# ---------------------------------------------------------------------------

def post_review_to_discord_sync(
    webhook_url: str,
    review: Dict[str, Any],
    player_name: str = "",
    image_b64: Optional[str] = None,
) -> Tuple[bool, str]:
    if not webhook_url:
        return False, "No Discord webhook URL configured for this channel."
    m = re.search(r"https://\S+", webhook_url.strip())
    if not m:
        return False, "Invalid Discord webhook URL."
    webhook_url = m.group(0)

    parts: List[str] = []
    if player_name:
        parts.append(f"**Player:** {player_name} · **Grade:** `{review.get('grade', '—')}`")
    else:
        parts.append(f"**Grade:** `{review.get('grade', '—')}`")

    if review.get("summary"):
        parts.append(review["summary"])

    fixes = review.get("topFixes") or []
    if fixes:
        parts.append("**Top Fixes:**\n" + "\n".join(f"• {f}" for f in fixes[:3]))

    moments = review.get("moments") or []
    if moments:
        lines = []
        for mom in moments[:5]:
            icon = "🔴" if mom.get("severity") == "mistake" else ("🟢" if mom.get("severity") == "highlight" else "🟡")
            lines.append(f"{icon} **`{mom.get('timestamp', '00:00')}` {mom.get('headline', '')}** — {mom.get('detail', '')}")
        parts.append("**Key Timestamps:**\n" + "\n".join(lines))

    embed: Dict[str, Any] = {
        "title": f"🎯 {review.get('title', 'FPS VOD Review')}"[:256],
        "description": "\n\n".join(parts)[:4000],
        "color": 0xC8FF00,  # Acid-lime accent
        "footer": {"text": f"FPS AI Coach · {review.get('model', 'Gemini 4')}"},
    }
    payload: Dict[str, Any] = {
        "username": "FPS AI Coach",
        "embeds": [embed],
    }

    # If caller didn't pass an annotated image, grab first extracted keyframe from disk
    img_bytes = None
    if image_b64:
        if "," in image_b64 and image_b64.startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        img_bytes = base64.b64decode(image_b64)
    else:
        for mom in moments:
            if mom.get("frameFile"):
                fp = FRAMES_DIR / mom["frameFile"]
                if fp.exists():
                    img_bytes = fp.read_bytes()
                    break

    if img_bytes:
        embed["image"] = {"url": "attachment://keyframe.jpg"}
        boundary = f"----MarathonCoach{uuid.uuid4().hex}"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(b'Content-Disposition: form-data; name="payload_json"\r\n')
        body.extend(b"Content-Type: application/json\r\n\r\n")
        body.extend(json.dumps(payload).encode("utf-8"))
        body.extend(b"\r\n")
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(b'Content-Disposition: form-data; name="files[0]"; filename="keyframe.jpg"\r\n')
        body.extend(b"Content-Type: image/jpeg\r\n\r\n")
        body.extend(img_bytes)
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            webhook_url,
            data=bytes(body),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "MarathonCoach/1.0",
            },
            method="POST",
        )
    else:
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "MarathonCoach/1.0"},
            method="POST",
        )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if 200 <= resp.status < 300:
                return True, "Posted to Discord."
            return False, f"Discord returned HTTP {resp.status}"
    except urllib.error.HTTPError as err:
        return False, f"Discord HTTP {err.code}: {err.read().decode('utf-8', errors='ignore')[:250]}"
    except Exception as exc:
        return False, f"Discord post failed: {exc}"


# ---------------------------------------------------------------------------
# Background Job Queue & Xbox/OneDrive Watched Folder Monitor
# ---------------------------------------------------------------------------

jobs: Dict[str, Dict[str, Any]] = {}
jobs_lock = threading.Lock()


def set_job(job_id: str, **updates: Any) -> None:
    with jobs_lock:
        if job_id not in jobs:
            jobs[job_id] = {"id": job_id, "status": "queued", "stage": "Queued…", "createdAt": time.time()}
        jobs[job_id].update(updates)


def start_analysis_job(
    video_path: Path,
    original_name: str,
    focus_prompt: str = "",
    model: str = "gemini-4-hydrogen",
    processing_mode: str = "agentic",
    thinking_level: str = "high",
    enable_search: bool = True,
    fast_720p: bool = False,
    auto_discord_channel: str = "off",
    source: str = "upload",
) -> str:
    job_id = uuid.uuid4().hex[:12]
    set_job(
        job_id,
        status="running",
        stage="Inspecting video…",
        fileName=original_name,
        source=source,
    )

    def worker() -> None:
        temp_compressed: Optional[Path] = None
        try:
            env = load_env_file()
            api_key = env.get("GEMINI_API_KEY", "")
            if not api_key:
                raise RuntimeError("No Gemini API key configured. Open Settings to add one.")

            duration = probe_video_duration(video_path)
            size_mb = round(video_path.stat().st_size / (1024 * 1024), 1)
            set_job(job_id, stage=f"Preparing video ({size_mb} MB)…")

            upload_path, created_tmp = maybe_compress_video(video_path, force_720p=fast_720p)
            if created_tmp:
                temp_compressed = upload_path

            video_info = upload_video_to_gemini(
                api_key,
                upload_path,
                original_name,
                progress_cb=lambda msg: set_job(job_id, stage=msg),
            )

            set_job(job_id, stage="Running Gemini 4 Agentic Video analysis…")
            gem = run_gemini_video_review(
                api_key=api_key,
                model=model,
                video_info=video_info,
                focus_prompt=focus_prompt,
                processing_mode=processing_mode,
                thinking_level=thinking_level,
                enable_search=enable_search,
                progress_cb=lambda msg: set_job(job_id, stage=msg),
            )

            parsed = parse_coach_json(gem["rawText"], Path(original_name).stem)

            # Extract crisp keyframes for up to 5 key moments using ffmpeg
            set_job(job_id, stage="Extracting keyframes at coaching timestamps…")
            review_id = uuid.uuid4().hex[:12]
            extracted = 0
            for idx, mom in enumerate(parsed["moments"]):
                if extracted >= 6:
                    break
                frame_name = f"{review_id}_{idx}.jpg"
                out_jpg = FRAMES_DIR / frame_name
                if extract_keyframe(video_path, mom["seconds"], out_jpg):
                    mom["frameFile"] = frame_name
                    extracted += 1

            review = {
                "id": review_id,
                "createdAt": time.strftime("%Y-%m-%d %H:%M"),
                "fileName": original_name,
                "game": detect_game_name(original_name, parsed.get("title", "")),
                "videoPath": str(video_path),
                "durationSeconds": round(duration, 1),
                "sizeMb": size_mb,
                "source": source,
                "focusPrompt": focus_prompt,
                "model": gem["model"],
                "processingMode": processing_mode,
                "usedAgentic": gem["usedAgentic"],
                "interactionId": gem["interactionId"],
                "followUps": [],
                **parsed,
            }
            upsert_review(review)

            discord_note = ""
            if auto_discord_channel in ("primary", "solo"):
                wh = env.get("DISCORD_WEBHOOK_SOLO", "") if auto_discord_channel == "solo" else env.get("DISCORD_WEBHOOK_URL", "")
                if wh:
                    set_job(job_id, stage="Auto-posting breakdown to Discord…")
                    ok, msg = post_review_to_discord_sync(wh, review, player_name=env.get("PLAYER_NAME", ""))
                    discord_note = msg if ok else f"Discord error: {msg}"

            set_job(
                job_id,
                status="completed",
                stage="Done!",
                reviewId=review_id,
                review=review,
                discordNote=discord_note,
            )
        except Exception as exc:
            set_job(job_id, status="failed", stage="Failed", error=str(exc))
        finally:
            if temp_compressed and temp_compressed.exists():
                try:
                    temp_compressed.unlink()
                except OSError:
                    pass

    threading.Thread(target=worker, daemon=True).start()
    return job_id


class FolderWatcher:
    """Watches an Xbox OneDrive / OBS clips folder and auto-reviews new clips."""

    def __init__(self) -> None:
        self.enabled = False
        self.auto_discord_channel = "solo"
        self.model = "gemini-4-hydrogen"
        self.thinking = "high"
        self.seen_files: Set[str] = set()
        self.last_folder = ""
        self._stop = False
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def configure(self, enabled: bool, channel: str, model: str, thinking: str = "high") -> None:
        self.enabled = enabled
        self.auto_discord_channel = channel
        self.model = model
        self.thinking = thinking or "high"
        env = load_env_file()
        folder = os.path.expanduser(env.get("WATCH_FOLDER", "").strip())
        if folder and folder != self.last_folder:
            self.last_folder = folder
            self._snapshot_existing(folder)

    def _snapshot_existing(self, folder: str) -> None:
        self.seen_files.clear()
        p = Path(folder)
        if p.is_dir():
            for child in p.iterdir():
                if child.is_file() and child.suffix.lower() in VIDEO_EXTENSIONS:
                    self.seen_files.add(str(child.resolve()))

    def _loop(self) -> None:
        while not self._stop:
            time.sleep(4)
            if not self.enabled:
                continue
            env = load_env_file()
            folder = os.path.expanduser(env.get("WATCH_FOLDER", "").strip())
            if not folder:
                continue
            p = Path(folder)
            if not p.is_dir():
                continue
            if folder != self.last_folder:
                self.last_folder = folder
                self._snapshot_existing(folder)
                continue

            for child in p.iterdir():
                if not child.is_file() or child.suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                key = str(child.resolve())
                if key in self.seen_files:
                    continue
                # Wait until OneDrive/OBS finishes writing the file
                try:
                    s1 = child.stat().st_size
                    time.sleep(2.5)
                    s2 = child.stat().st_size
                    if s2 == 0 or s1 != s2:
                        continue
                except OSError:
                    continue

                self.seen_files.add(key)
                print(f"[watcher] New clip detected: {child.name}", flush=True)
                start_analysis_job(
                    video_path=child,
                    original_name=child.name,
                    focus_prompt="Auto-captured gameplay clip — break down the fight, positioning, and key mistakes/highlights.",
                    model=self.model,
                    processing_mode="agentic",
                    thinking_level=self.thinking,
                    enable_search=True,
                    fast_720p=False,
                    auto_discord_channel=self.auto_discord_channel,
                    source="watched_folder",
                )


# ---------------------------------------------------------------------------
# Async HTTP Server (with Range Streaming for instant <video> seeking)
# ---------------------------------------------------------------------------

def http_response(
    status: int,
    reason: str,
    body: bytes,
    content_type: str = "application/octet-stream",
    extra_headers: Optional[List[str]] = None,
) -> bytes:
    headers = [
        f"HTTP/1.1 {status} {reason}",
        f"Content-Type: {content_type}",
        f"Content-Length: {len(body)}",
        "Cache-Control: no-store",
    ]
    if extra_headers:
        headers.extend(extra_headers)
    headers.extend(["Connection: close", "", ""])
    return "\r\n".join(headers).encode("utf-8") + body


def json_response(status: int, payload: Dict[str, Any]) -> bytes:
    reasons = {200: "OK", 400: "Bad Request", 404: "Not Found", 500: "Internal Server Error"}
    data = json.dumps(payload).encode("utf-8")
    return http_response(status, reasons.get(status, "OK"), data, "application/json; charset=utf-8")


class MarathonCoachServer:
    def __init__(self, watcher: FolderWatcher) -> None:
        self.watcher = watcher

    async def handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw_head = await reader.readuntil(b"\r\n\r\n")
        except Exception:
            writer.close()
            return

        head_text = raw_head.decode("utf-8", errors="ignore")
        lines = head_text.split("\r\n")
        if not lines or " " not in lines[0]:
            writer.close()
            return

        parts = lines[0].split(" ")
        method = parts[0].upper()
        full_url = parts[1]
        parsed_url = urllib.parse.urlsplit(full_url)
        raw_path = parsed_url.path
        query = urllib.parse.parse_qs(parsed_url.query)

        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        # Stream large raw binary video uploads directly to disk
        if raw_path == "/api/upload" and method == "POST":
            await self._handle_video_upload(reader, writer, headers, query)
            return

        # Stream local video with HTTP Range support for smooth seeking
        if raw_path.startswith("/api/video/") and method == "GET":
            review_id = raw_path.split("/api/video/", 1)[1]
            await self._serve_video_range(writer, review_id, headers)
            return

        content_length = int(headers.get("content-length", "0") or "0")
        body = b""
        if content_length > 0:
            try:
                body = await reader.readexactly(content_length)
            except Exception:
                writer.close()
                return

        resp = await self._route_http(method, raw_path, query, body)
        writer.write(resp)
        await writer.drain()
        writer.close()

    async def _handle_video_upload(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: Dict[str, str],
        query: Dict[str, List[str]],
    ) -> None:
        content_length = int(headers.get("content-length", "0") or "0")
        if content_length <= 0:
            writer.write(json_response(400, {"ok": False, "error": "Empty video upload."}))
            await writer.drain()
            writer.close()
            return

        orig_name = urllib.parse.unquote((query.get("filename") or ["clip.mp4"])[0])
        safe_ext = Path(orig_name).suffix.lower()
        if safe_ext not in VIDEO_EXTENSIONS:
            safe_ext = ".mp4"
        dest = UPLOADS_DIR / f"{uuid.uuid4().hex[:10]}_{re.sub(r'[^a-zA-Z0-9._-]', '_', Path(orig_name).stem)}{safe_ext}"

        remaining = content_length
        try:
            with open(dest, "wb") as fh:
                while remaining > 0:
                    chunk = await reader.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    remaining -= len(chunk)
        except Exception as exc:
            writer.write(json_response(500, {"ok": False, "error": f"Upload failed: {exc}"}))
            await writer.drain()
            writer.close()
            return

        job_id = start_analysis_job(
            video_path=dest,
            original_name=orig_name,
            focus_prompt=urllib.parse.unquote((query.get("focus") or [""])[0]),
            model=(query.get("model") or ["gemini-4-hydrogen"])[0],
            processing_mode=(query.get("processing") or ["agentic"])[0],
            thinking_level=(query.get("thinking") or ["high"])[0],
            enable_search=(query.get("search") or ["true"])[0].lower() != "false",
            fast_720p=(query.get("fast720p") or ["false"])[0].lower() == "true",
            auto_discord_channel=(query.get("discordChannel") or ["off"])[0],
            source="upload",
        )
        writer.write(json_response(200, {"ok": True, "jobId": job_id}))
        await writer.drain()
        writer.close()

    async def _serve_video_range(
        self,
        writer: asyncio.StreamWriter,
        review_id: str,
        headers: Dict[str, str],
    ) -> None:
        review = next((r for r in load_reviews() if r.get("id") == review_id), None)
        if not review or not review.get("videoPath") or not Path(review["videoPath"]).is_file():
            writer.write(http_response(404, "Not Found", b"Video not found", "text/plain"))
            await writer.drain()
            writer.close()
            return

        vpath = Path(review["videoPath"])
        file_size = vpath.stat().st_size
        ctype = mimetypes.guess_type(str(vpath))[0] or "video/mp4"
        range_hdr = headers.get("range")

        start = 0
        end = file_size - 1
        status = 200
        reason = "OK"

        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr.split("=", 1)[1].split(",", 1)[0].strip()
            a, b = spec.split("-", 1)
            if a:
                start = int(a)
            if b:
                end = min(int(b), file_size - 1)
            status = 206
            reason = "Partial Content"

        length = max(0, end - start + 1)
        hdrs = [
            f"HTTP/1.1 {status} {reason}",
            f"Content-Type: {ctype}",
            "Accept-Ranges: bytes",
            f"Content-Length: {length}",
        ]
        if status == 206:
            hdrs.append(f"Content-Range: bytes {start}-{end}/{file_size}")
        hdrs.extend(["Connection: close", "", ""])

        try:
            writer.write("\r\n".join(hdrs).encode("utf-8"))
            await writer.drain()
            with open(vpath, "rb") as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(512 * 1024, left))
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
                    left -= len(chunk)
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _route_http(
        self, method: str, path: str, query: Dict[str, List[str]], body: bytes
    ) -> bytes:
        if path == "/api/config" and method == "GET":
            env = load_env_file()
            w1 = env.get("DISCORD_WEBHOOK_URL", "")
            w2 = env.get("DISCORD_WEBHOOK_SOLO", "")
            return json_response(
                200,
                {
                    "hasApiKey": bool(env.get("GEMINI_API_KEY")),
                    "playerName": env.get("PLAYER_NAME", ""),
                    "watchFolder": env.get("WATCH_FOLDER", ""),
                    "watcherEnabled": self.watcher.enabled,
                    "ffmpegAvailable": bool(FFMPEG_BIN),
                    "discordChannels": {
                        "primary": {
                            "label": env.get("DISCORD_LABEL_1") or "Brothers",
                            "configured": bool(w1),
                            "masked": (w1[:42] + "...") if len(w1) > 45 else w1,
                        },
                        "solo": {
                            "label": env.get("DISCORD_LABEL_2") or "Solo",
                            "configured": bool(w2),
                            "masked": (w2[:42] + "...") if len(w2) > 45 else w2,
                        },
                    },
                },
            )

        if path == "/api/config" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            updates: Dict[str, str] = {}
            if payload.get("apiKey"):
                updates["GEMINI_API_KEY"] = str(payload["apiKey"])
            if payload.get("discordWebhookUrl") and str(payload["discordWebhookUrl"]).strip():
                updates["DISCORD_WEBHOOK_URL"] = str(payload["discordWebhookUrl"])
            if payload.get("discordWebhookSolo") and str(payload["discordWebhookSolo"]).strip():
                updates["DISCORD_WEBHOOK_SOLO"] = str(payload["discordWebhookSolo"])
            if "discordLabel1" in payload and str(payload["discordLabel1"] or "").strip():
                updates["DISCORD_LABEL_1"] = str(payload["discordLabel1"])
            if "discordLabel2" in payload and str(payload["discordLabel2"] or "").strip():
                updates["DISCORD_LABEL_2"] = str(payload["discordLabel2"])
            if "watchFolder" in payload:
                updates["WATCH_FOLDER"] = str(payload["watchFolder"] or "")
            if "playerName" in payload:
                updates["PLAYER_NAME"] = str(payload["playerName"] or "")
            if payload.get("model"):
                updates["DEFAULT_MODEL"] = str(payload["model"])
            if payload.get("thinking"):
                updates["DEFAULT_THINKING"] = str(payload["thinking"])
            env = save_env_values(updates)
            w1 = env.get("DISCORD_WEBHOOK_URL", "")
            w2 = env.get("DISCORD_WEBHOOK_SOLO", "")
            return json_response(
                200,
                {
                    "ok": True,
                    "hasApiKey": bool(env.get("GEMINI_API_KEY")),
                    "playerName": env.get("PLAYER_NAME", ""),
                    "watchFolder": env.get("WATCH_FOLDER", ""),
                    "discordChannels": {
                        "primary": {
                            "label": env.get("DISCORD_LABEL_1") or "Brothers",
                            "configured": bool(w1),
                            "masked": (w1[:42] + "...") if len(w1) > 45 else w1,
                        },
                        "solo": {
                            "label": env.get("DISCORD_LABEL_2") or "Solo",
                            "configured": bool(w2),
                            "masked": (w2[:42] + "...") if len(w2) > 45 else w2,
                        },
                    },
                },
            )

        if path == "/api/watcher" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            enabled = bool(payload.get("enabled", False))
            channel = str(payload.get("discordChannel") or "solo")
            model = str(payload.get("model") or "gemini-4-hydrogen")
            thinking = str(payload.get("thinking") or "high")
            self.watcher.configure(
                enabled=enabled,
                channel=channel,
                model=model,
                thinking=thinking,
            )
            save_env_values({
                "AUTO_WATCH": "true" if enabled else "false",
                "AUTO_WATCH_DISCORD": channel,
            })
            return json_response(200, {"ok": True, "enabled": self.watcher.enabled})

        if path == "/api/analyze-local" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            raw_p = os.path.expanduser(str(payload.get("path") or "").strip().strip("'\""))
            vpath = Path(raw_p)
            if not vpath.is_file():
                return json_response(400, {"ok": False, "error": f"File not found: {raw_p}"})
            job_id = start_analysis_job(
                video_path=vpath,
                original_name=vpath.name,
                focus_prompt=str(payload.get("focus") or ""),
                model=str(payload.get("model") or "gemini-4-hydrogen"),
                processing_mode=str(payload.get("processing") or "agentic"),
                thinking_level=str(payload.get("thinking") or "high"),
                enable_search=bool(payload.get("search", True)),
                fast_720p=bool(payload.get("fast720p", False)),
                auto_discord_channel=str(payload.get("discordChannel") or "off"),
                source="local_path",
            )
            return json_response(200, {"ok": True, "jobId": job_id})

        if path == "/api/jobs" and method == "GET":
            with jobs_lock:
                items = sorted(jobs.values(), key=lambda j: j.get("createdAt", 0), reverse=True)[:10]
            return json_response(200, {"jobs": items})

        if path.startswith("/api/jobs/") and method == "GET":
            jid = path.split("/api/jobs/", 1)[1]
            with jobs_lock:
                job = jobs.get(jid)
            if not job:
                return json_response(404, {"ok": False, "error": "Job not found"})
            return json_response(200, {"ok": True, "job": job})

        if path == "/api/reviews" and method == "GET":
            enriched = [enrich_review(r) for r in load_reviews()]
            games = sorted({str(r.get("game") or "Other FPS") for r in enriched})
            return json_response(
                200,
                {"reviews": enriched, "habits": compute_habit_summary(), "games": games},
            )

        if path == "/api/coach-briefing" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            game_filter = str(payload.get("game") or "all")
            limit = max(2, min(25, int(payload.get("limit") or 10)))
            enriched = [enrich_review(r) for r in load_reviews()]
            if game_filter != "all":
                enriched = [r for r in enriched if r.get("game") == game_filter]
            subset = enriched[:limit]
            env = load_env_file()
            loop = asyncio.get_running_loop()
            res = await loop.run_in_executor(
                None,
                run_coach_briefing_sync,
                env.get("GEMINI_API_KEY", ""),
                str(payload.get("model") or env.get("DEFAULT_MODEL") or "gemini-4-hydrogen"),
                subset,
                game_filter,
            )
            return json_response(200 if res.get("ok") else 400, res)

        if path.startswith("/api/reviews/") and method == "DELETE":
            rid = path.split("/api/reviews/", 1)[1]
            reviews = [r for r in load_reviews() if r.get("id") != rid]
            save_reviews(reviews)
            return json_response(200, {"ok": True})

        if path == "/api/followup" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            review_id = str(payload.get("reviewId") or "")
            question = str(payload.get("question") or "").strip()
            if not question:
                return json_response(400, {"ok": False, "error": "Question is required."})
            reviews = load_reviews()
            review = next((r for r in reviews if r.get("id") == review_id), None)
            if not review or not review.get("interactionId"):
                return json_response(404, {"ok": False, "error": "Review session not found."})

            env = load_env_file()
            loop = asyncio.get_running_loop()
            res = await loop.run_in_executor(
                None,
                run_gemini_followup,
                env.get("GEMINI_API_KEY", ""),
                str(payload.get("model") or review.get("model") or "gemini-4-hydrogen"),
                review["interactionId"],
                question,
                True,
            )
            if res.get("ok"):
                review["interactionId"] = res["interactionId"]
                review.setdefault("followUps", []).append({"q": question, "a": res["answer"]})
                upsert_review(review)
            return json_response(200 if res.get("ok") else 400, res)

        if path == "/api/discord/post" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            review_id = str(payload.get("reviewId") or "")
            channel = str(payload.get("channel") or "primary")
            image_b64 = payload.get("imageBase64")
            review = next((r for r in load_reviews() if r.get("id") == review_id), None)
            if not review:
                return json_response(404, {"ok": False, "error": "Review not found."})

            env = load_env_file()
            wh = env.get("DISCORD_WEBHOOK_SOLO", "") if channel == "solo" else env.get("DISCORD_WEBHOOK_URL", "")
            loop = asyncio.get_running_loop()
            ok, msg = await loop.run_in_executor(
                None,
                post_review_to_discord_sync,
                wh,
                review,
                env.get("PLAYER_NAME", ""),
                image_b64,
            )
            return json_response(200 if ok else 400, {"ok": ok, "message": msg})

        if path.startswith("/api/frames/") and method == "GET":
            fname = Path(path.split("/api/frames/", 1)[1]).name
            target = (FRAMES_DIR / fname).resolve()
            if not str(target).startswith(str(FRAMES_DIR.resolve())) or not target.is_file():
                return http_response(404, "Not Found", b"Not Found", "text/plain")
            return http_response(200, "OK", target.read_bytes(), "image/jpeg")

        if method != "GET":
            return json_response(404, {"error": "Not found"})

        rel = "index.html" if path == "/" else path.lstrip("/")
        target = (PUBLIC_DIR / rel).resolve()
        if not str(target).startswith(str(PUBLIC_DIR.resolve())) or not target.is_file():
            return http_response(404, "Not Found", b"Not Found", "text/plain")

        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        return http_response(200, "OK", target.read_bytes(), ctype or "application/octet-stream")


async def main() -> None:
    env = load_env_file()
    port = int(env.get("PORT") or "8766")

    watcher = FolderWatcher()
    watch_folder = os.path.expanduser(env.get("WATCH_FOLDER", "").strip())
    auto_watch_enabled = env.get("AUTO_WATCH", "true").strip().lower() != "false"
    if watch_folder and Path(watch_folder).is_dir() and auto_watch_enabled:
        watcher.configure(
            enabled=True,
            channel=env.get("AUTO_WATCH_DISCORD") or "solo",
            model=env.get("DEFAULT_MODEL") or "gemini-4-hydrogen",
            thinking=env.get("DEFAULT_THINKING") or "high",
        )

    app = MarathonCoachServer(watcher)
    server = await asyncio.start_server(app.handle_client, "127.0.0.1", port)

    print(f"\n  FPS AI Coach running at:            http://127.0.0.1:{port}")
    print(f"  ffmpeg keyframes & compression:     {'ready (' + FFMPEG_BIN + ')' if FFMPEG_BIN else 'not found'}")
    if watcher.enabled:
        print(f"  Auto-Watch OneDrive folder:         active ({len(watcher.seen_files)} existing clips skipped)")
    else:
        print("  Auto-Watch OneDrive folder:         off")
    print("  Press Ctrl+C to stop.\n", flush=True)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    finally:
        server.close()
        await server.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
