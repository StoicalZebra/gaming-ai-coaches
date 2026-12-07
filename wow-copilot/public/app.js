/**
 * WoW AI Coach — Gemini 4 Voice-to-Visual + Discord Auto-Post Client
 *
 * Flow:
 *  1. User holds global hotkey (Right Option), controller combo (L1+R1), Space, or Hold button.
 *  2. Captures a crisp native macOS screenshot (/api/capture) right on press + records 16kHz WAV audio.
 *  3. On release, verifies real speech energy (ignores empty taps/clicks) and sends voice + screenshot
 *     to Gemini 4 (/api/ask) with Google Search grounding & visual callout coordinates.
 *  4. Draws high-contrast highlight boxes & callout labels on the screenshot, displays the card,
 *     and auto-posts the formatted Markdown answer + annotated screenshot straight to Discord!
 */

const CALLOUT_COLORS = ['#f5b942', '#38bdf8', '#34d399', '#fb7185', '#c084fc'];

const el = {
  pillApi: document.getElementById('pill-api'),
  pillDiscord: document.getElementById('pill-discord'),
  pillBot: document.getElementById('pill-bot'),
  pillBridge: document.getElementById('pill-bridge'),
  pillGamepad: document.getElementById('pill-gamepad'),
  banner: document.getElementById('accessibility-banner'),
  btnDismissBanner: document.getElementById('btn-dismiss-banner'),
  btnSettings: document.getElementById('btn-settings'),
  btnCloseSettings: document.getElementById('btn-close-settings'),
  btnSaveSettings: document.getElementById('btn-save-settings'),
  settingsModal: document.getElementById('settings-modal'),
  settingsStatus: document.getElementById('settings-status'),
  inpApiKey: document.getElementById('inp-apikey'),
  inpPlayer: document.getElementById('inp-player'),
  selModel: document.getElementById('sel-model'),
  selThinking: document.getElementById('sel-thinking'),
  chkSearch: document.getElementById('chk-search'),
  inpDiscord: document.getElementById('inp-discord'),
  inpDiscordSolo: document.getElementById('inp-discord-solo'),
  inpDiscordLabel1: document.getElementById('inp-discord-label1'),
  inpDiscordLabel2: document.getElementById('inp-discord-label2'),
  inpBotToken: document.getElementById('inp-bot-token'),
  inpSystem: document.getElementById('inp-system'),
  btnArmMic: document.getElementById('btn-arm-mic'),
  btnTestCapture: document.getElementById('btn-test-capture'),
  btnShareBrowser: document.getElementById('btn-share-browser'),
  annotatedPreview: document.getElementById('annotated-preview'),
  screenVideo: document.getElementById('screen-video'),
  previewPlaceholder: document.getElementById('preview-placeholder'),
  captureCanvas: document.getElementById('capture-canvas'),
  annotateCanvas: document.getElementById('annotate-canvas'),
  pttOverlay: document.getElementById('ptt-overlay'),
  thinkingOverlay: document.getElementById('thinking-overlay'),
  btnPtt: document.getElementById('btn-ptt'),
  pttHint: document.getElementById('ptt-hint'),
  micMeter: document.getElementById('mic-meter'),
  chkAutoDiscord: document.getElementById('chk-auto-discord'),
  chkIncludeShot: document.getElementById('chk-include-shot'),
  chkChimes: document.getElementById('chk-chimes'),
  selDiscordChannel: document.getElementById('sel-discord-channel'),
  selCapture: document.getElementById('sel-capture'),
  selMic: document.getElementById('sel-mic'),
  selHotkey: document.getElementById('sel-hotkey'),
  selController: document.getElementById('sel-controller'),
  transcript: document.getElementById('transcript'),
  btnNewChat: document.getElementById('btn-new-chat'),
  btnClearLog: document.getElementById('btn-clear-log'),
  textForm: document.getElementById('text-form'),
  textInput: document.getElementById('text-input'),
  btnSendText: document.getElementById('btn-send-text'),
};

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

const state = {
  hasApiKey: false,
  discordConfigured: false,
  discordChannels: {
    primary: { label: 'Brothers', configured: false, masked: '' },
    solo: { label: 'Solo', configured: false, masked: '' },
  },
  discordChannel: localStorage.getItem('wow_discord_channel') || 'primary',
  playerName: '',
  model: localStorage.getItem('wow_g4_model') || 'gemini-4-hydrogen',
  thinkingLevel: localStorage.getItem('wow_g4_thinking') || 'low',
  enableSearch: localStorage.getItem('wow_g4_search') !== 'false',
  systemExtra: localStorage.getItem('wow_g4_extra') || '',
  captureSource: localStorage.getItem('wow_capture_src') || 'mac_wow',
  hotkey: localStorage.getItem('wow_hotkey') || 'right_option',
  controllerCombo: localStorage.getItem('wow_controller') || 'y_b',
  micDeviceId: localStorage.getItem('wow_mic_id') || '',
  autoDiscord: localStorage.getItem('wow_auto_discord') !== 'false',
  includeShot: localStorage.getItem('wow_include_shot') !== 'false',

  // Conversation continuity (Interactions API previous_interaction_id, persisted across restarts)
  previousInteractionId: localStorage.getItem('wow_prev_interaction_id') || null,

  // Bridge WebSocket
  bridgeWs: null,

  // Media
  screenStream: null,
  micStream: null,
  micCtx: null,
  micWorklet: null,
  micSink: null,
  chimeCtx: null,

  // PTT recording buffers
  pttActive: false,
  busy: false,
  pttIgnoreUntil: 0,
  pttStartedAt: 0,
  pttChunks: [],
  pttPeakRms: 0,
  pendingCapturePromise: null,
};

// ---------------------------------------------------------------------------
// UI Helpers
// ---------------------------------------------------------------------------

function setPill(node, text, variant) {
  node.className = `pill pill-${variant}`;
  node.innerHTML = `<span class="dot"></span>${escapeHtml(text)}`;
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function renderSimpleMarkdown(md) {
  let html = escapeHtml(md || '');
  // Links [text](url)
  html = html.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noreferrer">$1</a>'
  );
  // Bold **text**
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  // Inline code `code`
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
  return html;
}

