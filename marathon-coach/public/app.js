/**
 * Marathon AI Video Coach — Frontend
 *
 * - Upload MP4/MOV/MKV clips or paste a local/USB path (zero copy for 60-min Xbox USB VODs)
 * - Polls background Gemini 4 Agentic Video analysis jobs cleanly
 * - Draws tactical callout boxes onto extracted ffmpeg keyframes
 * - Clickable timestamp cards jump the HTML5 <video> player straight to that second
 * - Follow-up Coach Q&A via Interactions API previous_interaction_id
 * - Cross-match Habit Tracker & One-Click / Auto Discord posting (Brothers or Solo)
 */

const el = {
  pillApi: document.getElementById('pill-api'),
  pillFfmpeg: document.getElementById('pill-ffmpeg'),
  pillWatcher: document.getElementById('pill-watcher'),
  btnSettings: document.getElementById('btn-settings'),
  btnCloseSettings: document.getElementById('btn-close-settings'),
  btnSaveSettings: document.getElementById('btn-save-settings'),
  settingsModal: document.getElementById('settings-modal'),
  settingsStatus: document.getElementById('settings-status'),
  inpApiKey: document.getElementById('inp-apikey'),
  inpPlayer: document.getElementById('inp-player'),
  selModel: document.getElementById('sel-model'),
  selThinking: document.getElementById('sel-thinking'),
  inpWatchFolder: document.getElementById('inp-watch-folder'),
  inpLabel1: document.getElementById('inp-label1'),
  inpLabel2: document.getElementById('inp-label2'),
  inpDiscord1: document.getElementById('inp-discord1'),
  inpDiscord2: document.getElementById('inp-discord2'),

  dropZone: document.getElementById('drop-zone'),
  fileInput: document.getElementById('file-input'),
  inpFocus: document.getElementById('inp-focus'),
  selDiscord: document.getElementById('sel-discord'),
  selProcessing: document.getElementById('sel-processing'),
  chkFast720: document.getElementById('chk-fast-720'),
  inpLocalPath: document.getElementById('inp-local-path'),
  btnAnalyzePath: document.getElementById('btn-analyze-path'),
  jobStrip: document.getElementById('job-strip'),
  jobStage: document.getElementById('job-stage'),
  chkWatcher: document.getElementById('chk-watcher'),
  watcherPathLabel: document.getElementById('watcher-path-label'),

  habitCount: document.getElementById('habit-count'),
  habitsBody: document.getElementById('habits-body'),
  reviewList: document.getElementById('review-list'),

  emptyStage: document.getElementById('empty-stage'),
  activeReview: document.getElementById('active-review'),
  revGrade: document.getElementById('rev-grade'),
  revTitle: document.getElementById('rev-title'),
  revMeta: document.getElementById('rev-meta'),
  btnPostDiscord: document.getElementById('btn-post-discord'),
  btnDeleteReview: document.getElementById('btn-delete-review'),
  vodPlayer: document.getElementById('vod-player'),
  revSummary: document.getElementById('rev-summary'),
  revStrengths: document.getElementById('rev-strengths'),
  revFixes: document.getElementById('rev-fixes'),
  revTags: document.getElementById('rev-tags'),
  momentsGrid: document.getElementById('moments-grid'),
  followupList: document.getElementById('followup-list'),
  followupForm: document.getElementById('followup-form'),
  inpFollowup: document.getElementById('inp-followup'),
  btnSendFollowup: document.getElementById('btn-send-followup'),
  annotateCanvas: document.getElementById('annotate-canvas'),
};

const state = {
  hasApiKey: false,
  playerName: '',
  watchFolder: '',
  watcherEnabled: false,
  model: localStorage.getItem('mc_model') || 'gemini-4-hydrogen',
  thinking: localStorage.getItem('mc_thinking') || 'high',
  discordChannel: localStorage.getItem('mc_discord_ch') || 'off',
  discordChannels: {
    primary: { label: 'Brothers', configured: false, masked: '' },
    solo: { label: 'Solo', configured: false, masked: '' },
  },
  reviews: [],
  habits: null,
  activeReviewId: null,
  activeAnnotatedLeadFrame: null,
  activeJobId: null,
};

function setPill(node, text, variant) {
  node.className = `pill pill-${variant}`;
  node.innerHTML = `<span class="dot"></span>${escapeHtml(text)}`;
}

