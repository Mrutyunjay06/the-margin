const EDITION_URLS = ['data/edition.json', 'data/sample-edition.json'];
const ARCHIVE_INDEX_URL = 'data/archive/index.json';
const STORE_KEY = 'the_margin_state_v1';
const VALID_THEMES = new Set(['paper', 'crisp', 'night']);
const VALID_FONTS = new Set(['serif', 'sans']);
const VALID_SOURCES = new Set(['all', 'TH', 'IE']);
const SIZE_LABELS = {
  sm: 'Small',
  md: 'Medium',
  lg: 'Large',
  xl: 'Extra Large'
};

const defaultState = {
  theme: 'paper',
  font: 'serif',
  size: 'md',
  source: 'all',
  cat: 'must-read',
  query: '',
  autoRead: true,
  readIds: [],
  savedIds: [],
  notes: {}
};

function loadState() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    const merged = { ...defaultState, ...parsed };
    if (!VALID_THEMES.has(merged.theme)) merged.theme = 'paper';
    if (!VALID_FONTS.has(merged.font)) merged.font = 'serif';
    if (!SIZE_LABELS[merged.size]) merged.size = 'md';
    if (!VALID_SOURCES.has(merged.source)) merged.source = 'all';
    if (typeof merged.autoRead !== 'boolean') merged.autoRead = true;
    if (!Array.isArray(merged.readIds)) merged.readIds = [];
    if (!Array.isArray(merged.savedIds)) merged.savedIds = [];
    if (!merged.notes || typeof merged.notes !== 'object' || Array.isArray(merged.notes)) merged.notes = {};
    // Keep category valid if user had an old removed tab selected
    const validCats = new Set(['must-read', 'all', 'GS-1', 'GS-2', 'GS-3', 'GS-4', 'Editorial', 'Explained', 'saved']);
    if (!validCats.has(merged.cat)) merged.cat = 'must-read';
    return merged;
  } catch (_) {
    return { ...defaultState };
  }
}

let saveTimer = null;
function saveState(immediate = false) {
  clearTimeout(saveTimer);
  const persist = () => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (_) {}
  };
  if (immediate) persist();
  else saveTimer = setTimeout(persist, 120);
}

let stories = [];
let filteredCache = [];
let archiveDates = [];
let currentArchiveMode = 'latest'; // 'latest' | 'weekly' | 'YYYY-MM-DD'
let openNoteIds = new Set();
let editionSummaryText = 'Loading edition…';
let mastheadDateText = 'Loading…';
let editionStatus = 'Loading status…';
let state = loadState();
let toastTimer = null;
let undoHandler = null;
let searchTimer = null;
let backupStatusTimer = null;

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const storyList = $('#storyList');
const searchInput = $('#searchInput');
const savedCountEl = $('#savedCount');
const resultCountEl = $('#resultCount');
const editionSummaryEl = $('#editionSummary');
const mastheadDateEl = $('#mastheadDate');
const editionStatusLine = $('#editionStatusLine');
const progressText = $('#progressText');
const progressFill = $('#progressFill');
const toastEl = $('#toast');
const toastTextEl = $('#toastText');
const toastUndoBtn = $('#toastUndo');
const themeColorMeta = $('#themeColorMeta');
const appearanceBtn = $('#appearanceBtn');
const appearanceMenu = $('#appearanceMenu');
const appearanceCloseBtn = $('#appearanceCloseBtn');
const sizeReadout = $('#sizeReadout');
const autoReadToggle = $('#autoReadToggle');
const archiveSelect = $('#archiveSelect');
const weeklyBtn = $('#weeklyBtn');
const backupStatusEl = $('#backupStatus');
const importBackupInput = $('#importBackupInput');

