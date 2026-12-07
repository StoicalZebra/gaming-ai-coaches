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
DRILL_STATE_FILE = DATA_DIR / "drill_state.json"
COACH_CHAT_FILE = DATA_DIR / "coach_chat.json"
ENV_PATH = ROOT_DIR / ".env"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
FRAMES_DIR.mkdir(parents=True, exist_ok=True)

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"
DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
FILES_UPLOAD_URL = "https://generativelanguage.googleapis.com/upload/v1beta/files"
FILES_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

FPS_RUBRIC_QUESTIONS: Dict[str, Dict[str, Any]] = {
    "overall": {
        "type": "score",
        "instructions": "Rate the player's overall tactical FPS execution in this gameplay clip.",
        "criteria": [
            "0 - Severe errors: died unnecessarily from major positioning, awareness, or loadout mistakes with little positive play.",
            "1 - Below average: multiple avoidable positioning, healing, or peek mistakes outweighed positive moments.",
            "2 - Solid / average: mixed execution with clear good plays alongside 1-2 costly avoidable mistakes.",
            "3 - Strong: disciplined positioning, good aim/peeks, and smart fight management with only minor flaws.",
            "4 - Elite: textbook cover, crisp aim/peeks, clean resets, and dominant decision-making throughout.",
        ],
    },
    "positioning": {
        "type": "score",
        "instructions": "Rate the player's positioning, cover discipline, high-ground usage, and line-of-sight control.",
        "criteria": [
            "0 - Constantly exposed in open ground or bad angles without using nearby cover.",
            "1 - Frequently overextended or stayed stationary in poor cover while taking avoidable damage.",
            "2 - Used cover inconsistently; broke line of sight at times but took risky exposed positions.",
            "3 - Consistently played around hard cover, off-angles, or high ground with minor slips.",
            "4 - Textbook cover discipline, strong rotations, and superior positioning throughout.",
        ],
    },
    "aim_peeks": {
        "type": "score",
        "instructions": "Rate the player's crosshair placement, peek timing, target tracking, and combat commitment.",
        "criteria": [
            "0 - Poor aim/tracking, wide dry-peeks, or fighting unarmed/unprepared.",
            "1 - Shaky tracking or repeated wide peeks that surrendered first-shot advantage.",
            "2 - Serviceable aim and peeks with a mix of solid hits and sloppy engagements.",
            "3 - Clean tracking, smart peek timing, and decisive commitment in duels.",
            "4 - Crisp crosshair placement, tight peeks, and clinical target tracking.",
        ],
    },
    "shields_reloads": {
        "type": "score",
        "instructions": "Rate the player's shield/health healing, armor-swap discipline, and weapon reload timing.",
        "criteria": [
            "0 - Ignored critical health/shields or empty mags while re-peeking or looting in danger.",
            "1 - Delayed heals/reloads or skipped obvious armor swaps, leaving themselves vulnerable.",
            "2 - Reset shields/ammo at times, but had at least one risky unhealed or half-empty moment.",
            "3 - Good reset discipline; healed and reloaded behind cover before most re-engagements.",
            "4 - Flawless shield/health management, instant swaps, and clean reload timing.",
        ],
    },
    "game_sense": {
        "type": "score",
        "instructions": "Rate the player's situational awareness: flanks, third parties, ring/objective timing, and knowing when to disengage.",
        "criteria": [
            "0 - Tunnel-visioned; walked into traps, ring damage, or obvious flanks with no reaction.",
            "1 - Slow to read threats, third parties, or objective/ring pressure.",
            "2 - Basic awareness; reacted to immediate threats but missed secondary cues or greedily overstayed.",
            "3 - Good threat reading, timely disengages, and solid objective/ring awareness.",
            "4 - Exceptional foresight, proactive rotations, and crisp disengage/commit judgment.",
        ],
    },
}

FPS_OUTCOME_AND_CONTEXT_QUESTIONS: Dict[str, Dict[str, Any]] = {
    "clip_outcome": {
        "type": "choice",
        "instructions": "What was the primary outcome of the main fight or moment in this FPS clip?",
        "criteria": {
            "bad_drop_unarmed": "Landed contested/unarmed or died before having a real playable fight.",
            "lost_fight": "Player was eliminated or clearly lost the primary engagement.",
            "survived_reset": "Player disengaged, survived, or reset without winning a decisive fight.",
            "win_or_clutch": "Player won the primary engagement, clutched a fight, or secured an elimination/victory.",
        },
    },
    "fight_context": {
        "type": "choice",
        "instructions": "What was the tactical context of the main engagement?",
        "criteria": {
            "ambushed": "Player was caught by surprise or shot first from an unseen angle.",
            "fair_1v1": "Roughly even fight or standard squad skirmish with playable cover/weapons.",
            "outnumbered": "Player fought 1v2, 1v3, or at a clear numeric/gear disadvantage.",
            "third_partied": "Another team or ring/zone pressure intervened during or right after a fight.",
        },
    },
}