function escapeHtml(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function fmtDuration(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

// ---------------------------------------------------------------------------
// Annotate Extracted Keyframes with Tactical Callout Box
// ---------------------------------------------------------------------------

async function annotateFrameUrl(url, callout) {
  if (!callout || !callout.box_2d) return null;
  return new Promise((resolve) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      const c = el.annotateCanvas;
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      const ctx = c.getContext('2d');
      ctx.drawImage(img, 0, 0);

      const W = c.width;
      const H = c.height;
      const [ymin, xmin, ymax, xmax] = callout.box_2d;
      const x = (xmin / 1000) * W;
      const y = (ymin / 1000) * H;
      const bw = Math.max(26, ((xmax - xmin) / 1000) * W);
      const bh = Math.max(26, ((ymax - ymin) / 1000) * H);
      const lineW = Math.max(3, Math.round(W / 300));
      const fontSize = Math.max(16, Math.round(W / 62));

      ctx.save();
      ctx.strokeStyle = '#c8ff00';
      ctx.lineWidth = lineW;
      ctx.shadowColor = 'rgba(0,0,0,0.9)';
      ctx.shadowBlur = 10;
      ctx.strokeRect(x, y, bw, bh);

      ctx.shadowBlur = 0;
      ctx.fillStyle = 'rgba(200, 255, 0, 0.12)';
      ctx.fillRect(x, y, bw, bh);

      const label = callout.label || 'Key detail';
      ctx.font = `800 ${fontSize}px -apple-system, BlinkMacSystemFont, sans-serif`;
      const padX = Math.round(fontSize * 0.5);
      const pillH = Math.round(fontSize * 1.6);
      const pillW = Math.ceil(ctx.measureText(label).width) + padX * 2;
      const px = Math.min(Math.max(8, x), W - pillW - 8);
      const py = y - pillH - 6 >= 8 ? y - pillH - 6 : Math.min(H - pillH - 8, y + bh + 6);

      ctx.fillStyle = 'rgba(8, 10, 13, 0.92)';
      ctx.fillRect(px, py, pillW, pillH);
      ctx.strokeStyle = '#c8ff00';
      ctx.lineWidth = Math.max(2, Math.round(lineW * 0.65));
      ctx.strokeRect(px, py, pillW, pillH);
      ctx.fillStyle = '#c8ff00';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, px + padX, py + pillH / 2 + 1);
      ctx.restore();

      resolve(c.toDataURL('image/jpeg', 0.88));
    };
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

// ---------------------------------------------------------------------------
// API Calls & Polling
// ---------------------------------------------------------------------------

async function loadConfig() {
  const res = await fetch('/api/config');
  const data = await res.json();
  state.hasApiKey = Boolean(data.hasApiKey);
  state.playerName = data.playerName || '';
  state.watchFolder = data.watchFolder || '';
  state.watcherEnabled = Boolean(data.watcherEnabled);
  if (data.discordChannels) state.discordChannels = data.discordChannels;

  setPill(
    el.pillApi,
    state.hasApiKey ? `Gemini 4: ${state.model}` : 'Gemini 4: Add API Key',
    state.hasApiKey ? 'ok' : 'warn'
  );
  setPill(
    el.pillFfmpeg,
    data.ffmpegAvailable ? 'ffmpeg: Ready' : 'ffmpeg: Missing',
    data.ffmpegAvailable ? 'ok' : 'warn'
  );
  syncWatcherUi();
  syncDiscordSelect();

  if (state.hasApiKey) el.inpApiKey.placeholder = 'Saved locally in .env (leave blank to keep)';
  if (state.discordChannels.primary?.masked) el.inpDiscord1.placeholder = `Saved (${state.discordChannels.primary.masked})`;
  if (state.discordChannels.solo?.masked) el.inpDiscord2.placeholder = `Saved (${state.discordChannels.solo.masked})`;
}

function syncDiscordSelect() {
  const ch1 = state.discordChannels.primary || { label: 'Brothers', configured: false };
  const ch2 = state.discordChannels.solo || { label: 'Solo', configured: false };
  el.selDiscord.options[0].text = ch2.configured ? `${ch2.label} ✓` : `${ch2.label} (Set in Settings)`;
  el.selDiscord.options[1].text = ch1.configured ? `${ch1.label} ✓` : `${ch1.label} (Set in Settings)`;
  el.selDiscord.value = state.discordChannel;
}

function syncWatcherUi() {
  el.chkWatcher.checked = state.watcherEnabled;
  if (state.watchFolder) {
    el.watcherPathLabel.textContent = `Watching: ${state.watchFolder}`;
  } else {
    el.watcherPathLabel.textContent = 'No watch folder set — configure Xbox OneDrive folder in Settings';
  }
  setPill(
    el.pillWatcher,
    state.watcherEnabled ? 'Auto-Watch: Active' : 'Auto-Watch: Off',
    state.watcherEnabled ? 'ok' : 'muted'
  );
}

async function loadReviews(selectId = null, { background = false } = {}) {
  const res = await fetch('/api/reviews');
  const data = await res.json();
  const nextReviews = data.reviews || [];
  const prevSig = state.reviews.map((r) => `${r.id}:${(r.followUps || []).length}`).join('|');
  const nextSig = nextReviews.map((r) => `${r.id}:${(r.followUps || []).length}`).join('|');

  if (background && prevSig === nextSig) {
    return;
  }

  state.reviews = nextReviews;
  state.habits = data.habits || null;

  renderHabits();
  renderReviewList();

  if (selectId) {
    openReview(selectId);
  } else if (background) {
    // Never reload or interrupt the active video player during background polling
    if (!state.activeReviewId && state.reviews.length > 0) {
      openReview(state.reviews[0].id);
    }
  } else if (state.activeReviewId && state.reviews.some((r) => r.id === state.activeReviewId)) {
    openReview(state.activeReviewId);
  } else if (state.reviews.length > 0 && !state.activeReviewId) {
    openReview(state.reviews[0].id);
  }
}

function renderHabits() {
  const h = state.habits;
  if (!h || h.totalReviews === 0) {
    el.habitCount.textContent = '0 runs';
    el.habitsBody.innerHTML =
      '<p class="muted">Review a couple of clips and recurring patterns will appear here.</p>';
    return;
  }
  el.habitCount.textContent = `${h.totalReviews} run${h.totalReviews === 1 ? '' : 's'}`;
  const parts = [];
  if (h.recentGrades.length) {
    parts.push(
      `<div><span class="muted">Recent grades:</span> <strong>${h.recentGrades.slice(0, 6).map(escapeHtml).join(' · ')}</strong></div>`
    );
  }
  if (h.mistakeCategories.length) {
    parts.push(
      '<div class="habit-pill-row">' +
        h.mistakeCategories
          .map((c) => `<span class="habit-chip">${escapeHtml(c.category)}: <strong>${c.count}</strong></span>`)
          .join('') +
        '</div>'
    );
  }
  if (h.topHabits.length) {
    parts.push(
      '<div class="habit-pill-row">' +
        h.topHabits
          .slice(0, 6)
          .map((t) => `<span class="habit-chip">#${escapeHtml(t.tag)} (<strong>${t.count}</strong>)</span>`)
          .join('') +
        '</div>'
    );
  }
  el.habitsBody.innerHTML = parts.join('');
}

function renderReviewList() {
  if (!state.reviews.length) {
    el.reviewList.innerHTML = '<p class="muted">No reviewed videos yet.</p>';
    return;
  }
  el.reviewList.innerHTML = '';
  for (const r of state.reviews) {
    const item = document.createElement('div');
    item.className = `review-item ${r.id === state.activeReviewId ? 'active' : ''}`;
    item.innerHTML = `
      <div class="review-item-top">
        <span>${escapeHtml(r.title || r.fileName)}</span>
        <span class="mini-grade">${escapeHtml(r.grade || '—')}</span>
      </div>
      <div class="review-item-meta">
        ${escapeHtml(r.createdAt || '')} · ${fmtDuration(r.durationSeconds)} · ${r.sizeMb || '?'} MB
      </div>
    `;
    item.addEventListener('click', () => openReview(r.id));
    el.reviewList.appendChild(item);
  }
}

async function openReview(reviewId) {
  const rev = state.reviews.find((r) => r.id === reviewId);
  if (!rev) return;
  const sameReview = el.vodPlayer.dataset.reviewId === rev.id;
  state.activeReviewId = rev.id;
  renderReviewList();

  el.emptyStage.classList.add('hidden');
  el.activeReview.classList.remove('hidden');

  el.revGrade.textContent = rev.grade || '—';
  el.revTitle.textContent = rev.title || rev.fileName;
  el.revMeta.textContent = `${rev.fileName} · ${fmtDuration(rev.durationSeconds)} · ${rev.model || 'Gemini 4'}${rev.usedAgentic ? ' · Agentic Video ✓' : ''}`;
  el.revSummary.textContent = rev.summary || '';

  el.revStrengths.innerHTML = (rev.strengths || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('') || '<li>—</li>';
  el.revFixes.innerHTML = (rev.topFixes || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('') || '<li>—</li>';
  el.revTags.innerHTML = (rev.habitTags || []).map((t) => `<span class="tag">#${escapeHtml(t)}</span>`).join('');

  if (!sameReview) {
    state.activeAnnotatedLeadFrame = null;
    el.vodPlayer.dataset.reviewId = rev.id;
    el.vodPlayer.src = `/api/video/${encodeURIComponent(rev.id)}`;

    // Moments grid (only rebuild when switching to a different review)
    el.momentsGrid.innerHTML = '';
    for (const mom of rev.moments || []) {
      const card = document.createElement('div');
      const sev = ['mistake', 'highlight', 'tip'].includes(mom.severity) ? mom.severity : 'tip';
      card.className = `moment-card sev-${sev}`;

      let imgEl = null;
      if (mom.frameFile) {
        imgEl = document.createElement('img');
        imgEl.className = 'moment-img';
        imgEl.src = `/api/frames/${encodeURIComponent(mom.frameFile)}`;
        imgEl.alt = mom.headline;
        card.appendChild(imgEl);
      }

      const body = document.createElement('div');
      body.className = 'moment-body';
      body.innerHTML = `
        <div class="moment-top">
          <span class="ts-badge">▶ ${escapeHtml(mom.timestamp || fmtDuration(mom.seconds))}</span>
          <span class="cat-badge">${escapeHtml(mom.category || '')}</span>
        </div>
        <div class="moment-headline">${escapeHtml(mom.headline || '')}</div>
        <div class="moment-detail">${escapeHtml(mom.detail || '')}</div>
      `;
      card.appendChild(body);

      card.addEventListener('click', () => {
        el.vodPlayer.currentTime = Math.max(0, Number(mom.seconds || 0));
        el.vodPlayer.play().catch(() => {});
        el.vodPlayer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
      el.momentsGrid.appendChild(card);

      // Draw tactical callout box asynchronously onto extracted keyframe
      if (imgEl && mom.callout) {
        annotateFrameUrl(imgEl.src, mom.callout).then((dataUrl) => {
          if (dataUrl) {
            imgEl.src = dataUrl;
            if (!state.activeAnnotatedLeadFrame) {
              state.activeAnnotatedLeadFrame = dataUrl;
            }
          }
        });
      }
    }
  }

  renderFollowups(rev.followUps || []);
}

function renderFollowups(items) {
  el.followupList.innerHTML = '';
  for (const f of items) {
    const div = document.createElement('div');
    div.className = 'fu-item';
    div.innerHTML = `
      <div class="fu-q">You: ${escapeHtml(f.q)}</div>
      <div class="fu-a">${escapeHtml(f.a)}</div>
    `;
    el.followupList.appendChild(div);
  }
}

// ---------------------------------------------------------------------------
// Upload / Local Path Analysis + Progress Polling
// ---------------------------------------------------------------------------

async function uploadVideoFile(file) {
  if (!state.hasApiKey) {
    openSettings();
    el.settingsStatus.textContent = 'Add your Gemini API key first.';
    return;
  }
  showJobProgress(`Uploading ${file.name} (${(file.size / (1024 * 1024)).toFixed(1)} MB) to local server…`);

  const params = new URLSearchParams({
    filename: file.name,
    focus: el.inpFocus.value.trim(),
    model: state.model,
    processing: el.selProcessing.value,
    thinking: state.thinking,
    search: 'true',
    fast720p: String(el.chkFast720.checked),
    discordChannel: el.selDiscord.value,
  });

  try {
    const res = await fetch(`/api/upload?${params.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      body: file,
    });
    const data = await res.json();
    if (!data.ok) {
      hideJobProgress();
      alert(data.error || 'Upload failed');
      return;
    }
    pollJob(data.jobId);
  } catch (err) {
    hideJobProgress();
    alert(`Upload failed: ${err.message}`);
  }
}

async function analyzeLocalPath() {
  const pathVal = el.inpLocalPath.value.trim();
  if (!pathVal) return;
  if (!state.hasApiKey) {
    openSettings();
    el.settingsStatus.textContent = 'Add your Gemini API key first.';
    return;
  }
  showJobProgress(`Starting analysis on ${pathVal}…`);
  try {
    const res = await fetch('/api/analyze-local', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path: pathVal,
        focus: el.inpFocus.value.trim(),
        model: state.model,
        processing: el.selProcessing.value,
        thinking: state.thinking,
        search: true,
        fast720p: el.chkFast720.checked,
        discordChannel: el.selDiscord.value,
      }),
    });
    const data = await res.json();
    if (!data.ok) {
      hideJobProgress();
      alert(data.error || 'Could not start analysis');
      return;
    }
    el.inpLocalPath.value = '';
    pollJob(data.jobId);
  } catch (err) {
    hideJobProgress();
    alert(`Error: ${err.message}`);
  }
}

function showJobProgress(msg) {
  el.jobStrip.classList.remove('hidden');
  el.jobStage.textContent = msg;
}

function hideJobProgress() {
  el.jobStrip.classList.add('hidden');
}

async function pollJob(jobId) {
  state.activeJobId = jobId;
  while (state.activeJobId === jobId) {
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
      const data = await res.json();
      if (!data.ok || !data.job) break;
      const job = data.job;
      showJobProgress(`${job.fileName}: ${job.stage}`);
      if (job.status === 'completed') {
        state.activeJobId = null;
        hideJobProgress();
        await loadReviews(job.reviewId);
        return;
      }
      if (job.status === 'failed') {
        state.activeJobId = null;
        hideJobProgress();
        alert(`Analysis failed: ${job.error || 'Unknown error'}`);
        return;
      }
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 2000));
  }
}

// ---------------------------------------------------------------------------
// Settings Modal
// ---------------------------------------------------------------------------

function openSettings() {
  el.settingsStatus.textContent = '';
  el.inpApiKey.value = '';
  el.inpPlayer.value = state.playerName;
  el.selModel.value = state.model;
  el.selThinking.value = state.thinking;
  el.inpWatchFolder.value = state.watchFolder;
  el.inpLabel1.value = state.discordChannels.primary?.label || 'Brothers';
  el.inpLabel2.value = state.discordChannels.solo?.label || 'Solo';
  el.inpDiscord1.value = '';
  el.inpDiscord2.value = '';
  el.settingsModal.classList.remove('hidden');
}

function closeSettings() {
  el.settingsModal.classList.add('hidden');
}

async function saveSettings() {
  state.model = el.selModel.value;
  state.thinking = el.selThinking.value;
  localStorage.setItem('mc_model', state.model);
  localStorage.setItem('mc_thinking', state.thinking);

  const payload = {
    playerName: el.inpPlayer.value.trim(),
    watchFolder: el.inpWatchFolder.value.trim(),
    model: state.model,
    thinking: state.thinking,
    discordLabel1: el.inpLabel1.value.trim() || 'Brothers',
    discordLabel2: el.inpLabel2.value.trim() || 'Solo',
  };
  if (el.inpApiKey.value.trim()) payload.apiKey = el.inpApiKey.value.trim();
  if (el.inpDiscord1.value.trim()) payload.discordWebhookUrl = el.inpDiscord1.value.trim();
  if (el.inpDiscord2.value.trim()) payload.discordWebhookSolo = el.inpDiscord2.value.trim();

  const res = await fetch('/api/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (data.ok) {
    await loadConfig();
    el.settingsStatus.textContent = 'Saved!';
    setTimeout(closeSettings, 450);
  } else {
    el.settingsStatus.textContent = data.error || 'Save failed';
  }
}

// ---------------------------------------------------------------------------
// Event Wiring
// ---------------------------------------------------------------------------

el.dropZone.addEventListener('click', () => el.fileInput.click());
el.dropZone.addEventListener('dragover', (e) => {
  e.preventDefault();
  el.dropZone.classList.add('dragover');
});
el.dropZone.addEventListener('dragleave', () => el.dropZone.classList.remove('dragover'));
el.dropZone.addEventListener('drop', (e) => {
  e.preventDefault();
  el.dropZone.classList.remove('dragover');
  const file = e.dataTransfer?.files?.[0];
  if (file) uploadVideoFile(file);
});
el.fileInput.addEventListener('change', () => {
  const file = el.fileInput.files?.[0];
  el.fileInput.value = '';
  if (file) uploadVideoFile(file);
});

el.btnAnalyzePath.addEventListener('click', analyzeLocalPath);

el.selDiscord.addEventListener('change', () => {
  state.discordChannel = el.selDiscord.value;
  localStorage.setItem('mc_discord_ch', state.discordChannel);
});

el.chkWatcher.addEventListener('change', async () => {
  const enabled = el.chkWatcher.checked;
  if (enabled && !state.watchFolder) {
    el.chkWatcher.checked = false;
    openSettings();
    el.settingsStatus.textContent = 'Set your Xbox OneDrive / OBS Watch Folder first.';
    return;
  }
  const ch = el.selDiscord.value === 'off' ? 'solo' : el.selDiscord.value;
  const res = await fetch('/api/watcher', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled, discordChannel: ch, model: state.model, thinking: state.thinking }),
  });
  const data = await res.json();
  state.watcherEnabled = Boolean(data.enabled);
  syncWatcherUi();
});

el.btnPostDiscord.addEventListener('click', async () => {
  if (!state.activeReviewId) return;
  const ch = el.selDiscord.value === 'off' ? 'primary' : el.selDiscord.value;
  el.btnPostDiscord.disabled = true;
  el.btnPostDiscord.textContent = 'Posting…';
  try {
    const res = await fetch('/api/discord/post', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        reviewId: state.activeReviewId,
        channel: ch,
        imageBase64: state.activeAnnotatedLeadFrame,
      }),
    });
    const data = await res.json();
    el.btnPostDiscord.textContent = data.ok ? '✓ Posted to Discord' : 'Post Failed';
    if (!data.ok) alert(data.message || 'Discord post failed');
    setTimeout(() => {
      el.btnPostDiscord.textContent = 'Post Breakdown to Discord';
      el.btnPostDiscord.disabled = false;
    }, 1800);
  } catch (err) {
    el.btnPostDiscord.disabled = false;
    el.btnPostDiscord.textContent = 'Post Breakdown to Discord';
    alert(err.message);
  }
});

el.btnDeleteReview.addEventListener('click', async () => {
  if (!state.activeReviewId) return;
  if (!confirm('Delete this review from local history?')) return;
  await fetch(`/api/reviews/${encodeURIComponent(state.activeReviewId)}`, { method: 'DELETE' });
  state.activeReviewId = null;
  delete el.vodPlayer.dataset.reviewId;
  el.vodPlayer.removeAttribute('src');
  el.vodPlayer.load();
  el.activeReview.classList.add('hidden');
  el.emptyStage.classList.remove('hidden');
  await loadReviews();
});

el.followupForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = el.inpFollowup.value.trim();
  if (!q || !state.activeReviewId) return;
  el.inpFollowup.value = '';
  el.btnSendFollowup.disabled = true;
  el.btnSendFollowup.textContent = 'Thinking…';
  try {
    const res = await fetch('/api/followup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        reviewId: state.activeReviewId,
        question: q,
        model: state.model,
      }),
    });
    const data = await res.json();
    if (!data.ok) {
      alert(data.error || 'Follow-up failed');
    } else {
      await loadReviews(state.activeReviewId);
    }
  } finally {
    el.btnSendFollowup.disabled = false;
    el.btnSendFollowup.textContent = 'Ask Coach';
  }
});

el.btnSettings.addEventListener('click', openSettings);
el.btnCloseSettings.addEventListener('click', closeSettings);
el.btnSaveSettings.addEventListener('click', saveSettings);

// Periodically refresh list if Auto-Watch is running so new Xbox clips pop in live
setInterval(() => {
  if (state.watcherEnabled && !state.activeJobId) {
    loadReviews(null, { background: true });
  }
}, 10000);

// Boot
await loadConfig();
await loadReviews();
