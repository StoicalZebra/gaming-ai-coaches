/**
 * FPS AI Coach — Trends-First Coaching Dashboard & VOD Breakdown Frontend
 *
 * - Collapsible upload & Auto-Watch bar (starts collapsed for maximum vertical space)
 * - Hero Performance Trends dashboard: interactive Grade Trend SVG chart with regression
 *   slope, Game filter pills, Habit Radar with mistake delta arrows, and 1-click Coach Briefing
 * - Managed Reviewed Runs Table of Contents sidebar (latest 5 upfront, older runs collapsible)
 * - Flicker-free HTML5 VOD player with clickable annotated keyframes & Follow-up Coach Q&A
 */

const GRADE_ORDER = ['F', 'D-', 'D', 'D+', 'C-', 'C', 'C+', 'B-', 'B', 'B+', 'A-', 'A', 'A+'];
const RECENT_VISIBLE_LIMIT = 5;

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

  // Collapsible Ingest Bar
  btnToggleIngest: document.getElementById('btn-toggle-ingest'),
  ingestDrawer: document.getElementById('ingest-drawer'),
  compactDiscordBadge: document.getElementById('compact-discord-badge'),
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

  // Trends Hero
  trendBadge: document.getElementById('trend-badge'),
  gameFilterPills: document.getElementById('game-filter-pills'),
  selTrendWindow: document.getElementById('sel-trend-window'),
  kpiLatest: document.getElementById('kpi-latest'),
  kpiAvg: document.getElementById('kpi-avg'),
  kpiBest: document.getElementById('kpi-best'),
  kpiDelta: document.getElementById('kpi-delta'),
  chartStage: document.getElementById('chart-stage'),
  gradeChart: document.getElementById('grade-chart'),
  chartTooltip: document.getElementById('chart-tooltip'),
  focusText: document.getElementById('focus-text'),
  habitCount: document.getElementById('habit-count'),
  mistakeBars: document.getElementById('mistake-bars'),
  habitTagsRow: document.getElementById('habit-tags-row'),
  btnCoachBriefing: document.getElementById('btn-coach-briefing'),
  briefingBox: document.getElementById('briefing-box'),

  // Breakdowns & TOC Sidebar
  breakdownsSection: document.getElementById('breakdowns-section'),
  breakdownScopeNote: document.getElementById('breakdown-scope-note'),
  tocCount: document.getElementById('toc-count'),
  inpRunFilter: document.getElementById('inp-run-filter'),
  reviewListRecent: document.getElementById('review-list-recent'),
  olderRunsDetails: document.getElementById('older-runs-details'),
  olderRunsSummary: document.getElementById('older-runs-summary'),
  reviewListOlder: document.getElementById('review-list-older'),

  // Active Clip Stage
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
  ingestOpen: false,
  gameFilter: 'all',
  trendWindow: '10',
  runSearch: '',
  games: [],
  reviews: [],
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

function gradeToScore(grade) {
  if (!grade) return null;
  const idx = GRADE_ORDER.indexOf(String(grade).trim().toUpperCase());
  return idx >= 0 ? idx : null;
}

function scoreToGrade(score) {
  if (score === null || score === undefined || Number.isNaN(score)) return '—';
  const idx = Math.max(0, Math.min(GRADE_ORDER.length - 1, Math.round(score)));
  return GRADE_ORDER[idx];
}

function gradeColor(score) {
  if (score === null || score === undefined) return '#8b9bb4';
  if (score >= 10) return '#34d399'; // A- to A+
  if (score >= 7) return '#c8ff00';  // B- to B+
  if (score >= 4) return '#fbbf24';  // C- to C+
  return '#fb7185';                  // D/F
}

