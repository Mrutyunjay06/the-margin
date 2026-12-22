const EDITION_URLS = ['data/edition.json', 'data/sample-edition.json'];
const STORE_KEY = 'the_margin_state_v1';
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
  notes: {}
};

function loadState() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    const merged = { ...defaultState, ...parsed };
    if (!SIZE_LABELS[merged.size]) merged.size = 'md';
    return merged;
  } catch (_) {
    return { ...defaultState };
  }
}

let saveTimer = null;
function saveState() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (_) {}
  }, 120);
}

let briefs = [];
let filteredCache = [];
let editionMeta = 'Preview Edition · Sample UPSC Briefs';
let editionNote = 'Links open official newspaper sections of The Hindu and The Indian Express.';
let isLiveEdition = false;
let state = loadState();
let toastTimer = null;
let searchTimer = null;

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
const progressText = $('#progressText');
const progressFill = $('#progressFill');
const toastEl = $('#toast');
const themeColorMeta = $('#themeColorMeta');
const appearanceBtn = $('#appearanceBtn');
const appearanceMenu = $('#appearanceMenu');
const appearanceCloseBtn = $('#appearanceCloseBtn');
const sizeReadout = $('#sizeReadout');

function showToast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove('show'), 1900);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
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
  filteredCache = briefs.filter((b) => {
    if (state.source !== 'all' && !b.sources.some(s => s.code === state.source)) return false;
    if (state.cat === 'must-read' && b.priority !== 'must-read') return false;
    if (state.cat === 'saved' && !state.savedIds.includes(b.id)) return false;
    if (!['all', 'must-read', 'saved'].includes(state.cat)) {
      if (b.paper !== state.cat && !b.tags.includes(state.cat)) return false;
    }
    if (q) {
      const hay = b._search || [
        b.title, b.hook, b.syllabus, b.paper, b.why,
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
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
    if (active && scrollActive) {
      btn.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
    }
  });
}

function buildMetaSpacer(b) {
  const isSaved = state.savedIds.includes(b.id);
  const isRead = state.readIds.includes(b.id);
  return `${isSaved ? '<span title="Saved" aria-label="Saved">★</span>' : ''}${isRead ? '<span title="Read" aria-label="Read">✓</span>' : `${b.readMins || 2}m`}`;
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
    const srcBadges = b.sources.map(s => `<span class="chip ${s.code === 'TH' ? 'chip-th' : 'chip-ie'}">${escapeHtml(s.code)}</span>`).join('');
    const extraTag = (b.tags || []).find(t => t !== b.paper) || '';
    return `
      <li class="story-item">
        <button type="button" class="story-card" data-id="${escapeHtml(b.id)}" aria-current="${isSelected ? 'true' : 'false'}" data-read="${isRead}">
          <div class="meta-row">
            ${b.priority === 'must-read' ? '<span class="priority-dot" title="Must-Read"></span>' : ''}
            <span class="chip chip-gs">${escapeHtml(b.paper)}</span>
            ${extraTag ? `<span class="chip chip-type">${escapeHtml(extraTag)}</span>` : ''}
            ${srcBadges}
            <span class="meta-spacer" data-spacer-for="${escapeHtml(b.id)}">${buildMetaSpacer(b)}</span>
          </div>
          <h2 class="story-title">${escapeHtml(b.title)}</h2>
          <p class="story-hook">${escapeHtml(b.hook)}</p>
        </button>
      </li>
    `;
  }).join('');
}

