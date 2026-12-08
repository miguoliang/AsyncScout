#!/usr/bin/env python3
"""AsyncScout Phase 1 — HN Who is hiring → hard filter → LLM score → Markdown digest.

Zero-bloat MVP: stdlib + optional OpenAI-compatible HTTP API. No framework.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALGOLIA_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={}"
DEFAULT_MODEL = os.environ.get("ASYNCSCOUT_MODEL", "gpt-4o-mini")
DEFAULT_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
KEEP_SCORE = 8
CANDIDATE_PROFILE = (
    "Senior partner voice: 15+ years backend and AI architecture. "
    "Based in China (UTC+8). Targets high-ROI overseas remote USD work "
    "(full-time or high hourly contract). Prefers async-first, contract, "
    "or fractional roles; can collaborate across timezones without forced "
    "EST/PST core hours. Strong at diagnosing engineering bottlenecks and "
    "shipping systems that remove them."
)

# Hard drop: geo lock / clearance / strong sync. Applied before any LLM call.
GEO_DROP = [
    r"\bus[\s-]?only\b",
    r"\bunited states only\b",
    r"\bmust be (?:located|based|living) in (?:the )?(?:us|u\.s\.|united states|usa)\b",
    r"\bus work authorization required\b",
    r"\bmust have (?:us|u\.s\.) work authorization\b",
    r"\beu[\s-]?only\b",
    r"\beurope only\b",
    r"\buk[\s-]?only\b",
    r"\buk\/eu only\b",
    r"\beea only\b",
    r"\bmust be (?:an? )?(?:us|u\.s\.|uk|eu) citizen\b",
    r"\bcitizenship required\b",
    r"\bsecurity clearance\b",
    r"\bactive (?:secret|ts|top secret|ts\/sci) clearance\b",
    r"\brequires clearance\b",
    r"\bonsite only\b",
    r"\bin[\s-]?office only\b",
    r"\bno remote\b",
    r"\bnot remote\b",
]

SYNC_DROP = [
    r"\bmust overlap .{0,60}\b(?:est|edt|et|pst|pdt|pt|cet|cest)\b",
    r"\b(?:required|must|need(?:s)? to)\s+(?:have\s+)?(?:at least\s+)?(?:\d+\+?\s*)?(?:[-–]?\s*\d+\s*)?(?:hours?\s+)?overlap\b",
    r"\b(?:\d+\+?\s*)hours?\s+overlap\b.{0,40}\b(?:est|edt|et|pst|pdt|pt|cet|cest)\b",
    r"\boverlap with (?:at least\s+)?(?:est|edt|et|pst|pdt|pt|cet|cest)\b",
    r"\bcore hours?.{0,40}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bworking hours?.{0,40}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bmust work .{0,30}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bsync(?:hronous)?[\s-]first\b",
    r"\bdaily standup(?:s)? (?:required|mandatory)\b",
]

# Soft boosts: Contract / Fractional / Async-first (used for ranking into LLM budget).
BOOST_PATTERNS = [
    (r"\basync(?:hronous)?[\s-](?:first|friendly|ok|okay|fine)\b", 3, "async"),
    (r"\basync(?:hronous)?\b", 2, "async"),
    (r"\bfractional\b", 3, "fractional"),
    (r"\bpart[\s-]time\b", 2, "part-time"),
    (r"\bcontract(?:or|ing)?\b", 2, "contract"),
    (r"\bfreelance\b", 2, "freelance"),
    (r"\bconsult(?:ant|ing)\b", 1, "consulting"),
    (r"\btimezone[\s-]flexible\b", 2, "tz-flexible"),
    (r"\bany(?:where)? in the world\b", 2, "worldwide"),
    (r"\bworldwide\b", 2, "worldwide"),
    (r"\bremote[\s-]first\b", 1, "remote-first"),
    (r"\bcto\b|\bfounding engineer\b|\bstaff engineer\b|\bprincipal\b", 1, "senior-signal"),
]


@dataclass
class JobPost:
    object_id: str
    author: str
    text: str
    created_at: str
    story_id: str
    story_title: str
    boost_score: int = 0
    boost_tags: list[str] = field(default_factory=list)
    drop_reason: str | None = None

    @property
    def url(self) -> str:
        return HN_ITEM_URL.format(self.object_id)


@dataclass
class ScoredJob:
    post: JobPost
    score: int
    pain_point: str
    contact_path: str
    cold_email: str
    rationale: str


def http_get_json(url: str, timeout: float = 30.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "AsyncScout/0.1 (+https://github.com/miguoliang/AsyncScout)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 90.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def strip_html(raw: str) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def find_latest_who_is_hiring() -> dict[str, Any]:
    """Latest Ask HN: Who is hiring? thread from official whoishiring account."""
    params = urllib.parse.urlencode(
        {
            "tags": "story,author_whoishiring",
            "hitsPerPage": "20",
        }
    )
    data = http_get_json(f"{ALGOLIA_SEARCH}?{params}")
    for hit in data.get("hits", []):
        title = hit.get("title") or ""
        if re.search(r"who is hiring\?", title, re.I) and "who wants to be hired" not in title.lower():
            return hit
    raise RuntimeError("No Ask HN: Who is hiring? story found via Algolia")


def fetch_thread_comments(story_id: str, max_pages: int = 20) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    page = 0
    while page < max_pages:
        params = urllib.parse.urlencode(
            {
                "tags": f"comment,story_{story_id}",
                "hitsPerPage": "100",
                "page": str(page),
            }
        )
        data = http_get_json(f"{ALGOLIA_SEARCH}?{params}")
        batch = data.get("hits") or []
        if not batch:
            break
        hits.extend(batch)
        if page + 1 >= int(data.get("nbPages") or 1):
            break
        page += 1
    return hits


def is_top_level_hiring_post(hit: dict[str, Any], story_id: str) -> bool:
    """Keep direct replies to the monthly thread; drop nested discussion."""
    parent = hit.get("parent_id")
    try:
        return int(parent) == int(story_id)
    except (TypeError, ValueError):
        return False


def hard_filter(text: str) -> tuple[bool, str | None]:
    """Return (keep, drop_reason). True means pass to LLM stage."""
    low = text.lower()
    for pat in GEO_DROP:
        if re.search(pat, low, re.I):
            return False, f"geo:{pat}"
    for pat in SYNC_DROP:
        if re.search(pat, low, re.I):
            return False, f"sync:{pat}"
    # Soft geo preference: remote US/EU/UK-only without worldwide exception.
    if re.search(r"\bremote\b", low) and re.search(
        r"\b(?:remote\s*\((?:us|u\.s\.|usa|united states|uk|eu|europe|north america)(?:\s*/\s*(?:us|u\.s\.|uk|eu|canada|europe))*\)|remote\s*[-–]\s*(?:us|u\.s\.|uk|eu)\b)",
        low,
        re.I,
    ):
        if not re.search(r"\b(?:worldwide|anywhere|global|apac|asia|latam|africa)\b", low):
            return False, "geo:remote-region-locked"
    return True, None


def boost_signals(text: str) -> tuple[int, list[str]]:
    low = text.lower()
    score = 0
    tags: list[str] = []
    for pat, pts, tag in BOOST_PATTERNS:
        if re.search(pat, low, re.I):
            score += pts
            if tag not in tags:
                tags.append(tag)
    if re.search(r"\bremote\b", low) and not re.search(r"\bonsite\b|\bin[\s-]office\b", low):
        score += 1
        tags.append("remote")
    return score, tags


def ingest_and_filter(limit: int | None = None) -> tuple[dict[str, Any], list[JobPost], list[JobPost]]:
    story = find_latest_who_is_hiring()
    story_id = str(story["objectID"])
    raw_hits = fetch_thread_comments(story_id)
    kept: list[JobPost] = []
    dropped: list[JobPost] = []

    for hit in raw_hits:
        if not is_top_level_hiring_post(hit, story_id):
            continue
        text = strip_html(hit.get("comment_text") or "")
        if len(text) < 180:
            continue
        post = JobPost(
            object_id=str(hit.get("objectID")),
            author=str(hit.get("author") or ""),
            text=text,
            created_at=str(hit.get("created_at") or ""),
            story_id=story_id,
            story_title=str(hit.get("story_title") or story.get("title") or ""),
        )
        ok, reason = hard_filter(text)
        if not ok:
            post.drop_reason = reason
            dropped.append(post)
            continue
        post.boost_score, post.boost_tags = boost_signals(text)
        kept.append(post)

    kept.sort(key=lambda p: (-p.boost_score, p.created_at))
    if limit is not None:
        kept = kept[:limit]
    return story, kept, dropped


def extract_json_object(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise
        return json.loads(match.group(0))


def llm_score_post(post: JobPost, api_key: str, model: str, base_url: str) -> ScoredJob:
    system = (
        "You are a senior technical hiring scout and engineering partner. "
        "Be concrete, skeptical of fluff, and optimize for high-ROI remote USD opportunities "
        "for a China-based (UTC+8) senior backend/AI architect. "
        "Reply with a single JSON object only — no markdown fences."
    )
    user = f"""Candidate profile:
{CANDIDATE_PROFILE}