const ICON_CHECK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>`;
const ICON_BOOKMARK = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>`;
const ICON_BOOKMARK_FILLED = `<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>`;
const ICON_NOTE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`;

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(msg, onUndo = null) {
  toastTextEl.textContent = msg;
  undoHandler = onUndo;
  toastUndoBtn.hidden = !onUndo;
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.classList.remove('show');
    undoHandler = null;
  }, onUndo ? 3600 : 2100);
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

function normalizeEditionItems(data) {
  const raw = Array.isArray(data.stories) ? data.stories : (Array.isArray(data.briefs) ? data.briefs : []);
  return raw.map((item) => {
    const sources = (item.sources || []).map((s) => {
      const code = s.code === 'IE' ? 'IE' : 'TH';
      const fallbackName = code === 'IE' ? 'The Indian Express' : 'The Hindu';
      let section = s.section || '';
      if (!section && typeof s.label === 'string' && s.label.includes('·')) {
        section = s.label.split('·').slice(1).join('·').trim();
      }
      return {
        code,
        name: s.name || fallbackName,
        section,
        url: String(s.url || '').trim(),
        publishedIso: s.publishedIso || item.publishedIso || '',
        publishedLabel: s.publishedLabel || item.publishedLabel || ''
      };
    }).filter((s) => s.url);

    let topic = item.topic || '';
    if (!topic && typeof item.syllabus === 'string') {
      topic = item.syllabus.includes('·') ? item.syllabus.split('·').slice(1).join('·').trim() : item.syllabus;
    }

    // Strict verbatim deck only (null if absent; never synthesize prose)
    const deck = (typeof item.deck === 'string' && item.deck.trim().length > 0) ? item.deck.trim() : null;

    return {
      id: item.id,
      title: String(item.title || '').trim(),
      deck,
      paper: item.paper || 'GS-2',
      topic: topic || '',
      tags: Array.isArray(item.tags) ? item.tags : [],
      priority: item.priority === 'must-read' ? 'must-read' : 'standard',
      publishedIso: item.publishedIso || '',
      publishedLabel: item.publishedLabel || '',
      score: Number(item.score || 0),
      sources,
      _archiveDateLabel: item._archiveDateLabel || ''
    };
  }).filter((s) => s.id && s.title && s.sources.length > 0);
}

function formatEditionStatus(data, fallbackLabel = 'Edition') {
  const modeRaw = (data && typeof data.triage_mode === 'string')
    ? data.triage_mode.toLowerCase()
    : (data && typeof data.enrichment_mode === 'string' ? data.enrichment_mode.toLowerCase() : 'rules');
  const modeText = modeRaw === 'ai' ? 'AI Triage' : 'Rule Triage';

  if (data && typeof data.updatedTimeIst === 'string' && data.updatedTimeIst.trim()) {
    return `Updated ${data.updatedTimeIst.trim()} · ${modeText}`;
  }
  if (data && typeof data.generated_at_ist === 'string' && data.generated_at_ist.trim()) {
    const parts = data.generated_at_ist.split(',');
    const timePart = (parts.length > 1 ? parts[1] : parts[0]).trim().replace(/^0(\d:)/, '$1');
    return `Updated ${timePart} · ${modeText}`;
  }
  return `${fallbackLabel} · ${modeText}`;
}

function formatShortTime(story) {
  if (story.publishedIso) {
    const dt = new Date(story.publishedIso);
    if (!Number.isNaN(dt.getTime())) {
      const diffMins = Math.round((Date.now() - dt.getTime()) / 60000);
      if (diffMins >= 0 && diffMins < 60) return `${Math.max(1, diffMins)}m ago`;
      if (diffMins >= 60 && diffMins < 24 * 60) return `${Math.floor(diffMins / 60)}h ago`;
    }
  }
  return story.publishedLabel || '';
}

function applyAppearance() {
  const root = document.documentElement;
  root.dataset.theme = state.theme;
  root.dataset.font = state.font;
  root.dataset.size = state.size;

  if (themeColorMeta) {
    themeColorMeta.content = state.theme === 'night' ? '#1A1917' : state.theme === 'crisp' ? '#FFFFFF' : '#FAF9F5';
  }
  if (sizeReadout) sizeReadout.textContent = SIZE_LABELS[state.size] || SIZE_LABELS.md;
  if (autoReadToggle) autoReadToggle.checked = Boolean(state.autoRead);

  $$('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === state.theme)));
  $$('[data-font-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.fontChoice === state.font)));
  $$('[data-size-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.sizeChoice === state.size)));
  $$('[data-source]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.source === state.source)));
}

function setMenuOpen(open) {
  appearanceMenu.hidden = !open;
  appearanceBtn.setAttribute('aria-expanded', String(open));
}

function updateHeaderAndStatus() {
  if (mastheadDateEl) mastheadDateEl.textContent = mastheadDateText;
  if (editionSummaryEl) editionSummaryEl.textContent = editionSummaryText;
  if (editionStatusLine) {
    editionStatusLine.textContent = editionStatus;
    editionStatusLine.title = editionStatus;
  }
}

function computeFiltered() {
  const q = state.query.trim().toLowerCase();
  filteredCache = stories.filter((s) => {
    if (state.source !== 'all' && !s.sources.some(src => src.code === state.source)) return false;
    if (state.cat === 'must-read' && s.priority !== 'must-read') return false;
    if (state.cat === 'saved' && !state.savedIds.includes(s.id)) return false;
    if (!['all', 'must-read', 'saved'].includes(state.cat)) {
      if (s.paper !== state.cat && !s.tags.includes(state.cat)) return false;
    }
    if (q) {
      const hay = s._search || [
        s.title,
        s.deck || '',
        s.paper,
        s.topic,
        ...s.tags,
        ...s.sources.map(src => `${src.name} ${src.section}`)
      ].join(' ').toLowerCase();
      s._search = hay;
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  return filteredCache;
}

function updateProgress() {
  const total = stories.length || 1;
  const done = state.readIds.filter(id => stories.some(s => s.id === id)).length;
  progressText.textContent = `${done}/${stories.length} read`;
  progressFill.style.transform = `scaleX(${Math.min(1, done / total)})`;
  savedCountEl.textContent = `(${state.savedIds.length})`;
}

function renderTabs(scrollActive = false) {
  $$('#subjectTabs .tab-btn').forEach(btn => {
    const active = btn.dataset.cat === state.cat;
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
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

function renderFeed() {
  updateHeaderAndStatus();
  resultCountEl.textContent = `${filteredCache.length} ${filteredCache.length === 1 ? 'story' : 'stories'}`;

  if (filteredCache.length === 0) {
    storyList.innerHTML = `<li class="empty-state">No stories match this filter.<br><button type="button" class="reset-btn" data-action="reset-filters">Reset filters</button></li>`;
    return;
  }

  storyList.innerHTML = filteredCache.map((s) => {
    const isRead = state.readIds.includes(s.id);
    const isSaved = state.savedIds.includes(s.id);
    const noteVal = typeof state.notes[s.id] === 'string' ? state.notes[s.id] : '';
    const hasNote = noteVal.trim().length > 0;
    const isNoteOpen = openNoteIds.has(s.id);
    const primarySource = s.sources[0];
    const timeLabel = formatShortTime(s);
    const syllabusLabel = s.topic ? `${s.paper} · ${s.topic}` : s.paper;
    const extraTags = s.tags.filter(t => t === 'Editorial' || t === 'Explained');

    const sourceButtonsHtml = s.sources.map((src) => {
      const shortName = src.code === 'TH' ? 'The Hindu' : 'Indian Express';
      const secPart = src.section ? ` <span class="src-section">· ${escapeHtml(src.section)}</span>` : '';
      return `<a href="${escapeHtml(src.url)}" target="_blank" rel="noopener noreferrer" class="src-btn ${src.code === 'TH' ? 'src-btn-th' : 'src-btn-ie'}" data-story-link="${escapeHtml(s.id)}">${shortName}${secPart} <span aria-hidden="true">↗</span></a>`;
    }).join('');

    return `
      <li class="story-row" data-story-id="${escapeHtml(s.id)}" data-read="${isRead}">
        <div class="story-meta">
          <span class="meta-syllabus">${escapeHtml(syllabusLabel)}</span>
          ${s.priority === 'must-read' ? '<span class="meta-tag meta-tag-must"><span class="must-dot" aria-hidden="true"></span>Must-Read</span>' : ''}
          ${extraTags.map(t => `<span class="meta-tag">${escapeHtml(t)}</span>`).join('')}
          ${s._archiveDateLabel ? `<span class="meta-date-chip">${escapeHtml(s._archiveDateLabel)}</span>` : ''}
          ${timeLabel ? `<span class="meta-time" title="${escapeHtml(s.publishedLabel)}">${escapeHtml(timeLabel)}</span>` : ''}
        </div>

        <h2 class="story-headline-wrap">
          <a href="${escapeHtml(primarySource.url)}" target="_blank" rel="noopener noreferrer" class="story-headline" data-story-link="${escapeHtml(s.id)}">${escapeHtml(s.title)}</a>
        </h2>

        ${s.deck ? `<p class="story-deck">${escapeHtml(s.deck)}</p>` : ''}

        <div class="story-actions">
          <div class="source-links" aria-label="Read original article">
            ${sourceButtonsHtml}
          </div>

          <div class="util-group" aria-label="Story actions">
            <button type="button" class="util-btn" data-action="toggle-read" data-kind="read" data-id="${escapeHtml(s.id)}" aria-pressed="${isRead}" aria-label="${isRead ? 'Mark unread' : 'Mark read'}" title="${isRead ? 'Read (tap to undo)' : 'Mark read'}">
              ${ICON_CHECK}
            </button>
            <button type="button" class="util-btn" data-action="toggle-save" data-kind="save" data-id="${escapeHtml(s.id)}" aria-pressed="${isSaved}" aria-label="${isSaved ? 'Remove bookmark' : 'Save story'}" title="${isSaved ? 'Saved' : 'Save'}">
              ${isSaved ? ICON_BOOKMARK_FILLED : ICON_BOOKMARK}
            </button>
            <button type="button" class="util-btn" data-action="toggle-note" data-kind="note" data-id="${escapeHtml(s.id)}" aria-expanded="${isNoteOpen}" aria-pressed="${isNoteOpen}" aria-label="Personal note" title="Personal note">
              ${ICON_NOTE}
              ${hasNote ? '<span class="note-dot" aria-hidden="true"></span>' : ''}
            </button>
          </div>
        </div>

        <div class="inline-note" data-note-panel="${escapeHtml(s.id)}" ${isNoteOpen ? '' : 'hidden'}>
          <label class="inline-note-label" for="note-${escapeHtml(s.id)}">
            <span>Personal Note</span>
            <span class="inline-note-status" data-note-status="${escapeHtml(s.id)}">${hasNote ? 'Saved on device' : 'Private · local only'}</span>
          </label>
          <textarea id="note-${escapeHtml(s.id)}" class="note-textarea" data-note-for="${escapeHtml(s.id)}" placeholder="Jot a quick static link, Article, or revision takeaway…">${escapeHtml(noteVal)}</textarea>
        </div>
      </li>
    `;
  }).join('');
}

function patchRowState(id) {
  const row = storyList.querySelector(`.story-row[data-story-id="${CSS.escape(id)}"]`);
  if (!row) return;
  const isRead = state.readIds.includes(id);
  const isSaved = state.savedIds.includes(id);
  const hasNote = Boolean(state.notes[id] && state.notes[id].trim());
  const isNoteOpen = openNoteIds.has(id);

  row.dataset.read = String(isRead);

  const readBtn = row.querySelector('[data-action="toggle-read"]');
  if (readBtn) {
    readBtn.setAttribute('aria-pressed', String(isRead));
    readBtn.setAttribute('aria-label', isRead ? 'Mark unread' : 'Mark read');
    readBtn.title = isRead ? 'Read (tap to undo)' : 'Mark read';
  }

  const saveBtn = row.querySelector('[data-action="toggle-save"]');
  if (saveBtn) {
    saveBtn.setAttribute('aria-pressed', String(isSaved));
    saveBtn.setAttribute('aria-label', isSaved ? 'Remove bookmark' : 'Save story');
    saveBtn.title = isSaved ? 'Saved' : 'Save';
    saveBtn.innerHTML = isSaved ? ICON_BOOKMARK_FILLED : ICON_BOOKMARK;
  }

  const noteBtn = row.querySelector('[data-action="toggle-note"]');
  if (noteBtn) {
    noteBtn.setAttribute('aria-expanded', String(isNoteOpen));
    noteBtn.setAttribute('aria-pressed', String(isNoteOpen));
    noteBtn.innerHTML = `${ICON_NOTE}${hasNote ? '<span class="note-dot" aria-hidden="true"></span>' : ''}`;
  }
}

function renderFiltered(scrollTab = false) {
  updateProgress();
  renderTabs(scrollTab);
  computeFiltered();
  renderFeed();
}

function triggerDownload(content, filename, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function exportMarkdown() {
  const target = stories.filter(s => state.savedIds.includes(s.id) || (state.notes[s.id] && state.notes[s.id].trim()));
  const items = target.length > 0 ? target : stories;
  const heading = target.length > 0 ? '# The Margin — Saved Headlines & Notes' : '# The Margin — Newspaper Index';
  const md = [
    heading,
    `*${editionSummaryText} · Sources: The Hindu & The Indian Express*`,
    '',
    ...items.flatMap(s => [
      `## ${s.title}`,
      `**${s.paper}${s.topic ? ` · ${s.topic}` : ''}**${s.publishedLabel ? ` | ${s.publishedLabel}` : ''}`,
      `**Links:** ${s.sources.map(src => `[${src.name}${src.section ? ` (${src.section})` : ''}](${src.url})`).join(' · ')}`,
      ...(s.deck ? ['', `> ${s.deck}`] : []),
      ...(state.notes[s.id] && state.notes[s.id].trim() ? ['', `**Note:** ${state.notes[s.id].trim()}`] : []),
      '',
      '---',
      ''
    ])
  ].join('\n');

  triggerDownload(md, 'the-margin-notes.md', 'text/markdown;charset=utf-8');
  showToast(target.length > 0 ? `Exported ${target.length} saved stories` : 'Exported edition as Markdown');
}

