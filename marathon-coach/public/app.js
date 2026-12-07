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

const METRIC_LABELS = {
  overall: 'Overall Score',
  positioning: 'Positioning & Cover',
  aim_peeks: 'Aim & Peeks',
  shields_reloads: 'Shields & Reloads',
  game_sense: 'Game Sense',
};

const PILLAR_HELP = {
  overall: {
    title: 'Overall Tactical Execution (0–100)',
    desc: 'A single calibrated score for how cleanly you played the fight from start to finish — combining your cover usage, aim & peeking, shield/reload timing, and situational awareness.',
    tip: 'Use this to track your big-picture trend over time, then click the four pillars below to see which specific habit is pulling your score up or down.',
    scale: '88+ A (Strong/Elite) · 76–87 B (Solid) · 63–75 C (Avoidable mistakes) · <63 D/F',
  },
  positioning: {
    title: 'Positioning & Cover (0–100)',
    desc: 'Grades how well you use solid ("hard") cover like walls, rocks, and head-glitches, take high ground when available, and immediately break line of sight the moment your shields crack instead of standing in the open.',
    tip: 'What good looks like: staying within one step of solid cover during gunfights, attacking from unexpected ("off") angles, and ducking behind cover as soon as you take heavy damage.',
    scale: '85+ Textbook cover & rotations · <65 Fighting exposed in open ground. Click row to plot.',
  },
  aim_peeks: {
    title: 'Aim & Peeks (0–100)',
    desc: 'Grades where your crosshair rests before a fight, how tightly you peek corners, how smoothly you track moving enemies, and whether you commit cleanly to winnable duels.',
    tip: 'What good looks like: pre-aiming at chest/head height, keeping steady tracking, and giving yourself an edge before committing to a peek — like a quick tight peek for info, a height/crouch change, an ability or grenade, or a teammate drawing fire — instead of swinging wide into an open lane.',
    scale: '85+ Crisp tracking & tight peeks · <65 Wide peeks or shaky aim. Click row to plot.',
  },
  shields_reloads: {
    title: 'Shields & Reloads (0–100)',
    desc: 'Grades how reliably you reset your health, shields, and magazine behind solid cover before re-engaging or looting — including grabbing a fresh shield ("armor swap") from a nearby deathbox when time is tight.',
    tip: 'What good looks like: popping a shield battery/cell or armor-swapping and finishing your reload behind cover before peeking again, rather than challenging or looting while cracked or half-empty.',
    scale: '85+ Clean resets behind cover · <65 Re-peeking or looting at low HP/mag. Click row to plot.',
  },
  game_sense: {
    title: 'Game Sense (0–100)',
    desc: 'Grades your awareness of everything happening outside your crosshair: listening for footsteps and third-party teams arriving late, watching the closing storm/ring, tracking teammates, and knowing when to back off vs. push.',
    tip: 'What good looks like: checking your flanks after firing, rotating early before the ring forces you into the open, and disengaging from bad outnumbered fights instead of tunnel-visioning on one target.',
    scale: '85+ Proactive awareness & smart disengages · <65 Tunnel vision. Click row to plot.',
  },
};

const MISTAKE_LABELS = {
  err_exposed_in_open: 'Exposed in Open',
  err_late_heal_or_swap: 'Late Heal / Swap',
  err_wide_dry_peek: 'Wide / Dry Peek',
  err_reloaded_exposed: 'Reloaded Exposed',
  err_greed_looting: 'Greed Looting',
  err_missed_flank_ring: 'Flank / Ring Tunnel',
};

const MISTAKE_HELP = {
  err_exposed_in_open: {
    title: 'Exposed in Open',
    desc: 'Flagged when you take avoidable damage while standing, strafing, or crossing open ground or water instead of fighting from nearby solid ("hard") cover like a wall, rock, or doorframe.',
    tip: 'How to fix it: hug solid cover so at least a third of your screen is blocked by it, and move cover-to-cover instead of taking duels in the middle of an open lane.',
  },
  err_late_heal_or_swap: {
    title: 'Late Heal / Swap',
    desc: 'Flagged when your shields are cracked or your health is low, yet you re-peek, chase a knock, or loot instead of healing up or grabbing a fresh shield ("armor swap") from a nearby box first.',
    tip: 'How to fix it: the second your shields break, duck behind cover and start a heal or swap shields immediately — only re-peek once you can actually survive return fire.',
  },
  err_wide_dry_peek: {
    title: 'Wide / Dry Peek',
    desc: 'Two habits rolled into one: a "wide peek" means swinging far out past cover into an open lane (exposing your whole body), and a "dry peek" means stepping out with zero setup — no grenade, smoke, flash, ability, or teammate distraction — straight into an enemy already aiming at that corner.',
    tip: 'How to fix it: do a tight, quick shoulder peek close to cover to spot them first, use utility or a different angle to force them to move, and stay one step from cover so you can pull back instantly.',
  },
  err_reloaded_exposed: {
    title: 'Reloaded Exposed',
    desc: 'Flagged when you get caught in the middle of a reload animation out in the open where you cannot shoot back, or when you step into a new fight with a half-empty magazine despite having safe time to reload beforehand.',
    tip: 'How to fix it: break line of sight behind solid cover before pressing reload, or switch to your secondary weapon to finish a weak enemy instead of reloading in front of them.',
  },
  err_greed_looting: {
    title: 'Greed Looting',
    desc: 'Flagged when you spend risky time standing still inside a deathbox, chest, or loot menu while unhealed, before clearing nearby enemies, or while another squad is closing in on the gunfire.',
    tip: 'How to fix it: heal or quick-swap shields first, scan/listen for a second to make sure the area is clear, and keep looting brief so you are not a stationary target.',
  },
  err_missed_flank_ring: {
    title: 'Flank / Ring Tunnel',
    desc: 'Flagged when you lock onto one enemy or doorway ("tunnel vision") and miss footsteps behind you, a third-party squad rolling in from the side, or the closing storm/ring forcing you to take damage or bad rotations.',
    tip: 'How to fix it: glance at the minimap and ring timer between bursts, pause after loud fights to listen for flanking footsteps, and reposition early before you get pinched.',
  },
};

