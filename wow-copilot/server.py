#!/usr/bin/env python3
"""
WoW AI Co-Pilot Local Server (Zero external Python dependencies)

Provides:
  - Static web app hosting (http://127.0.0.1:8765)
  - Native macOS silent screen capture (/api/capture via /usr/sbin/screencapture)
  - Gemini 4 Interactions API proxy (/api/ask) with voice+screenshot+Google Search
    and structured visual callout coordinates
  - Local RFC 6455 WebSocket bridge (/bridge) streaming global hotkey & game
    controller push-to-talk events from the native macOS Swift helper
  - Discord Webhook rich embed + annotated screenshot poster (/api/discord/post)
"""

import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent / "bridge"))
from discord_bot import DiscordBotManager

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
DATA_DIR = ROOT_DIR / "data"
LATENCY_LOG_PATH = DATA_DIR / "latency.jsonl"
ENV_PATH = ROOT_DIR / ".env"
SESSION_STATE_PATH = ROOT_DIR / ".session_state.json"
BRIDGE_BIN = ROOT_DIR / "bridge" / "input-bridge"
FIND_WINDOW_BIN = ROOT_DIR / "bridge" / "find-window"
WIN_BRIDGE_SCRIPT = ROOT_DIR / "bridge" / "windows_bridge.py"
WIN_CAPTURE_PS1 = ROOT_DIR / "bridge" / "windows_capture.ps1"

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"

def build_system_instruction(has_image: bool, enable_search: bool, system_extra: str = "") -> str:
    """Builds a lean, mode-specific system prompt (omits vision/callout rules on text-only turns)."""
    lines = [
        "You are an expert, friendly World of Warcraft AI Coach helping a player and their brothers while they play.",
        "- Always respond in English unless the player explicitly asks for another language.",
    ]
    if has_image:
        lines.append(
            "- Carefully listen to the player's voice question (or read their typed question) AND closely inspect "
            "their game screenshot (minimap dots/icons, zone map, quest tracker, buffs/debuffs, tooltips, chat, "
            "action bars, NPCs, directions)."
        )
    else:
        lines.append(
            "- Carefully listen to the player's voice question (or read their typed question) and give a direct, "
            "accurate World of Warcraft answer. No screenshot is attached — do not guess or invent what is on screen; "
            "if the question requires seeing their screen, briefly tell them to use `!snap` or attach a screenshot."
        )

    if enable_search:
        lines.append(
            "- Use Google Search whenever helpful to verify WoW routes, NPC locations, minimap icon meanings, "
            "quest steps, dungeon/raid mechanics, or patch info."
        )
    else:
        lines.append(
            "- Answer directly from your World of Warcraft knowledge without calling external search tools."
        )

    lines.append(
        "- Keep your answer concise, scannable, and formatted with clean Discord Markdown "
        "(short bullet points, bold key turns/locations/NPCs, coordinates if known)."
    )

    if has_image:
        lines.append(
            "- Whenever pointing to something visible on the screenshot (a minimap dot, quest icon, button, buff, "
            "NPC, path/direction, or map location), include 1-4 visual callouts with normalized "
            "[ymin, xmin, ymax, xmax] bounding boxes on a 0-1000 scale so the app can circle and label them!"
        )
        schema = """Return ONLY a single JSON object (no text outside the JSON) with this exact shape:
{
  "heard": "Clean transcript of what the player asked",
  "title": "Short 3-7 word title for the Discord card",
  "answer": "Concise Discord Markdown answer (bullet points, bold key names/directions, helpful links if verified)",
  "include_screenshot": true,
  "callouts": [
    {
      "label": "Short 1-4 word label shown on screenshot",
      "box_2d": [ymin, xmin, ymax, xmax]
    }
  ]
}
If nothing specific on the screenshot needs to be circled/highlighted, return "callouts": []."""
    else:
        schema = """Return ONLY a single JSON object (no text outside the JSON) with this exact shape:
{
  "heard": "Clean transcript of what the player asked (or empty string if typed)",
  "title": "Short 3-7 word title for the Discord card",
  "answer": "Concise Discord Markdown answer (bullet points, bold key names/directions, helpful links if verified)"
}"""

    prompt = "\n".join(lines) + "\n\n" + schema
    if system_extra and system_extra.strip():
        prompt += f"\n\nAdditional user preferences:\n{system_extra.strip()}"
    return prompt


# Legacy alias kept for compatibility with external scripts
WOW_CO_PILOT_SYSTEM_BASE = build_system_instruction(has_image=True, enable_search=True)


# ---------------------------------------------------------------------------
# .env helpers
# ---------------------------------------------------------------------------

def load_env_file() -> Dict[str, str]:
    data: Dict[str, str] = {}
    if ENV_PATH.exists():
        for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            data[k] = v
    for key in (
        "GEMINI_API_KEY",
        "DISCORD_WEBHOOK_URL",
        "DISCORD_WEBHOOK_SOLO",
        "DISCORD_BOT_TOKEN",
        "DISCORD_LABEL_1",
        "DISCORD_LABEL_2",
        "DEFAULT_MODEL",
        "DEFAULT_THINKING",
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
        "# WoW AI Co-Pilot local configuration (do not commit)",
        f"GEMINI_API_KEY={existing.get('GEMINI_API_KEY', '')}",
        f"DISCORD_WEBHOOK_URL={existing.get('DISCORD_WEBHOOK_URL', '')}",
        f"DISCORD_WEBHOOK_SOLO={existing.get('DISCORD_WEBHOOK_SOLO', '')}",
        f"DISCORD_BOT_TOKEN={existing.get('DISCORD_BOT_TOKEN', '')}",
        f"DISCORD_LABEL_1={existing.get('DISCORD_LABEL_1', 'Brothers')}",
        f"DISCORD_LABEL_2={existing.get('DISCORD_LABEL_2', 'Solo')}",
        f"DEFAULT_MODEL={existing.get('DEFAULT_MODEL', 'gemini-4-hydrogen')}",
        f"DEFAULT_THINKING={existing.get('DEFAULT_THINKING', 'low')}",
        f"PLAYER_NAME={existing.get('PLAYER_NAME', '')}",
        f"PORT={existing.get('PORT', '8765')}",
        "",
    ]
    ENV_PATH.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass
    return load_env_file()


