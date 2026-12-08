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
5. **Zero bloat** — one Python file for Step 1. Dedupe, GitHub Actions, and push notifications are Step 2.

## Step 1 pipeline

| Stage | Behavior |
|-------|----------|
| Ingest | HN Algolia (latest Who is hiring? top-level comments with remote signal) + WWR Programming RSS + RemoteOK API |
| Filter | Geo/sync blacklist; boost Contract / PT / Async / Worldwide / 0-to-1 / AI |
| LLM | OpenAI-compatible JSON: `score`, `engagement_mode`, `contact_info`, `cn_insight`, `cold_email_draft` |
| Keep | Score **≥ 7** |
| Output | `digests/digest_YYYY-MM-DD.md` |

### LLM JSON fields

| Field | Meaning |
|-------|---------|
| `score` | 1–10: async friendliness + 0-to-1 match + contract flexibility |
| `engagement_mode` | `Contract` / `Part-time` / `Full-time` / `Async` |
| `contact_info` | Email or apply URL |
| `cn_insight` | Exactly 2 plain Chinese sentences (what they do + missing firefighting skill) |
| `cold_email_draft` | `Subject:` + 3 US-style sentences (pain → US-client/0-to-1 trust → GitHub CTA + 15-min ask) |

**Not in Step 1:** `seen_jobs.json` dedupe, GitHub Actions 08:00 CST, Feishu/Telegram push.

## File layout

```
AsyncScout/
├── scout.py           # entire Step 1 pipeline (stdlib)
├── requirements.txt   # no runtime deps
├── .env.example       # LLM + optional GitHub CTA
├── digests/           # digest_YYYY-MM-DD.md outputs
├── LICENSE            # MIT
└── README.md
```

## Requirements

- Python 3.10+
- Network access to `hn.algolia.com`, `weworkremotely.com`, `remoteok.com`
- OpenAI-compatible API key for real scoring

## Environment variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `OPENAI_API_KEY` | for LLM mode | Chat completions bearer token |
| `ASYNCSCOUT_API_KEY` | alt | Same role as `OPENAI_API_KEY` |
| `OPENAI_BASE_URL` | no | Default `https://api.openai.com/v1` |
| `ASYNCSCOUT_MODEL` | no | Default `gpt-4o-mini` |
| `ASYNCSCOUT_GITHUB` | no | GitHub URL used in cold-email CTA (default `https://github.com/miguoliang`) |

```bash
cp .env.example .env
# edit .env — set OPENAI_API_KEY
```

## Run locally

```bash
# Hard-filter stats only (no LLM)
python3 scout.py --filter-report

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