function addSystemMessage(text) {
  const div = document.createElement('div');
  div.className = 'msg msg-system';
  div.textContent = text;
  el.transcript.appendChild(div);
  el.transcript.scrollTop = el.transcript.scrollHeight;
  return div;
}

function showPreviewImage(base64Jpeg) {
  el.screenVideo.classList.remove('active');
  el.previewPlaceholder.classList.add('hidden');
  el.annotatedPreview.src = `data:image/jpeg;base64,${base64Jpeg}`;
  el.annotatedPreview.classList.remove('hidden');
}

function playChime(isStart) {
  if (!el.chkChimes.checked) return;
  try {
    if (!state.chimeCtx) {
      state.chimeCtx = new AudioContext();
    }
    if (state.chimeCtx.state === 'suspended') {
      state.chimeCtx.resume().catch(() => {});
    }
    const ctx = state.chimeCtx;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    const now = ctx.currentTime;
    if (isStart) {
      osc.frequency.setValueAtTime(520, now);
      osc.frequency.exponentialRampToValueAtTime(720, now + 0.055);
    } else {
      osc.frequency.setValueAtTime(560, now);
      osc.frequency.exponentialRampToValueAtTime(380, now + 0.055);
    }
    gain.gain.setValueAtTime(0.045, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.07);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.075);
  } catch {
    // ignore autoplay restriction
  }
}

function updatePttHint() {
  const hkLabel = el.selHotkey.options[el.selHotkey.selectedIndex]?.text || state.hotkey;
  const gpLabel = el.selController.options[el.selController.selectedIndex]?.text || state.controllerCombo;
  if (!state.micStream) {
    el.pttHint.textContent = `Click Enable Mic first · then hold ${hkLabel} or ${gpLabel}`;
  } else {
    el.pttHint.textContent = `Mic Ready · Hold button, Space (focused), ${hkLabel}, or ${gpLabel}`;
  }
}

