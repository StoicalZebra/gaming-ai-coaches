#!/usr/bin/env python3
"""
Zero-dependency Discord Gateway v10 Bot for WoW AI Coach.

Uses Python 3 stdlib asyncio + ssl + urllib only (no discord.py required).
Features:
  - Auto-discovers channel IDs from your saved Brothers & Solo Discord Webhooks
  - Replies to EVERY message/voice note/screenshot in:
      * Direct Messages (DMs) with the bot
      * Your private Solo channel
  - Replies ONLY on @mention or reply-to-bot in Brothers / other server channels
  - Understands Discord voice messages (audio/ogg) & attached screenshots natively via Gemini 4
  - Shares conversation memory (previous_interaction_id) with your Mac's Y + B Push-to-Talk
  - If World of Warcraft is currently open on your Mac (or user types "!snap"), silently snaps
    the WoW window so mobile voice/text questions can inspect your live game screen too!
"""

import asyncio
import base64
import hashlib
import json
import os
import re
import ssl
import struct
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

DISCORD_API = "https://discord.com/api/v10"
DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
DEFAULT_FPS_COACH_URL = "http://127.0.0.1:8766"
DISCORD_USER_AGENT = "DiscordBot (https://github.com/StoicalZebra/gaming-ai-coaches, 2.1)"
GATEWAY_HOST = "gateway.discord.gg"
GATEWAY_PATH = "/?v=10&encoding=json"

# GUILD_MESSAGES (1<<9) | DIRECT_MESSAGES (1<<12) | MESSAGE_CONTENT (1<<15)
GATEWAY_INTENTS = (1 << 9) | (1 << 12) | (1 << 15)


# ---------------------------------------------------------------------------
# Minimal RFC 6455 Async TLS WebSocket Client (stdlib only)
# ---------------------------------------------------------------------------

class AsyncWsClient:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.closed = False

    @classmethod
    async def connect(cls, host: str, path: str, port: int = 443) -> "AsyncWsClient":
        ctx = ssl.create_default_context()
        reader, writer = await asyncio.open_connection(host, port, ssl=ctx, server_hostname=host)
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"User-Agent: {DISCORD_USER_AGENT}\r\n\r\n"
        )
        writer.write(req.encode("utf-8"))
        await writer.drain()

        raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
        status_line = raw_head.split(b"\r\n", 1)[0].decode("utf-8", errors="ignore")
        if "101" not in status_line:
            writer.close()
            raise RuntimeError(f"Discord Gateway handshake failed: {status_line}")
        return cls(reader, writer)

    async def send_json(self, obj: Dict[str, Any]) -> None:
        await self._send_frame(0x1, json.dumps(obj).encode("utf-8"))

    async def send_pong(self, payload: bytes = b"") -> None:
        await self._send_frame(0xA, payload)

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            return
        length = len(payload)
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.writer.write(bytes(header) + masked)
        await self.writer.drain()

    async def recv_json(self) -> Optional[Dict[str, Any]]:
        chunks: List[bytes] = []
        while True:
            try:
                hdr = await self.reader.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionResetError, OSError):
                self.closed = True
                return None

            fin = (hdr[0] & 0x80) != 0
            opcode = hdr[0] & 0x0F
            masked = (hdr[1] & 0x80) != 0
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await self.reader.readexactly(8))[0]
            mask = await self.reader.readexactly(4) if masked else b""
            data = await self.reader.readexactly(length) if length > 0 else b""
            if masked and data:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))

            if opcode == 0x8:  # Close
                self.closed = True
                if len(data) >= 2:
                    code = struct.unpack("!H", data[:2])[0]
                    reason = data[2:].decode("utf-8", errors="ignore")
                    print(f"[discord-bot] Gateway closed ({code}): {reason}", file=sys.stderr, flush=True)
                    return {"_close_code": code, "_close_reason": reason}
                return None
            if opcode == 0x9:  # Ping
                await self.send_pong(data)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x1, 0x2, 0x0):
                chunks.append(data)
                if fin:
                    raw = b"".join(chunks).decode("utf-8", errors="ignore")
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        return None

    async def close(self) -> None:
        self.closed = True
        try:
            self.writer.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Discord REST Helpers (stdlib only)
# ---------------------------------------------------------------------------

def resolve_webhook_channel_id(webhook_url: str) -> Optional[str]:
    if not webhook_url:
        return None
    m = re.search(r"https://discord\.com/api/webhooks/(\d+)/([^\s/?]+)", webhook_url.strip())
    if not m:
        return None
    url = f"{DISCORD_API}/webhooks/{m.group(1)}/{m.group(2)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": DISCORD_USER_AGENT},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            info = json.loads(resp.read().decode("utf-8"))
            cid = info.get("channel_id")
            return str(cid) if cid else None
    except Exception as exc:
        print(f"[discord-bot] Could not resolve webhook channel ID: {exc}", file=sys.stderr, flush=True)
        return None


