# The Margin

A calm, ad-free, zero-login **Progressive Web App (PWA)** for UPSC CSE aspirants that reads **only *The Hindu* and *The Indian Express***, filters out exam noise, merges duplicate coverage across both papers, and sorts briefs subject-wise (`GS-1`, `GS-2`, `GS-3`, `GS-4`, `Prelims`, `Editorial`, `Explained`).

No App Store fee. No Mac required. Built for **iPhone**, **iPad**, **Android**, and desktop.

---

## Features

- **Strictly *The Hindu* & *The Indian Express*** — public RSS metadata only, never scrapes paywalled article text, direct links back to both newspapers.
- **Smart Deduplication** — stories covered by both papers merge into one card with `TH` + `IE` links.
- **Toggleable Claude-inspired UI (`Aa`)** — **Paper / Crisp / Night** themes, **Editorial Serif (`Newsreader`) / Modern Sans (`Inter`)**, **S / M / L / XL** scaling, and **Split View / Focus Mode**.
- **Student Revision Tools (zero login, stored privately on your device)** — Mark Read, Save/Bookmark, collapsible Mains practice question & keywords, 1-line personal revision note, and one-tap **Export `.md`**.
- **Offline-first** — Service Worker caches the app shell and the latest edition. Saved briefs are stored on the device and outlive the daily edition.
- **Grounded by design** — if a feed item has only a headline, no summary is invented. A feed outage keeps the last good edition.

---

## Free Setup (Live URL + Auto-Updates at 6:30 AM & 6:30 PM IST)

1. Push this `the-margin/` folder to a **GitHub repository**.
2. Go to **Settings → Pages → Build and deployment**:
   - Source: **Deploy from a branch**
   - Branch: **`main`** / **`/ (root)`** → **Save**
3. Go to **Settings → Actions → General → Workflow permissions**:
   - Select **Read and write permissions** → **Save**
4. *(Optional — AI-Enriched Briefs)* Go to **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `GEMINI_API_KEY`
   - Value: your Gemini API key (uses `gemini-3.5-flash-lite` via the `v1` Interactions API to enrich headline/summary metadata with crisp bullets, static Prelims pointers, and topic-specific Mains questions).
   - *Without this secret, the script still runs cleanly with built-in rule-based UPSC syllabus triage.*
5. Open **Actions → Update Daily UPSC Edition → Run workflow** once to test.

---

## Install on iPhone & iPad (Zero \$99 Apple Fee)

1. Open your live GitHub Pages link in **Safari** on your iPhone or iPad.
2. Tap the **Share** button.
3. Tap **Add to Home Screen** → **Add**.
4. Open **The Margin** from your Home Screen — full-screen, no browser bar, ready to read!

---

## Run Locally

```bash
# Refresh data/edition.json (rule-based)
python3 scripts/fetch_and_curate.py

# Refresh with optional Gemini enrichment
GEMINI_API_KEY="your-key" python3 scripts/fetch_and_curate.py

# Run tests
python3 -m unittest discover -s tests

# Preview locally
python3 -m http.server 8000
```