function setIngestOpen(open) {
  state.ingestOpen = Boolean(open);
  el.ingestDrawer.classList.toggle('hidden', !state.ingestOpen);
  el.btnToggleIngest.setAttribute('aria-expanded', String(state.ingestOpen));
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
// Config & Status Sync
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

  if (state.discordChannel === 'solo') {
    setPill(el.compactDiscordBadge, `Discord: ${ch2.label}`, ch2.configured ? 'ok' : 'warn');
  } else if (state.discordChannel === 'primary') {
    setPill(el.compactDiscordBadge, `Discord: ${ch1.label}`, ch1.configured ? 'ok' : 'warn');
  } else {
    setPill(el.compactDiscordBadge, 'Discord: Manual', 'muted');
  }
}

function syncWatcherUi() {
  el.chkWatcher.checked = state.watcherEnabled;
  if (state.watchFolder) {
    const parts = state.watchFolder.split('/').filter(Boolean);
    const shortName = parts.slice(-2).join('/') || state.watchFolder;
    el.watcherPathLabel.textContent = shortName;
    el.watcherPathLabel.title = state.watchFolder;
  } else {
    el.watcherPathLabel.textContent = 'No watch folder set';
    el.watcherPathLabel.title = '';
  }
  setPill(
    el.pillWatcher,
    state.watcherEnabled ? 'Auto-Watch: Active' : 'Auto-Watch: Off',
    state.watcherEnabled ? 'ok' : 'muted'
  );
}

// ---------------------------------------------------------------------------
// Data Filtering & Performance Trends Hero
// ---------------------------------------------------------------------------

function getGameFilteredReviews() {
  if (state.gameFilter === 'all') return state.reviews;
  return state.reviews.filter((r) => (r.game || 'Other FPS') === state.gameFilter);
}

function getWindowedReviews() {
  const filtered = getGameFilteredReviews();
  if (state.trendWindow === 'all') return filtered;
  const n = Number(state.trendWindow) || 10;
  return filtered.slice(0, n);
}

function renderGameFilterPills() {
  const games = state.games || [];
  if (state.gameFilter !== 'all' && !games.includes(state.gameFilter)) {
    state.gameFilter = 'all';
  }
  el.gameFilterPills.innerHTML = '';

  const allBtn = document.createElement('button');
  allBtn.type = 'button';
  allBtn.className = `filter-pill ${state.gameFilter === 'all' ? 'active' : ''}`;
  allBtn.textContent = `All Games (${state.reviews.length})`;
  allBtn.addEventListener('click', () => {
    state.gameFilter = 'all';
    onScopeChanged();
  });
  el.gameFilterPills.appendChild(allBtn);

  for (const g of games) {
    const count = state.reviews.filter((r) => (r.game || 'Other FPS') === g).length;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `filter-pill ${state.gameFilter === g ? 'active' : ''}`;
    btn.textContent = `${g} (${count})`;
    btn.addEventListener('click', () => {
      state.gameFilter = g;
      onScopeChanged();
    });
    el.gameFilterPills.appendChild(btn);
  }
}

function onScopeChanged() {
  el.briefingBox.classList.add('hidden');
  renderGameFilterPills();
  renderTrendsHero();
  renderReviewList();
  el.breakdownScopeNote.textContent =
    state.gameFilter === 'all' ? 'Showing all games' : `Filtered to ${state.gameFilter}`;
}