def download_attachment_sync(url: str, max_bytes: int = 12 * 1024 * 1024) -> Optional[bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": DISCORD_USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                return None
            return data
    except Exception as exc:
        print(f"[discord-bot] Attachment download failed: {exc}", file=sys.stderr, flush=True)
        return None


def discord_trigger_typing_sync(bot_token: str, channel_id: str) -> None:
    req = urllib.request.Request(
        f"{DISCORD_API}/channels/{channel_id}/typing",
        data=b"",
        headers={
            "Authorization": f"Bot {bot_token}",
            "User-Agent": DISCORD_USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8):
            pass
    except Exception as exc:
        print(f"[discord-bot] Typing indicator error: {exc}", file=sys.stderr, flush=True)


def discord_send_reply_sync(
    bot_token: str,
    channel_id: str,
    reply_to_message_id: Optional[str],
    title: str,
    answer: str,
    heard: str = "",
    sources: Optional[List[Dict[str, str]]] = None,
    image_b64: Optional[str] = None,
    color: int = 0xF5B942,
    footer_text: str = "WoW AI Coach · Gemini 4 (2-Way Bot)",
) -> Tuple[bool, str]:
    parts: List[str] = []
    if heard:
        parts.append(f"> *Heard:* \"{heard}\"")
    if answer:
        parts.append(answer)
    if sources:
        links = " · ".join(f"[{s['title'][:45]}]({s['url']})" for s in sources[:3] if s.get("url"))
        if links:
            parts.append(f"**Sources:** {links}")

    embed: Dict[str, Any] = {
        "title": (title or "AI Coach")[:256],
        "description": "\n\n".join(parts)[:4000] or "(Empty response)",
        "color": color,
        "footer": {"text": footer_text[:2048]},
    }
    payload: Dict[str, Any] = {"embeds": [embed]}
    if reply_to_message_id:
        payload["message_reference"] = {
            "message_id": reply_to_message_id,
            "fail_if_not_exists": False,
        }

    url = f"{DISCORD_API}/channels/{channel_id}/messages"

    if image_b64:
        if "," in image_b64 and image_b64.startswith("data:"):
            image_b64 = image_b64.split(",", 1)[1]
        img_bytes = base64.b64decode(image_b64)
        embed["image"] = {"url": "attachment://screenshot.jpg"}

        boundary = f"----WowBot{uuid.uuid4().hex}"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(b'Content-Disposition: form-data; name="payload_json"\r\n')
        body.extend(b"Content-Type: application/json\r\n\r\n")
        body.extend(json.dumps(payload).encode("utf-8"))
        body.extend(b"\r\n")
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(b'Content-Disposition: form-data; name="files[0]"; filename="screenshot.jpg"\r\n')
        body.extend(b"Content-Type: image/jpeg\r\n\r\n")
        body.extend(img_bytes)
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            url,
            data=bytes(body),
            headers={
                "Authorization": f"Bot {bot_token}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": DISCORD_USER_AGENT,
            },
            method="POST",
        )
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bot {bot_token}",
                "Content-Type": "application/json",
                "User-Agent": DISCORD_USER_AGENT,
            },
            method="POST",
        )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if 200 <= resp.status < 300:
                return True, "Sent reply"
            return False, f"Discord HTTP {resp.status}"
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")[:250]
        print(f"[discord-bot] Send reply HTTP {err.code}: {detail}", file=sys.stderr, flush=True)
        return False, f"Discord HTTP {err.code}: {detail}"
    except Exception as exc:
        print(f"[discord-bot] Send reply error: {exc}", file=sys.stderr, flush=True)
        return False, f"Reply failed: {exc}"


# ---------------------------------------------------------------------------
# Multi-Coach Routing Helpers (Tier 4 gemini-decision-1 + FPS Coach Bridge)
# ---------------------------------------------------------------------------