function makeTraceId() {
  const bytes = new Uint8Array(4);
  if (window.crypto?.getRandomValues) {
    window.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 4; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

function roundMs(ms) {
  return Math.round(Math.max(0, Number(ms) || 0) * 10) / 10;
}

function formatDurationCompact(ms) {
  if (!Number.isFinite(ms)) return '';
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`;
}

function formatTimingSummary(timings) {
  if (!timings || !Number.isFinite(timings.total_e2e_ms)) return '';
  const bits = [`${formatDurationCompact(timings.total_e2e_ms)} total`];
  if (Number.isFinite(timings.gemini_api_ms)) {
    bits.push(`Gemini ${formatDurationCompact(timings.gemini_api_ms)}`);
  }
  if (Number.isFinite(timings.annotate_ms) && timings.annotate_ms > 0) {
    bits.push(`Annotate ${formatDurationCompact(timings.annotate_ms)}`);
  }
  const disc = timings.discord_post_ms ?? timings.discord_reply_ms;
  if (Number.isFinite(disc) && disc > 0) {
    bits.push(`Discord ${formatDurationCompact(disc)}`);
  }
  return bits.join(' · ');
}

function reportLatencyMetrics(payload) {
  fetch('/api/metrics', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).catch(() => {});
}

// ---------------------------------------------------------------------------
// Screen Capture (Native macOS screencapture OR Browser Window Picker)
// ---------------------------------------------------------------------------

async function captureCurrentScreenWithTiming() {
  const t0 = performance.now();
  if (state.captureSource === 'none') {
    return { imageBase64: null, bytes: 0, timingsMs: { total_ms: 0 } };
  }

  if (state.captureSource === 'browser') {
    if (!state.screenStream || el.screenVideo.readyState < 2) {
      return { imageBase64: null, bytes: 0, timingsMs: { total_ms: roundMs(performance.now() - t0) } };
    }
    const vw = el.screenVideo.videoWidth;
    const vh = el.screenVideo.videoHeight;
    if (!vw || !vh) {
      return { imageBase64: null, bytes: 0, timingsMs: { total_ms: roundMs(performance.now() - t0) } };
    }
    const scale = Math.min(1, 1600 / vw);
    const w = Math.round(vw * scale);
    const h = Math.round(vh * scale);
    el.captureCanvas.width = w;
    el.captureCanvas.height = h;
    el.captureCanvas.getContext('2d').drawImage(el.screenVideo, 0, 0, w, h);
    const b64 = el.captureCanvas.toDataURL('image/jpeg', 0.86).split(',')[1];
    return {
      imageBase64: b64,
      bytes: Math.floor((b64.length * 3) / 4),
      timingsMs: { total_ms: roundMs(performance.now() - t0) },
    };
  }

  // Native macOS silent capture via /api/capture (WoW Window Only or Full Display)
  const mode = state.captureSource === 'mac_wow' ? 'wow' : 'display';
  const display = state.captureSource === 'mac_2' ? 2 : 1;
  try {
    const res = await fetch('/api/capture', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, display }),
    });
    const data = await res.json();
    const totalMs = roundMs(performance.now() - t0);
    if (!data.ok) {
      addSystemMessage(data.error || 'Native macOS screen capture failed.');
      return { imageBase64: null, bytes: 0, timingsMs: { ...(data.timingsMs || {}), total_ms: totalMs } };
    }
    state.lastCaptureTarget = data.capturedTarget || '';
    return {
      imageBase64: data.imageBase64,
      bytes: Number(data.bytes || 0),
      timingsMs: { ...(data.timingsMs || {}), total_ms: totalMs },
    };
  } catch (err) {
    addSystemMessage(`Screen capture error: ${err.message}`);
    return { imageBase64: null, bytes: 0, timingsMs: { total_ms: roundMs(performance.now() - t0) } };
  }
}

async function captureCurrentScreenBase64() {
  const res = await captureCurrentScreenWithTiming();
  return res.imageBase64;
}

async function toggleBrowserScreenShare() {
  if (state.screenStream) {
    state.screenStream.getTracks().forEach((t) => t.stop());
    state.screenStream = null;
    el.screenVideo.srcObject = null;
    el.screenVideo.classList.remove('active');
    el.btnShareBrowser.textContent = 'Pick Browser Window';
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { frameRate: { ideal: 15 }, width: { ideal: 1920 }, height: { ideal: 1080 } },
      audio: false,
    });
    state.screenStream = stream;
    el.screenVideo.srcObject = stream;
    el.annotatedPreview.classList.add('hidden');
    el.previewPlaceholder.classList.add('hidden');
    el.screenVideo.classList.add('active');
    el.btnShareBrowser.textContent = 'Stop Window Share';
    const [track] = stream.getVideoTracks();
    if (track) track.addEventListener('ended', () => toggleBrowserScreenShare());
  } catch (err) {
    addSystemMessage(`Window picker cancelled: ${err.message}`);
  }
}

// ---------------------------------------------------------------------------
// Visual Callout Annotator (draws glowing boxes + numbered labels on JPEG)
// ---------------------------------------------------------------------------

async function renderAnnotatedScreenshot(rawBase64, callouts) {
  if (!rawBase64) return null;
  if (!callouts || callouts.length === 0) return rawBase64;

  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const canvas = el.annotateCanvas;
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(img, 0, 0);

      const W = canvas.width;
      const H = canvas.height;
      const lineW = Math.max(3, Math.round(W / 320));
      const fontSize = Math.max(15, Math.round(W / 68));
      ctx.font = `700 ${fontSize}px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif`;

      callouts.forEach((c, idx) => {
        const [ymin, xmin, ymax, xmax] = c.box_2d;
        const x = (xmin / 1000) * W;
        const y = (ymin / 1000) * H;
        const bw = Math.max(24, ((xmax - xmin) / 1000) * W);
        const bh = Math.max(24, ((ymax - ymin) / 1000) * H);
        const color = CALLOUT_COLORS[idx % CALLOUT_COLORS.length];

        // Outer shadow glow + rounded highlight box
        ctx.save();
        ctx.shadowColor = 'rgba(0,0,0,0.85)';
        ctx.shadowBlur = 10;
        ctx.strokeStyle = color;
        ctx.lineWidth = lineW;
        drawRoundedRect(ctx, x, y, bw, bh, Math.max(6, lineW * 2));
        ctx.stroke();

        // Soft tint fill
        ctx.shadowBlur = 0;
        ctx.fillStyle = hexToRgba(color, 0.14);
        drawRoundedRect(ctx, x, y, bw, bh, Math.max(6, lineW * 2));
        ctx.fill();

        // Crisp label pill above (or below if near top edge)
        const labelText = `${idx + 1}. ${c.label || 'Look here'}`;
        const padX = Math.round(fontSize * 0.55);
        const pillH = Math.round(fontSize * 1.65);
        const pillW = Math.ceil(ctx.measureText(labelText).width) + padX * 2;
        const pillX = Math.min(Math.max(8, x), W - pillW - 8);
        const pillY = y - pillH - 6 >= 8 ? y - pillH - 6 : Math.min(H - pillH - 8, y + bh + 6);

        ctx.fillStyle = 'rgba(11, 14, 20, 0.92)';
        drawRoundedRect(ctx, pillX, pillY, pillW, pillH, 8);
        ctx.fill();
        ctx.strokeStyle = color;
        ctx.lineWidth = Math.max(2, Math.round(lineW * 0.65));
        drawRoundedRect(ctx, pillX, pillY, pillW, pillH, 8);
        ctx.stroke();

        ctx.fillStyle = color;
        ctx.textBaseline = 'middle';
        ctx.fillText(labelText, pillX + padX, pillY + pillH / 2 + 1);
        ctx.restore();
      });

      const annotated = canvas.toDataURL('image/jpeg', 0.88).split(',')[1];
      resolve(annotated);
    };
    img.onerror = () => resolve(rawBase64);
    img.src = `data:image/jpeg;base64,${rawBase64}`;
  });
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
}

function hexToRgba(hex, alpha) {
  const clean = hex.replace('#', '');
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

// ---------------------------------------------------------------------------
// Microphone Capture (16kHz PCM -> clean standard WAV clip)
// ---------------------------------------------------------------------------

async function refreshMicDevices() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const inputs = devices.filter((d) => d.kind === 'audioinput');
    const prev = state.micDeviceId || '';
    el.selMic.innerHTML = '<option value="">System Default Mic</option>';
    for (const d of inputs) {
      const opt = document.createElement('option');
      opt.value = d.deviceId;
      opt.textContent = d.label || `Microphone (${d.deviceId.slice(0, 6)})`;
      el.selMic.appendChild(opt);
    }
    el.selMic.value = inputs.some((d) => d.deviceId === prev) ? prev : '';
  } catch {
    // ignore
  }
}

async function startMicCapture() {
  if (state.micStream) return true;
  const audioConstraints = {
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
    channelCount: 1,
  };
  if (state.micDeviceId) {
    audioConstraints.deviceId = { exact: state.micDeviceId };
  }

  try {
    state.micStream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints });
  } catch {
    delete audioConstraints.deviceId;
    state.micDeviceId = '';
    localStorage.removeItem('wow_mic_id');
    state.micStream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints });
  }

  await refreshMicDevices();

  state.micCtx = new AudioContext();
  if (state.micCtx.state === 'suspended') {
    await state.micCtx.resume();
  }
  await state.micCtx.audioWorklet.addModule('/audio-worklet.js');
  const source = state.micCtx.createMediaStreamSource(state.micStream);
  state.micWorklet = new AudioWorkletNode(state.micCtx, 'pcm16-capture-processor');

  // Silent output sink keeps Chrome/Safari AudioWorklet actively pulling mic frames
  state.micSink = state.micCtx.createGain();
  state.micSink.gain.value = 0;

  state.micWorklet.port.onmessage = (event) => {
    const { pcm, rms } = event.data;
    const pct = Math.min(100, Math.round(rms * 350));
    el.micMeter.style.width = `${pct}%`;

    if (!state.pttActive) return;
    if (performance.now() < state.pttIgnoreUntil) return;

    if (rms > state.pttPeakRms) {
      state.pttPeakRms = rms;
    }
    state.pttChunks.push(new Int16Array(pcm));
  };

  source.connect(state.micWorklet);
  state.micWorklet.connect(state.micSink);
  state.micSink.connect(state.micCtx.destination);

  el.btnArmMic.textContent = 'Mic Ready ✓';
  el.btnArmMic.classList.remove('btn-primary');
  el.btnArmMic.classList.add('btn-ok');
  updatePttHint();
  return true;
}

function stopMicCapture() {
  if (state.micSink) {
    state.micSink.disconnect();
    state.micSink = null;
  }
  if (state.micWorklet) {
    state.micWorklet.disconnect();
    state.micWorklet = null;
  }
  if (state.micCtx) {
    state.micCtx.close().catch(() => {});
    state.micCtx = null;
  }
  if (state.micStream) {
    state.micStream.getTracks().forEach((t) => t.stop());
    state.micStream = null;
  }
  el.micMeter.style.width = '0%';
  el.btnArmMic.textContent = 'Enable Mic';
  el.btnArmMic.classList.remove('btn-ok');
  el.btnArmMic.classList.add('btn-primary');
  updatePttHint();
}

function encodeWavFromInt16Chunks(chunks, sampleRate = 16000) {
  let totalSamples = 0;
  for (const c of chunks) totalSamples += c.length;
  const dataBytes = totalSamples * 2;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeStr = (off, s) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // Linear PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // Byte rate
  view.setUint16(32, 2, true); // Block align
  view.setUint16(34, 16, true); // Bits per sample
  writeStr(36, 'data');
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i++) {
      view.setInt16(offset, chunk[i], true);
      offset += 2;
    }
  }
  return buffer;
}

// ---------------------------------------------------------------------------
// Push-to-Talk -> Native Capture + Gemini 4 -> Annotated Card -> Discord
// ---------------------------------------------------------------------------

async function startPushToTalk(source = 'button') {
  if (state.busy || state.pttActive) return;

  if (!state.hasApiKey) {
    openSettings();
    el.settingsStatus.textContent = 'Add your Gemini API key first.';
    return;
  }

  if (!state.micStream) {
    try {
      await startMicCapture();
    } catch (err) {
      addSystemMessage(`Microphone permission needed: ${err.message}`);
      return;
    }
  }

  state.pttActive = true;
  state.pttStartedAt = performance.now();
  state.pttChunks = [];
  state.pttPeakRms = 0;

  playChime(true);
  // Drop chime tail so chime never enters the recorded voice clip
  state.pttIgnoreUntil = performance.now() + (el.chkChimes.checked ? 160 : 40);

  el.btnPtt.classList.add('recording');
  el.btnPtt.querySelector('.ptt-label').textContent = `RECORDING (${source.toUpperCase()}) — SPEAK NOW`;
  el.pttOverlay.classList.remove('hidden');

  // Immediately capture the screen at the exact moment user pressed PTT!
  state.pendingCapturePromise = captureCurrentScreenWithTiming();
}

async function endPushToTalk(cancel = false) {
  if (!state.pttActive) return;
  state.pttActive = false;

  const tRelease = performance.now();
  const heldMs = tRelease - state.pttStartedAt;
  const chunks = state.pttChunks;
  const peakRms = state.pttPeakRms;
  const capturePromise = state.pendingCapturePromise;

  state.pttChunks = [];
  state.pendingCapturePromise = null;

  el.btnPtt.classList.remove('recording');
  el.pttOverlay.classList.add('hidden');

  if (cancel) {
    el.btnPtt.querySelector('.ptt-label').textContent = 'HOLD TO ASK GEMINI 4';
    return;
  }

  playChime(false);

  // Guard against accidental micro-taps or silent/wrong mic
  if (heldMs < 260 || chunks.length === 0) {
    el.btnPtt.querySelector('.ptt-label').textContent = 'HOLD TO ASK GEMINI 4';
    return;
  }
  if (peakRms < 0.01) {
    el.btnPtt.querySelector('.ptt-label').textContent = 'HOLD TO ASK GEMINI 4';
    addSystemMessage(
      `No speech heard on mic (peak ${(peakRms * 100).toFixed(1)}%). Check the Microphone dropdown and make sure the Mic meter moves when you speak.`
    );
    return;
  }

  const traceId = makeTraceId();
  const tEnc = performance.now();
  const wavBuf = encodeWavFromInt16Chunks(chunks, 16000);
  const audioBase64 = arrayBufferToBase64(wavBuf);
  const audioEncodeMs = roundMs(performance.now() - tEnc);

  const tCapWait = performance.now();
  const captureRes = capturePromise ? await capturePromise : { imageBase64: null, bytes: 0, timingsMs: {} };
  const captureWaitMs = roundMs(performance.now() - tCapWait);

  await submitToGemini({
    source: 'mac_ptt',
    traceId,
    startedAt: tRelease,
    audioEncodeMs,
    audioBytes: wavBuf.byteLength,
    captureWaitMs,
    captureTimings: captureRes?.timingsMs || {},
    captureBytes: captureRes?.bytes || 0,
    audioBase64,
    audioMime: 'audio/wav',
    rawImageBase64: captureRes?.imageBase64 || null,
  });
}

async function submitToGemini({
  source = 'mac_text',
  traceId = makeTraceId(),
  startedAt = performance.now(),
  audioEncodeMs = 0,
  audioBytes = 0,
  captureWaitMs = 0,
  captureTimings = {},
  captureBytes = 0,
  text = '',
  audioBase64 = null,
  audioMime = 'audio/wav',
  rawImageBase64 = null,
}) {
  if (state.busy) return;
  if (!state.hasApiKey) {
    openSettings();
    el.settingsStatus.textContent = 'Add your Gemini API key first.';
    return;
  }

  state.busy = true;
  el.btnPtt.disabled = true;
  el.btnSendText.disabled = true;
  el.btnPtt.classList.add('thinking');
  el.btnPtt.querySelector('.ptt-label').textContent = `ASKING ${state.model.toUpperCase()}…`;
  el.thinkingOverlay.classList.remove('hidden');

  if (rawImageBase64) {
    showPreviewImage(rawImageBase64);
  }

  const timings = {};
  if (audioEncodeMs > 0) timings.audio_encode_ms = audioEncodeMs;
  if (captureWaitMs > 0) timings.capture_wait_ms = captureWaitMs;
  if (captureTimings && typeof captureTimings === 'object') {
    if (Number.isFinite(captureTimings.total_ms) && captureTimings.total_ms > 0) {
      timings.capture_ms = captureTimings.total_ms;
    }
    for (const [k, v] of Object.entries(captureTimings)) {
      if (k !== 'total_ms' && Number.isFinite(v)) {
        timings[`capture_${k}`] = v;
      }
    }
  }

  let askData = null;
  let discordPosted = false;
  let discordOk = false;
  let imageAttachedToDiscord = false;
  let errorKind = '';

  try {
    const sendAsk = async (prevId) => {
      const r = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          traceId,
          model: state.model,
          thinkingLevel: state.thinkingLevel,
          enableSearch: state.enableSearch,
          systemExtra: state.systemExtra,
          text,
          audioBase64,
          audioMime,
          imageBase64: rawImageBase64,
          previousInteractionId: prevId,
        }),
      });
      return r.json();
    };

    const tAsk = performance.now();
    let data = await sendAsk(state.previousInteractionId);
    // Auto-recover cleanly if a saved session ID expired or belongs to a different API key
    if (!data.ok && state.previousInteractionId && /interaction|not found|404|403/i.test(data.error || '')) {
      state.previousInteractionId = null;
      localStorage.removeItem('wow_prev_interaction_id');
      data = await sendAsk(null);
    }
    timings.ask_roundtrip_ms = roundMs(performance.now() - tAsk);
    askData = data;
    if (data?.timingsMs) {
      if (Number.isFinite(data.timingsMs.gemini_api_ms)) timings.gemini_api_ms = data.timingsMs.gemini_api_ms;
      if (Number.isFinite(data.timingsMs.parse_ms)) timings.parse_ms = data.timingsMs.parse_ms;
    }

    if (!data.ok) {
      errorKind = 'gemini_error';
      addSystemMessage(data.error || 'Gemini request failed.');
      return;
    }

    if (data.interactionId) {
      state.previousInteractionId = data.interactionId;
      localStorage.setItem('wow_prev_interaction_id', data.interactionId);
    }

    const baseImage = rawImageBase64 || data.capturedImageBase64 || null;
    let annotatedImage = null;
    if (baseImage) {
      const tAnn = performance.now();
      annotatedImage = await renderAnnotatedScreenshot(baseImage, data.callouts || []);
      timings.annotate_ms = roundMs(performance.now() - tAnn);
    }

    if (annotatedImage) {
      showPreviewImage(annotatedImage);
    }

    const questionText = data.heard || text || '';
    const attachImage =
      el.chkIncludeShot.checked && data.includeScreenshot !== false ? annotatedImage : null;
    imageAttachedToDiscord = Boolean(attachImage);

    const card = renderAnswerCard({
      title: data.title || 'WoW AI Coach',
      question: questionText,
      answer: data.answer || '',
      annotatedImage,
      sources: data.sources || [],
      model: data.model || state.model,
      timingsMs: timings,
    });

    // Auto-post straight to selected Discord channel if enabled & configured!
    if (el.chkAutoDiscord.checked && isActiveDiscordReady()) {
      discordPosted = true;
      const targetName = getActiveDiscordLabel();
      const statusEl = card.querySelector('.discord-status');
      statusEl.textContent = `Posting to ${targetName}…`;
      const tDisc = performance.now();
      const postRes = await postCardToDiscord({
        traceId,
        title: data.title || 'WoW AI Coach',
        question: questionText,
        message: data.answer || '',
        imageBase64: attachImage,
        sources: data.sources || [],
        channel: state.discordChannel,
      });
      timings.discord_roundtrip_ms = roundMs(performance.now() - tDisc);
      if (postRes?.timingsMs) {
        if (Number.isFinite(postRes.timingsMs.discord_post_ms)) {
          timings.discord_post_ms = postRes.timingsMs.discord_post_ms;
        }
        if (Number.isFinite(postRes.timingsMs.discord_http_ms)) {
          timings.discord_http_ms = postRes.timingsMs.discord_http_ms;
        }
      }
      discordOk = Boolean(postRes.ok);
      if (postRes.ok) {
        statusEl.textContent = `✓ Auto-posted to ${targetName}`;
        statusEl.classList.add('badge-discord-ok');
      } else {
        errorKind = 'discord_error';
        statusEl.textContent = `Discord failed: ${postRes.message}`;
      }
    }

    timings.total_e2e_ms = roundMs(performance.now() - startedAt);
    const timingEl = card.querySelector('.card-timing');
    if (timingEl) {
      timingEl.textContent = formatTimingSummary(timings);
    }
  } catch (err) {
    errorKind = 'client_exception';
    addSystemMessage(`Request failed: ${err.message}`);
  } finally {
    if (!Number.isFinite(timings.total_e2e_ms)) {
      timings.total_e2e_ms = roundMs(performance.now() - startedAt);
    }
    reportLatencyMetrics({
      trace_id: traceId,
      source,
      model: askData?.model || state.model,
      thinking_level: state.thinkingLevel,
      search_enabled: state.enableSearch,
      search_triggered: Boolean(askData?.searchTriggered),
      search_queries_count: Number(askData?.searchQueriesCount || 0),
      has_audio: Boolean(audioBase64),
      audio_bytes: audioBytes || Number(askData?.audioBytes || 0),
      has_image: Boolean(rawImageBase64),
      image_bytes: captureBytes || Number(askData?.imageBytes || 0),
      image_attached_to_discord: imageAttachedToDiscord,
      callouts_count: Array.isArray(askData?.callouts) ? askData.callouts.length : 0,
      discord_channel: state.discordChannel,
      discord_posted: discordPosted,
      discord_ok: discordOk,
      ok: Boolean(askData?.ok) && (!discordPosted || discordOk),
      error_kind: errorKind,
      usage: askData?.usage || {},
      timings_ms: timings,
    });
    state.busy = false;
    el.btnPtt.disabled = false;
    el.btnSendText.disabled = false;
    el.btnPtt.classList.remove('thinking');
    el.btnPtt.querySelector('.ptt-label').textContent = 'HOLD TO ASK GEMINI 4';
    el.thinkingOverlay.classList.add('hidden');
  }
}

function renderAnswerCard({ title, question, answer, annotatedImage, sources, model, timingsMs = null }) {
  const card = document.createElement('article');
  card.className = 'msg card-answer';

  const header = document.createElement('div');
  header.className = 'card-header';
  const h3 = document.createElement('h3');
  h3.className = 'card-title';
  h3.textContent = title;
  header.appendChild(h3);

  const postBtn = document.createElement('button');
  postBtn.type = 'button';
  postBtn.className = 'btn btn-secondary btn-sm';
  postBtn.textContent = 'Post to Discord';
  header.appendChild(postBtn);
  card.appendChild(header);

  if (question) {
    const heard = document.createElement('div');
    heard.className = 'card-heard';
    const who = state.playerName ? `${state.playerName}: ` : '';
    heard.textContent = `${who}"${question}"`;
    card.appendChild(heard);
  }

  const body = document.createElement('div');
  body.className = 'card-body';
  body.innerHTML = renderSimpleMarkdown(answer);
  card.appendChild(body);

  if (annotatedImage) {
    const img = document.createElement('img');
    img.className = 'card-thumb';
    img.src = `data:image/jpeg;base64,${annotatedImage}`;
    img.alt = title;
    img.title = 'Click to show in main preview';
    img.addEventListener('click', () => showPreviewImage(annotatedImage));
    card.appendChild(img);
  }

  if (sources && sources.length > 0) {
    const srcRow = document.createElement('div');
    srcRow.className = 'card-sources';
    srcRow.innerHTML =
      '<span>Sources:</span>' +
      sources
        .slice(0, 3)
        .map((s) => `<a href="${escapeHtml(s.url)}" target="_blank" rel="noreferrer">${escapeHtml(s.title)}</a>`)
        .join(' · ');
    card.appendChild(srcRow);
  }

  const footer = document.createElement('div');
  footer.className = 'card-footer';
  const modelSpan = document.createElement('span');
  modelSpan.textContent = model;
  const timingSpan = document.createElement('span');
  timingSpan.className = 'card-timing';
  timingSpan.textContent = formatTimingSummary(timingsMs);
  const statusSpan = document.createElement('span');
  statusSpan.className = 'discord-status';
  statusSpan.textContent = state.discordConfigured ? '' : 'Discord not configured';
  footer.appendChild(modelSpan);
  footer.appendChild(timingSpan);
  footer.appendChild(statusSpan);
  card.appendChild(footer);

  postBtn.addEventListener('click', async () => {
    const channelToUse = state.discordChannel === 'off' ? 'primary' : state.discordChannel;
    const targetName = state.discordChannels[channelToUse]?.label || 'Discord';
    postBtn.disabled = true;
    statusSpan.textContent = `Posting to ${targetName}…`;
    const imgToSend = el.chkIncludeShot.checked ? annotatedImage : null;
    const res = await postCardToDiscord({
      title,
      question,
      message: answer,
      imageBase64: imgToSend,
      sources,
      channel: channelToUse,
    });
    postBtn.disabled = false;
    if (res.ok) {
      statusSpan.textContent = `✓ Posted to ${targetName}`;
      statusSpan.classList.add('badge-discord-ok');
    } else {
      statusSpan.textContent = `Discord error: ${res.message}`;
    }
  });

  el.transcript.appendChild(card);
  el.transcript.scrollTop = el.transcript.scrollHeight;
  return card;
}

async function postCardToDiscord({ traceId = '', title, question, message, imageBase64, sources, channel }) {
  try {
    const res = await fetch('/api/discord/post', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        traceId,
        title,
        question,
        message,
        imageBase64,
        playerName: state.playerName,
        sources,
        channel: channel || state.discordChannel || 'primary',
      }),
    });
    return await res.json();
  } catch (err) {
    return { ok: false, message: err.message };
  }
}

function isActiveDiscordReady() {
  if (state.discordChannel === 'off') return false;
  return Boolean(state.discordChannels[state.discordChannel]?.configured);
}

function getActiveDiscordLabel() {
  if (state.discordChannel === 'off') return 'Off';
  return state.discordChannels[state.discordChannel]?.label || 'Discord';
}

function syncDiscordUi() {
  const ch1 = state.discordChannels.primary || { label: 'Brothers', configured: false };
  const ch2 = state.discordChannels.solo || { label: 'Solo', configured: false };

  el.selDiscordChannel.options[0].text = ch1.configured ? `${ch1.label} ✓` : `${ch1.label} (Not Set)`;
  el.selDiscordChannel.options[1].text = ch2.configured ? `${ch2.label} ✓` : `${ch2.label} (Add in Settings)`;
  el.selDiscordChannel.value = state.discordChannel;

  if (state.discordChannel === 'off') {
    setPill(el.pillDiscord, 'Discord: Off', 'muted');
  } else if (isActiveDiscordReady()) {
    setPill(el.pillDiscord, `Discord: ${getActiveDiscordLabel()}`, 'ok');
  } else {
    setPill(el.pillDiscord, `Discord: ${getActiveDiscordLabel()} (No URL)`, 'warn');
  }
}

// ---------------------------------------------------------------------------
// Local macOS Native Input Bridge WebSocket (/bridge)
// ---------------------------------------------------------------------------

function connectBridgeWs() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${proto}//${location.host}/bridge-v2`);
  state.bridgeWs = ws;

  ws.onopen = () => {
    sendBridgeConfig();
  };

  ws.onmessage = (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }

    if (msg.type === 'bridge_status') {
      const isRunning = msg.running !== false;
      if (isRunning) {
        if (msg.accessibility) {
          setPill(el.pillBridge, 'Bridge: Global PTT Active', 'ok');
          el.banner.classList.add('hidden');
        } else {
          setPill(el.pillBridge, 'Bridge: Needs Accessibility', 'warn');
          el.banner.classList.remove('hidden');
        }
      } else {
        setPill(el.pillBridge, 'Bridge: Stopped', 'warn');
      }

      const controllers = msg.controllers || [];
      if (controllers.length > 0) {
        setPill(el.pillGamepad, `Controller: ${controllers[0]}`, 'ok');
      } else {
        setPill(el.pillGamepad, 'Controller: None', 'muted');
      }
    } else if (msg.type === 'ptt_down') {
      startPushToTalk(msg.source || 'bridge');
    } else if (msg.type === 'ptt_up') {
      endPushToTalk(false);
    } else if (msg.type === 'discord_bot_reply') {
      if (msg.interactionId) {
        state.previousInteractionId = msg.interactionId;
        localStorage.setItem('wow_prev_interaction_id', msg.interactionId);
      }
      renderAnswerCard({
        title: `${msg.title || 'Discord Follow-up'} (via Discord)`,
        question: msg.question ? `${msg.author}: ${msg.question}` : '',
        answer: msg.answer || '',
        annotatedImage: null,
        sources: msg.sources || [],
        model: msg.model || state.model,
        timingsMs: msg.timingsMs || null,
      });
    }
  };

  ws.onclose = () => {
    setPill(el.pillBridge, 'Bridge: Reconnecting…', 'muted');
    setTimeout(connectBridgeWs, 2500);
  };
}

