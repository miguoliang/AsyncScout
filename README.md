# AsyncScout

Scouting remote opportunities while I sleep.

## First principles

The scarce resource is not job listings. It is **attention from technical decision-makers** plus **proof that you can remove a live engineering pain**.

So AsyncScout optimizes for:

1. **Source over volume** — start from HN *Ask HN: Who is hiring?* (first-hand founders/CTOs), not low-SNR aggregators.
2. **Hard filters before intelligence** — drop geo-locked and sync-locked roles in code; never burn LLM tokens on them.
3. **Cold outreach over ATS** — extract a contact path and a ≤100-word pain-point email; applications into black holes are a last resort.
4. **Zero bloat** — one Python file: ingest → filter → score → Markdown digest. Scheduling and push notifications are Phase 2.

Formula: *Offer = high-SNR channel × proof that hits current pain.*

## Phase 1 (this repo)

Runnable MVP:

| Step | What |
|------|------|
| Ingest | Algolia HN API → latest `whoishiring` “Who is hiring?” comments |
| Hard filter | Drop US/EU/UK-only, clearance, strong EST/PST core-hour sync; boost Contract / Fractional / Async |
| LLM | Score match/feasibility 1–10 (keep ≥8); name the real bottleneck; draft cold email + contact path |
| Output | `digests/YYYY-MM-DD.md` |

**Not in Phase 1:** SQLite/JSON dedupe, GitHub Actions, Feishu/Telegram.

## File layout

```
AsyncScout/
├── scout.py           # entire Phase 1 pipeline (single module)
├── requirements.txt   # empty of runtime deps (stdlib only)
├── .env.example       # LLM env vars
├── digests/           # generated Markdown digests
├── LICENSE            # MIT
└── README.md
```

## Requirements

- Python 3.10+
- Network access to `hn.algolia.com`
- For LLM scoring: an OpenAI-compatible API key

## Environment variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `OPENAI_API_KEY` | for LLM mode | Bearer token for chat completions |
| `ASYNCSCOUT_API_KEY` | alt | Same as `OPENAI_API_KEY` if you prefer a project-specific name |
| `OPENAI_BASE_URL` | no | Default `https://api.openai.com/v1` (OpenRouter, Azure-compatible gateways, local proxies OK) |
| `ASYNCSCOUT_MODEL` | no | Default `gpt-4o-mini` |

Copy `.env.example` → `.env` and fill in the key. `scout.py` loads `.env` automatically if present.

## Run locally

```bash
# optional: copy env
cp .env.example .env
# edit .env — set OPENAI_API_KEY

# Hard-filter report only (no LLM, no digest file)
python3 scout.py --filter-report

# Full run with LLM (scores ≥8 → digests/YYYY-MM-DD.md)
python3 scout.py

# Cap how many filtered posts hit the LLM
python3 scout.py --limit 15

# No API key / offline rehearsal (boost-ranked heuristic drafts)
python3 scout.py --heuristic

# Custom output path / model
python3 scout.py --out digests/today.md --model gpt-4o-mini
```

Without an API key, the tool falls back to heuristic mode and prints a warning. Heuristic digests are for pipeline smoke tests, not outreach.

## Candidate profile (prompt default)

Unless you change `CANDIDATE_PROFILE` in `scout.py`, scoring assumes a senior partner voice: **15+ years backend / AI architecture**, China UTC+8, hunting high-ROI overseas remote USD (FT or high hourly contract), preferring async / contract / fractional.

## License

MIT — see [LICENSE](LICENSE).