function exportJsonBackup() {
  const backup = {
    app: 'the-margin',
    version: 1,
    exportedAt: new Date().toISOString(),
    preferences: {
      theme: state.theme,
      font: state.font,
      size: state.size,
      source: state.source,
      autoRead: state.autoRead
    },
    savedIds: [...new Set(state.savedIds)],
    readIds: [...new Set(state.readIds)],
    notes: { ...state.notes }
  };
  const dateStamp = new Date().toISOString().slice(0, 10);
  triggerDownload(JSON.stringify(backup, null, 2), `the-margin-backup-${dateStamp}.json`, 'application/json;charset=utf-8');
  const noteCount = Object.values(backup.notes).filter(v => typeof v === 'string' && v.trim()).length;
  showBackupStatus(`Exported ${backup.savedIds.length} saved, ${backup.readIds.length} read, ${noteCount} notes.`);
  showToast('Backup downloaded (.json)');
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
      if (!current) {
        state.notes[id] = val;
        addedNotes += 1;
      }
    });
  }

  if (hasPrefs) {
    const p = parsed.preferences;
    if (VALID_THEMES.has(p.theme)) state.theme = p.theme;
    if (VALID_FONTS.has(p.font)) state.font = p.font;
    if (SIZE_LABELS[p.size]) state.size = p.size;
    if (VALID_SOURCES.has(p.source)) state.source = p.source;
    if (typeof p.autoRead === 'boolean') state.autoRead = p.autoRead;
  }

  saveState(true);
  applyAppearance();
  renderFiltered(false);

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