FPS_MISTAKE_DETECTOR_QUESTIONS: Dict[str, Dict[str, Any]] = {
    "err_exposed_in_open": {
        "type": "noul",
        "instructions": "Did the player take avoidable damage by fighting or standing exposed in open ground instead of using nearby hard cover?",
        "criteria": {
            "true_description": "Player stayed in open ground, open water, or away from cover while taking fire.",
            "false_description": "Player consistently played near hard cover or broke line of sight promptly.",
        },
    },
    "err_late_heal_or_swap": {
        "type": "noul",
        "instructions": "Did the player delay healing/shields or skip an obvious armor swap while low on health/shields?",
        "criteria": {
            "true_description": "Player re-peeked, pushed, or looted at low HP/shields instead of healing or swapping first.",
            "false_description": "Player healed/swapped cleanly behind cover or was already healthy.",
        },
    },
    "err_wide_dry_peek": {
        "type": "noul",
        "instructions": "Did the player make an overly wide peek or repeatedly dry-peek a held enemy angle?",
        "criteria": {
            "true_description": "Player swung wide into enemy crosshairs or re-peeked a pre-aimed angle predictably.",
            "false_description": "Player used tight peeks, off-angles, utility, or did not make a bad wide peek.",
        },
    },
    "err_reloaded_exposed": {
        "type": "noul",
        "instructions": "Did the player reload in the open or re-engage with a nearly empty magazine when they had time to reload safely?",
        "criteria": {
            "true_description": "Player got caught reloading out of cover or entered a duel with a half-empty mag unnecessarily.",
            "false_description": "Player managed reloads behind cover or ammo was not an issue.",
        },
    },
    "err_greed_looting": {
        "type": "noul",
        "instructions": "Did the player overstay in a loot menu/deathbox/container while vulnerable to enemies or while unhealed?",
        "criteria": {
            "true_description": "Player spent risky time looting while low HP or exposed to threats.",
            "false_description": "Player looted safely/quickly or no risky looting occurred.",
        },
    },
    "err_missed_flank_ring": {
        "type": "noul",
        "instructions": "Did the player get caught off-guard by a flank, third party, or avoidable ring/zone damage?",
        "criteria": {
            "true_description": "Player showed tunnel vision and took avoidable damage from a flank, third party, or closing zone.",
            "false_description": "Player tracked threats and zone positioning well.",
        },
    },
}

DRILL_PRESETS: Dict[str, Dict[str, str]] = {
    "positioning": {
        "pillar": "positioning",
        "label": "Positioning & Cover",
        "cue": "Always play within one stride of hard cover and break line of sight the instant your shields crack.",
    },
    "shields_reloads": {
        "pillar": "shields_reloads",
        "label": "Shields & Reloads",
        "cue": "Heal, armor-swap, and reload behind hard cover before re-peeking or looting.",
    },
    "aim_peeks": {
        "pillar": "aim_peeks",
        "label": "Aim & Peeks",
        "cue": "Keep crosshair at head/chest height and avoid wide dry-peeking held angles without cover or utility.",
    },
    "game_sense": {
        "pillar": "game_sense",
        "label": "Game Sense",
        "cue": "Check flanks, third-party audio, and ring/zone edges before committing or looting.",
    },
}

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


def rubric_raw_to_100(raw_0_to_4: float) -> float:
    """Maps calibrated 0.0-4.0 expected rubric score onto an intuitive 45-99 scale."""
    x = max(0.0, min(4.0, float(raw_0_to_4)))
    anchors = [(0.0, 45.0), (1.0, 63.0), (2.0, 77.0), (3.0, 89.0), (4.0, 99.0)]
    for i in range(len(anchors) - 1):
        x0, y0 = anchors[i]
        x1, y1 = anchors[i + 1]
        if x <= x1:
            t = (x - x0) / (x1 - x0)
            return round(y0 + t * (y1 - y0), 1)
    return 99.0