Hiring post (HN comment by {post.author}):
---
{post.text[:6000]}
---

Tasks:
1. Reverse-engineer the real engineering bottleneck / pain (not the job-ad marketing).
2. Score match+feasibility for this candidate on 1-10 integers (10 = pursue immediately).
3. Extract email if present, else the best path to a decision-maker (HN author, CTO name, careers URL, apply form).
4. Draft a cold email in English, ≤100 words, no fluff, three short beats: pain, proof angle, ask.

Return JSON keys:
{{
  "score": <int 1-10>,
  "pain_point": "<one sentence>",
  "contact_path": "<email or path>",
  "cold_email": "<≤100 words>",
  "rationale": "<one short sentence why this score>"
}}
"""
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "AsyncScout/0.1",
    }
    try:
        data = http_post_json(url, payload, headers)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {exc.code}: {body[:400]}") from exc

    content = data["choices"][0]["message"]["content"]
    parsed = extract_json_object(content)
    email = str(parsed.get("cold_email") or "").strip()
    words = email.split()
    if len(words) > 100:
        email = " ".join(words[:100])
    score = int(parsed.get("score") or 0)
    return ScoredJob(
        post=post,
        score=max(1, min(10, score)),
        pain_point=str(parsed.get("pain_point") or "").strip(),
        contact_path=str(parsed.get("contact_path") or "").strip(),
        cold_email=email,
        rationale=str(parsed.get("rationale") or "").strip(),
    )


def heuristic_score(post: JobPost) -> ScoredJob:
    """Offline fallback when no API key — ranks by boost signals only, never claims LLM insight."""
    base = 5 + min(4, post.boost_score // 2)
    emails = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", post.text, flags=re.I)
    contact = emails[0] if emails else f"HN @{post.author} via {post.url}"
    first_line = post.text.split("\n", 1)[0][:120]
    return ScoredJob(
        post=post,
        score=base,
        pain_point=f"(heuristic) Inspect bottleneck behind: {first_line}",
        contact_path=contact,
        cold_email=(
            f"Saw your HN post ({first_line}). I reverse-engineer backend/AI bottlenecks "
            f"and ship the fix end-to-end. If that pain is live, happy to send a 15-min "
            f"diagnosis outline — no deck."
        ),
        rationale=f"heuristic boost={post.boost_score} tags={','.join(post.boost_tags) or 'none'}",
    )


def render_digest(
    story: dict[str, Any],
    scored: list[ScoredJob],
    kept_count: int,
    dropped_count: int,
    mode: str,
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story_id = story.get("objectID")
    lines = [
        f"# AsyncScout Digest — {now}",
        "",
        f"**Source:** [{story.get('title')}]({HN_ITEM_URL.format(story_id)})",
        f"**Mode:** {mode}",
        f"**Pipeline:** {kept_count} passed hard filter · {dropped_count} dropped · "
        f"{len(scored)} kept after score ≥{KEEP_SCORE}",
        "",
        "## First principles",
        "",
        "Source over volume. Cold outreach over ATS. LLM only after hard geographic/sync filters.",
        "",
    ]
    if not scored:
        lines += ["_No posts scored ≥8 this run._", ""]
        return "\n".join(lines)

    for i, item in enumerate(scored, 1):
        tags = ", ".join(item.post.boost_tags) or "none"
        lines += [
            f"## {i}. Score {item.score}/10 — HN @{item.post.author}",
            "",
            f"- **Link:** {item.post.url}",
            f"- **Boost tags:** {tags}",
            f"- **Pain point:** {item.pain_point}",
            f"- **Contact path:** {item.contact_path}",
            f"- **Why:** {item.rationale}",
            "",
            "### Cold email draft",
            "",
            "```",
            item.cold_email,
            "```",
            "",
            "<details><summary>Original post (truncated)</summary>",
            "",
            "```",
            item.post.text[:1500],
            "```",
            "",
            "</details>",
            "",
        ]
    return "\n".join(lines)


def load_dotenv(path: Path = Path(".env")) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip("'").strip('"')
        os.environ.setdefault(key, val)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AsyncScout Phase 1 — HN Who is hiring digester")
    p.add_argument("--limit", type=int, default=25, help="Max posts to send through LLM after hard filter (default 25)")
    p.add_argument("--out", type=Path, default=None, help="Output Markdown path (default digests/YYYY-MM-DD.md)")
    p.add_argument("--heuristic", action="store_true", help="Skip LLM; emit boost-ranked heuristic digest")
    p.add_argument("--filter-report", action="store_true", help="Print hard-filter stats and exit (no digest)")
    p.add_argument("--model", default=None, help="Chat model (default ASYNCSCOUT_MODEL or gpt-4o-mini)")
    p.add_argument("--keep-below", action="store_true", help="Include scores <8 in digest (debug)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    print("Fetching latest Who is hiring thread…", file=sys.stderr)
    story, kept, dropped = ingest_and_filter(limit=None)
    print(
        f"Thread: {story.get('title')} ({story.get('objectID')}) — "
        f"{len(kept)} kept / {len(dropped)} dropped after hard filter",
        file=sys.stderr,
    )

    if args.filter_report:
        tag_hist: dict[str, int] = {}
        for post in kept:
            for t in post.boost_tags or ["(none)"]:
                tag_hist[t] = tag_hist.get(t, 0) + 1
        reasons: dict[str, int] = {}
        for post in dropped:
            key = (post.drop_reason or "unknown").split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
        print(json.dumps({"kept": len(kept), "dropped": len(dropped), "boost_tags": tag_hist, "drop_reasons": reasons}, indent=2))
        return 0

    candidates = sorted(kept, key=lambda p: (-p.boost_score, p.created_at))[: args.limit]
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ASYNCSCOUT_API_KEY")
    model = args.model or DEFAULT_MODEL
    base_url = os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL)
    use_heuristic = args.heuristic or not api_key

    scored: list[ScoredJob] = []
    if use_heuristic:
        if not args.heuristic and not api_key:
            print(
                "No OPENAI_API_KEY / ASYNCSCOUT_API_KEY — using heuristic mode. "
                "Set a key for real LLM pain scoring.",
                file=sys.stderr,
            )
        mode = "heuristic"
        for post in candidates:
            scored.append(heuristic_score(post))
    else:
        mode = f"llm:{model}"
        for i, post in enumerate(candidates, 1):
            print(f"[{i}/{len(candidates)}] scoring {post.object_id} (@{post.author})…", file=sys.stderr)
            try:
                scored.append(llm_score_post(post, api_key=api_key, model=model, base_url=base_url))
            except Exception as exc:  # noqa: BLE001 — keep digest useful on partial failure
                print(f"  LLM failed: {exc}", file=sys.stderr)

    scored.sort(key=lambda s: (-s.score, -s.post.boost_score))
    if not args.keep_below:
        scored = [s for s in scored if s.score >= KEEP_SCORE]

    out = args.out
    if out is None:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out = Path("digests") / f"{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    digest = render_digest(story, scored, kept_count=len(kept), dropped_count=len(dropped), mode=mode)
    out.write_text(digest, encoding="utf-8")
    print(f"Wrote {out} ({len(scored)} opportunities)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