function sendBridgeConfig() {
  if (state.bridgeWs && state.bridgeWs.readyState === WebSocket.OPEN) {
    state.bridgeWs.send(
      JSON.stringify({
        type: 'config',
        hotkey: state.hotkey,
        controllerCombo: state.controllerCombo,
      })
    );
  }
}

// ---------------------------------------------------------------------------
// Config Load / Save
// ---------------------------------------------------------------------------

function syncBotUi(bot) {
  if (!bot || !bot.configured) {
    setPill(el.pillBot, '2-Way Bot: Off', 'muted');
  } else if (bot.connected) {
    setPill(el.pillBot, `2-Way Bot: @${bot.username || 'Online'}`, 'ok');
  } else if (bot.error) {
    setPill(el.pillBot, '2-Way Bot: Error', 'err');
  } else {
    setPill(el.pillBot, '2-Way Bot: Connecting…', 'warn');
  }
}

async function loadServerConfig() {
  try {
    const res = await fetch('/api/config');
    const data = await res.json();
    state.hasApiKey = Boolean(data.hasApiKey);
    state.discordConfigured = Boolean(data.discordConfigured);
    state.playerName = data.playerName || '';
    if (data.discordChannels) {
      state.discordChannels = data.discordChannels;
    }
    if (data.previousInteractionId && !state.previousInteractionId) {
      state.previousInteractionId = data.previousInteractionId;
      localStorage.setItem('wow_prev_interaction_id', data.previousInteractionId);
    }

    setPill(
      el.pillApi,
      state.hasApiKey ? `Gemini 4: ${state.model}` : 'Gemini 4: Add Key',
      state.hasApiKey ? 'ok' : 'warn'
    );
    syncDiscordUi();
    syncBotUi(data.bot);

    if (state.hasApiKey) {
      el.inpApiKey.placeholder = 'Saved locally in .env (leave blank to keep)';
    }
    if (data.hasBotToken) {
      el.inpBotToken.placeholder = 'Saved locally in .env (leave blank to keep)';
    }
    if (state.discordChannels.primary?.masked) {
      el.inpDiscord.placeholder = `Saved (${state.discordChannels.primary.masked})`;
    }
    if (state.discordChannels.solo?.masked) {
      el.inpDiscordSolo.placeholder = `Saved (${state.discordChannels.solo.masked})`;
    }
  } catch (err) {
    addSystemMessage(`Could not reach local server: ${err.message}`);
  }
}