def get_shared_interaction_id() -> Optional[str]:
    if not SESSION_STATE_PATH.exists():
        return None
    try:
        data = json.loads(SESSION_STATE_PATH.read_text(encoding="utf-8"))
        val = data.get("previousInteractionId")
        return str(val) if val else None
    except Exception:
        return None


def set_shared_interaction_id(iid: Optional[str]) -> None:
    try:
        SESSION_STATE_PATH.write_text(
            json.dumps({"previousInteractionId": iid}),
            encoding="utf-8",
        )
    except OSError:
        pass


def new_trace_id() -> str:
    return uuid.uuid4().hex[:8]


def _round_ms(seconds: float) -> float:
    return round(max(0.0, seconds) * 1000.0, 1)


def _sanitize_numeric_map(raw: Any) -> Dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    clean: Dict[str, float] = {}
    for k, v in raw.items():
        if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool):
            clean[k[:64]] = round(float(v), 1)
    return clean


def append_latency_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Append timings and non-sensitive metadata ONLY (never prompts, audio, or screenshots)."""
    clean: Dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "trace_id": str(record.get("trace_id") or new_trace_id())[:16],
        "source": str(record.get("source") or "unknown")[:32],
        "model": str(record.get("model") or "")[:64],
        "thinking_level": str(record.get("thinking_level") or "")[:16],
        "search_enabled": bool(record.get("search_enabled", False)),
        "search_triggered": bool(record.get("search_triggered", False)),
        "search_queries_count": int(record.get("search_queries_count") or 0),
        "has_audio": bool(record.get("has_audio", False)),
        "audio_bytes": int(record.get("audio_bytes") or 0),
        "has_image": bool(record.get("has_image", False)),
        "image_bytes": int(record.get("image_bytes") or 0),
        "image_attached_to_discord": bool(record.get("image_attached_to_discord", False)),
        "callouts_count": int(record.get("callouts_count") or 0),
        "discord_channel": str(record.get("discord_channel") or "")[:24],
        "discord_posted": bool(record.get("discord_posted", False)),
        "discord_ok": bool(record.get("discord_ok", False)),
        "ok": bool(record.get("ok", False)),
        "error_kind": str(record.get("error_kind") or "")[:48],
        "usage": _sanitize_numeric_map(record.get("usage")),
        "timings_ms": _sanitize_numeric_map(record.get("timings_ms")),
    }
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with LATENCY_LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(clean) + "\n")
    except OSError as exc:
        print(f"[metrics] failed to write latency log: {exc}", file=sys.stderr, flush=True)

    t = clean["timings_ms"]
    parts = []
    for label, key in (
        ("enc", "audio_encode_ms"),
        ("type", "typing_ms"),
        ("dl", "attachment_download_ms"),
        ("cap", "capture_ms"),
        ("cap_wait", "capture_wait_ms"),
        ("gemini", "gemini_api_ms"),
        ("parse", "parse_ms"),
        ("ann", "annotate_ms"),
        ("discord", "discord_post_ms"),
        ("discord", "discord_reply_ms"),
    ):
        if key in t and t[key] > 0:
            parts.append(f"{label}={t[key]:.0f}ms")
    search_tag = (
        f"search={'on(fired)' if clean['search_triggered'] else 'on(idle)'}"
        if clean["search_enabled"]
        else "search=off"
    )
    img_tag = f"img={clean['image_bytes'] // 1024}KB" if clean["has_image"] else "img=none"
    total_ms = t.get("total_e2e_ms", 0.0)
    print(
        f"[trace {clean['trace_id']}] {clean['source']} total={total_ms:.0f}ms "
        f"({' '.join(parts) if parts else 'no-steps'}) "
        f"model={clean['model']} think={clean['thinking_level']} {search_tag} {img_tag} ok={clean['ok']}",
        flush=True,
    )
    return clean


def read_recent_latency_records(limit: int = 50) -> List[Dict[str, Any]]:
    if not LATENCY_LOG_PATH.exists():
        return []
    try:
        lines = LATENCY_LOG_PATH.read_text(encoding="utf-8").splitlines()
        out = []
        for raw in lines[-max(1, min(limit, 500)):]:
            try:
                out.append(json.loads(raw))
            except json.JSONDecodeError:
                pass
        return out
    except OSError:
        return []


def capture_wow_only_detailed_sync() -> Tuple[Optional[str], Dict[str, float], int]:
    """Captures ONLY the World of Warcraft window if open; returns (image_b64, timings_ms, image_bytes)."""
    res = capture_screen_sync(display=1, max_dim=1600, mode="wow")
    timings = res.get("timingsMs") or {}
    if res.get("ok") and not res.get("fallback"):
        return res.get("imageBase64"), timings, int(res.get("bytes") or 0)
    return None, timings, 0


def capture_wow_only_if_open_sync() -> Optional[str]:
    """Captures ONLY the World of Warcraft window if open; returns None otherwise (never leaks desktop)."""
    img, _, _ = capture_wow_only_detailed_sync()
    return img


# ---------------------------------------------------------------------------
# Native macOS silent screen capture (/usr/sbin/screencapture)
# ---------------------------------------------------------------------------

def find_wow_window_sync() -> Optional[Dict[str, Any]]:
    if not FIND_WINDOW_BIN.exists():
        return None
    try:
        res = subprocess.run([str(FIND_WINDOW_BIN)], capture_output=True, text=True, timeout=3)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout.strip())
            if data.get("found") and data.get("windowId"):
                return data
    except Exception:
        pass
    return None


def capture_mac_screen_sync(display: int = 1, max_dim: int = 1600, mode: str = "display") -> Dict[str, Any]:
    t_total = time.perf_counter()
    timings: Dict[str, float] = {}
    tmp_path = Path(tempfile.gettempdir()) / f"wow_copilot_cap_{uuid.uuid4().hex}.jpg"
    captured_target = f"Display {display}"
    fallback_used = False
    try:
        t_find = time.perf_counter()
        wow_win = find_wow_window_sync() if mode == "wow" else None
        if mode == "wow":
            timings["find_window_ms"] = _round_ms(time.perf_counter() - t_find)

        t_cap = time.perf_counter()
        if wow_win:
            wid = str(wow_win["windowId"])
            cmd = ["/usr/sbin/screencapture", "-x", "-o", "-t", "jpg", "-l", wid, str(tmp_path)]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
                captured_target = f"World of Warcraft window ({wow_win.get('width', '?')}×{wow_win.get('height', '?')})"
            else:
                # Fallback to main display if window capture failed (e.g. minimized/off-space)
                wow_win = None
                fallback_used = True

        if not wow_win:
            if mode == "wow":
                fallback_used = True
                captured_target = "Main Display (WoW window not detected)"
            cmd = ["/usr/sbin/screencapture", "-x", "-t", "jpg", "-D", str(display), str(tmp_path)]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
                if display != 1:
                    cmd = ["/usr/sbin/screencapture", "-x", "-t", "jpg", "-D", "1", str(tmp_path)]
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
                if res.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
                    timings["screencapture_ms"] = _round_ms(time.perf_counter() - t_cap)
                    timings["total_ms"] = _round_ms(time.perf_counter() - t_total)
                    err_txt = (res.stderr or res.stdout or "").strip()
                    return {
                        "ok": False,
                        "timingsMs": timings,
                        "error": (
                            "Native macOS capture failed. Grant Screen Recording permission to Terminal "
                            "in System Settings → Privacy & Security → Screen & System Audio Recording "
                            "(or switch Capture Source to Browser Window Picker)."
                            + (f" ({err_txt})" if err_txt else "")
                        ),
                    }
        timings["screencapture_ms"] = _round_ms(time.perf_counter() - t_cap)

        # Downscale huge Retina 5K screenshots to max_dim for crispness + fast upload
        t_resize = time.perf_counter()
        try:
            subprocess.run(
                ["/usr/bin/sips", "-Z", str(max_dim), str(tmp_path)],
                capture_output=True,
                timeout=6,
                check=False,
            )
        except Exception:
            pass
        timings["resize_ms"] = _round_ms(time.perf_counter() - t_resize)

        t_enc = time.perf_counter()
        img_bytes = tmp_path.read_bytes()
        b64 = base64.b64encode(img_bytes).decode("ascii")
        timings["encode_ms"] = _round_ms(time.perf_counter() - t_enc)
        timings["total_ms"] = _round_ms(time.perf_counter() - t_total)
        return {
            "ok": True,
            "imageBase64": b64,
            "bytes": len(img_bytes),
            "display": display,
            "capturedTarget": captured_target,
            "fallback": fallback_used,
            "timingsMs": timings,
        }
    except Exception as exc:
        timings["total_ms"] = _round_ms(time.perf_counter() - t_total)
        return {"ok": False, "error": f"Screen capture error: {exc}", "timingsMs": timings}
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def capture_windows_screen_sync(display: int = 1, max_dim: int = 1600, mode: str = "wow") -> Dict[str, Any]:
    t_total = time.perf_counter()
    if not WIN_CAPTURE_PS1.exists():
        return {"ok": False, "error": "Windows capture script missing (bridge/windows_capture.ps1)."}
    tmp_path = Path(tempfile.gettempdir()) / f"wow_copilot_cap_{uuid.uuid4().hex}.jpg"
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(WIN_CAPTURE_PS1),
            "-Mode",
            mode,
            "-Display",
            str(display),
            "-MaxDim",
            str(max_dim),
            "-OutPath",
            str(tmp_path),
        ]
        t_cap = time.perf_counter()
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=12, creationflags=creation_flags)
        cap_ms = _round_ms(time.perf_counter() - t_cap)
        if res.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
            err_txt = (res.stderr or res.stdout or "").strip()[:300]
            return {
                "ok": False,
                "timingsMs": {"screencapture_ms": cap_ms, "total_ms": _round_ms(time.perf_counter() - t_total)},
                "error": f"Windows screen capture failed ({err_txt or 'switch Capture Source to Browser Window Picker'}).",
            }
        meta = {}
        try:
            last_line = [ln for ln in res.stdout.splitlines() if ln.strip()][-1]
            meta = json.loads(last_line)
        except Exception:
            pass
        t_enc = time.perf_counter()
        img_bytes = tmp_path.read_bytes()
        b64 = base64.b64encode(img_bytes).decode("ascii")
        enc_ms = _round_ms(time.perf_counter() - t_enc)
        return {
            "ok": True,
            "imageBase64": b64,
            "bytes": len(img_bytes),
            "display": display,
            "capturedTarget": meta.get("capturedTarget") or f"Display {display}",
            "fallback": bool(meta.get("fallback", False)),
            "timingsMs": {
                "screencapture_ms": cap_ms,
                "encode_ms": enc_ms,
                "total_ms": _round_ms(time.perf_counter() - t_total),
            },
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Windows capture error: {exc}",
            "timingsMs": {"total_ms": _round_ms(time.perf_counter() - t_total)},
        }
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def capture_screen_sync(display: int = 1, max_dim: int = 1600, mode: str = "wow") -> Dict[str, Any]:
    if sys.platform == "win32":
        return capture_windows_screen_sync(display=display, max_dim=max_dim, mode=mode)
    return capture_mac_screen_sync(display=display, max_dim=max_dim, mode=mode)

# ---------------------------------------------------------------------------
# Gemini 4 Interactions API (/v1/interactions)
# ---------------------------------------------------------------------------

def extract_model_text_and_sources(resp: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
    text_parts: List[str] = []
    sources: List[Dict[str, str]] = []
    seen_urls: Set[str] = set()

    steps = resp.get("steps") or []
    # Collect trailing model_output steps (matches SDK interaction.output_text behavior)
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
                for ann in block.get("annotations") or []:
                    url = ann.get("url") or ann.get("source")
                    title = ann.get("title") or url
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        sources.append({"title": str(title), "url": str(url)})

    # Also scan google_search_result steps for clean citations if any
    for step in steps:
        for block in step.get("content") or []:
            if isinstance(block, dict):
                for item in block.get("result") or [] if isinstance(block.get("result"), list) else []:
                    if isinstance(item, dict) and item.get("url") and item["url"] not in seen_urls:
                        seen_urls.add(item["url"])
                        sources.append({
                            "title": str(item.get("title") or item["url"]),
                            "url": str(item["url"]),
                        })

    # Fallback if an older/custom response shape returned `outputs`
    if not text_parts and isinstance(resp.get("outputs"), list):
        for out in resp["outputs"]:
            if isinstance(out, dict) and out.get("type") == "text" and out.get("text"):
                text_parts.append(out["text"])

    return "".join(text_parts).strip(), sources[:5]


def parse_structured_answer(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    candidate = fence.group(1) if fence else cleaned
    if not candidate.startswith("{"):
        first = candidate.find("{")
        last = candidate.rfind("}")
        if first != -1 and last > first:
            candidate = candidate[first : last + 1]

    try:
        obj = json.loads(candidate)
        if isinstance(obj, dict) and ("answer" in obj or "title" in obj):
            callouts = []
            for c in obj.get("callouts") or []:
                if (
                    isinstance(c, dict)
                    and isinstance(c.get("box_2d"), list)
                    and len(c["box_2d"]) == 4
                ):
                    try:
                        box = [max(0, min(1000, float(v))) for v in c["box_2d"]]
                        callouts.append({
                            "label": str(c.get("label") or "")[:40],
                            "box_2d": box,
                        })
                    except (TypeError, ValueError):
                        pass
            return {
                "heard": str(obj.get("heard") or "").strip(),
                "title": str(obj.get("title") or "WoW AI Co-Pilot").strip()[:200],
                "answer": str(obj.get("answer") or "").strip(),
                "includeScreenshot": bool(obj.get("include_screenshot", True)),
                "callouts": callouts[:5],
            }
    except json.JSONDecodeError:
        pass

    return {
        "heard": "",
        "title": "WoW AI Co-Pilot",
        "answer": raw_text.strip() or "(Empty response from Gemini)",
        "includeScreenshot": True,
        "callouts": [],
    }


def inspect_gemini_response_meta(resp: Dict[str, Any], sources_count: int) -> Tuple[bool, int, Dict[str, float]]:
    """Extracts non-sensitive metadata (whether search fired, query count, token usage)."""
    search_triggered = sources_count > 0
    queries_count = 0
    for step in resp.get("steps") or []:
        stype = str(step.get("type") or "").lower()
        if "search" in stype:
            search_triggered = True
        for block in step.get("content") or []:
            if not isinstance(block, dict):
                continue
            btype = str(block.get("type") or "").lower()
            if "google_search" in btype:
                search_triggered = True
                if "call" in btype:
                    args = block.get("arguments") or {}
                    q = args.get("queries")
                    if isinstance(q, list):
                        queries_count += len(q)
                    else:
                        queries_count += 1
    if search_triggered and queries_count == 0:
        queries_count = 1

    usage: Dict[str, float] = {}
    raw_usage = resp.get("usage")
    if isinstance(raw_usage, dict):
        for k, v in raw_usage.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                usage[str(k)] = float(v)
    return search_triggered, queries_count, usage


def ask_gemini_sync(
    api_key: str,
    model: str,
    system_extra: str,
    text_question: str,
    audio_b64: Optional[str],
    audio_mime: str,
    image_b64: Optional[str],
    enable_search: bool,
    thinking_level: str,
    previous_interaction_id: Optional[str],
    trace_id: Optional[str] = None,
) -> Dict[str, Any]:
    t_total = time.perf_counter()
    tid = trace_id or new_trace_id()
    if not api_key:
        return {"ok": False, "traceId": tid, "error": "No Gemini API key configured. Open Settings to add one."}

    input_blocks: List[Dict[str, Any]] = []
    image_bytes = 0
    audio_bytes = 0

    if image_b64:
        if "," in image_b64 and image_b64.startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        image_bytes = (len(image_b64) * 3) // 4
        input_blocks.append({
            "type": "image",
            "data": image_b64,
            "mime_type": "image/jpeg",
        })

    if audio_b64:
        if "," in audio_b64 and audio_b64.startswith("data:"):
            audio_b64 = audio_b64.split(",", 1)[1]
        audio_bytes = (len(audio_b64) * 3) // 4
        input_blocks.append({
            "type": "audio",
            "data": audio_b64,
            "mime_type": audio_mime or "audio/wav",
        })
        prompt_text = (
            "Listen to the player's spoken question in the audio clip"
            + (" and inspect their game screenshot. " if image_b64 else ". ")
            + "Answer clearly in the required JSON format."
        )
        if text_question:
            prompt_text += f" Additional note: {text_question}"
        input_blocks.append({"type": "text", "text": prompt_text})
    elif text_question:
        input_blocks.append({"type": "text", "text": text_question})
    else:
        return {"ok": False, "traceId": tid, "error": "Provide either a voice clip or a text question."}

    system_instruction = build_system_instruction(
        has_image=bool(image_b64),
        enable_search=enable_search,
        system_extra=system_extra,
    )

    body: Dict[str, Any] = {
        "model": model or "gemini-4-hydrogen",
        "system_instruction": system_instruction,
        "input": [
            {
                "type": "user_input",
                "content": input_blocks,
            }
        ],
    }

    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id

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

    t_api = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        api_ms = _round_ms(time.perf_counter() - t_api)
        raw_err = err.read().decode("utf-8", errors="ignore")
        try:
            err_json = json.loads(raw_err)
            msg = err_json.get("error", {}).get("message") or raw_err[:400]
        except Exception:
            msg = raw_err[:400]
        return {
            "ok": False,
            "traceId": tid,
            "timingsMs": {"gemini_api_ms": api_ms, "total_ms": _round_ms(time.perf_counter() - t_total)},
            "error": f"Gemini API HTTP {err.code}: {msg}",
        }
    except Exception as exc:
        api_ms = _round_ms(time.perf_counter() - t_api)
        return {
            "ok": False,
            "traceId": tid,
            "timingsMs": {"gemini_api_ms": api_ms, "total_ms": _round_ms(time.perf_counter() - t_total)},
            "error": f"Gemini API request failed: {exc}",
        }
    api_ms = _round_ms(time.perf_counter() - t_api)

    t_parse = time.perf_counter()
    if data.get("status") == "failed":
        errs = data.get("errors") or []
        first_err = errs[0] if isinstance(errs, list) and errs and isinstance(errs[0], dict) else {}
        err_code = first_err.get("code") or "interaction_failed"
        err_msg = first_err.get("message") or "Gemini interaction returned status=failed."
        return {
            "ok": False,
            "traceId": tid,
            "timingsMs": {"gemini_api_ms": api_ms, "total_ms": _round_ms(time.perf_counter() - t_total)},
            "error": f"Gemini failed ({err_code}): {err_msg}",
        }

    raw_text, sources = extract_model_text_and_sources(data)
    parsed = parse_structured_answer(raw_text)
    search_triggered, search_queries_count, usage = inspect_gemini_response_meta(data, len(sources))
    parse_ms = _round_ms(time.perf_counter() - t_parse)

    parsed["ok"] = True
    parsed["traceId"] = tid
    parsed["interactionId"] = data.get("id")
    parsed["model"] = data.get("model") or model
    parsed["sources"] = sources
    parsed["searchTriggered"] = search_triggered
    parsed["searchQueriesCount"] = search_queries_count
    parsed["usage"] = usage
    parsed["audioBytes"] = audio_bytes
    parsed["imageBytes"] = image_bytes
    parsed["timingsMs"] = {
        "gemini_api_ms": api_ms,
        "parse_ms": parse_ms,
        "total_ms": _round_ms(time.perf_counter() - t_total),
    }
    return parsed


# ---------------------------------------------------------------------------
# Discord Webhook multipart poster (stdlib only)
# ---------------------------------------------------------------------------

def post_to_discord_detailed_sync(
    webhook_url: str,
    message: str,
    title: str = "WoW AI Coach",
    image_b64: Optional[str] = None,
    question: Optional[str] = None,
    player_name: Optional[str] = None,
    sources: Optional[List[Dict[str, str]]] = None,
) -> Tuple[bool, str, Dict[str, float]]:
    t_total = time.perf_counter()
    if not webhook_url:
        return False, "No Discord webhook URL configured in Settings.", {"discord_post_ms": 0.0}

    m = re.search(r"https://\S+", webhook_url.strip())
    if not m:
        return (
            False,
            "Invalid Discord webhook URL — expected https://discord.com/api/webhooks/...",
            {"discord_post_ms": 0.0},
        )
    webhook_url = m.group(0)

    t_build = time.perf_counter()
    desc_parts: List[str] = []
    if question:
        who = f"**{player_name}** asked" if player_name else "Asked"
        desc_parts.append(f"> {who}: *\"{question}\"*")
    if message:
        desc_parts.append(message)
    if sources:
        links = " · ".join(f"[{s['title'][:45]}]({s['url']})" for s in sources[:3] if s.get("url"))
        if links:
            desc_parts.append(f"\n**Sources:** {links}")

    description = "\n\n".join(desc_parts)[:4000]

    embed: Dict[str, Any] = {
        "title": title[:256] if title else "WoW AI Coach",
        "description": description,
        "color": 0xF5B942,
        "footer": {"text": "WoW AI Coach · Gemini 4"},
    }

    payload: Dict[str, Any] = {
        "username": "WoW AI Coach",
        "embeds": [embed],
    }

    if image_b64:
        if "," in image_b64 and image_b64.startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        img_bytes = base64.b64decode(image_b64)
        embed["image"] = {"url": "attachment://screenshot.jpg"}

        boundary = f"----WowCopilot{uuid.uuid4().hex}"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(b'Content-Disposition: form-data; name="payload_json"\r\n')
        body.extend(b"Content-Type: application/json\r\n\r\n")
        body.extend(json.dumps(payload).encode("utf-8"))
        body.extend(b"\r\n")

        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            b'Content-Disposition: form-data; name="files[0]"; filename="screenshot.jpg"\r\n'
        )
        body.extend(b"Content-Type: image/jpeg\r\n\r\n")
        body.extend(img_bytes)
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            webhook_url,
            data=bytes(body),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "WowCopilot/2.0",
            },
            method="POST",
        )
    else:
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "WowCopilot/2.0",
            },
            method="POST",
        )
    build_ms = _round_ms(time.perf_counter() - t_build)

    t_http = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            http_ms = _round_ms(time.perf_counter() - t_http)
            timings = {
                "discord_encode_ms": build_ms,
                "discord_http_ms": http_ms,
                "discord_post_ms": _round_ms(time.perf_counter() - t_total),
            }
            if 200 <= resp.status < 300:
                return True, "Posted to Discord.", timings
            return False, f"Discord returned HTTP {resp.status}", timings
    except urllib.error.HTTPError as err:
        http_ms = _round_ms(time.perf_counter() - t_http)
        detail = err.read().decode("utf-8", errors="ignore")[:300]
        return (
            False,
            f"Discord HTTP {err.code}: {detail}",
            {
                "discord_encode_ms": build_ms,
                "discord_http_ms": http_ms,
                "discord_post_ms": _round_ms(time.perf_counter() - t_total),
            },
        )
    except Exception as exc:
        http_ms = _round_ms(time.perf_counter() - t_http)
        return (
            False,
            f"Discord post failed: {exc}",
            {
                "discord_encode_ms": build_ms,
                "discord_http_ms": http_ms,
                "discord_post_ms": _round_ms(time.perf_counter() - t_total),
            },
        )


def post_to_discord_sync(
    webhook_url: str,
    message: str,
    title: str = "WoW AI Coach",
    image_b64: Optional[str] = None,
    question: Optional[str] = None,
    player_name: Optional[str] = None,
    sources: Optional[List[Dict[str, str]]] = None,
) -> Tuple[bool, str]:
    ok, detail, _ = post_to_discord_detailed_sync(
        webhook_url=webhook_url,
        message=message,
        title=title,
        image_b64=image_b64,
        question=question,
        player_name=player_name,
        sources=sources,
    )
    return ok, detail


# ---------------------------------------------------------------------------
# Minimal RFC 6455 WebSocket framing (stdlib only)
# ---------------------------------------------------------------------------

def build_ws_text_frame(text: str) -> bytes:
    payload = text.encode("utf-8")
    length = len(payload)
    header = bytearray([0x81])
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def read_ws_frame(reader: asyncio.StreamReader) -> Optional[Tuple[int, bytes]]:
    try:
        hdr = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionResetError):
        return None
    opcode = hdr[0] & 0x0F
    masked = (hdr[1] & 0x80) != 0
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b""
    data = await reader.readexactly(length)
    if masked:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return opcode, data


# ---------------------------------------------------------------------------
# Native macOS Swift Input Bridge Supervisor
# ---------------------------------------------------------------------------

class InputBridgeManager:
    def __init__(self) -> None:
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.clients: Set[asyncio.StreamWriter] = set()
        self.last_status: Dict[str, Any] = {
            "type": "bridge_status",
            "running": False,
            "accessibility": False,
            "hotkey": "right_option",
            "controllerCombo": "l1_r1",
            "controllers": [],
            "message": "Bridge not started",
        }
        self._reader_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if sys.platform == "win32":
            if not WIN_BRIDGE_SCRIPT.exists():
                self.last_status["message"] = "Windows input bridge missing (bridge/windows_bridge.py)."
                return
            cmd = [sys.executable, str(WIN_BRIDGE_SCRIPT)]
        else:
            if not BRIDGE_BIN.exists():
                self.last_status["message"] = (
                    "Native input bridge binary not built yet. Run ./start.sh."
                )
                return
            cmd = [str(BRIDGE_BIN)]

        try:
            kwargs: Dict[str, Any] = {
                "stdin": asyncio.subprocess.PIPE,
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
            }
            if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            self.proc = await asyncio.create_subprocess_exec(*cmd, **kwargs)
            self.last_status["running"] = True
            self.last_status["message"] = "Input bridge running"
            self._reader_task = asyncio.create_task(self._read_loop())
            asyncio.create_task(self._stderr_loop())
        except Exception as exc:
            self.last_status["running"] = False
            self.last_status["message"] = f"Failed to start input bridge: {exc}"

    async def stop(self) -> None:
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self.proc.kill()

    async def send_command(self, cmd: Dict[str, Any]) -> None:
        if self.proc and self.proc.stdin and self.proc.returncode is None:
            try:
                line = json.dumps(cmd) + "\n"
                self.proc.stdin.write(line.encode("utf-8"))
                await self.proc.stdin.drain()
            except Exception as exc:
                print(f"[bridge] failed to send command: {exc}", file=sys.stderr)

    async def _stderr_loop(self) -> None:
        assert self.proc and self.proc.stderr
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                break
            print(f"[bridge stderr] {line.decode('utf-8', errors='ignore').rstrip()}", file=sys.stderr)

    async def _read_loop(self) -> None:
        assert self.proc and self.proc.stdout
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="ignore").strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except json.JSONDecodeError:
                continue

            if event.get("type") == "bridge_status":
                self.last_status = {**self.last_status, **event, "running": True}
                await self.broadcast(self.last_status)
            else:
                await self.broadcast(event)

        self.last_status["running"] = False
        self.last_status["message"] = "Input bridge exited"
        await self.broadcast(self.last_status)

    async def broadcast(self, event: Dict[str, Any]) -> None:
        if not self.clients:
            return
        frame = build_ws_text_frame(json.dumps(event))
        dead = []
        for writer in list(self.clients):
            try:
                writer.write(frame)
                await writer.drain()
            except Exception:
                dead.append(writer)
        for writer in dead:
            self.clients.discard(writer)


# ---------------------------------------------------------------------------
# Async HTTP + WebSocket Server
# ---------------------------------------------------------------------------

def http_response(
    status: int,
    reason: str,
    body: bytes,
    content_type: str = "application/octet-stream",
) -> bytes:
    headers = [
        f"HTTP/1.1 {status} {reason}",
        f"Content-Type: {content_type}",
        f"Content-Length: {len(body)}",
        "Cache-Control: no-store",
        "Connection: close",
        "",
        "",
    ]
    return "\r\n".join(headers).encode("utf-8") + body


def json_response(status: int, payload: Dict[str, Any]) -> bytes:
    reasons = {200: "OK", 400: "Bad Request", 404: "Not Found", 500: "Internal Server Error"}
    data = json.dumps(payload).encode("utf-8")
    return http_response(status, reasons.get(status, "OK"), data, "application/json; charset=utf-8")


class LocalAppServer:
    def __init__(self, bridge: InputBridgeManager, bot: Optional[DiscordBotManager] = None) -> None:
        self.bridge = bridge
        self.bot = bot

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
        raw_path = parts[1].split("?", 1)[0]

        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        if raw_path == "/bridge-v2" and headers.get("upgrade", "").lower() == "websocket":
            await self._handle_bridge_ws(reader, writer, headers)
            return

        content_length = int(headers.get("content-length", "0") or "0")
        body = b""
        if content_length > 0:
            try:
                body = await reader.readexactly(content_length)
            except Exception:
                writer.close()
                return

        resp = await self._route_http(method, raw_path, body)
        writer.write(resp)
        await writer.drain()
        writer.close()

    async def _handle_bridge_ws(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: Dict[str, str],
    ) -> None:
        key = headers.get("sec-websocket-key", "")
        accept = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("utf-8")).digest()
        ).decode("utf-8")

        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        )
        writer.write(handshake.encode("utf-8"))
        await writer.drain()

        self.bridge.clients.add(writer)
        try:
            writer.write(build_ws_text_frame(json.dumps(self.bridge.last_status)))
            await writer.drain()

            while True:
                frame = await read_ws_frame(reader)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    pong = bytearray([0x8A, len(payload)]) + payload
                    writer.write(bytes(pong))
                    await writer.drain()
                    continue
                if opcode == 0x1:
                    try:
                        cmd = json.loads(payload.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue
                    await self.bridge.send_command(cmd)
        finally:
            self.bridge.clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass

    async def _route_http(self, method: str, path: str, body: bytes) -> bytes:
        if path == "/api/config" and method == "GET":
            env = load_env_file()
            w1 = env.get("DISCORD_WEBHOOK_URL", "")
            w2 = env.get("DISCORD_WEBHOOK_SOLO", "")
            return json_response(
                200,
                {
                    "hasApiKey": bool(env.get("GEMINI_API_KEY")),
                    "playerName": env.get("PLAYER_NAME", ""),
                    "discordConfigured": bool(w1 or w2),
                    "hasBotToken": bool(env.get("DISCORD_BOT_TOKEN")),
                    "bot": self.bot.status if self.bot else {"configured": False, "connected": False},
                    "previousInteractionId": get_shared_interaction_id(),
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
                    "bridge": self.bridge.last_status,
                },
            )

        if path == "/api/config" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            updates: Dict[str, str] = {}
            bot_changed = False
            if payload.get("apiKey"):
                updates["GEMINI_API_KEY"] = str(payload["apiKey"])
            if payload.get("discordWebhookUrl") and str(payload["discordWebhookUrl"]).strip():
                updates["DISCORD_WEBHOOK_URL"] = str(payload["discordWebhookUrl"])
                bot_changed = True
            if payload.get("discordWebhookSolo") and str(payload["discordWebhookSolo"]).strip():
                updates["DISCORD_WEBHOOK_SOLO"] = str(payload["discordWebhookSolo"])
                bot_changed = True
            if payload.get("discordBotToken") and str(payload["discordBotToken"]).strip():
                updates["DISCORD_BOT_TOKEN"] = str(payload["discordBotToken"])
                bot_changed = True
            if payload.get("model"):
                updates["DEFAULT_MODEL"] = str(payload["model"])
            if payload.get("thinkingLevel"):
                updates["DEFAULT_THINKING"] = str(payload["thinkingLevel"])
            if "discordLabel1" in payload and str(payload["discordLabel1"] or "").strip():
                updates["DISCORD_LABEL_1"] = str(payload["discordLabel1"])
            if "discordLabel2" in payload and str(payload["discordLabel2"] or "").strip():
                updates["DISCORD_LABEL_2"] = str(payload["discordLabel2"])
            if "playerName" in payload:
                updates["PLAYER_NAME"] = str(payload["playerName"] or "")
            env = save_env_values(updates)
            if bot_changed and self.bot:
                asyncio.create_task(self.bot.restart())
            w1 = env.get("DISCORD_WEBHOOK_URL", "")
            w2 = env.get("DISCORD_WEBHOOK_SOLO", "")
            return json_response(
                200,
                {
                    "ok": True,
                    "hasApiKey": bool(env.get("GEMINI_API_KEY")),
                    "playerName": env.get("PLAYER_NAME", ""),
                    "discordConfigured": bool(w1 or w2),
                    "hasBotToken": bool(env.get("DISCORD_BOT_TOKEN")),
                    "bot": self.bot.status if self.bot else {"configured": False, "connected": False},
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

        if path == "/api/session/reset" and method == "POST":
            set_shared_interaction_id(None)
            return json_response(200, {"ok": True})

        if path == "/api/capture" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                payload = {}
            display = int(payload.get("display") or 1)
            mode = str(payload.get("mode") or "display")
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, capture_screen_sync, display, 1600, mode)
            return json_response(200 if result.get("ok") else 400, result)

        if path == "/api/metrics" and method == "GET":
            return json_response(200, {"ok": True, "records": read_recent_latency_records(100)})

        if path == "/api/metrics" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            saved = append_latency_record(payload)
            return json_response(200, {"ok": True, "traceId": saved["trace_id"]})

        if path == "/api/ask" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            env = load_env_file()
            api_key = env.get("GEMINI_API_KEY", "")
            model = str(payload.get("model") or "gemini-4-hydrogen")
            system_extra = str(payload.get("systemExtra") or "")
            text_question = str(payload.get("text") or "")
            audio_b64 = payload.get("audioBase64")
            audio_mime = str(payload.get("audioMime") or "audio/wav")
            image_b64 = payload.get("imageBase64")
            enable_search = bool(payload.get("enableSearch", True))
            thinking_level = str(payload.get("thinkingLevel") or "low")
            prev_id = payload.get("previousInteractionId") or get_shared_interaction_id()
            trace_id = str(payload.get("traceId") or new_trace_id())[:16]

            # Optional native capture right inside /api/ask if client didn't attach one
            cap_timings: Dict[str, float] = {}
            if not image_b64 and payload.get("captureNativeDisplay"):
                loop = asyncio.get_running_loop()
                cap = await loop.run_in_executor(
                    None, capture_screen_sync, int(payload["captureNativeDisplay"]), 1600, "wow"
                )
                cap_timings = cap.get("timingsMs") or {}
                if cap.get("ok"):
                    image_b64 = cap["imageBase64"]

            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                None,
                ask_gemini_sync,
                api_key,
                model,
                system_extra,
                text_question,
                audio_b64,
                audio_mime,
                image_b64,
                enable_search,
                thinking_level,
                prev_id,
                trace_id,
            )
            if cap_timings and isinstance(result.get("timingsMs"), dict):
                result["timingsMs"]["server_capture_ms"] = cap_timings.get("total_ms", 0.0)
            if result.get("ok"):
                if result.get("interactionId"):
                    set_shared_interaction_id(result["interactionId"])
                if image_b64:
                    result["capturedImageBase64"] = image_b64
            return json_response(200 if result.get("ok") else 400, result)

        if path == "/api/discord/post" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return json_response(400, {"ok": False, "error": "Invalid JSON"})
            env = load_env_file()
            channel = str(payload.get("channel") or "primary")
            if payload.get("webhookUrl"):
                webhook_url = str(payload["webhookUrl"])
            elif channel == "solo":
                webhook_url = env.get("DISCORD_WEBHOOK_SOLO", "")
            else:
                webhook_url = env.get("DISCORD_WEBHOOK_URL", "")
            message = str(payload.get("message", ""))
            title = str(payload.get("title", "WoW AI Coach"))
            image_b64 = payload.get("imageBase64")
            question = payload.get("question")
            player_name = payload.get("playerName") or env.get("PLAYER_NAME", "")
            sources = payload.get("sources")
            trace_id = str(payload.get("traceId") or "")[:16]

            loop = asyncio.get_running_loop()
            ok, detail, post_timings = await loop.run_in_executor(
                None,
                post_to_discord_detailed_sync,
                webhook_url,
                message,
                title,
                image_b64,
                question,
                player_name,
                sources,
            )
            return json_response(
                200 if ok else 400,
                {"ok": ok, "message": detail, "traceId": trace_id, "timingsMs": post_timings},
            )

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
    port = int(env.get("PORT") or "8765")

    bridge = InputBridgeManager()
    await bridge.start()

    bot = DiscordBotManager(
        load_env_fn=load_env_file,
        ask_gemini_fn=ask_gemini_sync,
        capture_wow_only_fn=capture_wow_only_if_open_sync,
        get_session_id_fn=get_shared_interaction_id,
        set_session_id_fn=set_shared_interaction_id,
        on_bot_exchange_fn=bridge.broadcast,
        record_metrics_fn=append_latency_record,
        capture_wow_detailed_fn=capture_wow_only_detailed_sync,
    )
    bot.start()

    app = LocalAppServer(bridge, bot)
    server = await asyncio.start_server(app.handle_client, "127.0.0.1", port)

    print(f"\n  WoW AI Co-Pilot (Gemini 4 + Discord) running at: http://127.0.0.1:{port}")
    print(f"  Native input bridge: {'active' if bridge.last_status['running'] else bridge.last_status['message']}")
    print(f"  Discord 2-Way Bot:   {'connecting…' if env.get('DISCORD_BOT_TOKEN') else 'not configured (add Bot Token in Settings)'}")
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
        await bot.stop()
        await bridge.stop()


if __name__ == "__main__":
    asyncio.run(main())