function renderTrendsHero() {
  const windowedNewestFirst = getWindowedReviews();
  // Chronological oldest -> newest for trend chart & momentum calculations
  const chrono = [...windowedNewestFirst].reverse();
  const scored = chrono
    .map((r, idx) => ({
      review: r,
      idx,
      score: r.gradeScore !== undefined && r.gradeScore !== null ? Number(r.gradeScore) : gradeToScore(r.grade),
    }))
    .filter((d) => d.score !== null);

  el.habitCount.textContent = `${windowedNewestFirst.length} run${windowedNewestFirst.length === 1 ? '' : 's'}`;
  const btnScope = state.trendWindow === 'all' ? 'All Runs' : `Last ${state.trendWindow} Runs`;
  el.btnCoachBriefing.textContent = `✨ Generate Coach Briefing (${btnScope})`;
  el.btnCoachBriefing.disabled = windowedNewestFirst.length < 2;

  // KPIs & Momentum Badge
  if (scored.length === 0) {
    el.kpiLatest.textContent = '—';
    el.kpiAvg.textContent = '—';
    el.kpiBest.textContent = '—';
    el.kpiDelta.textContent = '—';
    el.trendBadge.className = 'trend-badge trend-steady';
    el.trendBadge.textContent = 'Drop clips to track trends';
  } else {
    const latest = scored[scored.length - 1];
    const avg = scored.reduce((a, b) => a + b.score, 0) / scored.length;
    const best = Math.max(...scored.map((d) => d.score));

    el.kpiLatest.textContent = latest.review.grade || scoreToGrade(latest.score);
    el.kpiLatest.style.color = gradeColor(latest.score);
    el.kpiAvg.textContent = scoreToGrade(avg);
    el.kpiAvg.style.color = gradeColor(avg);
    el.kpiBest.textContent = scoreToGrade(best);
    el.kpiBest.style.color = gradeColor(best);

    if (scored.length >= 2) {
      const split = Math.max(1, Math.floor(scored.length / 2));
      const earlier = scored.slice(0, split);
      const recent = scored.slice(split);
      const prevAvg = earlier.reduce((a, b) => a + b.score, 0) / earlier.length;
      const recAvg = recent.reduce((a, b) => a + b.score, 0) / recent.length;
      const diff = recAvg - prevAvg; // in grade steps (3 steps = 1 full letter grade)
      const letterDiff = diff / 3;
      const sign = letterDiff >= 0 ? '+' : '';

      if (diff >= 0.45) {
        el.kpiDelta.textContent = `▲ ${sign}${letterDiff.toFixed(1)}`;
        el.kpiDelta.style.color = '#34d399';
        el.trendBadge.className = 'trend-badge trend-up';
        el.trendBadge.textContent = `▲ Improving (${scoreToGrade(prevAvg)} → ${scoreToGrade(recAvg)})`;
      } else if (diff <= -0.45) {
        el.kpiDelta.textContent = `▼ ${letterDiff.toFixed(1)}`;
        el.kpiDelta.style.color = '#fb7185';
        el.trendBadge.className = 'trend-badge trend-down';
        el.trendBadge.textContent = `▼ Slumping (${scoreToGrade(prevAvg)} → ${scoreToGrade(recAvg)})`;
      } else {
        el.kpiDelta.textContent = '→ Flat';
        el.kpiDelta.style.color = '#fbbf24';
        el.trendBadge.className = 'trend-badge trend-steady';
        el.trendBadge.textContent = `→ Holding Steady (~${scoreToGrade(avg)})`;
      }
    } else {
      el.kpiDelta.textContent = '1 run';
      el.kpiDelta.style.color = '#8b9bb4';
      el.trendBadge.className = 'trend-badge trend-steady';
      el.trendBadge.textContent = 'Baseline (1 run)';
    }
  }

  renderGradeChart(scored);
  renderHabitRadar(chrono);
}