def score100_to_grade(score_100: float) -> str:
    s = float(score_100)
    if s >= 96:
        return "A+"
    if s >= 92:
        return "A"
    if s >= 88:
        return "A-"
    if s >= 84:
        return "B+"
    if s >= 80:
        return "B"
    if s >= 76:
        return "B-"
    if s >= 72:
        return "C+"
    if s >= 68:
        return "C"
    if s >= 63:
        return "C-"
    if s >= 58:
        return "D+"
    if s >= 53:
        return "D"
    if s >= 48:
        return "D-"
    return "F"


def grade_score_to_approx_100(grade_score: Optional[int]) -> Optional[float]:
    if grade_score is None:
        return None
    table = [45.0, 50.0, 55.0, 60.0, 65.0, 70.0, 74.0, 78.0, 82.0, 86.0, 90.0, 94.0, 98.0]
    idx = max(0, min(len(table) - 1, int(grade_score)))
    return table[idx]


def extract_recorded_at(file_name: str = "", video_path: str = "", fallback_created_at: str = "") -> str:
    """
    Extracts true gameplay capture timestamp (YYYY-MM-DD HH:MM) from Xbox/OBS filenames
    (e.g. 'Apex Legends-2026_08_25-18-23-26.mp4'), falling back to file mtime, then createdAt.
    """
    m = re.search(r"(20\d{2})[_-](\d{2})[_-](\d{2})[T _-](\d{2})[_-](\d{2})", file_name or "")
    if m:
        y, mo, d, hh, mm = (int(m.group(i)) for i in range(1, 6))
        if 2015 <= y <= 2035 and 1 <= mo <= 12 and 1 <= d <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{y:04d}-{mo:02d}-{d:02d} {hh:02d}:{mm:02d}"
    if video_path:
        try:
            p = Path(video_path)
            if p.is_file():
                st = p.stat()
                return time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
        except OSError:
            pass
    return fallback_created_at or time.strftime("%Y-%m-%d %H:%M")


def load_drill_state() -> Dict[str, Any]:
    if not DRILL_STATE_FILE.exists():
        return {"mode": "auto", "pillar": "", "customCue": ""}
    try:
        data = json.loads(DRILL_STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "mode": str(data.get("mode") or "auto"),
                "pillar": str(data.get("pillar") or ""),
                "customCue": str(data.get("customCue") or "").strip(),
            }
    except Exception:
        pass
    return {"mode": "auto", "pillar": "", "customCue": ""}


def save_drill_state(mode: str = "auto", pillar: str = "", custom_cue: str = "") -> Dict[str, Any]:
    state = {
        "mode": mode if mode in ("auto", "preset", "custom") else "auto",
        "pillar": pillar if pillar in DRILL_PRESETS else "",
        "customCue": custom_cue.strip()[:220],
    }
    try:
        DRILL_STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass
    return state


