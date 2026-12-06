#!/usr/bin/env python3
"""
Zero-dependency Discord Gateway v10 Bot for WoW AI Co-Pilot.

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
DISCORD_USER_AGENT = "DiscordBot (https://github.com/StoicalZebra/gaming-ai-coaches, 2.0)"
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
        "title": (title or "WoW AI Coach")[:256],
        "description": "\n\n".join(parts)[:4000] or "(Empty response)",
        "color": 0xF5B942,
        "footer": {"text": "WoW AI Coach · Gemini 4 (2-Way Bot)"},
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
            "error": "",
        }
        self._task: Optional[asyncio.Task] = None
        self._ws: Optional[AsyncWsClient] = None
        self._hb_task: Optional[asyncio.Task] = None
        self._seq: Optional[int] = None
        self._stop_requested = False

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
        self.status["soloChannelId"] = solo_id
        self.status["brothersChannelId"] = bro_id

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
                            self.status["username"] = user.get("username", "AI CoPilot")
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

        bot_id = self.status.get("userId", "")
        mentioned = any(str(u.get("id", "")) == bot_id for u in (msg.get("mentions") or []))

        ref_msg = msg.get("referenced_message") or {}
        ref_author = ref_msg.get("author") or {}
        replied_to_bot = (
            bool(ref_author)
            and (
                str(ref_author.get("id", "")) == bot_id
                or bool(ref_author.get("bot"))  # Also catches replies to our WoW AI Co-Pilot webhook cards!
            )
        )

        # Strip @mention tags from prompt text
        cleaned = re.sub(rf"<@!?{re.escape(bot_id)}>", "", content).strip() if bot_id else content

        if is_dm or is_solo_channel:
            return True, cleaned
        if mentioned or replied_to_bot:
            return True, cleaned
        return False, ""

    async def _handle_message(self, msg: Dict[str, Any]) -> None:
        author = msg.get("author") or {}
        if author.get("bot") or str(author.get("id", "")) == self.status.get("userId"):
            return
        should, text = self._should_respond(msg)
        ch_id = str(msg.get("channel_id") or "")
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

        # Quick reset command from phone
        if text.lower() in ("!new", "!reset", "/new"):
            self.set_session_id(None)
            loop = asyncio.get_running_loop()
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

        if not text and not audio_b64 and not image_b64:
            return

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