function renderGradeChart(scored) {
  const svg = el.gradeChart;
  const W = 640;
  const H = 215;
  const padL = 34;
  const padR = 18;
  const padT = 18;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  if (scored.length === 0) {
    svg.innerHTML = `
      <text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#64748b" font-size="13">
        Review 2+ clips to plot your grade trajectory over time
      </text>
    `;
    return;
  }

  const xFor = (i) =>
    scored.length === 1 ? padL + plotW / 2 : padL + (i / (scored.length - 1)) * plotW;
  const yFor = (score) => padT + (1 - score / 12) * plotH;

  // Horizontal gridlines for A (11), B (8), C (5), D (2)
  const gridLevels = [
    { label: 'A', score: 11 },
    { label: 'B', score: 8 },
    { label: 'C', score: 5 },
    { label: 'D', score: 2 },
  ];

  let out = `
    <defs>
      <linearGradient id="limeArea" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#c8ff00" stop-opacity="0.24" />
        <stop offset="100%" stop-color="#c8ff00" stop-opacity="0.0" />
      </linearGradient>
    </defs>
  `;

  for (const g of gridLevels) {
    const y = yFor(g.score).toFixed(1);
    out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#1f2937" stroke-dasharray="3 4" />`;
    out += `<text x="${padL - 8}" y="${Number(y) + 4}" text-anchor="end" fill="#64748b" font-size="11" font-weight="700">${g.label}</text>`;
  }

  const pts = scored.map((d, i) => ({ x: xFor(i), y: yFor(d.score), ...d }));

  // Area + Grade polyline
  if (pts.length >= 2) {
    const polyPts = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
    const areaPath =
      `M ${pts[0].x.toFixed(1)},${(padT + plotH).toFixed(1)} ` +
      pts.map((p) => `L ${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ') +
      ` L ${pts[pts.length - 1].x.toFixed(1)},${(padT + plotH).toFixed(1)} Z`;
    out += `<path d="${areaPath}" fill="url(#limeArea)" />`;
    out += `<polyline points="${polyPts}" fill="none" stroke="#c8ff00" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />`;

    // Linear regression trendline (least squares)
    const n = pts.length;
    let sumX = 0, sumY = 0, sumXY = 0, sumXX = 0;
    for (let i = 0; i < n; i++) {
      sumX += i;
      sumY += pts[i].score;
      sumXY += i * pts[i].score;
      sumXX += i * i;
    }
    const denom = n * sumXX - sumX * sumX;
    if (denom > 0) {
      const slope = (n * sumXY - sumX * sumY) / denom;
      const intercept = (sumY - slope * sumX) / n;
      const yStart = yFor(Math.max(0, Math.min(12, intercept)));
      const yEnd = yFor(Math.max(0, Math.min(12, intercept + slope * (n - 1))));
      out += `<line x1="${pts[0].x.toFixed(1)}" y1="${yStart.toFixed(1)}" x2="${pts[n - 1].x.toFixed(1)}" y2="${yEnd.toFixed(1)}" stroke="#38bdf8" stroke-width="2" stroke-dasharray="6 5" opacity="0.8" />`;
    }
  }

  // X-axis run labels (oldest -> newest)
  const labelStep = pts.length <= 10 ? 1 : Math.ceil(pts.length / 8);
  pts.forEach((p, i) => {
    if (i % labelStep === 0 || i === pts.length - 1) {
      const shortDate = (p.review.createdAt || '').slice(5, 10) || `#${i + 1}`;
      out += `<text x="${p.x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="#64748b" font-size="10.5">${escapeHtml(shortDate)}</text>`;
    }
  });

  // Clickable Dots
  pts.forEach((p, i) => {
    const isActive = p.review.id === state.activeReviewId;
    const col = gradeColor(p.score);
    if (isActive) {
      out += `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="10.5" fill="none" stroke="${col}" stroke-width="2" opacity="0.55" />`;
    }
    out += `<circle class="chart-dot" data-idx="${i}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${isActive ? 6.5 : 5.5}" fill="${col}" stroke="#080a0d" stroke-width="2" />`;
  });

  svg.innerHTML = out;

  // Bind hover tooltip & click-to-jump
  svg.querySelectorAll('.chart-dot').forEach((dot) => {
    const idx = Number(dot.getAttribute('data-idx'));
    const p = pts[idx];
    dot.addEventListener('mouseenter', (ev) => {
      el.chartTooltip.innerHTML = `
        <strong>${escapeHtml(p.review.grade || '—')} · ${escapeHtml(p.review.title || p.review.fileName)}</strong><br/>
        <span style="color:#94a3b8">${escapeHtml(p.review.game || 'FPS')} · ${escapeHtml(p.review.createdAt || '')}</span>
      `;
      el.chartTooltip.classList.remove('hidden');
      const rect = el.chartStage.getBoundingClientRect();
      const left = Math.min(rect.width - 230, Math.max(8, ev.clientX - rect.left + 12));
      const top = Math.max(8, ev.clientY - rect.top - 52);
      el.chartTooltip.style.left = `${left}px`;
      el.chartTooltip.style.top = `${top}px`;
    });
    dot.addEventListener('mouseleave', () => {
      el.chartTooltip.classList.add('hidden');
    });
    dot.addEventListener('click', () => {
      jumpToReviewFromChart(p.review.id);
    });
  });
}