function patchCardState(id) {
  const b = briefs.find(x => x.id === id);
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

  const sourceLinksHtml = b.sources.map(s => `
    <a href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer" class="src-link ${s.code === 'TH' ? 'src-link-th' : 'src-link-ie'}">
      ${escapeHtml(s.label)} <span aria-hidden="true">↗</span>
    </a>
  `).join('');

  const prelimsHtml = (b.prelims && b.prelims.length)
    ? `<section class="brief-section">
         <h3 class="section-label">Prelims Pointers</h3>
         <ul class="prelims-grid">${b.prelims.map(p => `<li class="prelims-item"><strong>${escapeHtml(p.k)}</strong>${escapeHtml(p.v)}</li>`).join('')}</ul>
       </section>`
    : '';

  readerInner.innerHTML = `
    <button type="button" class="mobile-back" data-action="back">← Back to feed</button>

    <div class="reader-kicker">
      ${b.priority === 'must-read' ? '<span class="chip chip-gs">Must-Read</span>' : '<span class="chip chip-type">Good to Know</span>'}
      <span>·</span>
      <span class="syllabus-path">${escapeHtml(b.syllabus)}</span>
      <span>·</span>
      <span>${b.readMins || 2} min brief</span>
      ${publishedStr}
    </div>

    <h2 class="reader-title">${escapeHtml(b.title)}</h2>

    <div class="source-bar">
      <div class="source-links" aria-label="Original newspaper links">
        ${sourceLinksHtml}
        ${b.sources.length > 1 ? '<span style="font-size:0.72rem;color:var(--text-muted)">Merged duplicate</span>' : ''}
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
      <h3 class="section-label">Key Takeaways</h3>
      <ul class="brief-list">${(b.bullets || []).map(line => `<li>${escapeHtml(line)}</li>`).join('')}</ul>
    </section>

    <section class="brief-section">
      <h3 class="section-label">Why It Matters for UPSC</h3>
      <div class="why-box"><p>${escapeHtml(b.why)}</p></div>
    </section>

    ${prelimsHtml}

    <section class="brief-section">
      <details class="mains-details">
        <summary>Mains Practice Question &amp; Keywords</summary>
        <div class="mains-body">
          <p>${escapeHtml(b.mainsQ)}</p>
          <div class="keywords">${(b.keywords || []).map(k => `<span class="kw-tag">${escapeHtml(k)}</span>`).join('')}</div>
        </div>
      </details>
    </section>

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
      <strong>${isLiveEdition ? 'Live Edition:' : 'Preview Edition:'}</strong> ${escapeHtml(editionNote)}
    </footer>
  `;
}

function goToBrief(id, openReader = true) {
  const prevId = state.selectedId;
  state.selectedId = id;
  if (openReader) workspace.dataset.view = 'reader';
  saveState();
  selectCardInDom(prevId, id);
  renderReader();
  readerPane.scrollTop = 0;
  if (window.innerWidth < 860 || state.layout === 'focus') {
    window.scrollTo(0, 0);
  }
}

function exportMarkdown() {
  const target = briefs.filter(b => state.savedIds.includes(b.id) || (state.notes[b.id] && state.notes[b.id].trim()));
  const items = target.length > 0 ? target : briefs;
  const heading = target.length > 0 ? '# The Margin — Saved UPSC Revision Notes' : '# The Margin — Daily UPSC Briefs';
  const md = [
    heading,
    `*Sources: The Hindu & The Indian Express*`,
    '',
    ...items.flatMap(b => [
      `## ${b.title}`,
      `**Paper:** ${b.paper} | **Syllabus:** ${b.syllabus}`,
      `**Sources:** ${b.sources.map(s => `[${s.label}](${s.url})`).join(' · ')}`,
      '',
      ...(b.bullets || []).map(x => `- ${x}`),
      '',
      `> **Why it matters:** ${b.why}`,
      ...(state.notes[b.id] && state.notes[b.id].trim() ? ['', `**My Revision Note:** ${state.notes[b.id].trim()}`] : []),
      '',
      '---',
      ''
    ])
  ].join('\n');

  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'the-margin-upsc-notes.md';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast(target.length > 0 ? `Exported ${target.length} saved notes` : 'Exported edition as Markdown');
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

  // Appearance choices (delegated — zero delay, immediate feedback)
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
    }
  });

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
    if (['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
    if (e.key !== 'j' && e.key !== 'k') return;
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
      workspace.dataset.view = 'list';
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
        `Why it matters: ${b.why}`,
        state.notes[b.id] ? `\nMy Note: ${state.notes[b.id]}` : ''
      ].join('\n').trim();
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
}

async function loadEdition() {
  for (const url of EDITION_URLS) {
    try {
      const res = await fetch(url, { cache: 'no-cache' });
      if (!res.ok) continue;
      const data = await res.json();
      if (Array.isArray(data.briefs) && data.briefs.length > 0) {
        briefs = data.briefs;
        editionMeta = data.editionLabel || editionMeta;
        isLiveEdition = url.includes('edition.json') && !url.includes('sample-');
        if (data.note) editionNote = data.note;
        if (!state.selectedId) state.selectedId = briefs[0].id;
        return true;
      }
    } catch (_) {}
  }
  return false;
}

async function init() {
  applyAppearance();
  bindEvents();
  const ok = await loadEdition();
  if (!ok) {
    editionLabelEl.textContent = 'Offline / Error';
    readerInner.innerHTML = `<div class="empty-state">Could not load edition data. Open via HTTP/HTTPS server to load briefs.</div>`;
    return;
  }
  // If Must-Read is empty for some reason, gracefully show All
  if (state.cat === 'must-read' && !briefs.some(b => b.priority === 'must-read')) {
    state.cat = 'all';
  }
  renderFiltered(false);

  if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }
}

init();