def classify_coach_route_decision1_sync(
    api_key: str,
    text: str,
    recent_coach: Optional[str] = None,
    recent_summary: str = "",
) -> Tuple[str, float, float]:
    """
    Tier 4 smart router: calls gemini-decision-1 (0 output tokens, ~200ms) to route
    ambiguous messages in mixed channels between 'wow' and 'fps', taking into account
    the most recent coach card posted in that channel (just like a normal text chat).
    Returns (choice, confidence, elapsed_ms).
    """
    fallback = recent_coach if recent_coach in ("wow", "fps") else "wow"
    if not api_key or not text.strip():
        return fallback, 0.0, 0.0
    t0 = time.perf_counter()
    input_text = text.strip()[:1200]
    if recent_coach in ("wow", "fps"):
        coach_name = "FPS AI Coach" if recent_coach == "fps" else "WoW AI Coach"
        ctx_line = f"Most recent coach message in this Discord channel: {coach_name}"
        if recent_summary:
            ctx_line += f" ({recent_summary[:260]})"
        input_text = f"{ctx_line}\n\nPlayer's next message:\n{input_text}"
    body = {
        "model": "gemini-decision-1",
        "input": [{"type": "text", "text": input_text}],
        "questions": {
            "coach_route": {
                "type": "choice",
                "instructions": (
                    "Which gaming AI coach should answer the player's latest Discord message? "
                    "If the message is a follow-up or generic question (like 'what should I have done instead?'), "
                    "keep it with the most recent coach in this channel. If the player clearly switches games or topics, "
                    "route to the matching coach."
                ),
                "criteria": {
                    "wow": (
                        "World of Warcraft (quests, zones, dungeons, raids, specs, talents, gear, "
                        "upgrades, addons, macros, mounts, gold, PvP arenas/BGs, or general MMO questions) "
                        "OR a generic follow-up right after a WoW AI Coach message."
                    ),
                    "fps": (
                        "First-person or tactical shooter coaching (Apex Legends, Marathon, Fortnite, "
                        "Destiny 2, Call of Duty, Halo, THE FINALS, Valorant, CS2, aim, peeks, "
                        "wide/dry peeks, hard cover, shields, armor swaps, reloads, greed looting, "
                        "flanking, ring/storm, controller sensitivity, VOD clip reviews, Active Drill, "
                        "skill pillars, mistake rates) OR a generic follow-up right after an FPS AI Coach card."
                    ),
                },
            }
        },
    }
    req = urllib.request.Request(
        DECISIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        ans = (data.get("answers") or {}).get("coach_route") or {}
        choice = str(ans.get("choice") or fallback).lower()
        conf = float(ans.get("confidence") or 0.0)
        if choice not in ("wow", "fps"):
            choice = fallback
        return choice, conf, elapsed_ms
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        print(f"[discord-bot] decision-1 router fallback to {fallback} ({exc})", file=sys.stderr, flush=True)
        return fallback, 0.0, elapsed_ms


def ask_fps_coach_sync(
    fps_url: str,
    question: str = "",
    audio_b64: Optional[str] = None,
    audio_mime: str = "audio/ogg",
    image_b64: Optional[str] = None,
    reply_context: str = "",
    author: str = "Player",
) -> Dict[str, Any]:
    url = fps_url.rstrip("/") + "/api/chat"
    payload: Dict[str, Any] = {
        "question": question,
        "audioBase64": audio_b64,
        "audioMime": audio_mime,
        "imageBase64": image_b64,
        "replyContext": reply_context,
        "author": author,
        "source": "discord",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=65) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError:
        return {
            "ok": False,
            "error": f"FPS AI Coach ({fps_url}) isn't running right now — open FPS AI Coach on your Mac and try again.",
        }
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")[:300]
        return {"ok": False, "error": f"FPS AI Coach HTTP {err.code}: {raw}"}
    except Exception as exc:
        return {"ok": False, "error": f"FPS AI Coach request failed: {exc}"}


def reset_fps_coach_sync(fps_url: str) -> Tuple[bool, str]:
    url = fps_url.rstrip("/") + "/api/chat/reset"
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300, "Reset FPS AI Coach chat."
    except Exception as exc:
        return False, f"Could not reach FPS AI Coach ({exc})"


def _parse_id_set(raw: str) -> List[str]:
    return [x.strip() for x in re.split(r"[,\s]+", raw or "") if x.strip()]


def _inspect_reply_card_coach(ref_msg: Dict[str, Any]) -> Tuple[Optional[str], str]:
    """Tier 3: inspect replied-to embed/author to see if it's an FPS or WoW card."""
    if not isinstance(ref_msg, dict) or not ref_msg:
        return None, ""
    embeds = ref_msg.get("embeds") or []
    author_name = str((ref_msg.get("author") or {}).get("username") or "")
    title = str(embeds[0].get("title") or "") if embeds else ""
    desc = str(embeds[0].get("description") or "")[:500] if embeds else ""
    footer = str((embeds[0].get("footer") or {}).get("text") or "") if embeds else ""
    haystack = f"{author_name} {title} {footer}".lower()
    summary = f"'{title}': {desc}".strip() if (title or desc) else ""
    if any(tok in haystack for tok in ("fps ai coach", "marathon coach", "active drill", "rubric pillars", "gemini-decision-1")):
        return "fps", summary
    if "wow ai coach" in haystack:
        return "wow", summary
    return None, summary


# ---------------------------------------------------------------------------
# Two-Way Discord Bot Manager
# ---------------------------------------------------------------------------

class DiscordBotManager:
    def __init__(
        self,
        load_env_fn: Callable[[], Dict[str, str]],
        ask_gemini_fn: Callable[..., Dict[str, Any]],
        capture_wow_only_fn: Callable[[], Optional[str]],
        get_session_id_fn: Callable[[], Optional[str]],
        set_session_id_fn: Callable[[Optional[str]], None],
        on_bot_exchange_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
        record_metrics_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
        capture_wow_detailed_fn: Optional[Callable[[], Tuple[Optional[str], Dict[str, float], int]]] = None,
    ) -> None:
        self.load_env = load_env_fn
        self.ask_gemini = ask_gemini_fn
        self.capture_wow_only = capture_wow_only_fn
        self.capture_wow_detailed = capture_wow_detailed_fn
        self.get_session_id = get_session_id_fn
        self.set_session_id = set_session_id_fn
        self.on_bot_exchange = on_bot_exchange_fn
        self.record_metrics = record_metrics_fn

        self.status: Dict[str, Any] = {
            "configured": False,
            "connected": False,
            "username": "",
            "userId": "",
            "soloChannelId": "",
            "brothersChannelId": "",
            "fpsChannelIds": [],
            "wowChannelIds": [],
            "error": "",
        }
        self._task: Optional[asyncio.Task] = None
        self._ws: Optional[AsyncWsClient] = None
        self._hb_task: Optional[asyncio.Task] = None
        self._seq: Optional[int] = None
        self._stop_requested = False
        self._last_channel_coach: Dict[str, Dict[str, Any]] = {}

    def start(self) -> None:
        env = self.load_env()
        token = env.get("DISCORD_BOT_TOKEN", "").strip()
        self.status["configured"] = bool(token)
        if not token:
            self.status["connected"] = False
            self.status["username"] = ""
            self.status["error"] = ""
            return
        self._stop_requested = False
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._run_forever())

    async def restart(self) -> None:
        await self.stop()
        self.start()

    async def stop(self) -> None:
        self._stop_requested = True
        if self._hb_task:
            self._hb_task.cancel()
            self._hb_task = None
        if self._ws:
            await self._ws.close()
            self._ws = None
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except BaseException:
                pass
            self._task = None
        self.status["connected"] = False

    async def _refresh_channel_ids(self, env: Dict[str, str]) -> None:
        loop = asyncio.get_running_loop()
        solo_id = env.get("DISCORD_SOLO_CHANNEL_ID", "").strip()
        if not solo_id and env.get("DISCORD_WEBHOOK_SOLO"):
            solo_id = await loop.run_in_executor(None, resolve_webhook_channel_id, env["DISCORD_WEBHOOK_SOLO"]) or ""
        bro_id = env.get("DISCORD_BROTHERS_CHANNEL_ID", "").strip()
        if not bro_id and env.get("DISCORD_WEBHOOK_URL"):
            bro_id = await loop.run_in_executor(None, resolve_webhook_channel_id, env["DISCORD_WEBHOOK_URL"]) or ""
        fps_ids = _parse_id_set(env.get("DISCORD_FPS_CHANNEL_IDS", ""))
        wow_ids = _parse_id_set(env.get("DISCORD_WOW_CHANNEL_IDS", ""))
        self.status["soloChannelId"] = solo_id
        self.status["brothersChannelId"] = bro_id
        self.status["fpsChannelIds"] = fps_ids
        self.status["wowChannelIds"] = wow_ids

    async def _run_forever(self) -> None:
        backoff = 2
        while not self._stop_requested:
            env = self.load_env()
            token = env.get("DISCORD_BOT_TOKEN", "").strip()
            if not token:
                self.status["configured"] = False
                self.status["connected"] = False
                return

            self.status["configured"] = True
            self.status["error"] = ""
            await self._refresh_channel_ids(env)

            try:
                ws = await AsyncWsClient.connect(GATEWAY_HOST, GATEWAY_PATH)
                self._ws = ws
                self._seq = None

                hello = await asyncio.wait_for(ws.recv_json(), timeout=15)
                if not hello or hello.get("op") != 10:
                    raise RuntimeError("Did not receive Gateway Hello")

                interval_ms = int((hello.get("d") or {}).get("heartbeat_interval", 41250))
                self._hb_task = asyncio.create_task(self._heartbeat_loop(ws, interval_ms / 1000.0))

                await ws.send_json({
                    "op": 2,
                    "d": {
                        "token": token,
                        "intents": GATEWAY_INTENTS,
                        "properties": {
                            "os": sys.platform,
                            "browser": "wow-copilot",
                            "device": "wow-copilot",
                        },
                    },
                })

                backoff = 2
                while not self._stop_requested:
                    event = await ws.recv_json()
                    if event is None:
                        break
                    if "_close_code" in event:
                        code = event["_close_code"]
                        reason = event.get("_close_reason") or ""
                        if code in (4004, 4014):
                            self.status["error"] = f"Discord {code}: {reason}"
                            self._stop_requested = True
                        break
                    if event.get("s") is not None:
                        self._seq = event["s"]

                    op = event.get("op")
                    if op == 1:  # Immediate heartbeat request
                        await ws.send_json({"op": 1, "d": self._seq})
                    elif op == 7:  # Reconnect
                        break
                    elif op == 9:  # Invalid session
                        await asyncio.sleep(2)
                        break
                    elif op == 0:  # Dispatch
                        t = event.get("t")
                        d = event.get("d") or {}
                        if t == "READY":
                            user = d.get("user") or {}
                            self.status["connected"] = True
                            self.status["username"] = user.get("username", "AI Coach")
                            self.status["userId"] = str(user.get("id", ""))
                            self.status["error"] = ""
                            print(
                                f"  Discord 2-Way Bot online:   @{self.status['username']} "
                                f"(Solo ch: {self.status['soloChannelId'] or 'DMs only'})",
                                flush=True,
                            )
                        elif t == "MESSAGE_CREATE":
                            asyncio.create_task(self._handle_message(d))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.status["connected"] = False
                self.status["error"] = str(exc)[:180]
                print(f"[discord-bot] Reconnecting in {backoff}s ({exc})", file=sys.stderr, flush=True)
            finally:
                self.status["connected"] = False
                if self._hb_task:
                    self._hb_task.cancel()
                    self._hb_task = None
                if self._ws:
                    await self._ws.close()
                    self._ws = None

            if not self._stop_requested:
                await asyncio.sleep(backoff)
                backoff = min(30, backoff * 2)

    async def _heartbeat_loop(self, ws: AsyncWsClient, interval_s: float) -> None:
        try:
            await asyncio.sleep(interval_s * 0.5)
            while not ws.closed:
                await ws.send_json({"op": 1, "d": self._seq})
                await asyncio.sleep(interval_s)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    def _should_respond(self, msg: Dict[str, Any]) -> Tuple[bool, str]:
        """Returns (should_reply, cleaned_text)."""
        author = msg.get("author") or {}
        if author.get("bot") or str(author.get("id", "")) == self.status.get("userId"):
            return False, ""

        content = (msg.get("content") or "").strip()
        channel_id = str(msg.get("channel_id") or "")
        is_dm = msg.get("guild_id") is None
        is_solo_channel = bool(self.status.get("soloChannelId")) and channel_id == self.status["soloChannelId"]
        is_fps_channel = channel_id in (self.status.get("fpsChannelIds") or [])
        is_wow_channel = channel_id in (self.status.get("wowChannelIds") or [])

        bot_id = self.status.get("userId", "")
        mentioned = any(str(u.get("id", "")) == bot_id for u in (msg.get("mentions") or []))

        ref_msg = msg.get("referenced_message") or {}
        ref_author = ref_msg.get("author") or {}
        replied_to_bot = (
            bool(ref_author)
            and (
                str(ref_author.get("id", "")) == bot_id
                or bool(ref_author.get("bot"))  # Also catches replies to WoW & FPS webhook cards!
            )
        )

        # Strip @mention tags from prompt text
        cleaned = re.sub(rf"<@!?{re.escape(bot_id)}>", "", content).strip() if bot_id else content
        has_explicit_prefix = bool(re.match(r"^(!fps|/fps|!wow|/wow)\b", cleaned, flags=re.I))

        if is_dm or is_solo_channel or is_fps_channel or is_wow_channel:
            return True, cleaned
        if mentioned or replied_to_bot or has_explicit_prefix:
            return True, cleaned
        return False, ""

    async def _determine_route(
        self,
        channel_id: str,
        text: str,
        ref_msg: Dict[str, Any],
        api_key: str,
    ) -> Tuple[str, str, str, str, float]:
        """
        4-Tier Multi-Coach Router:
          Tier 1: Dedicated channel IDs (DISCORD_FPS_CHANNEL_IDS / DISCORD_WOW_CHANNEL_IDS) -> 0ms
          Tier 2: Explicit command prefix (!fps / !wow) -> 0ms
          Tier 3: Replied-to card embed inspection (FPS vs WoW breakdown card) -> 0ms
          Tier 4: gemini-decision-1 smart intent classifier (mixed channels only) -> ~150ms
        Returns (target_coach, route_reason, stripped_text, reply_summary, router_ms).
        """
        # Tier 2 prefix check first if user explicitly overrides even inside a dedicated channel
        m_fps = re.match(r"^(?:!fps|/fps)\b[:,\s]*(.*)$", text, flags=re.I | re.S)
        if m_fps:
            _, ref_summary = _inspect_reply_card_coach(ref_msg)
            return "fps", "prefix !fps", m_fps.group(1).strip(), ref_summary, 0.0

        m_wow = re.match(r"^(?:!wow|/wow)\b[:,\s]*(.*)$", text, flags=re.I | re.S)
        if m_wow:
            _, ref_summary = _inspect_reply_card_coach(ref_msg)
            return "wow", "prefix !wow", m_wow.group(1).strip(), ref_summary, 0.0

        # Tier 1: Dedicated channel IDs (0ms, 100% deterministic)
        if channel_id in (self.status.get("fpsChannelIds") or []):
            _, ref_summary = _inspect_reply_card_coach(ref_msg)
            return "fps", "channel #fps-coach", text, ref_summary, 0.0

        if channel_id in (self.status.get("wowChannelIds") or []):
            _, ref_summary = _inspect_reply_card_coach(ref_msg)
            return "wow", "channel #wow-coach", text, ref_summary, 0.0

        # Tier 3: Replied-to card embed inspection (0ms, deterministic)
        ref_coach, ref_summary = _inspect_reply_card_coach(ref_msg)
        if ref_coach in ("fps", "wow"):
            return ref_coach, f"reply to {ref_coach.upper()} card", text, ref_summary, 0.0

        # Grab most recent coach card in this channel (within last 30 min) as natural chat context
        recent = self._last_channel_coach.get(channel_id)
        recent_coach: Optional[str] = None
        recent_summary = ""
        if recent and (time.time() - float(recent.get("ts") or 0)) <= 1800:
            recent_coach = recent.get("coach")
            recent_summary = str(recent.get("summary") or "")

        # Tier 4: Smart AI router (gemini-decision-1) for mixed channels (Solo / 3 Bros / DMs)
        if text.strip():
            loop = asyncio.get_running_loop()
            choice, conf, r_ms = await loop.run_in_executor(
                None,
                classify_coach_route_decision1_sync,
                api_key,
                text,
                recent_coach,
                recent_summary,
            )
            effective_summary = ref_summary or (recent_summary if choice == recent_coach else "")
            if choice == "fps" and (conf >= 0.65 or recent_coach == "fps"):
                return "fps", f"decision-1 ({round(conf * 100)}%)", text, effective_summary, r_ms
            if conf > 0:
                return "wow", f"decision-1 ({round(conf * 100)}%)", text, effective_summary, r_ms
            if recent_coach == "fps":
                return "fps", "recent FPS card", text, recent_summary, r_ms
            return "wow", "default (WoW)", text, ref_summary, r_ms

        # Textless voice note / screenshot: follow the most recent coach card in this channel!
        if recent_coach == "fps":
            return "fps", "recent FPS card", text, recent_summary, 0.0
        return "wow", "default (WoW)", text, ref_summary, 0.0

    async def _handle_message(self, msg: Dict[str, Any]) -> None:
        author = msg.get("author") or {}
        ch_id = str(msg.get("channel_id") or "")
        if author.get("bot") or str(author.get("id", "")) == self.status.get("userId"):
            # Track webhook / bot coach cards so the player's next message naturally continues that thread
            card_coach, card_summary = _inspect_reply_card_coach(msg)
            if card_coach in ("fps", "wow") and ch_id:
                self._last_channel_coach[ch_id] = {
                    "coach": card_coach,
                    "summary": card_summary,
                    "ts": time.time(),
                }
            return
        should, text = self._should_respond(msg)
        print(
            f"[discord-bot] Message from {author.get('username')} in ch={ch_id} "
            f"(solo={self.status.get('soloChannelId') or 'none'}) -> {'REPLY' if should else 'ignore'}",
            flush=True,
        )
        if not should:
            return

        t_start = time.perf_counter()
        trace_id = uuid.uuid4().hex[:8]
        timings: Dict[str, float] = {}

        env = self.load_env()
        bot_token = env.get("DISCORD_BOT_TOKEN", "").strip()
        api_key = env.get("GEMINI_API_KEY", "").strip()
        channel_id = str(msg.get("channel_id") or "")
        msg_id = str(msg.get("id") or "")
        author_name = (msg.get("author") or {}).get("global_name") or (msg.get("author") or {}).get("username") or "Player"
        is_solo = bool(self.status.get("soloChannelId")) and channel_id == self.status["soloChannelId"]
        is_dm = msg.get("guild_id") is None
        channel_kind = "dm" if is_dm else ("solo" if is_solo else "server")
        fps_url = (env.get("FPS_COACH_URL") or DEFAULT_FPS_COACH_URL).strip()
        ref_msg = msg.get("referenced_message") or {}

        # Determine target coach via 4-tier router
        route_target, route_reason, routed_text, reply_summary, router_ms = await self._determine_route(
            channel_id, text, ref_msg, api_key
        )
        if router_ms > 0:
            timings["router_decision1_ms"] = router_ms
        print(
            f"[discord-bot] Route [{trace_id}] -> {route_target.upper()} via {route_reason}",
            flush=True,
        )

        # Quick reset command from phone
        if routed_text.lower() in ("!new", "!reset", "/new"):
            loop = asyncio.get_running_loop()
            if route_target == "fps":
                ok_r, msg_r = await loop.run_in_executor(None, reset_fps_coach_sync, fps_url)
                await loop.run_in_executor(
                    None,
                    discord_send_reply_sync,
                    bot_token,
                    channel_id,
                    msg_id,
                    "🎯 Fresh FPS Coach Session" if ok_r else "FPS Coach Reset Error",
                    "Cleared FPS AI Coach chat memory — ready for your next question!" if ok_r else msg_r,
                    "",
                    None,
                    None,
                    0xC8FF00,
                    f"FPS AI Coach · routed via {route_reason}",
                )
            else:
                self.set_session_id(None)
                await loop.run_in_executor(
                    None,
                    discord_send_reply_sync,
                    bot_token,
                    channel_id,
                    msg_id,
                    "Fresh Session Started",
                    "Cleared previous conversation memory — ready for your next question!",
                )
            return

        loop = asyncio.get_running_loop()
        # Fire typing indicator in background so it doesn't delay Gemini (~130ms saved)
        loop.run_in_executor(None, discord_trigger_typing_sync, bot_token, channel_id)

        # Inspect Discord attachments (voice messages audio/ogg OR pasted screenshots image/*)
        audio_b64: Optional[str] = None
        audio_mime = "audio/ogg"
        audio_bytes = 0
        image_b64: Optional[str] = None
        image_bytes = 0

        t_dl = time.perf_counter()
        downloaded_any = False
        for att in msg.get("attachments") or []:
            ctype = str(att.get("content_type") or "").lower()
            fname = str(att.get("filename") or "").lower()
            url = att.get("url")
            if not url:
                continue
            if not audio_b64 and (ctype.startswith("audio/") or fname.endswith((".ogg", ".mp3", ".wav", ".m4a"))):
                downloaded_any = True
                raw = await loop.run_in_executor(None, download_attachment_sync, url)
                if raw:
                    audio_bytes = len(raw)
                    audio_b64 = base64.b64encode(raw).decode("ascii")
                    audio_mime = ctype.split(";", 1)[0] if ctype.startswith("audio/") else "audio/ogg"
            elif not image_b64 and (ctype.startswith("image/") or fname.endswith((".png", ".jpg", ".jpeg", ".webp"))):
                downloaded_any = True
                raw = await loop.run_in_executor(None, download_attachment_sync, url)
                if raw:
                    image_bytes = len(raw)
                    image_b64 = base64.b64encode(raw).decode("ascii")
        if downloaded_any:
            timings["attachment_download_ms"] = round((time.perf_counter() - t_dl) * 1000.0, 1)

        if not routed_text and not audio_b64 and not image_b64:
            return

        # Branch A: Route to FPS AI Coach (localhost:8766/api/chat)
        if route_target == "fps":
            t_fps = time.perf_counter()
            fps_res = await loop.run_in_executor(
                None,
                ask_fps_coach_sync,
                fps_url,
                routed_text,
                audio_b64,
                audio_mime,
                image_b64,
                reply_summary,
                author_name,
            )
            timings["fps_coach_ms"] = round((time.perf_counter() - t_fps) * 1000.0, 1)
            t_rep = time.perf_counter()
            if fps_res.get("ok"):
                rep_ok, _ = await loop.run_in_executor(
                    None,
                    discord_send_reply_sync,
                    bot_token,
                    channel_id,
                    msg_id,
                    fps_res.get("title") or "🎯 FPS AI Coach",
                    fps_res.get("answer") or "",
                    "",
                    fps_res.get("sources") or [],
                    None,
                    0xC8FF00,
                    f"FPS AI Coach · Gemini 4 (routed via {route_reason})",
                )
            else:
                rep_ok, _ = await loop.run_in_executor(
                    None,
                    discord_send_reply_sync,
                    bot_token,
                    channel_id,
                    msg_id,
                    "🎯 FPS AI Coach Unavailable",
                    fps_res.get("error") or "FPS AI Coach failed to respond.",
                    "",
                    None,
                    None,
                    0xFB7185,
                    f"FPS AI Coach · routed via {route_reason}",
                )
            timings["discord_reply_ms"] = round((time.perf_counter() - t_rep) * 1000.0, 1)
            timings["total_e2e_ms"] = round((time.perf_counter() - t_start) * 1000.0, 1)
            if self.record_metrics:
                self.record_metrics({
                    "trace_id": trace_id,
                    "source": "discord_bot_fps",
                    "route_reason": route_reason,
                    "has_audio": bool(audio_b64),
                    "audio_bytes": audio_bytes,
                    "has_image": bool(image_b64),
                    "image_bytes": image_bytes,
                    "discord_channel": channel_kind,
                    "discord_posted": True,
                    "discord_ok": bool(rep_ok),
                    "ok": bool(fps_res.get("ok")),
                    "timings_ms": timings,
                })
            return

        # Branch B: WoW AI Coach (default)
        text = routed_text

        # Text-only by default in Discord; snap live WoW window ONLY when user uses !snap or asks about their screen
        wants_snap = bool(
            re.search(
                r"\b(!snap|snap|screen|minimap|looking at|see my|quest log|tooltip|"
                r"is this an upgrade|an upgrade|where am i|my gear|my stats|my bags|my talents)\b",
                text,
                re.I,
            )
        )
        snapped_live_wow = False
        if not image_b64 and wants_snap:
            t_cap = time.perf_counter()
            if self.capture_wow_detailed:
                wow_shot, cap_detail, cap_bytes = await loop.run_in_executor(None, self.capture_wow_detailed)
                timings["capture_ms"] = round((time.perf_counter() - t_cap) * 1000.0, 1)
                for k, v in (cap_detail or {}).items():
                    if k != "total_ms":
                        timings[f"capture_{k}"] = v
                if wow_shot:
                    image_b64 = wow_shot
                    image_bytes = cap_bytes
                    snapped_live_wow = True
            else:
                wow_shot = await loop.run_in_executor(None, self.capture_wow_only)
                timings["capture_ms"] = round((time.perf_counter() - t_cap) * 1000.0, 1)
                if wow_shot:
                    image_b64 = wow_shot
                    image_bytes = (len(wow_shot) * 3) // 4
                    snapped_live_wow = True

        clean_text = re.sub(r"^!snap\s*", "", text, flags=re.I).strip()

        # Include quoted message context if user replied to a specific earlier card
        ref_msg = msg.get("referenced_message") or {}
        ref_embeds = ref_msg.get("embeds") or []
        if ref_embeds and not self.get_session_id():
            ref_title = ref_embeds[0].get("title", "")
            ref_desc = ref_embeds[0].get("description", "")[:500]
            clean_text = f"(Replying to earlier card '{ref_title}': {ref_desc})\n\n{clean_text}".strip()

        prev_id = self.get_session_id()
        model = env.get("DEFAULT_MODEL") or "gemini-4-hydrogen"
        thinking = env.get("DEFAULT_THINKING") or "low"

        res = await loop.run_in_executor(
            None,
            self.ask_gemini,
            api_key,
            model,
            f"Message sent from Discord by {author_name}.",
            clean_text,
            audio_b64,
            audio_mime,
            image_b64,
            True,
            thinking,
            prev_id,
            trace_id,
        )

        # Auto-recover if previous_interaction_id expired
        if not res.get("ok") and prev_id and re.search(r"interaction|not found|404|403", res.get("error", ""), re.I):
            first_attempt_ms = (res.get("timingsMs") or {}).get("gemini_api_ms", 0.0)
            self.set_session_id(None)
            res = await loop.run_in_executor(
                None,
                self.ask_gemini,
                api_key,
                model,
                f"Message sent from Discord by {author_name}.",
                clean_text,
                audio_b64,
                audio_mime,
                image_b64,
                True,
                thinking,
                None,
                trace_id,
            )
            timings["gemini_retry_ms"] = first_attempt_ms

        g_timings = res.get("timingsMs") or {}
        if "gemini_api_ms" in g_timings:
            timings["gemini_api_ms"] = g_timings["gemini_api_ms"]
        if "parse_ms" in g_timings:
            timings["parse_ms"] = g_timings["parse_ms"]

        if not res.get("ok"):
            t_rep = time.perf_counter()
            rep_ok, _ = await loop.run_in_executor(
                None,
                discord_send_reply_sync,
                bot_token,
                channel_id,
                msg_id,
                "Coach Error",
                res.get("error") or "Gemini request failed.",
            )
            timings["discord_reply_ms"] = round((time.perf_counter() - t_rep) * 1000.0, 1)
            timings["total_e2e_ms"] = round((time.perf_counter() - t_start) * 1000.0, 1)
            if self.record_metrics:
                self.record_metrics({
                    "trace_id": trace_id,
                    "source": "discord_bot",
                    "model": model,
                    "thinking_level": thinking,
                    "search_enabled": True,
                    "search_triggered": False,
                    "has_audio": bool(audio_b64),
                    "audio_bytes": audio_bytes,
                    "has_image": bool(image_b64),
                    "image_bytes": image_bytes,
                    "discord_channel": channel_kind,
                    "discord_posted": True,
                    "discord_ok": bool(rep_ok),
                    "ok": False,
                    "error_kind": "gemini_error",
                    "timings_ms": timings,
                })
            return

        if res.get("interactionId"):
            self.set_session_id(res["interactionId"])

        attach_img = image_b64 if (snapped_live_wow and res.get("includeScreenshot", True)) else None
        t_rep = time.perf_counter()
        rep_ok, _ = await loop.run_in_executor(
            None,
            discord_send_reply_sync,
            bot_token,
            channel_id,
            msg_id,
            res.get("title") or "WoW AI Coach",
            res.get("answer") or "",
            res.get("heard") or ("" if not audio_b64 else clean_text),
            res.get("sources") or [],
            attach_img,
            0xF5B942,
            f"WoW AI Coach · Gemini 4 (routed via {route_reason})",
        )
        timings["discord_reply_ms"] = round((time.perf_counter() - t_rep) * 1000.0, 1)
        timings["total_e2e_ms"] = round((time.perf_counter() - t_start) * 1000.0, 1)

        if self.record_metrics:
            self.record_metrics({
                "trace_id": trace_id,
                "source": "discord_bot",
                "model": res.get("model") or model,
                "thinking_level": thinking,
                "search_enabled": True,
                "search_triggered": bool(res.get("searchTriggered", False)),
                "search_queries_count": int(res.get("searchQueriesCount") or 0),
                "has_audio": bool(audio_b64),
                "audio_bytes": audio_bytes or int(res.get("audioBytes") or 0),
                "has_image": bool(image_b64),
                "image_bytes": image_bytes or int(res.get("imageBytes") or 0),
                "image_attached_to_discord": bool(attach_img),
                "callouts_count": len(res.get("callouts") or []),
                "discord_channel": channel_kind,
                "discord_posted": True,
                "discord_ok": bool(rep_ok),
                "ok": True,
                "usage": res.get("usage") or {},
                "timings_ms": timings,
            })

        # Notify open Mac browser UI so the feed stays in sync too
        if self.on_bot_exchange:
            try:
                maybe = self.on_bot_exchange({
                    "type": "discord_bot_reply",
                    "traceId": trace_id,
                    "timingsMs": timings,
                    "author": author_name,
                    "question": res.get("heard") or clean_text,
                    "title": res.get("title") or "WoW AI Coach",
                    "answer": res.get("answer") or "",
                    "interactionId": res.get("interactionId"),
                    "sources": res.get("sources") or [],
                    "model": res.get("model") or model,
                })
                if asyncio.iscoroutine(maybe):
                    await maybe
            except Exception:
                pass