function renderHabitRadar(chronoReviews) {
  if (!chronoReviews.length) {
    el.focusText.textContent = 'Review a couple of clips to surface your top recurring habit.';
    el.mistakeBars.innerHTML = '<span class="muted">No mistake breakdown yet.</span>';
    el.habitTagsRow.innerHTML = '';
    return;
  }

  // Split chronological list into earlier half vs recent half for mistake trend arrows
  const split = Math.floor(chronoReviews.length / 2);
  const earlier = chronoReviews.slice(0, split);
  const recent = chronoReviews.slice(split);

  const countCats = (arr) => {
    const map = {};
    for (const r of arr) {
      for (const m of r.moments || []) {
        if (m.severity === 'mistake' && m.category) {
          map[m.category] = (map[m.category] || 0) + 1;
        }
      }
    }
    return map;
  };

  const totalCats = countCats(chronoReviews);
  const earlyCats = countCats(earlier);
  const recCats = countCats(recent);

  const sortedCats = Object.entries(totalCats).sort((a, b) => b[1] - a[1]).slice(0, 5);
  const maxCat = sortedCats[0]?.[1] || 1;

  if (!sortedCats.length) {
    el.mistakeBars.innerHTML = '<span class="muted">No mistakes logged in this window.</span>';
  } else {
    el.mistakeBars.innerHTML = sortedCats
      .map(([cat, count]) => {
        const pct = Math.max(8, Math.round((count / maxCat) * 100));
        let deltaHtml = '<span class="delta-flat">→</span>';
        if (earlier.length > 0 && recent.length > 0) {
          const eRate = (earlyCats[cat] || 0) / earlier.length;
          const rRate = (recCats[cat] || 0) / recent.length;
          if (rRate < eRate - 0.15) {
            deltaHtml = '<span class="delta-good" title="Fewer mistakes in recent runs">▼</span>';
          } else if (rRate > eRate + 0.15) {
            deltaHtml = '<span class="delta-bad" title="More mistakes in recent runs">▲</span>';
          }
        }
        return `
          <div class="mbar-row">
            <span class="mbar-label">${escapeHtml(cat)}</span>
            <div class="mbar-track"><div class="mbar-fill" style="width:${pct}%"></div></div>
            <span class="mbar-val">${count}× ${deltaHtml}</span>
          </div>
        `;
      })
      .join('');
  }

  // Habit tag frequency across window
  const tagCounts = {};
  for (const r of chronoReviews) {
    for (const t of r.habitTags || []) {
      const k = String(t).trim().toLowerCase();
      if (k) tagCounts[k] = (tagCounts[k] || 0) + 1;
    }
  }
  const topTags = Object.entries(tagCounts).sort((a, b) => b[1] - a[1]).slice(0, 6);
  el.habitTagsRow.innerHTML = topTags
    .map(([tag, c]) => `<span class="habit-chip">#${escapeHtml(tag)} (<strong>${c}</strong>)</span>`)
    .join('');

  // #1 Focus Callout: pick top recurring tag + latest concrete fix
  const newestReview = chronoReviews[chronoReviews.length - 1];
  const latestFix = (newestReview?.topFixes || [])[0] || '';
  if (topTags.length > 0) {
    const [topTag, topCount] = topTags[0];
    el.focusText.innerHTML = `<strong>#${escapeHtml(topTag)}</strong> flagged in <strong>${topCount}</strong> of ${chronoReviews.length} runs.${
      latestFix ? ` Latest cue: ${escapeHtml(latestFix)}` : ''
    }`;
  } else if (latestFix) {
    el.focusText.textContent = latestFix;
  } else {
    el.focusText.textContent = 'Keep stacking clips to pinpoint recurring habits.';
  }
}

