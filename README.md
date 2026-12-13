# AsyncScout

Scouting remote opportunities while I sleep — then reviewing them in about **15 minutes** each morning.

## Mission

Find the **lowest-friction path to overseas remote USD** in the **$2k–$5k/mo** band.

Preference order:

1. **Part-time / Contract / Fractional**
2. **Light async full-time** (timezone-flexible, not EST all-day overlap)
3. High-pressure sync FT — deprioritized

This is not a “spray the ATS” job board scraper. It compresses first-hand remote signals into a cold-outreach digest.

### Unfair advantage encoded in scoring

- 15+ years shipping **0-to-1** complex systems
- Prior **US-client** delivery experience
- Comfortable with **English / async** collaboration norms
- Actively building **AI Agent** engineering skills

## Operating principles

1. **Source over volume** — HN *Who is hiring?*, We Work Remotely Programming, RemoteOK — not low-SNR aggregators.
2. **Blacklist before intelligence** — drop US/EU/UK/Canada-only, clearance, hard EST all-day / forced overlap in code; never spend LLM tokens on them.
3. **Weight what fits** — Async-first, Worldwide, Part-time, Contract, Fractional, 0-to-1 delivery, AI/LLM integration.
4. **Cold outreach over ATS** — structured contact path + US-style short email with GitHub CTA.
5. **Zero bloat** — one Python file for Step 1. Dedupe and push notifications are Step 2. Morning digests stay **local-only** (no GitHub Actions).

### Hard filters after Dec 2026 calibration

Reject (or soft-cap ≤6 before morning send) patterns that burned review time on geo-locked / closed / founding-trap false positives — see mission above:

- **Geo** — Americas/Europe remote windows, US/Canada/EU/UK/AU-only stacks, RemoteOK “based in … United States” / region locks, country allowlists / “N eligible countries” / “Somewhere else” without China·Worldwide·Asia
- **Stale / closed** — past apply-by deadlines (Asia/Shanghai run day); HN “role is now closed” replies mapped to the hiring post
- **Sync** — `Nh CET/EST overlap` floors (including `2h CET overlap`) that break UTC+8 PT/Async
- **Founding funnel** — Founding Engineer + unpaid PR-as-application + sync/FT ownership traps
- **Cashflow soft-cap** — opaque “up to $X/hr” trainer platforms, batch/task settlement, delayed start (>~30d), one-shot pen-test/infra

LLM score ≥7 still requires async friendliness + CN/Worldwide viability + ongoing Contract/PT cashflow fit.

## Step 1 pipeline

| Stage | Behavior |
|-------|----------|
| Ingest | HN Algolia (latest Who is hiring? top-level comments with remote signal) + WWR Programming RSS + RemoteOK API |
| Filter | Geo/sync/closed/founding-trap blacklist + soft cashflow caps; boost Contract / PT / Async / Worldwide / 0-to-1 / AI |
| LLM | OpenAI-compatible JSON: `score`, `engagement_mode`, `contact_info`, `cn_insight`, `cold_email_draft` |
| Keep | Score **≥ 7** |
| Output | `digests/digest_YYYY-MM-DD.md` |

### LLM JSON fields

| Field | Meaning |
|-------|---------|
| `score` | 1–10: async + 0-to-1 + contract flexibility + CN geo viability + cashflow continuity (≥7 only if all fit) |
| `engagement_mode` | `Contract` / `Part-time` / `Full-time` / `Async` |
| `contact_info` | Email or apply URL |
| `cn_insight` | Exactly 2 plain Chinese sentences (what they do + missing firefighting skill) |
| `cold_email_draft` | `Subject:` + 3 US-style sentences (pain → US-client/0-to-1 trust → GitHub CTA + 15-min ask) |

**Not in Step 1:** `seen_jobs.json` dedupe, Feishu/Telegram push.

### Morning runs (local only)

Run both digests on your machine each morning — **no GitHub Actions** cron or workflow for scout/bounty:

```bash
python3 scout.py          # → digests/digest_YYYY-MM-DD.md
python3 bounty_scout.py   # → digests/bounty_YYYY-MM-DD.md
```

Use a local scheduler (cron, launchd, Task Scheduler) if you want them at a fixed time (e.g. 08:00 / 13:30 Asia/Shanghai). A tracked helper lives at `scripts/run-digests.sh` (install copy under `~/Library/Application Support/AsyncScout/` for LaunchAgents); on finish it writes `~/Library/Application Support/AsyncScout/status.json` for the desktop panel (primary) and optionally posts a Notification Center alert via `osascript` (set `ASYNCSCOUT_NOTIFY=0` to skip). Do not re-add Actions that auto-run these scripts.

### Desktop status panel (macOS)

Always-on-top floating panel (SwiftUI + AppKit `NSPanel`) that reads `status.json` every ~2s. Glance-first: quiet strip when 0/0 OK (dot + two large counts); loud when counts > 0 or **FAILED** (brighter border, bigger digits, flash on update). Click the body to open today’s digests as a web page in the browser; click trailing **Run** (or menu bar **AS** → Run Digests Now) to launch `run-digests.sh` in the background. Hide/Quit stay in the **AS** menu. The menu item **Open Digests** opens the same page.

