const EDITION_URL = 'data/edition.json';
const STALE_AFTER_HOURS = 18;
const ARCHIVE_INDEX_URL = 'data/archive/index.json';
const STORE_KEY = 'the_margin_state_v1';
const VALID_THEMES = new Set(['paper', 'crisp', 'night']);
const VALID_FONTS = new Set(['serif', 'sans']);
const VALID_LAYOUTS = new Set(['split', 'focus']);
const VALID_SOURCES = new Set(['all', 'TH', 'IE']);
const SIZE_LABELS = {
  sm: 'Small · 14px',
  md: 'Medium · 16px',
  lg: 'Large · 19px',
  xl: 'Extra Large · 21px'
};

const defaultState = {
  theme: 'paper',
  font: 'serif',
  size: 'md',
  layout: 'split',
  source: 'all',
  cat: 'must-read',
  query: '',
  selectedId: '',
  readIds: [],
  savedIds: [],
  notes: {},
  library: {} // full copies of saved/annotated briefs, so they outlive the daily edition
};

function loadState() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    const merged = { ...defaultState, ...parsed };
    if (!VALID_THEMES.has(merged.theme)) merged.theme = 'paper';
    if (!VALID_FONTS.has(merged.font)) merged.font = 'serif';
    if (!SIZE_LABELS[merged.size]) merged.size = 'md';
    if (!VALID_LAYOUTS.has(merged.layout)) merged.layout = 'split';
    if (!VALID_SOURCES.has(merged.source)) merged.source = 'all';
    if (!Array.isArray(merged.readIds)) merged.readIds = [];
    if (!Array.isArray(merged.savedIds)) merged.savedIds = [];
    if (!merged.notes || typeof merged.notes !== 'object' || Array.isArray(merged.notes)) merged.notes = {};
    if (!merged.library || typeof merged.library !== 'object' || Array.isArray(merged.library)) merged.library = {};
    merged.query = '';
    return merged;
  } catch (_) {
    return { ...defaultState, readIds: [], savedIds: [], notes: {}, library: {} };
  }
}

let saveTimer = null;
function saveState(immediate = false) {
  clearTimeout(saveTimer);
  const persist = () => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (_) {}
  };
  if (immediate) {
    persist();
  } else {
    saveTimer = setTimeout(persist, 120);
  }
}

let briefs = [];
let filteredCache = [];
let archiveDates = [];
let currentArchiveMode = 'latest'; // 'latest' | 'weekly' | 'YYYY-MM-DD'
let editionMeta = 'Preview Edition · Sample UPSC Briefs';
let editionNote = 'Links open official newspaper sections of The Hindu and The Indian Express.';
let editionStatus = 'Preview edition';
let isLiveEdition = false;
let state = loadState();
let toastTimer = null;
let searchTimer = null;
let backupStatusTimer = null;

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const workspace = $('#workspace');
const storyList = $('#storyList');
const readerPane = $('#readerPane');
const readerInner = $('#readerInner');
const searchInput = $('#searchInput');
const savedCountEl = $('#savedCount');
const resultCountEl = $('#resultCount');
const editionLabelEl = $('#editionLabel');
const editionStatusLine = $('#editionStatusLine');
const progressText = $('#progressText');
const progressFill = $('#progressFill');
const toastEl = $('#toast');
const themeColorMeta = $('#themeColorMeta');
const appearanceBtn = $('#appearanceBtn');
const appearanceMenu = $('#appearanceMenu');
const appearanceCloseBtn = $('#appearanceCloseBtn');
const sizeReadout = $('#sizeReadout');
const archiveSelect = $('#archiveSelect');
const weeklyBtn = $('#weeklyBtn');
const backupStatusEl = $('#backupStatus');
const importBackupInput = $('#importBackupInput');

function showToast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove('show'), 2100);
}