function openSettings() {
  el.settingsStatus.textContent = '';
  el.inpApiKey.value = '';
  el.inpPlayer.value = state.playerName;
  el.selModel.value = state.model;
  el.selThinking.value = state.thinkingLevel;
  el.chkSearch.checked = state.enableSearch;
  el.inpDiscord.value = '';
  el.inpDiscordSolo.value = '';
  el.inpBotToken.value = '';
  el.inpDiscordLabel1.value = state.discordChannels.primary?.label || 'Brothers';
  el.inpDiscordLabel2.value = state.discordChannels.solo?.label || 'Solo';
  el.inpSystem.value = state.systemExtra;
  el.settingsModal.classList.remove('hidden');
}

function closeSettings() {
  el.settingsModal.classList.add('hidden');
}

async function saveSettings() {
  state.model = el.selModel.value;
  state.thinkingLevel = el.selThinking.value;
  state.enableSearch = el.chkSearch.checked;
  state.systemExtra = el.inpSystem.value.trim();
  state.playerName = el.inpPlayer.value.trim();

  localStorage.setItem('wow_g4_model', state.model);
  localStorage.setItem('wow_g4_thinking', state.thinkingLevel);
  localStorage.setItem('wow_g4_search', String(state.enableSearch));
  localStorage.setItem('wow_g4_extra', state.systemExtra);

  const payload = {
    playerName: state.playerName,
    model: state.model,
    thinkingLevel: state.thinkingLevel,
    discordLabel1: el.inpDiscordLabel1.value.trim() || 'Brothers',
    discordLabel2: el.inpDiscordLabel2.value.trim() || 'Solo',
  };
  if (el.inpApiKey.value.trim()) payload.apiKey = el.inpApiKey.value.trim();
  if (el.inpDiscord.value.trim()) payload.discordWebhookUrl = el.inpDiscord.value.trim();
  if (el.inpDiscordSolo.value.trim()) payload.discordWebhookSolo = el.inpDiscordSolo.value.trim();
  if (el.inpBotToken.value.trim()) payload.discordBotToken = el.inpBotToken.value.trim();

  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    state.hasApiKey = Boolean(data.hasApiKey);
    state.discordConfigured = Boolean(data.discordConfigured);
    if (data.discordChannels) {
      state.discordChannels = data.discordChannels;
    }
    setPill(
      el.pillApi,
      state.hasApiKey ? `Gemini 4: ${state.model}` : 'Gemini 4: Add Key',
      state.hasApiKey ? 'ok' : 'warn'
    );
    syncDiscordUi();
    syncBotUi(data.bot);
    if (data.hasBotToken) {
      el.inpBotToken.placeholder = 'Saved locally in .env (leave blank to keep)';
      // Re-check bot connection status a couple seconds after hot-start
      setTimeout(loadServerConfig, 2500);
    }
    if (state.discordChannels.primary?.masked) {
      el.inpDiscord.placeholder = `Saved (${state.discordChannels.primary.masked})`;
    }
    if (state.discordChannels.solo?.masked) {
      el.inpDiscordSolo.placeholder = `Saved (${state.discordChannels.solo.masked})`;
    }
    el.settingsStatus.textContent = 'Saved!';
    setTimeout(() => closeSettings(), 450);
  } catch (err) {
    el.settingsStatus.textContent = `Save failed: ${err.message}`;
  }
}