```bash
# build + install LaunchAgent (RunAtLoad; restarts after crash, not after Quit)
chmod +x macos/AsyncScoutWidget/install.sh
./macos/AsyncScoutWidget/install.sh

# unload / quit persistence
launchctl bootout "gui/$(id -u)/com.miguoliang.asyncscout.widget"

# reload after rebuild
./macos/AsyncScoutWidget/install.sh
```

Live install paths: `~/Library/Application Support/AsyncScout/AsyncScoutWidget.app`, `status.json`, LaunchAgent `~/Library/LaunchAgents/com.miguoliang.asyncscout.widget.plist`. Separate from morning/afternoon digest agents.

## Bounty digest (`bounty_scout.py`)

Parallel morning path for **$1k–$5k+ 0-to-1 delivery gigs** (AI Agent/workflows, Web/SaaS MVP, scraping/pipelines) — prefer 1–4 week fixed-price or milestone.

| Stage | Behavior |
|-------|----------|
| Ingest | HN Freelancer (Algolia client posts across recent monthly threads) + Reddit `r/forhire` / `r/freelance_forhire` / `r/SideProject` `.json` (arctic-shift mirror fallback if Reddit 403) + optional `CUSTOM_BOUNTY_RSS` |
| Filter | Drop seekers / SideProject show-offs (no hire signal) / US·UK·EU-only / on-site / W2·SSN / equity-only / sub-$1k or <$40/hr (deposits & weekly×duration aware) / comment age >14d (not story age); soft-cap CSS polish · WP/Shopify installs · data-entry |
| LLM | `score`, `estimated_budget`, `clarity_level`, `contact_info`, `cn_insight`, `proposal_draft` |
| Keep | Score **≥ 7** |
| Output | `digests/bounty_YYYY-MM-DD.md` |

```bash
python3 bounty_scout.py --self-test
python3 bounty_scout.py --filter-report
python3 bounty_scout.py
python3 bounty_scout.py --heuristic --sources hn,reddit
```

Same `OPENAI_*` / `ASYNCSCOUT_*` env vars as `scout.py`. Optional: `CUSTOM_BOUNTY_RSS`.

**Reddit note:** Public `reddit.com/.../*.json` often returns **HTTP 403 Blocked** from datacenter / cloud egress even with a compliant `platform:app:version (by /u/…)` User-Agent. Local residential IPs may succeed. `bounty_scout.py` retries `www`/`old.reddit.com`, then falls back to the OAuth-free [arctic-shift](https://arctic-shift.photon-reddit.com/) post search mirror (still filtered by the same hard rules). Prefer official JSON when it works; the mirror is a best-effort workaround, not an API partner.

## File layout

```
AsyncScout/
├── scout.py           # remote USD Step 1 pipeline (stdlib)
├── bounty_scout.py    # freelance/bounty digest (stdlib)
├── scripts/           # local launchd helper (run-digests.sh → status.json + optional NC)
├── macos/AsyncScoutWidget/  # floating desktop panel (Swift sources + install.sh)
├── requirements.txt   # no runtime deps
├── .env.example       # LLM + optional GitHub CTA + RSS
├── digests/           # digest_*.md / bounty_*.md outputs (local morning runs)
├── LICENSE            # MIT
└── README.md
```

## Requirements

- Python 3.10+
- Network access to `hn.algolia.com`, `weworkremotely.com`, `remoteok.com` (bounty path also uses `reddit.com` or arctic-shift mirror)
- OpenAI-compatible API key for real scoring

## Environment variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `OPENAI_API_KEY` | for LLM mode | Chat completions bearer token |
| `ASYNCSCOUT_API_KEY` | alt | Same role as `OPENAI_API_KEY` |
| `OPENAI_BASE_URL` | no | Default `https://api.openai.com/v1` |
| `ASYNCSCOUT_MODEL` | no | Default `gpt-4o-mini` |
| `ASYNCSCOUT_GITHUB` | no | GitHub URL used in cold-email / proposal CTA (default `https://github.com/miguoliang`) |
| `CUSTOM_BOUNTY_RSS` | no | Optional RSS/Atom URL for `bounty_scout.py` |

```bash
cp .env.example .env
# edit .env — set OPENAI_API_KEY
```

## Run locally

Morning digests are **local only** — there is no GitHub Actions workflow for `scout.py` / `bounty_scout.py`.

```bash
# Hard-filter stats only (no LLM)
python3 scout.py --filter-report

# Offline Clera/StaysUp/Akademeia calibration fixtures
python3 scout.py --self-test

# Full run → digests/digest_YYYY-MM-DD.md
python3 scout.py

# Cap LLM volume / pick sources
python3 scout.py --limit 20 --sources hn,wwr
python3 scout.py --sources remoteok

# No API key / smoke test
python3 scout.py --heuristic

# Custom output
python3 scout.py --out digests/digest_today.md --model gpt-4o-mini
```

Without an API key, scout falls back to heuristic mode (pipeline rehearsal only — not for outreach).

## License

MIT — see [LICENSE](LICENSE).