async function generateCoachBriefing() {
  const limit = state.trendWindow === 'all' ? 25 : Number(state.trendWindow) || 10;
  el.btnCoachBriefing.disabled = true;
  el.btnCoachBriefing.textContent = 'Analyzing your recent runs…';
  try {
    const res = await fetch('/api/coach-briefing', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        game: state.gameFilter,
        limit,
        model: state.model,
      }),
    });
    const data = await res.json();
    if (!data.ok) {
      el.briefingBox.innerHTML = `<div style="color:#fda4af">${escapeHtml(data.error || 'Briefing failed')}</div>`;
      el.briefingBox.classList.remove('hidden');
      return;
    }
    const imp = (data.improving || []).map((x) => `<li>✅ ${escapeHtml(x)}</li>`).join('');
    const watch = (data.watchOut || []).map((x) => `<li>⚠️ ${escapeHtml(x)}</li>`).join('');
    el.briefingBox.innerHTML = `
      <div class="briefing-verdict">${escapeHtml(data.verdict)}</div>
      ${imp ? `<ul class="briefing-list">${imp}</ul>` : ''}
      ${watch ? `<ul class="briefing-list">${watch}</ul>` : ''}
      ${data.nextMatchDrill ? `<div class="briefing-drill">Next-Match Drill: ${escapeHtml(data.nextMatchDrill)}</div>` : ''}
    `;
    el.briefingBox.classList.remove('hidden');
  } catch (err) {
    el.briefingBox.innerHTML = `<div style="color:#fda4af">${escapeHtml(err.message)}</div>`;
    el.briefingBox.classList.remove('hidden');
  } finally {
    const btnScope = state.trendWindow === 'all' ? 'All Runs' : `Last ${state.trendWindow} Runs`;
    el.btnCoachBriefing.textContent = `✨ Generate Coach Briefing (${btnScope})`;
    el.btnCoachBriefing.disabled = getWindowedReviews().length < 2;
  }
}

// ---------------------------------------------------------------------------
// Reviews Load & Managed TOC Sidebar (Latest 5 upfront + Older collapsed)
// ---------------------------------------------------------------------------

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
  state.games = data.games || [];

  renderGameFilterPills();
  renderTrendsHero();
  renderReviewList();

  if (selectId) {
    openReview(selectId);
  } else if (background) {
    if (!state.activeReviewId && state.reviews.length > 0) {
      openReview(state.reviews[0].id);
    }
  } else if (state.activeReviewId && state.reviews.some((r) => r.id === state.activeReviewId)) {
    openReview(state.activeReviewId);
  } else if (state.reviews.length > 0 && !state.activeReviewId) {
    openReview(state.reviews[0].id);
  }
}

function buildReviewTocItem(r) {
  const item = document.createElement('div');
  item.className = `review-item ${r.id === state.activeReviewId ? 'active' : ''}`;
  item.dataset.reviewId = r.id;
  item.innerHTML = `
    <div class="review-item-top">
      <span>${escapeHtml(r.title || r.fileName)}</span>
      <span class="mini-grade">${escapeHtml(r.grade || '—')}</span>
    </div>
    <div class="review-item-meta">
      <span class="game-chip">${escapeHtml(r.game || 'FPS')}</span>
      <span>${escapeHtml(r.createdAt || '')} · ${fmtDuration(r.durationSeconds)}</span>
    </div>
  `;
  item.addEventListener('click', () => openReview(r.id));
  return item;
}