const OUTCOME_LABELS = {
  win_or_clutch: { text: 'Win / Clutch', cls: 'outcome-win' },
  survived_reset: { text: 'Survived', cls: 'outcome-neutral' },
  lost_fight: { text: 'Lost Fight', cls: 'outcome-loss' },
  bad_drop_unarmed: { text: 'Bad Drop', cls: 'outcome-loss' },
};

const CONTEXT_LABELS = {
  fair_1v1: 'Fair Fight',
  outnumbered: 'Outnumbered',
  third_partied: '3rd-Partied',
  ambushed: 'Ambushed',
};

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
  selOutcomeFilter: document.getElementById('sel-outcome-filter'),
  selTrendWindow: document.getElementById('sel-trend-window'),
  metricPills: document.getElementById('metric-pills'),
  kpiLatest: document.getElementById('kpi-latest'),
  kpiAvg: document.getElementById('kpi-avg'),
  kpiBest: document.getElementById('kpi-best'),
  kpiDelta: document.getElementById('kpi-delta'),
  chartStage: document.getElementById('chart-stage'),
  gradeChart: document.getElementById('grade-chart'),
  chartTooltip: document.getElementById('chart-tooltip'),
  chartFootnoteLeft: document.getElementById('chart-footnote-left'),
  drillKicker: document.getElementById('drill-kicker'),
  btnChangeDrill: document.getElementById('btn-change-drill'),
  focusText: document.getElementById('focus-text'),
  drillProgressRow: document.getElementById('drill-progress-row'),
  drillEditor: document.getElementById('drill-editor'),
  selDrillPreset: document.getElementById('sel-drill-preset'),
  inpCustomDrill: document.getElementById('inp-custom-drill'),
  btnSaveDrill: document.getElementById('btn-save-drill'),
  btnCancelDrill: document.getElementById('btn-cancel-drill'),
  radarBarsTitle: document.getElementById('radar-bars-title'),
  mistakeRatesTitle: document.getElementById('mistake-rates-title'),
  habitCount: document.getElementById('habit-count'),
  mistakeBars: document.getElementById('mistake-bars'),
  habitTagsRow: document.getElementById('habit-tags-row'),
  btnCoachBriefing: document.getElementById('btn-coach-briefing'),
  briefingBox: document.getElementById('briefing-box'),
  coachChatLog: document.getElementById('coach-chat-log'),
  coachChatForm: document.getElementById('coach-chat-form'),
  inpCoachChat: document.getElementById('inp-coach-chat'),
  btnSendCoachChat: document.getElementById('btn-send-coach-chat'),
  btnResetCoachChat: document.getElementById('btn-reset-coach-chat'),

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
  revScorecard: document.getElementById('rev-scorecard'),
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
  rubricTooltip: document.getElementById('rubric-tooltip'),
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
  outcomeFilter: 'all',
  chartMetric: 'overall',
  trendWindow: '10',
  runSearch: '',
  games: [],
  activeDrill: null,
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

function score100ToGrade(s) {
  if (s === null || s === undefined || Number.isNaN(s)) return '—';
  const v = Number(s);
  if (v >= 96) return 'A+';
  if (v >= 92) return 'A';
  if (v >= 88) return 'A-';
  if (v >= 84) return 'B+';
  if (v >= 80) return 'B';
  if (v >= 76) return 'B-';
  if (v >= 72) return 'C+';
  if (v >= 68) return 'C';
  if (v >= 63) return 'C-';
  if (v >= 58) return 'D+';
  if (v >= 53) return 'D';
  if (v >= 48) return 'D-';
  return 'F';
}

function score100Color(score) {
  const isLight = (document.documentElement.dataset.theme || 'editorial') === 'editorial';
  if (score === null || score === undefined) return isLight ? '#64748b' : '#8b9bb4';
  if (score >= 88) return isLight ? '#047857' : '#34d399'; // A range
  if (score >= 76) return isLight ? '#1d4ed8' : '#c8ff00'; // B range
  if (score >= 63) return isLight ? '#b45309' : '#fbbf24'; // C range
  return isLight ? '#dc2626' : '#fb7185';                  // D/F range
}