def get_active_drill(enriched_reviews: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolves the active coaching drill (auto = lowest calibrated pillar, or user preset/custom) + progress."""
    cfg = load_drill_state()
    pillar_avgs: List[Tuple[str, float]] = []
    recent_cal = [r for r in enriched_reviews[:10] if isinstance(r.get("rubric"), dict) and isinstance(r["rubric"].get("pillars"), dict)]
    for pk in ("positioning", "shields_reloads", "aim_peeks", "game_sense"):
        vals = [float(r["rubric"]["pillars"][pk]) for r in recent_cal if isinstance(r["rubric"]["pillars"].get(pk), (int, float))]
        if vals:
            pillar_avgs.append((pk, sum(vals) / len(vals)))
    pillar_avgs.sort(key=lambda x: x[1])

    mode = cfg["mode"]
    if mode == "custom" and cfg["customCue"]:
        drill = {
            "id": f"custom:{cfg['customCue'][:40].lower()}",
            "mode": "custom",
            "pillar": "custom",
            "label": "Custom Drill",
            "cue": cfg["customCue"],
        }
    elif mode == "preset" and cfg["pillar"] in DRILL_PRESETS:
        p = DRILL_PRESETS[cfg["pillar"]]
        drill = {"id": f"preset:{p['pillar']}", "mode": "preset", **p}
    else:
        chosen_pillar = pillar_avgs[0][0] if pillar_avgs else "positioning"
        p = DRILL_PRESETS[chosen_pillar]
        drill = {"id": f"preset:{p['pillar']}", "mode": "auto", **p}

    # Suggest next weakest pillar for graduation rotation
    next_pillar = next((pk for pk, _ in pillar_avgs if pk != drill["pillar"]), "shields_reloads" if drill["pillar"] == "positioning" else "positioning")
    drill["nextPillar"] = next_pillar
    drill["nextPillarLabel"] = DRILL_PRESETS[next_pillar]["label"]

    # Compute drill pass rate across recent clips evaluated against this drill (or same pillar)
    applicable = 0
    passed = 0
    for r in enriched_reviews[:15]:
        de = r.get("drillEval") or (r.get("rubric") or {}).get("drill")
        if not isinstance(de, dict):
            continue
        same_drill = (de.get("drillId") == drill["id"]) or (de.get("pillar") and de.get("pillar") == drill["pillar"])
        if not same_drill:
            continue
        status = de.get("status")
        if status in ("passed", "missed"):
            applicable += 1
            if status == "passed":
                passed += 1
        if applicable >= 5:
            break

    pass_rate = round(100.0 * passed / applicable, 0) if applicable > 0 else None
    drill["applicableCount"] = applicable
    drill["passedCount"] = passed
    drill["passRatePct"] = int(pass_rate) if pass_rate is not None else None
    drill["readyToGraduate"] = bool(applicable >= 5 and passed >= 4)
    return drill


def enrich_review(review: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(review)
    if not out.get("game"):
        out["game"] = detect_game_name(str(out.get("fileName") or ""), str(out.get("title") or ""))
    if not out.get("recordedAt"):
        out["recordedAt"] = extract_recorded_at(
            str(out.get("fileName") or ""),
            str(out.get("videoPath") or ""),
            str(out.get("createdAt") or ""),
        )
    out["gradeScore"] = grade_to_score(out.get("grade"))
    rubric = out.get("rubric")
    if isinstance(rubric, dict) and rubric.get("overall") is not None:
        out["calibratedScore"] = round(float(rubric["overall"]), 1)
        out["isCalibrated"] = True
        if rubric.get("outcome") and not out.get("outcome"):
            out["outcome"] = rubric["outcome"]
        if rubric.get("fightContext") and not out.get("fightContext"):
            out["fightContext"] = rubric["fightContext"]
        if rubric.get("mistakes") and not out.get("mistakes"):
            out["mistakes"] = rubric["mistakes"]
        if rubric.get("drill") and not out.get("drillEval"):
            out["drillEval"] = rubric["drill"]
    else:
        out["calibratedScore"] = grade_score_to_approx_100(out["gradeScore"])
        out["isCalibrated"] = False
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
    active_drill: Optional[Dict[str, Any]] = None,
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
    if active_drill and active_drill.get("cue"):
        user_text += (
            f"\nPlayer's current Active Focus Drill ({active_drill.get('label', 'Drill')}): "
            f"{active_drill['cue']} Explicitly note in your summary or moments whether the player executed this drill or slipped on it (if applicable)."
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


def run_calibrated_rubric_sync(
    api_key: str,
    video_info: Optional[Dict[str, Any]],
    coaching_data: Dict[str, Any],
    active_drill: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Runs a single deterministic prefill pass on gemini-decision-1 (0 output tokens)
    over the already-uploaded video URI + Gemini 4's factual observations to produce:
      - 5 calibrated 0-100 rubric scores (Overall + 4 skill pillars)
      - Clip outcome & fight context classification
      - 6 fixed calibrated binary mistake probabilities
      - Active Drill applicability & pass/miss check
    """
    if not api_key:
        return None
    input_blocks: List[Dict[str, Any]] = []
    if video_info and video_info.get("uri"):
        input_blocks.append({
            "type": "video",
            "uri": video_info["uri"],
            "mime_type": video_info.get("mime_type") or "video/mp4",
        })

    compact_obs = {
        "game": coaching_data.get("game") or "",
        "summary": coaching_data.get("summary") or "",
        "strengths": (coaching_data.get("strengths") or [])[:5],
        "top_fixes": (coaching_data.get("topFixes") or coaching_data.get("top_fixes") or [])[:5],
        "moments": [
            {
                "t": m.get("timestamp"),
                "cat": m.get("category"),
                "sev": m.get("severity"),
                "headline": m.get("headline"),
                "detail": m.get("detail"),
            }
            for m in (coaching_data.get("moments") or [])[:10]
        ],
    }
    input_blocks.append({
        "type": "text",
        "text": "\nCoaching observations:\n" + json.dumps(compact_obs),
    })

    questions: Dict[str, Any] = {}
    questions.update(FPS_RUBRIC_QUESTIONS)
    questions.update(FPS_OUTCOME_AND_CONTEXT_QUESTIONS)
    questions.update(FPS_MISTAKE_DETECTOR_QUESTIONS)
    if active_drill and active_drill.get("cue"):
        cue = active_drill["cue"]
        questions["drill_applicable"] = {
            "type": "noul",
            "instructions": f"Did a situation actually occur in this clip where this coaching drill applied? Drill: {cue}",
            "criteria": {
                "true_description": "The relevant combat/looting/cover situation arose in this clip.",
                "false_description": "That situation never came up in this clip.",
            },
        }
        questions["drill_passed"] = {
            "type": "noul",
            "instructions": f"Assuming the situation arose, did the player successfully execute this coaching drill? Drill: {cue}",
            "criteria": {
                "true_description": "The player followed the drill cleanly during the key moments.",
                "false_description": "The player violated or forgot the drill during a key moment.",
            },
        }

    body = {
        "model": "gemini-decision-1",
        "input": input_blocks,
        "questions": questions,
    }
    req = urllib.request.Request(
        DECISIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[rubric] gemini-decision-1 scoring skipped: {exc}", file=sys.stderr, flush=True)
        return None

    answers = data.get("answers") or {}
    if "overall" not in answers:
        return None

    raw_scores: Dict[str, float] = {}
    scores_100: Dict[str, float] = {}
    confidences: Dict[str, float] = {}
    for key in FPS_RUBRIC_QUESTIONS:
        ans = answers.get(key)
        if isinstance(ans, dict) and isinstance(ans.get("score"), (int, float)):
            raw_val = round(float(ans["score"]), 3)
            raw_scores[key] = raw_val
            scores_100[key] = rubric_raw_to_100(raw_val)
            confidences[key] = round(float(ans.get("confidence") or 0.0), 2)

    overall_100 = scores_100.get("overall")
    if overall_100 is None:
        return None

    outcome_ans = answers.get("clip_outcome") or {}
    context_ans = answers.get("fight_context") or {}
    outcome = str(outcome_ans.get("choice") or "")
    fight_context = str(context_ans.get("choice") or "")

    mistakes: Dict[str, float] = {}
    for mk in FPS_MISTAKE_DETECTOR_QUESTIONS:
        ans = answers.get(mk)
        if isinstance(ans, dict) and isinstance(ans.get("noul"), (int, float)):
            mistakes[mk] = round(float(ans["noul"]), 2)

    drill_eval = None
    if active_drill and active_drill.get("cue") and "drill_applicable" in answers and "drill_passed" in answers:
        p_app = float((answers.get("drill_applicable") or {}).get("noul") or 0.0)
        p_pass = float((answers.get("drill_passed") or {}).get("noul") or 0.0)
        if p_app < 0.55:
            d_status = "na"
        elif p_pass >= 0.58:
            d_status = "passed"
        else:
            d_status = "missed"
        drill_eval = {
            "drillId": active_drill.get("id", ""),
            "pillar": active_drill.get("pillar", ""),
            "label": active_drill.get("label", "Active Drill"),
            "cue": active_drill.get("cue", ""),
            "applicableProb": round(p_app, 2),
            "passedProb": round(p_pass, 2),
            "status": d_status,
        }

    return {
        "model": "gemini-decision-1",
        "overall": overall_100,
        "grade": score100_to_grade(overall_100),
        "pillars": {
            "positioning": scores_100.get("positioning"),
            "aim_peeks": scores_100.get("aim_peeks"),
            "shields_reloads": scores_100.get("shields_reloads"),
            "game_sense": scores_100.get("game_sense"),
        },
        "outcome": outcome,
        "fightContext": fight_context,
        "mistakes": mistakes,
        "drill": drill_eval,
        "raw": raw_scores,
        "confidences": confidences,
        "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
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
# Freeform FPS AI Coach Chat (Web UI + 2-Way Discord Router)
# ---------------------------------------------------------------------------

coach_chat_lock = threading.Lock()


def load_coach_chat() -> Dict[str, Any]:
    with coach_chat_lock:
        if COACH_CHAT_FILE.exists():
            try:
                data = json.loads(COACH_CHAT_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("interactionId", None)
                    data.setdefault("messages", [])
                    return data
            except Exception:
                pass
        return {"interactionId": None, "messages": []}


def save_coach_chat(state: Dict[str, Any]) -> None:
    with coach_chat_lock:
        msgs = state.get("messages") or []
        if len(msgs) > 40:
            state["messages"] = msgs[-40:]
        COACH_CHAT_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def reset_coach_chat() -> Dict[str, Any]:
    fresh = {"interactionId": None, "messages": []}
    save_coach_chat(fresh)
    return fresh


def build_fps_player_context(limit: int = 6) -> str:
    enriched = [enrich_review(r) for r in load_reviews()]
    enriched.sort(key=lambda r: str(r.get("recordedAt") or r.get("createdAt") or ""), reverse=True)
    if not enriched:
        return "No reviewed FPS clips yet."

    drill = get_active_drill(enriched)
    cal_runs = [r for r in enriched if isinstance(r.get("rubric"), dict) and r["rubric"].get("pillars")]
    lines: List[str] = []
    if drill:
        rate = f"{drill['passedCount']}/{drill['applicableCount']} ({drill['passRatePct']}%)" if drill.get("applicableCount") else "no evaluated runs yet"
        lines.append(f"ACTIVE DRILL: {drill.get('label')} — \"{drill.get('cue')}\" (pass rate: {rate})")

    if cal_runs:
        pillar_avgs: List[str] = []
        for k, lbl in (
            ("positioning", "Positioning & Cover"),
            ("aim_peeks", "Aim & Peeks"),
            ("shields_reloads", "Shields & Reloads"),
            ("game_sense", "Game Sense"),
        ):
            vals = [float(r["rubric"]["pillars"][k]) for r in cal_runs if r["rubric"]["pillars"].get(k) is not None]
            if vals:
                pillar_avgs.append(f"{lbl}: {sum(vals)/len(vals):.1f}/100")
        if pillar_avgs:
            lines.append("CALIBRATED SKILL PILLARS (" + str(len(cal_runs)) + " clips): " + " | ".join(pillar_avgs))

        mistake_hits: List[str] = []
        for k, lbl in (
            ("err_exposed_in_open", "Exposed in Open"),
            ("err_late_heal_or_swap", "Late Heal / Swap"),
            ("err_wide_dry_peek", "Wide / Dry Peek"),
            ("err_reloaded_exposed", "Reloaded Exposed"),
            ("err_greed_looting", "Greed Looting"),
            ("err_missed_flank_ring", "Flank / Ring Tunnel"),
        ):
            hits = sum(1 for r in cal_runs if float((r.get("mistakes") or {}).get(k) or 0) >= 0.6)
            if hits:
                mistake_hits.append(f"{lbl}: {round(100 * hits / len(cal_runs))}% ({hits}/{len(cal_runs)})")
        if mistake_hits:
            lines.append("RECURRING MISTAKE RATES: " + " | ".join(mistake_hits))

    lines.append("RECENT REVIEWED CLIPS (newest first):")
    for r in enriched[:limit]:
        dt = r.get("recordedAt") or r.get("createdAt") or ""
        score = r.get("calibratedScore")
        score_txt = f"{score:.1f}/100 ({r.get('grade', '?')})" if score is not None else str(r.get("grade", "?"))
        fixes = "; ".join((r.get("topFixes") or [])[:2])
        lines.append(
            f"- [{dt}] {r.get('game', 'FPS')} — \"{r.get('title', r.get('fileName', 'Clip'))}\" "
            f"| Score: {score_txt} | Outcome: {r.get('outcome') or 'unknown'} | Top fixes: {fixes or 'n/a'}"
        )
    return "\n".join(lines)


def run_fps_coach_chat_sync(
    api_key: str,
    model: str,
    question: str = "",
    audio_b64: Optional[str] = None,
    audio_mime: str = "audio/ogg",
    image_b64: Optional[str] = None,
    reply_context: str = "",
    author: str = "Player",
    source: str = "web",
    enable_search: bool = True,
) -> Dict[str, Any]:
    if not api_key:
        return {"ok": False, "error": "GEMINI_API_KEY is not configured in FPS AI Coach."}

    chat_state = load_coach_chat()
    prev_id = chat_state.get("interactionId")
    player_ctx = build_fps_player_context(limit=6)

    system_inst = (
        "You are FPS AI Coach — an elite, plain-English competitive FPS performance coach "
        "(Marathon, Apex Legends, Fortnite First-Person, Destiny 2, Call of Duty, Halo, THE FINALS). "
        "You have the player's live calibrated performance snapshot below. Ground your coaching in their "
        "actual skill pillars, recurring mistake rates, Active Drill, and recent clips whenever relevant. "
        "Explain any FPS terminology in plain English, be direct and encouraging, and keep answers concise "
        "(tight bullets or short paragraphs, easy to read in Discord or between matches). "
        "Use Google Search when asked about current game meta, weapons, controller settings, maps, or patch changes.\n\n"
        f"PLAYER SNAPSHOT:\n{player_ctx}"
    )

    content_parts: List[Dict[str, Any]] = []
    prompt_bits: List[str] = []
    if reply_context:
        prompt_bits.append(f"(Replying to FPS breakdown card: {reply_context})")
    if question:
        prompt_bits.append(question)
    elif audio_b64:
        prompt_bits.append(
            "Listen to the player's voice question and answer directly as their FPS AI Coach. "
            "Start with a one-line '> *Heard:* ...' only if helpful, or jump straight into the coaching."
        )
    elif image_b64:
        prompt_bits.append("Analyze this FPS screenshot (positioning, HUD, loadout, or settings) and coach the player.")

    if prompt_bits:
        content_parts.append({"type": "text", "text": "\n\n".join(prompt_bits)})

    if audio_b64:
        if "," in audio_b64 and audio_b64.startswith("data:"):
            audio_b64 = audio_b64.split(",", 1)[1]
        content_parts.append({"type": "audio", "data": audio_b64, "mime_type": audio_mime or "audio/ogg"})

    if image_b64:
        if "," in image_b64 and image_b64.startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        content_parts.append({"type": "image", "data": image_b64, "mime_type": "image/jpeg"})

    if not content_parts:
        return {"ok": False, "error": "Provide a question, voice note, or screenshot."}

    def _call(use_prev_id: Optional[str]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        body: Dict[str, Any] = {
            "model": model or "gemini-4-hydrogen",
            "system_instruction": system_inst,
            "input": [{"type": "user_input", "content": content_parts}],
            "generation_config": {"thinking_level": "low"},
        }
        if use_prev_id:
            body["previous_interaction_id"] = use_prev_id
        if enable_search:
            body["tools"] = [{"type": "google_search"}]

        req = urllib.request.Request(
            INTERACTIONS_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8")), None
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="ignore")
            return None, f"Gemini API HTTP {err.code}: {raw[:350]}"
        except Exception as exc:
            return None, f"FPS chat failed: {exc}"

    data, err_msg = _call(prev_id)
    if err_msg and prev_id and re.search(r"interaction|not found|404|403|expired", err_msg, re.I):
        data, err_msg = _call(None)
    if err_msg or not data:
        return {"ok": False, "error": err_msg or "No response from Gemini."}

    if data.get("status") == "failed":
        return {"ok": False, "error": f"Gemini interaction failed: {data.get('error') or 'unknown error'}"}

    answer_text, _ = extract_interaction_text(data)
    sources: List[Dict[str, str]] = []
    for out in data.get("outputs") or []:
        if not isinstance(out, dict):
            continue
        if out.get("type") == "google_search_result":
            for item in out.get("result") or []:
                if isinstance(item, dict) and item.get("url"):
                    sources.append({"title": str(item.get("title") or item["url"]), "url": str(item["url"])})

    new_id = data.get("id") or prev_id
    chat_state["interactionId"] = new_id
    chat_state.setdefault("messages", []).append({
        "ts": time.strftime("%Y-%m-%d %H:%M"),
        "source": source,
        "author": author,
        "q": question or ("🎤 Voice note" if audio_b64 else "🖼️ Screenshot"),
        "a": answer_text or "(No response)",
    })
    save_coach_chat(chat_state)

    return {
        "ok": True,
        "title": "🎯 FPS AI Coach",
        "answer": answer_text or "(No response)",
        "sources": sources[:3],
        "interactionId": new_id,
        "messages": chat_state["messages"][-20:],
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
    rubric = review.get("rubric") if isinstance(review.get("rubric"), dict) else None
    cal_str = f" (`{rubric['overall']:.1f}/100` calibrated)" if (rubric and rubric.get("overall") is not None) else ""
    if player_name:
        parts.append(f"**Player:** {player_name} · **Grade:** `{review.get('grade', '—')}`{cal_str}")
    else:
        parts.append(f"**Grade:** `{review.get('grade', '—')}`{cal_str}")

    if rubric and isinstance(rubric.get("pillars"), dict):
        p = rubric["pillars"]
        p_bits = []
        for lbl, k in (("Cover", "positioning"), ("Aim", "aim_peeks"), ("Shields", "shields_reloads"), ("Awareness", "game_sense")):
            if p.get(k) is not None:
                p_bits.append(f"{lbl} `{round(float(p[k]))}`")
        if p_bits:
            parts.append("**Rubric Pillars:** " + " · ".join(p_bits))

    de = review.get("drillEval") or (rubric.get("drill") if rubric else None)
    if isinstance(de, dict) and de.get("status"):
        st = de["status"]
        badge = "✅ PASSED" if st == "passed" else ("❌ MISSED" if st == "missed" else "➖ N/A")
        parts.append(f"**🎯 Active Drill ({de.get('label', 'Focus')}):** {badge}")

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

    footer_model = f"{review.get('model', 'Gemini 4')} + gemini-decision-1" if rubric else review.get("model", "Gemini 4")
    embed: Dict[str, Any] = {
        "title": f"🎯 {review.get('title', 'FPS VOD Review')}"[:256],
        "description": "\n\n".join(parts)[:4000],
        "color": 0xC8FF00,  # Acid-lime accent
        "footer": {"text": f"FPS AI Coach · {footer_model}"},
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

            active_drill = get_active_drill([enrich_review(r) for r in load_reviews()])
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
                active_drill=active_drill,
            )

            parsed = parse_coach_json(gem["rawText"], Path(original_name).stem)
            detected_game = detect_game_name(original_name, parsed.get("title", ""))

            # Calibrated 5-pillar rubric + outcome/context + mistake detectors + Active Drill pass
            set_job(job_id, stage="Calibrating rubric, mistakes & drill (gemini-decision-1)…")
            rubric = run_calibrated_rubric_sync(
                api_key=api_key,
                video_info=video_info,
                coaching_data={**parsed, "game": detected_game},
                active_drill=active_drill,
            )
            raw_llm_grade = parsed.get("grade")
            if rubric:
                parsed["grade"] = rubric["grade"]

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

            now_str = time.strftime("%Y-%m-%d %H:%M")
            review = {
                "id": review_id,
                "createdAt": now_str,
                "recordedAt": extract_recorded_at(original_name, str(video_path), now_str),
                "fileName": original_name,
                "game": detected_game,
                "videoPath": str(video_path),
                "durationSeconds": round(duration, 1),
                "sizeMb": size_mb,
                "source": source,
                "focusPrompt": focus_prompt,
                "model": gem["model"],
                "processingMode": processing_mode,
                "usedAgentic": gem["usedAgentic"],
                "interactionId": gem["interactionId"],
                "rawLlmGrade": raw_llm_grade,
                "rubric": rubric,
                "calibratedScore": rubric["overall"] if rubric else None,
                "outcome": rubric.get("outcome") if rubric else "",
                "fightContext": rubric.get("fightContext") if rubric else "",
                "mistakes": rubric.get("mistakes") if rubric else {},
                "drillEval": rubric.get("drill") if rubric else None,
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
            enriched.sort(key=lambda r: str(r.get("recordedAt") or r.get("createdAt") or ""), reverse=True)
            games = sorted({str(r.get("game") or "Other FPS") for r in enriched})
            active_drill = get_active_drill(enriched)
            return json_response(
                200,
                {
                    "reviews": enriched,
                    "habits": compute_habit_summary(),
                    "games": games,
                    "activeDrill": active_drill,
                    "drillPresets": list(DRILL_PRESETS.values()),
                },
            )

        if path == "/api/drill" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            mode = str(payload.get("mode") or "auto")
            pillar = str(payload.get("pillar") or "")
            custom_cue = str(payload.get("customCue") or "")
            save_drill_state(mode=mode, pillar=pillar, custom_cue=custom_cue)
            enriched = [enrich_review(r) for r in load_reviews()]
            enriched.sort(key=lambda r: str(r.get("recordedAt") or r.get("createdAt") or ""), reverse=True)
            return json_response(200, {"ok": True, "activeDrill": get_active_drill(enriched)})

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

        if path == "/api/chat" and method == "GET":
            chat_state = load_coach_chat()
            return json_response(200, {"ok": True, "messages": (chat_state.get("messages") or [])[-20:]})

        if path == "/api/chat/reset" and method == "POST":
            reset_coach_chat()
            return json_response(200, {"ok": True, "messages": []})

        if path == "/api/chat" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            question = str(payload.get("question") or "").strip()
            audio_b64 = payload.get("audioBase64")
            audio_mime = str(payload.get("audioMime") or "audio/ogg")
            image_b64 = payload.get("imageBase64")
            reply_context = str(payload.get("replyContext") or "").strip()
            author = str(payload.get("author") or "Player").strip()
            source = str(payload.get("source") or "web").strip()
            if not question and not audio_b64 and not image_b64:
                return json_response(400, {"ok": False, "error": "Question, audio, or image is required."})
            env = load_env_file()
            loop = asyncio.get_running_loop()
            res = await loop.run_in_executor(
                None,
                run_fps_coach_chat_sync,
                env.get("GEMINI_API_KEY", ""),
                str(payload.get("model") or env.get("DEFAULT_MODEL") or "gemini-4-hydrogen"),
                question,
                audio_b64,
                audio_mime,
                image_b64,
                reply_context,
                author,
                source,
                True,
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