function renderReviewList() {
  const baseList = getGameFilteredReviews();
  const q = state.runSearch.trim().toLowerCase();
  const matched = q
    ? baseList.filter((r) => {
        const hay = `${r.title || ''} ${r.fileName || ''} ${r.game || ''} ${(r.habitTags || []).join(' ')}`.toLowerCase();
        return hay.includes(q);
      })
    : baseList;

  el.tocCount.textContent = `${matched.length} run${matched.length === 1 ? '' : 's'}`;

  if (!matched.length) {
    el.reviewListRecent.innerHTML = '<p class="muted">No matching clips.</p>';
    el.olderRunsDetails.classList.add('hidden');
    return;
  }

  // When searching, show all matches directly; otherwise show latest 5 + collapse the rest
  const recentSlice = q ? matched : matched.slice(0, RECENT_VISIBLE_LIMIT);
  const olderSlice = q ? [] : matched.slice(RECENT_VISIBLE_LIMIT);

  el.reviewListRecent.innerHTML = '';
  for (const r of recentSlice) {
    el.reviewListRecent.appendChild(buildReviewTocItem(r));
  }

  if (olderSlice.length > 0) {
    el.olderRunsSummary.textContent = `Older Runs (${olderSlice.length})`;
    el.reviewListOlder.innerHTML = '';
    for (const r of olderSlice) {
      el.reviewListOlder.appendChild(buildReviewTocItem(r));
    }
    el.olderRunsDetails.classList.remove('hidden');
    // Auto-expand if the currently active review lives in Older Runs
    if (olderSlice.some((r) => r.id === state.activeReviewId)) {
      el.olderRunsDetails.open = true;
    }
  } else {
    el.olderRunsDetails.classList.add('hidden');
    el.olderRunsDetails.open = false;
  }
}

function jumpToReviewFromChart(reviewId) {
  openReview(reviewId);
  el.breakdownsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function openReview(reviewId) {
  const rev = state.reviews.find((r) => r.id === reviewId);
  if (!rev) return;
  const sameReview = el.vodPlayer.dataset.reviewId === rev.id;
  state.activeReviewId = rev.id;
  renderReviewList();
  renderTrendsHero(); // keeps active chart dot highlight in sync

  el.emptyStage.classList.add('hidden');
  el.activeReview.classList.remove('hidden');

  el.revGrade.textContent = rev.grade || '—';
  el.revTitle.textContent = rev.title || rev.fileName;
  el.revMeta.textContent = `${rev.game || 'FPS'} · ${rev.fileName} · ${fmtDuration(rev.durationSeconds)} · ${rev.model || 'Gemini 4'}${rev.usedAgentic ? ' · Agentic Video ✓' : ''}`;
  el.revSummary.textContent = rev.summary || '';

  el.revStrengths.innerHTML = (rev.strengths || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('') || '<li>—</li>';
  el.revFixes.innerHTML = (rev.topFixes || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('') || '<li>—</li>';
  el.revTags.innerHTML = (rev.habitTags || []).map((t) => `<span class="tag">#${escapeHtml(t)}</span>`).join('');

  if (!sameReview) {
    state.activeAnnotatedLeadFrame = null;
    el.vodPlayer.dataset.reviewId = rev.id;
    el.vodPlayer.src = `/api/video/${encodeURIComponent(rev.id)}`;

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
  setIngestOpen(false);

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
  setIngestOpen(false);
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

el.btnToggleIngest.addEventListener('click', () => setIngestOpen(!state.ingestOpen));

// Auto-expand upload drawer when dragging a video file anywhere onto the window
window.addEventListener('dragenter', (e) => {
  if (e.dataTransfer?.types?.includes('Files') && !state.ingestOpen) {
    setIngestOpen(true);
  }
});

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
  syncDiscordSelect();
});

el.selTrendWindow.addEventListener('change', () => {
  state.trendWindow = el.selTrendWindow.value;
  el.briefingBox.classList.add('hidden');
  renderTrendsHero();
});

el.inpRunFilter.addEventListener('input', () => {
  state.runSearch = el.inpRunFilter.value;
  renderReviewList();
});

el.btnCoachBriefing.addEventListener('click', generateCoachBriefing);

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