function getReviewScore100(r) {
  if (r.calibratedScore !== undefined && r.calibratedScore !== null) {
    return Number(r.calibratedScore);
  }
  const gs = r.gradeScore !== undefined && r.gradeScore !== null ? Number(r.gradeScore) : gradeToScore(r.grade);
  if (gs === null) return null;
  const table = [45, 50, 55, 60, 65, 70, 74, 78, 82, 86, 90, 94, 98];
  return table[Math.max(0, Math.min(table.length - 1, gs))];
}

function showRubricTooltip(anchorEl, title, desc, scale = '', tipText = '') {
  const tip = el.rubricTooltip;
  if (!tip) return;
  tip.innerHTML = `
    <div class="rt-title">${escapeHtml(title)}</div>
    <div class="rt-desc">${escapeHtml(desc)}</div>
    ${tipText ? `<div class="rt-tip">${escapeHtml(tipText)}</div>` : ''}
    ${scale ? `<div class="rt-scale">${escapeHtml(scale)}</div>` : ''}
  `;
  tip.classList.remove('hidden');
  const r = anchorEl.getBoundingClientRect();
  const tw = tip.offsetWidth || 340;
  const th = tip.offsetHeight || 120;
  let left = r.left + r.width / 2 - tw / 2;
  left = Math.max(10, Math.min(window.innerWidth - tw - 10, left));
  let top = r.top - th - 8;
  if (top < 10) {
    top = Math.min(window.innerHeight - th - 10, r.bottom + 8);
  }
  tip.style.left = `${Math.round(left)}px`;
  tip.style.top = `${Math.round(top)}px`;
}

function hideRubricTooltip() {
  if (el.rubricTooltip) el.rubricTooltip.classList.add('hidden');
}

function bindRubricTooltip(node, title, desc, scale = '', tipText = '') {
  node.addEventListener('mouseenter', () => showRubricTooltip(node, title, desc, scale, tipText));
  node.addEventListener('mouseleave', hideRubricTooltip);
  node.addEventListener('focus', () => showRubricTooltip(node, title, desc, scale, tipText));
  node.addEventListener('blur', hideRubricTooltip);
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

function getReviewMetricScore(r, metric = 'overall') {
  if (metric !== 'overall') {
    const val = r.rubric?.pillars?.[metric];
    return typeof val === 'number' ? val : null;
  }
  return getReviewScore100(r);
}

function getFilteredReviews() {
  let list = state.reviews;
  if (state.gameFilter !== 'all') {
    list = list.filter((r) => (r.game || 'Other FPS') === state.gameFilter);
  }
  if (state.outcomeFilter === 'losses') {
    list = list.filter((r) => ['lost_fight', 'bad_drop_unarmed'].includes(r.outcome));
  } else if (state.outcomeFilter === 'wins') {
    list = list.filter((r) => ['win_or_clutch', 'survived_reset'].includes(r.outcome));
  }
  return list;
}

function getGameFilteredReviews() {
  return getFilteredReviews();
}

function getWindowedReviews() {
  const filtered = getFilteredReviews();
  if (state.trendWindow === 'all') return filtered;
  const n = Number(state.trendWindow) || 10;
  return filtered.slice(0, n);
}

function syncMetricPills() {
  el.metricPills.querySelectorAll('.metric-pill').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.metric === state.chartMetric);
  });
  const mLabel = METRIC_LABELS[state.chartMetric] || 'Overall Score';
  el.chartFootnoteLeft.textContent = `Solid lime: ${mLabel} (0–100 calibrated) · Dashed blue: trend slope`;
}

function selectChartMetric(metric) {
  state.chartMetric = metric in METRIC_LABELS ? metric : 'overall';
  syncMetricPills();
  renderTrendsHero();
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
  const gameTxt = state.gameFilter === 'all' ? 'all games' : state.gameFilter;
  const outTxt =
    state.outcomeFilter === 'losses'
      ? ' · losses only'
      : state.outcomeFilter === 'wins'
        ? ' · wins & clutches'
        : '';
  el.breakdownScopeNote.textContent = `Showing ${gameTxt}${outTxt}`;
}