async function loadLatestEdition() {
  for (const url of EDITION_URLS) {
    try {
      const res = await fetch(url, { cache: 'no-cache' });
      if (!res.ok) continue;
      const data = await res.json();
      const items = normalizeEditionItems(data);
      if (items.length > 0) {
        stories = items;
        currentArchiveMode = 'latest';
        const isLive = url.includes('edition.json') && !url.includes('sample-');
        mastheadDateText = data.editionLabel || (isLive ? 'Latest Edition' : 'Preview');
        editionSummaryText = data.editionLabel || 'The Hindu & The Indian Express';
        editionStatus = formatEditionStatus(data, isLive ? 'Live' : 'Preview');
        openNoteIds.clear();
        updateHeaderAndStatus();
        renderArchiveControls();
        return true;
      }
    } catch (_) {}
  }
  return false;
}

async function loadArchivedDate(dateStr) {
  editionSummaryEl.textContent = `Loading ${shortDateLabel(dateStr)}…`;
  try {
    const res = await fetch(`data/archive/${encodeURIComponent(dateStr)}.json`, { cache: 'no-cache' });
    if (!res.ok) throw new Error('Archive missing');
    const data = await res.json();
    stories = normalizeEditionItems(data);
    currentArchiveMode = dateStr;
    mastheadDateText = `Archive · ${shortDateLabel(dateStr)}`;
    editionSummaryText = `Archive · ${shortDateLabel(dateStr)}`;
    editionStatus = formatEditionStatus(data, shortDateLabel(dateStr));
    openNoteIds.clear();
    updateHeaderAndStatus();
    renderArchiveControls();
    renderFiltered(false);
    showToast(`Opened ${shortDateLabel(dateStr)} edition`);
  } catch (_) {
    showToast(`Could not load archive for ${dateStr}`);
    renderArchiveControls();
  }
}