// ---------------------------------------------------------------------------
// Binary Helper
// ---------------------------------------------------------------------------

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

// ---------------------------------------------------------------------------
// Event Wiring & Boot
// ---------------------------------------------------------------------------

el.btnArmMic.addEventListener('click', async () => {
  if (state.micStream) {
    stopMicCapture();
    return;
  }
  try {
    await startMicCapture();
    addSystemMessage('Microphone armed! Hold your hotkey or controller combo anytime to ask Gemini 4.');
  } catch (err) {
    addSystemMessage(`Microphone permission denied: ${err.message}`);
  }
});

el.btnTestCapture.addEventListener('click', async () => {
  el.btnTestCapture.disabled = true;
  const b64 = await captureCurrentScreenBase64();
  el.btnTestCapture.disabled = false;
  if (b64) {
    showPreviewImage(b64);
    const label = state.lastCaptureTarget ? `Captured: ${state.lastCaptureTarget}` : 'Screen capture looks good!';
    addSystemMessage(label);
  }
});

el.btnShareBrowser.addEventListener('click', toggleBrowserScreenShare);

el.btnPtt.addEventListener('pointerdown', (e) => {
  e.preventDefault();
  startPushToTalk('button');
});
window.addEventListener('pointerup', () => endPushToTalk(false));