function renderTrendsHero() {
  syncMetricPills();
  const windowedNewestFirst = getWindowedReviews();
  // Chronological oldest -> newest (sorted by true recordedAt play date!)
  const chrono = [...windowedNewestFirst].reverse();
  const scored = chrono
    .map((r, idx) => ({
      review: r,
      idx,
      score: getReviewMetricScore(r, state.chartMetric),
    }))
    .filter((d) => d.score !== null);

  el.habitCount.textContent = `${windowedNewestFirst.length} run${windowedNewestFirst.length === 1 ? '' : 's'}`;
  const btnScope = state.trendWindow === 'all' ? 'All Runs' : `Last ${state.trendWindow} Runs`;
  el.btnCoachBriefing.textContent = `✨ Generate Coach Briefing (${btnScope})`;
  el.btnCoachBriefing.disabled = windowedNewestFirst.length < 2;

  // KPIs & Momentum Badge (continuous calibrated 0-100 points)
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

    el.kpiLatest.textContent = `${latest.score.toFixed(1)} (${latest.review.grade || score100ToGrade(latest.score)})`;
    el.kpiLatest.style.color = score100Color(latest.score);
    el.kpiAvg.textContent = `${avg.toFixed(1)} (${score100ToGrade(avg)})`;
    el.kpiAvg.style.color = score100Color(avg);
    el.kpiBest.textContent = `${best.toFixed(1)} (${score100ToGrade(best)})`;
    el.kpiBest.style.color = score100Color(best);

    if (scored.length >= 2) {
      const split = Math.max(1, Math.floor(scored.length / 2));
      const earlier = scored.slice(0, split);
      const recent = scored.slice(split);
      const prevAvg = earlier.reduce((a, b) => a + b.score, 0) / earlier.length;
      const recAvg = recent.reduce((a, b) => a + b.score, 0) / recent.length;
      const diff = recAvg - prevAvg;
      const sign = diff >= 0 ? '+' : '';

      if (diff >= 2.0) {
        el.kpiDelta.textContent = `▲ ${sign}${diff.toFixed(1)} pts`;
        el.kpiDelta.style.color = '#34d399';
        el.trendBadge.className = 'trend-badge trend-up';
        el.trendBadge.textContent = `▲ Improving (${prevAvg.toFixed(1)} → ${recAvg.toFixed(1)})`;
      } else if (diff <= -2.0) {
        el.kpiDelta.textContent = `▼ ${diff.toFixed(1)} pts`;
        el.kpiDelta.style.color = '#fb7185';
        el.trendBadge.className = 'trend-badge trend-down';
        el.trendBadge.textContent = `▼ Slumping (${prevAvg.toFixed(1)} → ${recAvg.toFixed(1)})`;
      } else {
        el.kpiDelta.textContent = `${sign}${diff.toFixed(1)} pts`;
        el.kpiDelta.style.color = '#fbbf24';
        el.trendBadge.className = 'trend-badge trend-steady';
        el.trendBadge.textContent = `→ Holding Steady (~${avg.toFixed(1)})`;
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
  const padL = 42;
  const padR = 18;
  const padT = 18;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const Y_MIN = 45;
  const Y_MAX = 100;

  if (scored.length === 0) {
    svg.innerHTML = `
      <text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#64748b" font-size="13">
        Review 2+ clips to plot your calibrated score trajectory over time
      </text>
    `;
    return;
  }

  const xFor = (i) =>
    scored.length === 1 ? padL + plotW / 2 : padL + (i / (scored.length - 1)) * plotW;
  const yFor = (score) => {
    const clamped = Math.max(Y_MIN, Math.min(Y_MAX, score));
    return padT + (1 - (clamped - Y_MIN) / (Y_MAX - Y_MIN)) * plotH;
  };

  // Horizontal gridlines at calibrated A / B / C / D bands
  const gridLevels = [
    { label: 'A 92', score: 92 },
    { label: 'B 82', score: 82 },
    { label: 'C 70', score: 70 },
    { label: 'D 56', score: 56 },
  ];

  const theme = document.documentElement.dataset.theme || 'editorial';
  const metricLbl = METRIC_LABELS[state.chartMetric] || 'Overall Score';
  if (el.chartFootnoteLeft) {
    const lineLabel = theme === 'cockpit' ? 'Solid orange' : theme === 'editorial' ? 'Solid blue' : 'Solid lime';
    const trendLabel = theme === 'editorial' ? 'Dashed green' : 'Dashed blue';
    el.chartFootnoteLeft.textContent = `${lineLabel}: ${metricLbl} (0–100 calibrated) · ${trendLabel}: trend slope`;
  }
  const chartPalette =
    theme === 'cockpit'
      ? { line: '#ff5500', area: '#ff5500', trend: '#38bdf8', grid: '#2a2e38', axis: '#9ca3af', dotStroke: '#16181d' }
      : theme === 'editorial'
      ? { line: '#2563eb', area: '#2563eb', trend: '#059669', grid: '#e2e8f0', axis: '#64748b', dotStroke: '#ffffff' }
      : { line: '#c8ff00', area: '#c8ff00', trend: '#38bdf8', grid: '#1f2937', axis: '#64748b', dotStroke: '#080a0d' };

  let out = `
    <defs>
      <linearGradient id="limeArea" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="${chartPalette.area}" stop-opacity="0.22" />
        <stop offset="100%" stop-color="${chartPalette.area}" stop-opacity="0.0" />
      </linearGradient>
    </defs>
  `;

  for (const g of gridLevels) {
    const y = yFor(g.score).toFixed(1);
    out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${chartPalette.grid}" stroke-dasharray="3 4" />`;
    out += `<text x="${padL - 7}" y="${Number(y) + 4}" text-anchor="end" fill="${chartPalette.axis}" font-size="10.5" font-weight="700">${g.label}</text>`;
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
    out += `<polyline points="${polyPts}" fill="none" stroke="${chartPalette.line}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />`;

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
      const yStart = yFor(intercept);
      const yEnd = yFor(intercept + slope * (n - 1));
      out += `<line x1="${pts[0].x.toFixed(1)}" y1="${yStart.toFixed(1)}" x2="${pts[n - 1].x.toFixed(1)}" y2="${yEnd.toFixed(1)}" stroke="${chartPalette.trend}" stroke-width="2" stroke-dasharray="6 5" opacity="0.85" />`;
    }
  }

  // X-axis run labels (oldest -> newest by true recordedAt play date)
  const labelStep = pts.length <= 10 ? 1 : Math.ceil(pts.length / 8);
  pts.forEach((p, i) => {
    if (i % labelStep === 0 || i === pts.length - 1) {
      const dateStr = p.review.recordedAt || p.review.createdAt || '';
      const shortDate = dateStr.slice(5, 10) || `#${i + 1}`;
      out += `<text x="${p.x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="${chartPalette.axis}" font-size="10.5">${escapeHtml(shortDate)}</text>`;
    }
  });

  // Clickable Dots
  pts.forEach((p, i) => {
    const isActive = p.review.id === state.activeReviewId;
    const col = score100Color(p.score);
    if (isActive) {
      out += `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="10.5" fill="none" stroke="${col}" stroke-width="2" opacity="0.55" />`;
    }
    out += `<circle class="chart-dot" data-idx="${i}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${isActive ? 6.5 : 5.5}" fill="${col}" stroke="${chartPalette.dotStroke}" stroke-width="2" />`;
  });

  svg.innerHTML = out;

  // Bind hover tooltip & click-to-jump
  svg.querySelectorAll('.chart-dot').forEach((dot) => {
    const idx = Number(dot.getAttribute('data-idx'));
    const p = pts[idx];
    dot.addEventListener('mouseenter', (ev) => {
      const mLabel = METRIC_LABELS[state.chartMetric] || 'Score';
      const outMeta = OUTCOME_LABELS[p.review.outcome];
      const outTag = outMeta ? ` · ${outMeta.text}` : '';
      const playDate = p.review.recordedAt || p.review.createdAt || '';
      el.chartTooltip.innerHTML = `
        <strong>${mLabel}: ${p.score.toFixed(1)}/100 (${score100ToGrade(p.score)})</strong><br/>
        <span>${escapeHtml(p.review.title || p.review.fileName)}</span><br/>
        <span style="color:#94a3b8">${escapeHtml(p.review.game || 'FPS')}${outTag} · ${escapeHtml(playDate)}</span>
      `;
      el.chartTooltip.classList.remove('hidden');
      const rect = el.chartStage.getBoundingClientRect();
      const left = Math.min(rect.width - 245, Math.max(8, ev.clientX - rect.left + 12));
      const top = Math.max(8, ev.clientY - rect.top - 64);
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

function renderActiveDrillCard() {
  const d = state.activeDrill;
  if (!d) {
    el.drillKicker.textContent = '🎯 ACTIVE DRILL';
    el.focusText.textContent = 'Review a couple of clips to set your active drill.';
    el.drillProgressRow.classList.add('hidden');
    return;
  }
  const modeTag = d.mode === 'auto' ? 'AUTO' : d.mode === 'custom' ? 'CUSTOM' : 'LOCKED';
  el.drillKicker.textContent = `🎯 ACTIVE DRILL · ${d.label.toUpperCase()} (${modeTag})`;
  el.focusText.textContent = d.cue;

  if (d.applicableCount > 0) {
    const pct = d.passRatePct ?? 0;
    const gradBtn = d.readyToGraduate
      ? `<button id="btn-graduate-drill" class="btn btn-primary btn-sm" type="button">🎓 Graduate → ${escapeHtml(d.nextPillarLabel)}</button>`
      : '';
    el.drillProgressRow.innerHTML = `
      <div class="drill-bar-wrap">
        <span><strong>${d.passedCount}/${d.applicableCount}</strong> passed (${pct}%)</span>
        <div class="drill-bar-track"><div class="drill-bar-fill" style="width:${pct}%"></div></div>
      </div>
      ${gradBtn}
    `;
    el.drillProgressRow.classList.remove('hidden');
    const gBtn = document.getElementById('btn-graduate-drill');
    if (gBtn) {
      gBtn.addEventListener('click', () => saveActiveDrill('preset', d.nextPillar, ''));
    }
  } else {
    el.drillProgressRow.innerHTML = '<span class="muted">Play &amp; clip a fight to start tracking your drill pass rate.</span>';
    el.drillProgressRow.classList.remove('hidden');
  }
}

async function saveActiveDrill(mode, pillar, customCue) {
  const res = await fetch('/api/drill', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, pillar, customCue }),
  });
  const data = await res.json();
  if (data.ok && data.activeDrill) {
    state.activeDrill = data.activeDrill;
    el.drillEditor.classList.add('hidden');
    renderActiveDrillCard();
  }
}

function renderHabitRadar(chronoReviews) {
  renderActiveDrillCard();
  if (!chronoReviews.length) {
    el.mistakeBars.innerHTML = '<span class="muted">No skill rubric data yet.</span>';
    el.habitTagsRow.innerHTML = '';
    return;
  }

  const calibratedRuns = chronoReviews.filter((r) => r.rubric && r.rubric.pillars);
  const split = Math.floor(calibratedRuns.length / 2);

  if (calibratedRuns.length > 0) {
    el.radarBarsTitle.textContent = 'Calibrated Skill Pillars (Click Any Pillar to Plot)';
    const pillarsMeta = [
      { key: 'positioning', label: 'Positioning & Cover' },
      { key: 'aim_peeks', label: 'Aim & Peeks' },
      { key: 'shields_reloads', label: 'Shields & Reloads' },
      { key: 'game_sense', label: 'Game Sense' },
    ];
    const earlier = calibratedRuns.slice(0, split);
    const recent = calibratedRuns.slice(split);

    const avgFor = (arr, key) => {
      const vals = arr.map((r) => r.rubric?.pillars?.[key]).filter((v) => typeof v === 'number');
      if (!vals.length) return null;
      return vals.reduce((a, b) => a + b, 0) / vals.length;
    };

    const rows = pillarsMeta
      .map((pm) => {
        const avg = avgFor(calibratedRuns, pm.key);
        const eAvg = avgFor(earlier, pm.key);
        const rAvg = avgFor(recent, pm.key);
        return { ...pm, avg, diff: eAvg !== null && rAvg !== null ? rAvg - eAvg : null };
      })
      .filter((r) => r.avg !== null);

    rows.sort((a, b) => a.avg - b.avg);

    el.mistakeBars.innerHTML = rows
      .map((r) => {
        const pct = Math.max(8, Math.min(100, Math.round(r.avg)));
        const col = score100Color(r.avg);
        let deltaHtml = '<span class="delta-flat">→</span>';
        if (r.diff !== null && Math.abs(r.diff) >= 1.5) {
          deltaHtml =
            r.diff > 0
              ? `<span class="delta-good" title="Improving in recent runs">▲+${r.diff.toFixed(0)}</span>`
              : `<span class="delta-bad" title="Dipping in recent runs">▼${r.diff.toFixed(0)}</span>`;
        }
        const activeCls = state.chartMetric === r.key ? 'active-pillar' : '';
        return `
          <div class="mbar-row clickable ${activeCls}" data-pillar="${r.key}" tabindex="0">
            <span class="mbar-label">${escapeHtml(r.label)}</span>
            <div class="mbar-track"><div class="mbar-fill-skill" style="width:${pct}%;background:${col}"></div></div>
            <span class="mbar-val"><strong>${r.avg.toFixed(0)}</strong> ${deltaHtml}</span>
          </div>
        `;
      })
      .join('');

    el.mistakeBars.querySelectorAll('.mbar-row.clickable').forEach((row) => {
      const pk = row.getAttribute('data-pillar');
      const help = PILLAR_HELP[pk];
      const match = rows.find((x) => x.key === pk);
      if (help) {
        const deltaNote =
          match && match.diff !== null
            ? `Avg ${match.avg.toFixed(1)}/100 (${match.diff >= 0 ? '+' : ''}${match.diff.toFixed(1)} vs earlier runs). ${help.scale}`
            : help.scale;
        bindRubricTooltip(row, help.title, help.desc, deltaNote, help.tip || '');
      }
      row.addEventListener('click', () => {
        hideRubricTooltip();
        selectChartMetric(state.chartMetric === pk ? 'overall' : pk);
      });
    });
  } else {
    el.radarBarsTitle.textContent = 'Calibrated Skill Pillars';
    el.mistakeBars.innerHTML = '<span class="muted">No calibrated rubric runs yet.</span>';
  }

  // Calibrated Mistake Rates (% of fights where binary detector >= 0.60)
  const mistakeRuns = chronoReviews.filter((r) => r.mistakes && Object.keys(r.mistakes).length > 0);
  if (mistakeRuns.length > 0) {
    el.mistakeRatesTitle.textContent = 'Calibrated Mistake Rates (% of Fights)';
    const mSplit = Math.floor(mistakeRuns.length / 2);
    const mEarlier = mistakeRuns.slice(0, mSplit);
    const mRecent = mistakeRuns.slice(mSplit);

    const rateFor = (arr, k) => {
      if (!arr.length) return 0;
      const hits = arr.filter((r) => Number(r.mistakes?.[k] || 0) >= 0.6).length;
      return Math.round((100 * hits) / arr.length);
    };

    const mRows = Object.entries(MISTAKE_LABELS)
      .map(([k, label]) => {
        const hits = mistakeRuns.filter((r) => Number(r.mistakes?.[k] || 0) >= 0.6).length;
        const pct = Math.round((100 * hits) / mistakeRuns.length);
        const ePct = mEarlier.length ? rateFor(mEarlier, k) : null;
        const rPct = mRecent.length ? rateFor(mRecent, k) : null;
        return { k, label, hits, total: mistakeRuns.length, pct, diff: ePct !== null && rPct !== null ? rPct - ePct : null };
      })
      .filter((x) => x.pct > 0)
      .sort((a, b) => b.pct - a.pct);

    el.habitTagsRow.innerHTML = mRows.length
      ? mRows
          .map((x) => {
            let arrow = '';
            if (x.diff !== null && Math.abs(x.diff) >= 15) {
              arrow = x.diff < 0 ? ' <span class="delta-good">▼</span>' : ' <span class="delta-bad">▲</span>';
            }
            return `<span class="habit-chip" data-mistake="${x.k}" tabindex="0">${escapeHtml(x.label)} <strong>${x.pct}%</strong>${arrow}</span>`;
          })
          .join('')
      : '<span class="muted">Clean window — no recurring failure modes flagged!</span>';

    el.habitTagsRow.querySelectorAll('.habit-chip[data-mistake]').forEach((chip) => {
      const mk = chip.getAttribute('data-mistake');
      const help = MISTAKE_HELP[mk];
      const item = mRows.find((x) => x.k === mk);
      if (help && item) {
        const trendTxt =
          item.diff !== null && Math.abs(item.diff) >= 15
            ? item.diff < 0
              ? ' · ▼ Improving (happening less often)'
              : ' · ▲ Rising (happening more often)'
            : '';
        bindRubricTooltip(
          chip,
          `${help.title} (${item.hits}/${item.total} fights)`,
          help.desc,
          `Lower % is better${trendTxt}`,
          help.tip || ''
        );
      }
    });
  } else {
    el.mistakeRatesTitle.textContent = 'Top Recurring Habit Tags';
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
  if (data.activeDrill) state.activeDrill = data.activeDrill;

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
  const scoreTxt = r.isCalibrated && r.calibratedScore != null ? `${Math.round(r.calibratedScore)} · ` : '';
  const outMeta = OUTCOME_LABELS[r.outcome];
  const outChip = outMeta ? `<span class="outcome-chip ${outMeta.cls}">${outMeta.text}</span>` : '';
  const playDate = r.recordedAt || r.createdAt || '';
  item.innerHTML = `
    <div class="review-item-top">
      <span>${escapeHtml(r.title || r.fileName)}</span>
      <span class="mini-grade">${scoreTxt}${escapeHtml(r.grade || '—')}</span>
    </div>
    <div class="review-item-meta">
      <span class="game-chip">${escapeHtml(r.game || 'FPS')}</span>
      ${outChip}
      <span>${escapeHtml(playDate)} · ${fmtDuration(r.durationSeconds)}</span>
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

  el.revGrade.textContent =
    rev.isCalibrated && rev.calibratedScore != null
      ? `${rev.grade || '—'} · ${rev.calibratedScore.toFixed(1)}`
      : rev.grade || '—';
  el.revTitle.textContent = rev.title || rev.fileName;
  el.revMeta.textContent = `${rev.game || 'FPS'} · ${rev.fileName} · ${fmtDuration(rev.durationSeconds)} · ${rev.model || 'Gemini 4'}${rev.usedAgentic ? ' · Agentic Video ✓' : ''}${rev.isCalibrated ? ' · Calibrated ✓' : ''}`;

  if (rev.rubric && rev.rubric.pillars) {
    const p = rev.rubric.pillars;
    const pills = [
      ['Cover', p.positioning],
      ['Aim', p.aim_peeks],
      ['Shields', p.shields_reloads],
      ['Game Sense', p.game_sense],
    ]
      .filter(([, v]) => typeof v === 'number')
      .map(([lbl, v]) => `<span class="sc-pill">${lbl} <strong style="color:${score100Color(v)}">${Math.round(v)}</strong></span>`)
      .join('');
    const outMeta = OUTCOME_LABELS[rev.outcome];
    const ctxTxt = CONTEXT_LABELS[rev.fightContext] || '';
    const outPill = outMeta ? `<span class="outcome-chip ${outMeta.cls}">${outMeta.text}${ctxTxt ? ` · ${ctxTxt}` : ''}</span>` : '';
    const de = rev.drillEval || rev.rubric.drill;
    let drillPill = '';
    if (de && de.status) {
      const dTxt = de.status === 'passed' ? '🎯 Drill ✅' : de.status === 'missed' ? '🎯 Drill ❌' : '🎯 Drill N/A';
      const dCls = de.status === 'passed' ? 'outcome-win' : de.status === 'missed' ? 'outcome-loss' : 'outcome-neutral';
      drillPill = `<span class="outcome-chip ${dCls}" title="${escapeHtml(de.cue || '')}">${dTxt}</span>`;
    }
    el.revScorecard.innerHTML = `<span class="sc-badge">✓ Calibrated (${rev.rubric.overall.toFixed(1)}/100)</span>${pills}${outPill}${drillPill}`;
    el.revScorecard.classList.remove('hidden');
  } else {
    el.revScorecard.classList.add('hidden');
    el.revScorecard.innerHTML = '';
  }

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

el.selOutcomeFilter.addEventListener('change', () => {
  state.outcomeFilter = el.selOutcomeFilter.value;
  onScopeChanged();
});

el.selTrendWindow.addEventListener('change', () => {
  state.trendWindow = el.selTrendWindow.value;
  el.briefingBox.classList.add('hidden');
  renderTrendsHero();
});

el.metricPills.querySelectorAll('.metric-pill').forEach((btn) => {
  const mKey = btn.dataset.metric;
  const help = PILLAR_HELP[mKey];
  if (help) {
    bindRubricTooltip(btn, help.title, help.desc, help.scale, help.tip || '');
  }
  btn.addEventListener('click', () => {
    hideRubricTooltip();
    selectChartMetric(mKey);
  });
});

el.btnChangeDrill.addEventListener('click', () => {
  const isHidden = el.drillEditor.classList.toggle('hidden');
  if (!isHidden && state.activeDrill) {
    const d = state.activeDrill;
    el.selDrillPreset.value = d.mode === 'auto' ? 'auto' : d.mode === 'custom' ? 'custom' : d.pillar;
    el.inpCustomDrill.value = d.mode === 'custom' ? d.cue : '';
    el.inpCustomDrill.classList.toggle('hidden', el.selDrillPreset.value !== 'custom');
  }
});

el.selDrillPreset.addEventListener('change', () => {
  el.inpCustomDrill.classList.toggle('hidden', el.selDrillPreset.value !== 'custom');
});

el.btnCancelDrill.addEventListener('click', () => el.drillEditor.classList.add('hidden'));

el.btnSaveDrill.addEventListener('click', () => {
  const v = el.selDrillPreset.value;
  if (v === 'auto') saveActiveDrill('auto', '', '');
  else if (v === 'custom') saveActiveDrill('custom', '', el.inpCustomDrill.value.trim());
  else saveActiveDrill('preset', v, '');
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

function renderCoachChat(messages) {
  if (!el.coachChatLog) return;
  const list = Array.isArray(messages) ? messages : [];
  if (!list.length) {
    el.coachChatLog.classList.add('hidden');
    el.coachChatLog.innerHTML = '';
    return;
  }
  el.coachChatLog.classList.remove('hidden');
  el.coachChatLog.innerHTML = list
    .map((m) => {
      const badge = m.source === 'discord' ? 'Discord' : 'Web';
      return `
        <div class="coach-chat-msg">
          <div class="coach-chat-q">
            <span>You: ${escapeHtml(m.q || '')}</span>
            <span class="coach-chat-meta">${escapeHtml(badge)} · ${escapeHtml(m.ts || '')}</span>
          </div>
          <div class="coach-chat-a">${escapeHtml(m.a || '')}</div>
        </div>
      `;
    })
    .join('');
  el.coachChatLog.scrollTop = el.coachChatLog.scrollHeight;
}

async function loadCoachChat() {
  try {
    const res = await fetch('/api/chat');
    const data = await res.json();
    if (data.ok) renderCoachChat(data.messages || []);
  } catch {}
}

if (el.coachChatForm) {
  el.coachChatForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const q = el.inpCoachChat.value.trim();
    if (!q) return;
    el.inpCoachChat.value = '';
    el.btnSendCoachChat.disabled = true;
    el.btnSendCoachChat.textContent = 'Thinking…';
    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: q, model: state.model, source: 'web' }),
      });
      const data = await res.json();
      if (!data.ok) {
        alert(data.error || 'Coach chat failed');
      } else {
        renderCoachChat(data.messages || []);
      }
    } catch (err) {
      alert(err.message);
    } finally {
      el.btnSendCoachChat.disabled = false;
      el.btnSendCoachChat.textContent = 'Ask Coach';
    }
  });
}

if (el.btnResetCoachChat) {
  el.btnResetCoachChat.addEventListener('click', async () => {
    const res = await fetch('/api/chat/reset', { method: 'POST' });
    const data = await res.json();
    if (data.ok) renderCoachChat([]);
  });
}

// Periodically refresh list if Auto-Watch is running so new Xbox clips pop in live
setInterval(() => {
  if (state.watcherEnabled && !state.activeJobId) {
    loadReviews(null, { background: true });
    loadCoachChat();
  }
}, 10000);

// Theme Switcher (Editorial Light / Pilot Cockpit / Classic Dark)
function applyFpsTheme(themeName) {
  const valid = ['editorial', 'cockpit', 'dark'];
  const chosen = valid.includes(themeName) ? themeName : 'editorial';
  document.documentElement.dataset.theme = chosen;
  localStorage.setItem('fps_theme', chosen);
  document.querySelectorAll('#theme-switcher .theme-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.theme === chosen);
  });
  if (state.reviews.length) {
    renderTrendsHero();
  }
}

document.querySelectorAll('#theme-switcher .theme-btn').forEach((btn) => {
  btn.addEventListener('click', () => applyFpsTheme(btn.dataset.theme));
});
applyFpsTheme(localStorage.getItem('fps_theme') || 'editorial');

// Boot
await loadConfig();
await loadReviews();
await loadCoachChat();