function showBackupStatus(msg, isError = false) {
  if (!backupStatusEl) return;
  backupStatusEl.textContent = msg;
  backupStatusEl.dataset.error = String(isError);
  backupStatusEl.hidden = false;
  clearTimeout(backupStatusTimer);
  backupStatusTimer = setTimeout(() => {
    backupStatusEl.hidden = true;
  }, 5500);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function safeUrl(url) {
  return /^https:\/\/([a-z0-9-]+\.)*(thehindu\.com|indianexpress\.com|news\.google\.com)\//i.test(String(url)) ? String(url) : '#';
}

function isKept(id) {
  return state.savedIds.includes(id) || Boolean(state.notes[id] && state.notes[id].trim());
}

function findBrief(id) {
  return filteredCache.find(b => b.id === id) || briefs.find(b => b.id === id) || state.library[id] || null;
}

// Copy (or drop) a brief in the on-device library as it is saved or annotated
function syncLibrary(id) {
  const b = findBrief(id);
  if (!isKept(id)) delete state.library[id];
  else if (b) {
    const { _search, _archiveDateLabel, ...copy } = b;
    state.library[id] = copy;
  }
}

// Recover briefs saved by the previous version, which stored only ids
async function backfillLibrary() {
  const missing = () => [...new Set([...state.savedIds, ...Object.keys(state.notes)])]
    .filter(id => isKept(id) && !state.library[id]);
  briefs.forEach(b => { if (isKept(b.id)) syncLibrary(b.id); });
  for (const entry of archiveDates) {
    const want = new Set(missing());
    if (!want.size) break;
    try {
      const res = await fetch(`data/archive/${encodeURIComponent(entry.date)}.json`);
      if (!res.ok) continue;
      const data = await res.json();
      (data.briefs || []).forEach(b => { if (want.has(b.id)) state.library[b.id] = b; });
    } catch (_) {}
  }
  saveState();
}

function formatEditionStatus(data, fallbackLabel = 'Preview') {
  const modeRaw = (data && typeof data.enrichment_mode === 'string')
    ? data.enrichment_mode.toLowerCase()
    : (data && data.aiEnriched ? 'ai' : 'rules');
  const modeText = modeRaw === 'ai' ? 'AI' : 'Rules';

  if (data && typeof data.updatedTimeIst === 'string' && data.updatedTimeIst.trim()) {
    return `Updated ${data.updatedTimeIst.trim()} · ${modeText}`;
  }
  if (data && typeof data.generated_at_ist === 'string' && data.generated_at_ist.trim()) {
    const parts = data.generated_at_ist.split(',');
    const timePart = (parts.length > 1 ? parts[1] : parts[0]).trim().replace(/^0(\d:)/, '$1');
    return `Updated ${timePart} · ${modeText}`;
  }
  if (data && typeof data.editionLabel === 'string' && data.editionLabel.includes(',')) {
    const timePart = data.editionLabel.split(',').slice(1).join(',').trim().replace(/^0(\d:)/, '$1');
    return `Updated ${timePart} · ${modeText}`;
  }
  return `${fallbackLabel} · ${modeText}`;
}

function updateEditionStatusUI() {
  if (editionStatusLine) {
    editionStatusLine.textContent = editionStatus;
    editionStatusLine.title = editionStatus;
  }
}

function applyAppearance() {
  const root = document.documentElement;
  root.dataset.theme = state.theme;
  root.dataset.font = state.font;
  root.dataset.size = state.size;
  workspace.dataset.layout = state.layout;

  if (themeColorMeta) {
    themeColorMeta.content = state.theme === 'night' ? '#1A1917' : state.theme === 'crisp' ? '#FFFFFF' : '#FAF9F5';
  }
  if (sizeReadout) sizeReadout.textContent = SIZE_LABELS[state.size] || SIZE_LABELS.md;

  $$('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === state.theme)));
  $$('[data-font-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.fontChoice === state.font)));
  $$('[data-size-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.sizeChoice === state.size)));
  $$('[data-layout-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.layoutChoice === state.layout)));
  $$('[data-source]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.source === state.source)));
}

function setMenuOpen(open) {
  appearanceMenu.hidden = !open;
  appearanceBtn.setAttribute('aria-expanded', String(open));
}

function computeFiltered() {
  const q = state.query.trim().toLowerCase();
  const pool = state.cat === 'saved'
    ? state.savedIds.map(id => state.library[id] || briefs.find(b => b.id === id)).filter(Boolean)
    : briefs;
  filteredCache = pool.filter((b) => {
    if (state.source !== 'all' && !(b.sources || []).some(s => s.code === state.source)) return false;
    if (state.cat === 'must-read' && b.priority !== 'must-read') return false;
    if (!['all', 'must-read', 'saved'].includes(state.cat)) {
      if (b.paper !== state.cat && !(b.tags || []).includes(state.cat)) return false;
    }
    if (q) {
      const hay = b._search || [
        b.title, b.hook, b.syllabus, b.paper, b.why, b.prelimsHook || '',
        ...(b.tags || []), ...(b.bullets || []), ...(b.keywords || []),
        ...((b.prelims || []).map(p => `${p.k} ${p.v}`))
      ].join(' ').toLowerCase();
      b._search = hay;
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  return filteredCache;
}

function updateProgress() {
  const total = briefs.length || 1;
  const done = state.readIds.filter(id => briefs.some(b => b.id === id)).length;
  progressText.textContent = `${done}/${briefs.length} read`;
  progressFill.style.transform = `scaleX(${Math.min(1, done / total)})`;
  savedCountEl.textContent = `(${state.savedIds.length})`;
}

function renderTabs(scrollActive = false) {
  $$('#subjectTabs .tab-btn').forEach(btn => {
    const active = btn.dataset.cat === state.cat;
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    if (active && scrollActive) {
      btn.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
    }
  });
}

function renderArchiveControls() {
  if (weeklyBtn) {
    weeklyBtn.setAttribute('aria-pressed', String(currentArchiveMode === 'weekly'));
  }
  if (archiveSelect) {
    if (currentArchiveMode === 'weekly') {
      archiveSelect.value = 'latest';
    } else {
      const hasVal = Array.from(archiveSelect.options).some(o => o.value === currentArchiveMode);
      archiveSelect.value = hasVal ? currentArchiveMode : 'latest';
    }
  }
}

function buildMetaSpacer(b) {
  const isSaved = state.savedIds.includes(b.id);
  const isRead = state.readIds.includes(b.id);
  return `${isSaved ? '<span role="img" aria-label="Saved">★</span>' : ''}${isRead ? '<span role="img" aria-label="Read">✓</span>' : `${Number(b.readMins) || 2}m`}`;
}

function renderList() {
  const filtered = filteredCache;
  editionLabelEl.textContent = editionMeta;
  resultCountEl.textContent = `${filtered.length} ${filtered.length === 1 ? 'brief' : 'briefs'}`;

  if (filtered.length === 0) {
    storyList.innerHTML = `<li class="empty-state">No briefs match this filter.<br><button type="button" class="action-pill" style="margin-top:12px" data-action="reset-filters">Reset filters</button></li>`;
    return;
  }

  if (!filtered.some(b => b.id === state.selectedId)) {
    state.selectedId = filtered[0].id;
  }

  storyList.innerHTML = filtered.map((b) => {
    const isSelected = b.id === state.selectedId;
    const isRead = state.readIds.includes(b.id);
    const srcBadges = (b.sources || []).map(s => `<span class="chip ${s.code === 'TH' ? 'chip-th' : 'chip-ie'}">${escapeHtml(s.code)}</span>`).join('');
    const extraTag = (b.tags || []).find(t => t !== b.paper && t !== 'Prelims') || '';
    const dateChip = b._archiveDateLabel ? `<span class="chip chip-date">${escapeHtml(b._archiveDateLabel)}</span>` : '';
    return `
      <li class="story-item">
        <button type="button" class="story-card" data-id="${escapeHtml(b.id)}" aria-current="${isSelected ? 'true' : 'false'}" data-read="${isRead}">
          <div class="meta-row">
            ${b.priority === 'must-read' ? '<span class="priority-dot" title="Must-Read"></span>' : ''}
            <span class="chip chip-gs">${escapeHtml(b.paper)}</span>
            <span class="chip chip-type">${escapeHtml(String(b.syllabus || '').split('·').slice(1).join('·').trim())}</span>
            ${extraTag ? `<span class="chip chip-type">${escapeHtml(extraTag)}</span>` : ''}
            ${srcBadges}
            ${dateChip}
            <span class="meta-spacer" data-spacer-for="${escapeHtml(b.id)}">${buildMetaSpacer(b)}</span>
          </div>
          <span class="story-title">${escapeHtml(b.title)}</span>
          ${b.hook && !b.headlineOnly ? `<span class="story-hook">${escapeHtml(b.hook)}</span>` : ''}
        </button>
      </li>
    `;
  }).join('');
}

function patchCardState(id) {
  const b = findBrief(id);
  if (!b) return;
  const card = storyList.querySelector(`.story-card[data-id="${CSS.escape(id)}"]`);
  if (!card) return;
  card.dataset.read = String(state.readIds.includes(id));
  const spacer = card.querySelector('.meta-spacer');
  if (spacer) spacer.innerHTML = buildMetaSpacer(b);
}

function selectCardInDom(prevId, nextId) {
  if (prevId) {
    const oldEl = storyList.querySelector(`.story-card[data-id="${CSS.escape(prevId)}"]`);
    if (oldEl) oldEl.setAttribute('aria-current', 'false');
  }
  const newEl = storyList.querySelector(`.story-card[data-id="${CSS.escape(nextId)}"]`);
  if (newEl) newEl.setAttribute('aria-current', 'true');
}

function renderReader() {
  const filtered = filteredCache;
  if (filtered.length === 0) {
    readerInner.innerHTML = `<div class="empty-state">Select a subject or reset filters to read briefs.</div>`;
    return;
  }

  const idx = Math.max(0, filtered.findIndex(b => b.id === state.selectedId));
  const b = filtered[idx];
  const prev = filtered[idx - 1] || null;
  const next = filtered[idx + 1] || null;
  const isRead = state.readIds.includes(b.id);
  const isSaved = state.savedIds.includes(b.id);
  const noteVal = state.notes[b.id] || '';
  const publishedStr = b.publishedLabel ? `<span>·</span><span>${escapeHtml(b.publishedLabel)}</span>` : '';

  const sourceLinksHtml = (b.sources || []).map(s => `
    <a href="${escapeHtml(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer" class="src-link ${s.code === 'TH' ? 'src-link-th' : 'src-link-ie'}">
      ${escapeHtml(s.label)} <span aria-hidden="true">↗</span>
    </a>
  `).join('');

  const hasPrelimsHook = Boolean(b.prelimsHook && String(b.prelimsHook).trim());
  const hasPrelimsGrid = Boolean(b.prelims && b.prelims.length);
  const prelimsHtml = (hasPrelimsHook || hasPrelimsGrid)
    ? `<section class="brief-section">
         <h3 class="section-label">Prelims Pointers</h3>
         ${hasPrelimsHook ? `<p class="prelims-hook"><strong>Hook:</strong>${escapeHtml(b.prelimsHook)}</p>` : ''}
         ${hasPrelimsGrid ? `<ul class="prelims-grid">${b.prelims.map(p => `<li class="prelims-item"><strong>${escapeHtml(p.k)}</strong>${escapeHtml(p.v)}</li>`).join('')}</ul>` : ''}
       </section>`
    : '';

  readerInner.innerHTML = `
    <button type="button" class="mobile-back" data-action="back">← Back to feed</button>

    <div class="reader-kicker">
      ${b.priority === 'must-read' ? '<span class="chip chip-gs">Must-Read</span>' : '<span class="chip chip-type">Good to Know</span>'}
      <span>·</span>
      <span class="syllabus-path">${escapeHtml(b.syllabus)}</span>
      <span>·</span>
      <span>${Number(b.readMins) || 2} min brief</span>
      ${publishedStr}
    </div>

    <h2 class="reader-title">${escapeHtml(b.title)}</h2>

    <div class="source-bar">
      <div class="source-links" aria-label="Original newspaper links">
        ${sourceLinksHtml}
        ${(b.sources || []).length > 1 ? '<span style="font-size:0.72rem;color:var(--text-muted)">Merged duplicate</span>' : ''}
      </div>
      <div class="reader-actions">
        <button type="button" class="action-pill" data-action="toggle-read" data-done="${isRead}" aria-pressed="${isRead}">
          ${isRead ? '✓ Read' : 'Mark Read'}
        </button>
        <button type="button" class="action-pill" data-action="toggle-save" aria-pressed="${isSaved}">
          ${isSaved ? '★ Saved' : '☆ Save'}
        </button>
        <button type="button" class="action-pill" data-action="copy" title="Copy clean summary">Copy</button>
      </div>
    </div>

    <section class="brief-section">
      <h3 class="section-label">What Happened</h3>
      ${(b.bullets || []).length && !b.headlineOnly
        ? `<ul class="brief-list">${b.bullets.map(line => `<li>${escapeHtml(line)}</li>`).join('')}</ul>`
        : '<p class="muted-note">The feed carried only the headline. Open the original above for the facts.</p>'}
    </section>

    ${b.why ? `<section class="brief-section">
      <h3 class="section-label">Why It Matters for UPSC</h3>
      <div class="why-box"><p>${escapeHtml(b.why)}</p></div>
    </section>` : ''}

    ${prelimsHtml}

    ${b.mainsQ ? `<section class="brief-section">
      <details class="mains-details">
        <summary>Mains Practice Question &amp; Keywords</summary>
        <div class="mains-body">
          <p>${escapeHtml(b.mainsQ)}</p>
          <div class="keywords">${(b.keywords || []).map(k => `<span class="kw-tag">${escapeHtml(k)}</span>`).join('')}</div>
        </div>
      </details>
    </section>` : ''}

    ${b.aiEnriched ? '<p class="muted-note">Study notes are AI-generated from the headline and feed summary. Check facts against the original.</p>' : ''}

    <section class="brief-section">
      <label class="section-label" for="personalNote" style="display:block">Your 1-Line Revision Note (saved on this device)</label>
      <textarea id="personalNote" class="note-area" data-note-for="${escapeHtml(b.id)}" placeholder="e.g., Link with Sarkaria recommendation + recent SC observation…">${escapeHtml(noteVal)}</textarea>
      <div class="note-status" id="noteStatus">${noteVal ? 'Saved locally on your device.' : 'Private · zero login required.'}</div>
    </section>

    <div class="reader-nav">
      <button type="button" class="nav-btn" data-action="prev" ${prev ? '' : 'disabled'}>← Previous</button>
      <span style="font-size:0.75rem;color:var(--text-muted)">${idx + 1} / ${filtered.length}</span>
      <button type="button" class="nav-btn" data-action="next" ${next ? '' : 'disabled'}>Next Brief →</button>
    </div>

    <footer class="demo-footer">
      <strong>${currentArchiveMode === 'weekly' ? 'Weekly Revision:' : isLiveEdition ? 'Live Edition:' : 'Preview Edition:'}</strong> ${escapeHtml(editionNote)}
    </footer>
  `;
}

let listScrollY = 0;

function isStacked() {
  return state.layout === 'focus' || !window.matchMedia('(min-width: 744px) and (min-height: 600px)').matches;
}

function showList() {
  workspace.dataset.view = 'list';
  if (isStacked()) window.scrollTo(0, listScrollY);
}

function closeReader() {
  if (history.state && history.state.reader) history.back();
  else showList();
}

function goToBrief(id, openReader = true) {
  const prevId = state.selectedId;
  state.selectedId = id;
  if (openReader && isStacked() && workspace.dataset.view !== 'reader') {
    listScrollY = window.scrollY;
    history.pushState({ reader: true }, '');
  }
  if (openReader) workspace.dataset.view = 'reader';
  saveState();
  selectCardInDom(prevId, id);
  renderReader();
  readerPane.scrollTop = 0;
  if (isStacked()) window.scrollTo(0, 0);
}

async function deliverFile(content, filename, mimeType) {
  const file = new File([content], filename, { type: mimeType });
  // The share sheet is the reliable way to save a file from an installed iOS app
  if (window.matchMedia('(pointer: coarse)').matches && navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file] }); return true; }
    catch (err) { if (err && err.name === 'AbortError') return false; }
  }
  const url = URL.createObjectURL(file);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  return true;
}

function exportMarkdown() {
  const ids = [...new Set([...state.savedIds, ...Object.keys(state.notes)])].filter(isKept);
  const items = ids.map(id => state.library[id] || briefs.find(b => b.id === id)).filter(Boolean);
  if (!items.length) {
    showToast('Nothing saved yet. Tap ☆ Save on a brief first.');
    return;
  }
  const heading = '# The Margin — Saved UPSC Revision Notes';
  const md = [
    heading,
    `*Sources: The Hindu & The Indian Express*`,
    '',
    ...items.flatMap(b => [
      `## ${b.title}`,
      `**Paper:** ${b.paper} | **Syllabus:** ${b.syllabus}`,
      `**Sources:** ${(b.sources || []).map(s => `[${s.label}](${safeUrl(s.url)})`).join(' · ')}`,
      '',
      ...(b.bullets || []).map(x => `- ${x}`),
      '',
      ...(b.why ? [`> **Why it matters:** ${b.why}`] : []),
      ...(b.prelimsHook ? ['', `**Prelims Hook:** ${b.prelimsHook}`] : []),
      ...(state.notes[b.id] && state.notes[b.id].trim() ? ['', `**My Revision Note:** ${state.notes[b.id].trim()}`] : []),
      '',
      '---',
      ''
    ])
  ].join('\n');

  deliverFile(md, 'the-margin-upsc-notes.md', 'text/markdown').then(ok => {
    if (ok) showToast(`Exported ${items.length} saved notes`);
  });
}

async function exportJsonBackup() {
  const backup = {
    app: 'the-margin',
    version: 1,
    exportedAt: new Date().toISOString(),
    preferences: {
      theme: state.theme,
      font: state.font,
      size: state.size,
      layout: state.layout,
      source: state.source
    },
    savedIds: [...new Set(state.savedIds)],
    readIds: [...new Set(state.readIds)],
    notes: { ...state.notes },
    library: state.library
  };
  const dateStamp = new Date().toISOString().slice(0, 10);
  if (!await deliverFile(JSON.stringify(backup, null, 2), `the-margin-backup-${dateStamp}.json`, 'application/json')) return;
  const noteCount = Object.values(backup.notes).filter(v => typeof v === 'string' && v.trim()).length;
  showBackupStatus(`Exported ${backup.savedIds.length} saved, ${backup.readIds.length} read, ${noteCount} notes.`);
  showToast('Backup exported (.json)');
}

function mergeJsonBackup(rawText) {
  let parsed;
  try {
    parsed = JSON.parse(rawText);
  } catch (_) {
    showBackupStatus('Invalid JSON file. Backup not imported.', true);
    return;
  }

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    showBackupStatus('Backup format must be a JSON object.', true);
    return;
  }
  if (parsed.app && parsed.app !== 'the-margin') {
    showBackupStatus('This JSON file is not a The Margin backup.', true);
    return;
  }

  const hasSaved = Array.isArray(parsed.savedIds);
  const hasRead = Array.isArray(parsed.readIds);
  const hasNotes = parsed.notes && typeof parsed.notes === 'object' && !Array.isArray(parsed.notes);
  const hasPrefs = parsed.preferences && typeof parsed.preferences === 'object' && !Array.isArray(parsed.preferences);

  if (!hasSaved && !hasRead && !hasNotes && !hasPrefs) {
    showBackupStatus('No valid backup fields found in file.', true);
    return;
  }

  const hadData = state.savedIds.length || state.readIds.length || Object.keys(state.notes).length;
  let addedSaved = 0;
  let addedRead = 0;
  let addedNotes = 0;

  if (hasSaved) {
    const existingSaved = new Set(state.savedIds);
    parsed.savedIds.forEach((id) => {
      if (typeof id === 'string' && id.trim() && !existingSaved.has(id)) {
        existingSaved.add(id);
        addedSaved += 1;
      }
    });
    state.savedIds = Array.from(existingSaved);
  }

  if (hasRead) {
    const existingRead = new Set(state.readIds);
    parsed.readIds.forEach((id) => {
      if (typeof id === 'string' && id.trim() && !existingRead.has(id)) {
        existingRead.add(id);
        addedRead += 1;
      }
    });
    state.readIds = Array.from(existingRead);
  }

  if (hasNotes) {
    Object.entries(parsed.notes).forEach(([id, val]) => {
      if (typeof id !== 'string' || !id.trim() || typeof val !== 'string') return;
      const incoming = val.trim();
      if (!incoming) return;
      const current = typeof state.notes[id] === 'string' ? state.notes[id].trim() : '';
      // Never lose either side: append an imported note that differs from the local one
      if (!current) {
        state.notes[id] = val;
        addedNotes += 1;
      } else if (!current.includes(incoming)) {
        state.notes[id] = `${current}\n${incoming}`;
        addedNotes += 1;
      }
    });
  }

  if (parsed.library && typeof parsed.library === 'object') {
    Object.values(parsed.library).forEach((b) => {
      const ok = b && typeof b.id === 'string' && typeof b.title === 'string' &&
        ['sources', 'bullets', 'tags', 'keywords', 'prelims'].every(k => b[k] === undefined || Array.isArray(b[k]));
      if (ok && !state.library[b.id]) state.library[b.id] = b;
    });
  }

  if (hasPrefs && !hadData) {
    const p = parsed.preferences;
    if (VALID_THEMES.has(p.theme)) state.theme = p.theme;
    if (VALID_FONTS.has(p.font)) state.font = p.font;
    if (SIZE_LABELS[p.size]) state.size = p.size;
    if (VALID_LAYOUTS.has(p.layout)) state.layout = p.layout;
    if (VALID_SOURCES.has(p.source)) state.source = p.source;
  }

  saveState(true);
  applyAppearance();
  backfillLibrary().then(() => renderFiltered(false));

  const summary = `Merged: +${addedSaved} saved, +${addedRead} read, +${addedNotes} notes.`;
  showBackupStatus(summary, false);
  showToast(summary);
}

function normalizeTitleKey(title) {
  return String(title || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function shortDateLabel(dateStr) {
  const parts = String(dateStr || '').split('-');
  if (parts.length !== 3) return dateStr;
  const d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  if (Number.isNaN(d.getTime())) return dateStr;
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

function populateArchiveSelect() {
  if (!archiveSelect) return;
  const opts = [`<option value="latest">Today (Latest)</option>`];
  archiveDates.forEach((entry, idx) => {
    const countText = Number.isFinite(entry.total) ? ` (${entry.total})` : '';
    const prefix = idx === 0 ? 'Latest · ' : '';
    opts.push(`<option value="${escapeHtml(entry.date)}">${escapeHtml(prefix + shortDateLabel(entry.date) + countText)}</option>`);
  });
  archiveSelect.innerHTML = opts.join('');
  renderArchiveControls();
}

async function fetchArchiveIndex() {
  try {
    const res = await fetch(ARCHIVE_INDEX_URL, { cache: 'no-cache' });
    if (!res.ok) return [];
    const data = await res.json();
    if (!Array.isArray(data.dates)) return [];
    return data.dates.filter(d => d && typeof d.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d.date));
  } catch (_) {
    return [];
  }
}

let lastLoadAt = 0;

async function loadLatestEdition() {
  try {
    const res = await fetch(EDITION_URL, { cache: 'no-cache' });
    if (!res.ok) return false;
    const data = await res.json();
    if (!Array.isArray(data.briefs) || !data.briefs.length) return false;
    briefs = data.briefs;
    lastLoadAt = Date.now();
    currentArchiveMode = 'latest';
    isLiveEdition = true;
    const ageHours = (Date.now() - Date.parse(data.generatedAt)) / 36e5;
    editionMeta = ageHours > STALE_AFTER_HOURS
      ? `Not updated since ${data.generated_at_ist}`
      : (data.editionLabel || editionMeta);
    editionNote = [data.sourceWarning, data.note].filter(Boolean).join(' ');
    editionStatus = formatEditionStatus(data, 'Live');
    if (!state.selectedId) state.selectedId = briefs[0].id;
    updateEditionStatusUI();
    renderArchiveControls();
    return true;
  } catch (_) {
    return false;
  }
}

async function loadArchivedDate(dateStr) {
  editionLabelEl.textContent = `Loading ${shortDateLabel(dateStr)}…`;
  try {
    const res = await fetch(`data/archive/${encodeURIComponent(dateStr)}.json`, { cache: 'no-cache' });
    if (!res.ok) throw new Error('Archive missing');
    const data = await res.json();
    if (!Array.isArray(data.briefs)) throw new Error('Invalid archive');
    briefs = data.briefs;
    currentArchiveMode = dateStr;
    editionMeta = `Archive · ${shortDateLabel(dateStr)}`;
    isLiveEdition = true;
    editionNote = data.note || editionNote;
    editionStatus = formatEditionStatus(data, shortDateLabel(dateStr));
    state.selectedId = briefs[0] ? briefs[0].id : '';
    workspace.dataset.view = 'list';
    updateEditionStatusUI();
    renderArchiveControls();
    renderFiltered(false);
    showToast(`Opened ${shortDateLabel(dateStr)} archive`);
  } catch (_) {
    showToast(`Could not load archive for ${dateStr}`);
    renderArchiveControls();
  }
}

async function loadWeeklyMustRead() {
  if (archiveDates.length === 0) {
    // Graceful fallback: aggregate current loaded edition's Must-Read briefs
    const mustOnly = briefs.filter(b => b.priority === 'must-read');
    if (mustOnly.length === 0) {
      showToast('No archived Must-Read editions available yet');
      return;
    }
  }

  editionLabelEl.textContent = 'Aggregating 7-Day Must-Read…';
  const last7 = archiveDates.slice(0, 7);
  const snapshots = [];

  if (last7.length > 0) {
    const settled = await Promise.allSettled(
      last7.map(async (entry) => {
        const res = await fetch(`data/archive/${encodeURIComponent(entry.date)}.json`, { cache: 'no-cache' });
        if (!res.ok) return null;
        const data = await res.json();
        return { date: entry.date, data };
      })
    );
    settled.forEach((s) => {
      if (s.status === 'fulfilled' && s.value && Array.isArray(s.value.data.briefs)) {
        snapshots.push(s.value);
      }
    });
  }

  if (snapshots.length === 0) {
    // Fallback to latest edition
    const res = await fetch(EDITION_URL, { cache: 'no-cache' }).catch(() => null);
    if (res && res.ok) {
      const data = await res.json();
      if (Array.isArray(data.briefs)) {
        snapshots.push({ date: data.editionDate || 'Latest', data });
      }
    }
  }

  const seenTitles = new Set();
  const seenUrls = new Set();
  const aggregated = [];

  // Process newest first so fresher / merged / AI-enriched entries win deduplication
  snapshots.sort((a, b) => String(b.date).localeCompare(String(a.date)));
  snapshots.forEach(({ date, data }) => {
    const dayTag = /^\d{4}-\d{2}-\d{2}$/.test(date) ? shortDateLabel(date) : date;
    (data.briefs || []).forEach((b) => {
      if (b.priority !== 'must-read') return;
      const tKey = normalizeTitleKey(b.title);
      const urls = (b.sources || []).map(s => String(s.url || '').split('?')[0].replace(/\/$/, '').toLowerCase()).filter(Boolean);
      const dupTitle = tKey && seenTitles.has(tKey);
      const dupUrl = urls.some(u => seenUrls.has(u));
      if (dupTitle || dupUrl) return;
      if (tKey) seenTitles.add(tKey);
      urls.forEach(u => seenUrls.add(u));
      aggregated.push({ ...b, _archiveDateLabel: dayTag });
    });
  });

  briefs = aggregated;
  currentArchiveMode = 'weekly';
  state.cat = 'must-read';
  editionMeta = `7-Day Must-Read · ${snapshots.length} ${snapshots.length === 1 ? 'day' : 'days'}`;
  editionNote = `Deduplicated Must-Read revision feed across the last ${snapshots.length} archived ${snapshots.length === 1 ? 'edition' : 'editions'}.`;
  editionStatus = snapshots.length > 0 ? formatEditionStatus(snapshots[0].data, '7-Day') : editionStatus;
  state.selectedId = briefs[0] ? briefs[0].id : '';
  workspace.dataset.view = 'list';
  updateEditionStatusUI();
  renderArchiveControls();
  renderFiltered(true);
  showToast(`Loaded ${aggregated.length} unique Must-Read briefs`);
}

function renderFiltered(scrollTab = false) {
  updateProgress();
  renderTabs(scrollTab);
  computeFiltered();
  renderList();
  renderReader();
}

function bindEvents() {
  // Source toggle (delegated)
  $('#sourceGroup').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-source]');
    if (!btn) return;
    state.source = btn.dataset.source;
    saveState();
    $$('[data-source]').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    renderFiltered(false);
  });

  // Archive selector & 7-Day Must-Read toggle
  if (archiveSelect) {
    archiveSelect.addEventListener('change', async () => {
      const val = archiveSelect.value;
      if (val === 'latest') {
        await loadLatestEdition();
        workspace.dataset.view = 'list';
        renderFiltered(false);
        showToast('Showing today’s latest edition');
      } else {
        await loadArchivedDate(val);
      }
    });
  }

  if (weeklyBtn) {
    weeklyBtn.addEventListener('click', async () => {
      if (currentArchiveMode === 'weekly') {
        await loadLatestEdition();
        workspace.dataset.view = 'list';
        renderFiltered(false);
        showToast('Returned to latest edition');
      } else {
        await loadWeeklyMustRead();
      }
    });
  }

  // Subject tabs (delegated)
  $('#subjectTabs').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-cat]');
    if (!btn) return;
    state.cat = btn.dataset.cat;
    workspace.dataset.view = 'list';
    saveState();
    renderFiltered(true);
  });

  // Appearance menu open/close
  appearanceBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    setMenuOpen(appearanceMenu.hidden);
  });
  appearanceCloseBtn.addEventListener('click', () => setMenuOpen(false));

  // Appearance & backup choices (delegated)
  appearanceMenu.addEventListener('click', (e) => {
    const themeBtn = e.target.closest('[data-theme-choice]');
    if (themeBtn) {
      state.theme = themeBtn.dataset.themeChoice;
      saveState();
      applyAppearance();
      return;
    }
    const fontBtn = e.target.closest('[data-font-choice]');
    if (fontBtn) {
      state.font = fontBtn.dataset.fontChoice;
      saveState();
      applyAppearance();
      return;
    }
    const sizeBtn = e.target.closest('[data-size-choice]');
    if (sizeBtn) {
      state.size = sizeBtn.dataset.sizeChoice;
      saveState();
      applyAppearance();
      return;
    }
    const layoutBtn = e.target.closest('[data-layout-choice]');
    if (layoutBtn) {
      state.layout = layoutBtn.dataset.layoutChoice;
      if (state.layout === 'focus') workspace.dataset.view = 'list';
      saveState();
      applyAppearance();
      return;
    }
    if (e.target.closest('#exportJsonBtn')) {
      exportJsonBackup();
      return;
    }
    if (e.target.closest('#importJsonBtn')) {
      if (importBackupInput) importBackupInput.click();
      return;
    }
    if (e.target.closest('#exportMdMenuBtn')) {
      exportMarkdown();
    }
  });

  if (importBackupInput) {
    importBackupInput.addEventListener('change', async () => {
      const file = importBackupInput.files && importBackupInput.files[0];
      importBackupInput.value = '';
      if (!file) return;
      try {
        const text = await file.text();
        mergeJsonBackup(text);
      } catch (_) {
        showBackupStatus('Could not read the selected file.', true);
      }
    });
  }

  document.addEventListener('click', (e) => {
    if (!appearanceMenu.hidden && !appearanceMenu.contains(e.target) && e.target !== appearanceBtn && !appearanceBtn.contains(e.target)) {
      setMenuOpen(false);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !appearanceMenu.hidden) {
      setMenuOpen(false);
      appearanceBtn.focus();
      return;
    }
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) return;
    if (e.metaKey || e.ctrlKey || e.altKey || (e.key !== 'j' && e.key !== 'k')) return;
    if (!filteredCache.length) return;
    const cur = Math.max(0, filteredCache.findIndex(b => b.id === state.selectedId));
    const next = e.key === 'j' ? Math.min(filteredCache.length - 1, cur + 1) : Math.max(0, cur - 1);
    if (next !== cur) goToBrief(filteredCache[next].id, false);
  });

  // Story list clicks (delegated)
  storyList.addEventListener('click', (e) => {
    if (e.target.closest('[data-action="reset-filters"]')) {
      state.cat = 'all';
      state.source = 'all';
      state.query = '';
      searchInput.value = '';
      saveState();
      applyAppearance();
      renderFiltered(true);
      return;
    }
    const card = e.target.closest('.story-card');
    if (!card) return;
    goToBrief(card.dataset.id, true);
  });

  // Reader actions (delegated)
  readerInner.addEventListener('click', async (e) => {
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    const idx = Math.max(0, filteredCache.findIndex(x => x.id === state.selectedId));
    const b = filteredCache[idx];
    if (!b) return;

    if (action === 'back') {
      closeReader();
      return;
    }
    if (action === 'prev' && filteredCache[idx - 1]) {
      goToBrief(filteredCache[idx - 1].id, true);
      return;
    }
    if (action === 'next' && filteredCache[idx + 1]) {
      goToBrief(filteredCache[idx + 1].id, true);
      return;
    }
    if (action === 'toggle-read') {
      const done = state.readIds.includes(b.id);
      state.readIds = done ? state.readIds.filter(id => id !== b.id) : [...state.readIds, b.id];
      if (!done) showToast('Marked as read');
      saveState();
      updateProgress();
      patchCardState(b.id);
      actionEl.dataset.done = String(!done);
      actionEl.setAttribute('aria-pressed', String(!done));
      actionEl.textContent = !done ? '✓ Read' : 'Mark Read';
      return;
    }
    if (action === 'toggle-save') {
      const saved = state.savedIds.includes(b.id);
      state.savedIds = saved ? state.savedIds.filter(id => id !== b.id) : [...state.savedIds, b.id];
      showToast(saved ? 'Removed from Saved' : 'Saved for revision');
      syncLibrary(b.id);
      saveState();
      updateProgress();
      if (state.cat === 'saved') {
        renderFiltered(false);
      } else {
        patchCardState(b.id);
        actionEl.setAttribute('aria-pressed', String(!saved));
        actionEl.textContent = !saved ? '★ Saved' : '☆ Save';
      }
      return;
    }
    if (action === 'copy') {
      const text = [
        `${b.title} [${b.paper}]`,
        `Syllabus: ${b.syllabus}`,
        '',
        ...(b.bullets || []).map(x => `• ${x}`),
        '',
        b.why ? `Why it matters: ${b.why}` : '',
        b.prelimsHook ? `Prelims Hook: ${b.prelimsHook}` : '',
        state.notes[b.id] ? `\nMy Note: ${state.notes[b.id]}` : ''
      ].filter(Boolean).join('\n').trim();
      try {
        await navigator.clipboard.writeText(text);
        showToast('Brief copied');
      } catch (_) {
        showToast('Copy unavailable in this context');
      }
    }
  });

  // Delegated personal note saving (debounced)
  readerInner.addEventListener('input', (e) => {
    const noteEl = e.target.closest('.note-area');
    if (!noteEl) return;
    const id = noteEl.dataset.noteFor;
    state.notes[id] = noteEl.value;
    syncLibrary(id);
    saveState();
    const status = $('#noteStatus');
    if (status) status.textContent = 'Saved locally on your device.';
  });

  // Debounced search
  searchInput.value = state.query;
  searchInput.addEventListener('input', () => {
    state.query = searchInput.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      saveState();
      renderFiltered(false);
    }, 110);
  });

  $('#exportBtn').addEventListener('click', exportMarkdown);

  window.addEventListener('popstate', showList);
  window.addEventListener('pagehide', () => saveState(true));

  // A Home Screen app is resumed, not reloaded: refetch when it comes back
  document.addEventListener('visibilitychange', async () => {
    if (document.visibilityState === 'hidden') { saveState(true); return; }
    if (currentArchiveMode !== 'latest' || Date.now() - lastLoadAt < 10 * 60 * 1000) return;
    if (document.activeElement && document.activeElement.classList.contains('note-area')) return;
    if (await loadLatestEdition()) {
      archiveDates = await fetchArchiveIndex();
      populateArchiveSelect();
      renderFiltered(false);
    }
  });
}

async function init() {
  applyAppearance();
  bindEvents();

  if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  const [ok, dates] = await Promise.all([loadLatestEdition(), fetchArchiveIndex()]);
  archiveDates = dates;
  populateArchiveSelect();

  if (!ok) {
    editionMeta = 'Offline';
    editionStatus = 'Today’s edition is not available offline';
    updateEditionStatusUI();
    showToast('Could not load today’s news. Saved briefs still work.');
  } else if (state.cat === 'must-read' && !briefs.some(b => b.priority === 'must-read')) {
    state.cat = 'all';
  }
  renderFiltered(false);
  await backfillLibrary();
  if (state.cat === 'saved') renderFiltered(false);
}

init();