window.addEventListener('keydown', (e) => {
  if (e.code === 'Space' && !e.repeat && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
    e.preventDefault();
    startPushToTalk('space');
  }
});
window.addEventListener('keyup', (e) => {
  if (e.code === 'Space' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
    endPushToTalk(false);
  }
});

el.selDiscordChannel.addEventListener('change', () => {
  state.discordChannel = el.selDiscordChannel.value;
  localStorage.setItem('wow_discord_channel', state.discordChannel);
  syncDiscordUi();
});

el.selCapture.value = state.captureSource;
el.btnShareBrowser.classList.toggle('hidden', state.captureSource !== 'browser');
el.selCapture.addEventListener('change', () => {
  state.captureSource = el.selCapture.value;
  localStorage.setItem('wow_capture_src', state.captureSource);
  el.btnShareBrowser.classList.toggle('hidden', state.captureSource !== 'browser');
});

el.selMic.addEventListener('change', async () => {
  state.micDeviceId = el.selMic.value;
  localStorage.setItem('wow_mic_id', state.micDeviceId);
  if (state.micStream) {
    stopMicCapture();
    await startMicCapture();
    addSystemMessage(`Switched mic to: ${el.selMic.options[el.selMic.selectedIndex]?.text || 'Default'}`);
  }
});