async function loadWeeklyMustRead() {
  editionSummaryEl.textContent = 'Loading 7-Day Must-Read…';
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
      if (s.status === 'fulfilled' && s.value) snapshots.push(s.value);
    });
  }

  if (snapshots.length === 0) {
    const res = await fetch(EDITION_URLS[0], { cache: 'no-cache' }).catch(() => null);
    if (res && res.ok) {
      const data = await res.json();
      snapshots.push({ date: data.editionDate || 'Latest', data });
    }
  }

  const seenTitles = new Set();
  const seenUrls = new Set();
  const aggregated = [];

  snapshots.sort((a, b) => String(b.date).localeCompare(String(a.date)));
  snapshots.forEach(({ date, data }) => {
    const dayTag = /^\d{4}-\d{2}-\d{2}$/.test(date) ? shortDateLabel(date) : date;
    normalizeEditionItems(data).forEach((s) => {
      if (s.priority !== 'must-read') return;
      const tKey = normalizeTitleKey(s.title);
      const urls = s.sources.map(src => src.url.split('?')[0].replace(/\/$/, '').toLowerCase()).filter(Boolean);
      if ((tKey && seenTitles.has(tKey)) || urls.some(u => seenUrls.has(u))) return;
      if (tKey) seenTitles.add(tKey);
      urls.forEach(u => seenUrls.add(u));
      aggregated.push({ ...s, _archiveDateLabel: dayTag });
    });
  });

  stories = aggregated;
  currentArchiveMode = 'weekly';
  state.cat = 'must-read';
  mastheadDateText = `7-Day Must-Read`;
  editionSummaryText = `7-Day Must-Read · ${snapshots.length} ${snapshots.length === 1 ? 'day' : 'days'}`;
  editionStatus = snapshots.length > 0 ? formatEditionStatus(snapshots[0].data, '7-Day') : editionStatus;
  openNoteIds.clear();
  updateHeaderAndStatus();
  renderArchiveControls();
  renderFiltered(true);
  showToast(`Loaded ${aggregated.length} unique Must-Read stories`);
}

function bindEvents() {
  toastUndoBtn.addEventListener('click', () => {
    if (typeof undoHandler === 'function') undoHandler();
    undoHandler = null;
    toastEl.classList.remove('show');
  });

  $('#sourceGroup').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-source]');
    if (!btn) return;
    state.source = btn.dataset.source;
    saveState();
    $$('[data-source]').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    renderFiltered(false);
  });

  if (archiveSelect) {
    archiveSelect.addEventListener('change', async () => {
      const val = archiveSelect.value;
      if (val === 'latest') {
        await loadLatestEdition();
        renderFiltered(false);
      } else {
        await loadArchivedDate(val);
      }
    });
  }

  if (weeklyBtn) {
    weeklyBtn.addEventListener('click', async () => {
      if (currentArchiveMode === 'weekly') {
        await loadLatestEdition();
        renderFiltered(false);
      } else {
        await loadWeeklyMustRead();
      }
    });
  }

  $('#subjectTabs').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-cat]');
    if (!btn) return;
    state.cat = btn.dataset.cat;
    saveState();
    renderFiltered(true);
  });

  appearanceBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    setMenuOpen(appearanceMenu.hidden);
  });
  appearanceCloseBtn.addEventListener('click', () => setMenuOpen(false));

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
    if (e.target.closest('#exportMdMenuBtn')) {
      exportMarkdown();
      return;
    }
    if (e.target.closest('#exportJsonBtn')) {
      exportJsonBackup();
      return;
    }
    if (e.target.closest('#importJsonBtn')) {
      if (importBackupInput) importBackupInput.click();
    }
  });

  if (autoReadToggle) {
    autoReadToggle.addEventListener('change', () => {
      state.autoRead = autoReadToggle.checked;
      saveState();
    });
  }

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
    }
  });

  // Feed actions (delegated)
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

    // Auto-mark read when clicking directly through to a newspaper article (with one-tap Undo)
    const linkEl = e.target.closest('a[data-story-link]');
    if (linkEl && state.autoRead) {
      const id = linkEl.dataset.storyLink;
      if (id && !state.readIds.includes(id)) {
        state.readIds = [...state.readIds, id];
        saveState();
        updateProgress();
        patchRowState(id);
        showToast('Marked as read', () => {
          state.readIds = state.readIds.filter(x => x !== id);
          saveState();
          updateProgress();
          patchRowState(id);
        });
      }
      return;
    }

    const btn = e.target.closest('[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id;
    if (!id) return;

    if (action === 'toggle-read') {
      const wasRead = state.readIds.includes(id);
      state.readIds = wasRead ? state.readIds.filter(x => x !== id) : [...state.readIds, id];
      saveState();
      updateProgress();
      patchRowState(id);
      showToast(wasRead ? 'Marked unread' : 'Marked read');
      return;
    }

    if (action === 'toggle-save') {
      const wasSaved = state.savedIds.includes(id);
      state.savedIds = wasSaved ? state.savedIds.filter(x => x !== id) : [...state.savedIds, id];
      saveState();
      updateProgress();
      if (state.cat === 'saved') {
        renderFiltered(false);
      } else {
        patchRowState(id);
      }
      showToast(wasSaved ? 'Removed from Saved' : 'Saved story');
      return;
    }

    if (action === 'toggle-note') {
      const panel = storyList.querySelector(`[data-note-panel="${CSS.escape(id)}"]`);
      if (openNoteIds.has(id)) {
        openNoteIds.delete(id);
        if (panel) panel.hidden = true;
      } else {
        openNoteIds.add(id);
        if (panel) {
          panel.hidden = false;
          const ta = panel.querySelector('textarea');
          if (ta) ta.focus();
        }
      }
      patchRowState(id);
    }
  });

  // Inline note auto-save (debounced)
  storyList.addEventListener('input', (e) => {
    const ta = e.target.closest('.note-textarea');
    if (!ta) return;
    const id = ta.dataset.noteFor;
    if (!id) return;
    state.notes[id] = ta.value;
    saveState();
    const stEl = storyList.querySelector(`[data-note-status="${CSS.escape(id)}"]`);
    if (stEl) stEl.textContent = ta.value.trim() ? 'Saved on device' : 'Private · local only';
    patchRowState(id);
  });

  // Debounced search
  searchInput.value = state.query;
  searchInput.addEventListener('input', () => {
    state.query = searchInput.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      saveState();
      renderFiltered(false);
    }, 100);
  });
}

async function init() {
  applyAppearance();
  bindEvents();

  const [ok, dates] = await Promise.all([loadLatestEdition(), fetchArchiveIndex()]);
  archiveDates = dates;
  populateArchiveSelect();

  if (!ok) {
    mastheadDateText = 'Offline';
    editionSummaryText = 'Could not load edition';
    editionStatus = 'Edition unavailable offline';
    updateHeaderAndStatus();
    storyList.innerHTML = `<li class="empty-state">Could not load edition data. Open via HTTP/HTTPS to fetch The Hindu &amp; Indian Express headlines.</li>`;
    return;
  }

  if (state.cat === 'must-read' && !stories.some(s => s.priority === 'must-read')) {
    state.cat = 'all';
  }
  renderFiltered(false);

  if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }
}

init();