el.selHotkey.value = state.hotkey;
el.selHotkey.addEventListener('change', () => {
  state.hotkey = el.selHotkey.value;
  localStorage.setItem('wow_hotkey', state.hotkey);
  sendBridgeConfig();
  updatePttHint();
});

el.selController.value = state.controllerCombo;
el.selController.addEventListener('change', () => {
  state.controllerCombo = el.selController.value;
  localStorage.setItem('wow_controller', state.controllerCombo);
  sendBridgeConfig();
  updatePttHint();
});

el.chkAutoDiscord.checked = state.autoDiscord;
el.chkAutoDiscord.addEventListener('change', () => {
  state.autoDiscord = el.chkAutoDiscord.checked;
  localStorage.setItem('wow_auto_discord', String(state.autoDiscord));
});

el.chkIncludeShot.checked = state.includeShot;
el.chkIncludeShot.addEventListener('change', () => {
  state.includeShot = el.chkIncludeShot.checked;
  localStorage.setItem('wow_include_shot', String(state.includeShot));
});

el.btnSettings.addEventListener('click', openSettings);
el.btnCloseSettings.addEventListener('click', closeSettings);
el.btnSaveSettings.addEventListener('click', saveSettings);
el.btnDismissBanner.addEventListener('click', () => el.banner.classList.add('hidden'));

el.btnNewChat.addEventListener('click', () => {
  state.previousInteractionId = null;
  localStorage.removeItem('wow_prev_interaction_id');
  fetch('/api/session/reset', { method: 'POST' }).catch(() => {});
  addSystemMessage('Started a fresh Gemini 4 conversation session (cleared Mac + Discord memory).');
});

el.btnClearLog.addEventListener('click', () => {
  el.transcript.innerHTML = '';
});

el.textForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = el.textInput.value.trim();
  if (!q || state.busy) return;
  el.textInput.value = '';
  const startedAt = performance.now();
  const traceId = makeTraceId();
  const capRes = await captureCurrentScreenWithTiming();
  await submitToGemini({
    source: 'mac_text',
    traceId,
    startedAt,
    captureTimings: capRes?.timingsMs || {},
    captureBytes: capRes?.bytes || 0,
    text: q,
    rawImageBase64: capRes?.imageBase64 || null,
  });
});

// Theme Switcher (Azeroth Tome / Illuminated Field Guide / Classic Dark)
function applyWowTheme(themeName) {
  const valid = ['azeroth', 'fieldguide', 'dark'];
  const chosen = valid.includes(themeName) ? themeName : 'azeroth';
  document.documentElement.dataset.theme = chosen;
  localStorage.setItem('wow_theme', chosen);
  document.querySelectorAll('#theme-switcher .theme-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.theme === chosen);
  });
}

document.querySelectorAll('#theme-switcher .theme-btn').forEach((btn) => {
  btn.addEventListener('click', () => applyWowTheme(btn.dataset.theme));
});
applyWowTheme(localStorage.getItem('wow_theme') || 'azeroth');

// Boot
await loadServerConfig();
await refreshMicDevices();
connectBridgeWs();
updatePttHint();
if (state.previousInteractionId) {
  addSystemMessage('Resumed your previous Gemini 4 conversation memory (click New Session anytime to start fresh).');
}
