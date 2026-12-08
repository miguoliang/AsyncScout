#!/usr/bin/env python3
"""AsyncScout Step 1 — multi-source remote scout → hard filter → LLM digest.

Sources: HN Who is hiring (Algolia), We Work Remotely Programming RSS, RemoteOK API.
Stdlib only. OpenAI-compatible chat API for structured scoring.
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
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

ALGOLIA_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={}"
WWR_PROGRAMMING_RSS = "https://weworkremotely.com/categories/remote-programming-jobs.rss"
REMOTEOK_API = "https://remoteok.com/api"
USER_AGENT = "AsyncScout/0.1 (+https://github.com/miguoliang/AsyncScout)"


def load_dotenv(path: Path = Path(".env")) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip("'").strip('"'))


# Env-backed defaults must follow load_dotenv so `.env` wins over empty process env.
load_dotenv()

DEFAULT_MODEL = os.environ.get("ASYNCSCOUT_MODEL", "gpt-4o-mini")
DEFAULT_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
KEEP_SCORE = 7
GITHUB_CTA = os.environ.get("ASYNCSCOUT_GITHUB", "https://github.com/miguoliang")

CANDIDATE_PROFILE = (
    "China-based (UTC+8) senior engineer optimizing for lowest-friction overseas "
    "remote USD cashflow in the $2k–$5k/mo range. Strong preference for Part-time, "
    "Contract, Fractional, or light Async full-time — not a high-pressure 40h grind. "
    "Unfair advantage: 15+ years shipping 0-to-1 complex systems; prior US-client "
    "delivery; fluent with English/async collaboration norms; actively building AI "
    "Agent engineering skills. Morning review budget ~15 minutes."
)

# Hard drop: geo lock / clearance / strong sync. Applied before any LLM call.
GEO_DROP = [
    r"\bus[\s-]?only\b",
    r"\bunited states only\b",
    r"\bcanada[\s-]?only\b",
    r"\bus\/canada only\b",
    r"\bmust be (?:located|based|living) in (?:the )?(?:us|u\.s\.|united states|usa|canada|uk|eu|europe)\b",
    r"\bus work authorization required\b",
    r"\bmust have (?:us|u\.s\.) work authorization\b",
    r"\beu[\s-]?only\b",
    r"\beurope only\b",
    r"\buk[\s-]?only\b",
    r"\buk\/eu only\b",
    r"\beea only\b",
    r"\bnorth america only\b",
    r"\bmust be (?:an? )?(?:us|u\.s\.|uk|eu|canadian) citizen\b",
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
    r"\b(?:all[\s-]?day|full[\s-]?day|business[\s-]?hours?).{0,20}\b(?:est|edt|et)\b",
    r"\b(?:est|edt|et)\b.{0,30}\b(?:all[\s-]?day|full[\s-]?day|business hours)\b",
    r"\bcore hours?.{0,40}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bworking hours?.{0,40}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bmust work .{0,30}\b(?:est|edt|et|pst|pdt|pt)\b",
    r"\bsync(?:hronous)?[\s-]first\b",
    r"\bdaily standup(?:s)? (?:required|mandatory)\b",
]

BOOST_PATTERNS = [
    (r"\basync(?:hronous)?[\s-](?:first|friendly|ok|okay|fine)\b", 3, "async"),
    (r"\basync(?:hronous)?\b", 2, "async"),
    (r"\bfractional\b", 3, "fractional"),
    (r"\bpart[\s-]time\b", 3, "part-time"),
    (r"\bcontract(?:or|ing)?\b", 2, "contract"),
    (r"\bfreelance\b", 2, "freelance"),
    (r"\bconsult(?:ant|ing)\b", 1, "consulting"),
    (r"\btimezone[\s-]flexible\b", 2, "tz-flexible"),
    (r"\bany(?:where)? in the world\b", 2, "worldwide"),
    (r"\bworldwide\b", 2, "worldwide"),
    (r"\bremote[\s-]first\b", 1, "remote-first"),
    (r"\b0[\s-]?to[\s-]?1\b|\bzero[\s-]to[\s-]one\b|\bgreen[\s-]?field\b|\bfrom scratch\b", 2, "0-to-1"),
    (r"\b(?:ai|llm|agent|agentic|langchain|rag)\b", 2, "ai-llm"),
    (r"\bcto\b|\bfounding engineer\b|\bstaff engineer\b|\bprincipal\b", 1, "senior-signal"),
]

ENGAGEMENT_MODES = ("Contract", "Part-time", "Full-time", "Async")


@dataclass
class JobPost:
    source: str  # hn | wwr | remoteok
    object_id: str
    title: str
    author: str
    text: str
    created_at: str
    url: str
    boost_score: int = 0
    boost_tags: list[str] = field(default_factory=list)
    drop_reason: str | None = None
    meta: dict[str, str] = field(default_factory=dict)


@dataclass
class ScoredJob:
    post: JobPost
    score: int
    engagement_mode: str
    contact_info: str
    cn_insight: str
    cold_email_draft: str


def http_get_bytes(url: str, timeout: float = 45.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_json(url: str, timeout: float = 45.0) -> Any:
    return json.loads(http_get_bytes(url, timeout=timeout).decode("utf-8"))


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


def has_remote_signal(text: str) -> bool:
    low = text.lower()
    return bool(
        re.search(r"\bremote\b|\bwork from (?:home|anywhere)\b|\bwfh\b|\bdistributed\b", low)
    )


def hard_filter(text: str, *, region_hint: str = "") -> tuple[bool, str | None]:
    """Return (keep, drop_reason). True means pass to LLM stage."""
    blob = f"{region_hint}\n{text}".lower()
    for pat in GEO_DROP:
        if re.search(pat, blob, re.I):
            return False, f"geo:{pat}"
    for pat in SYNC_DROP:
        if re.search(pat, blob, re.I):
            return False, f"sync:{pat}"
    if re.search(r"\bremote\b", blob) and re.search(
        r"\b(?:remote\s*\((?:us|u\.s\.|usa|united states|uk|eu|europe|canada|north america)"
        r"(?:\s*/\s*(?:us|u\.s\.|uk|eu|canada|europe))*\)|remote\s*[-–]\s*(?:us|u\.s\.|uk|eu|canada)\b)",
        blob,
        re.I,
    ):
        if not re.search(r"\b(?:worldwide|anywhere|global|apac|asia|latam|africa)\b", blob):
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
        if "remote" not in tags:
            tags.append("remote")
    return score, tags


# --- Ingestion -----------------------------------------------------------------


def find_latest_who_is_hiring() -> dict[str, Any]:
    params = urllib.parse.urlencode({"tags": "story,author_whoishiring", "hitsPerPage": "20"})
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
            {"tags": f"comment,story_{story_id}", "hitsPerPage": "100", "page": str(page)}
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
    parent = hit.get("parent_id")
    try:
        return int(parent) == int(story_id)
    except (TypeError, ValueError):
        return False


def ingest_hn() -> tuple[dict[str, Any], list[JobPost]]:
    story = find_latest_who_is_hiring()
    story_id = str(story["objectID"])
    posts: list[JobPost] = []
    for hit in fetch_thread_comments(story_id):
        if not is_top_level_hiring_post(hit, story_id):
            continue
        text = strip_html(hit.get("comment_text") or "")
        if len(text) < 180 or not has_remote_signal(text):
            continue
        first = text.split("\n", 1)[0][:140]
        posts.append(
            JobPost(
                source="hn",
                object_id=str(hit.get("objectID")),
                title=first,
                author=str(hit.get("author") or ""),
                text=text,
                created_at=str(hit.get("created_at") or ""),
                url=HN_ITEM_URL.format(hit.get("objectID")),
                meta={"story_id": story_id, "story_title": str(story.get("title") or "")},
            )
        )
    return story, posts


def _rss_text(el: ET.Element | None) -> str:
    if el is None or el.text is None:
        return ""
    return el.text.strip()


def ingest_wwr(limit: int = 80) -> list[JobPost]:
    raw = http_get_bytes(WWR_PROGRAMMING_RSS)
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        return []
    posts: list[JobPost] = []
    for item in channel.findall("item")[:limit]:
        title = _rss_text(item.find("title"))
        link = _rss_text(item.find("link"))
        desc = strip_html(_rss_text(item.find("description")))
        region = _rss_text(item.find("region"))
        category = _rss_text(item.find("category"))
        pub = _rss_text(item.find("pubDate"))
        created = ""
        if pub:
            try:
                created = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, IndexError):
                created = pub
        text = f"{title}\nRegion: {region}\nCategory: {category}\n\n{desc}".strip()
        object_id = link or title
        posts.append(
            JobPost(
                source="wwr",
                object_id=object_id,
                title=title or "WWR job",
                author=title.split(":")[0].strip() if ":" in title else "wwr",
                text=text,
                created_at=created,
                url=link,
                meta={"region": region, "category": category},
            )
        )
    return posts


def ingest_remoteok(limit: int = 80) -> list[JobPost]:
    data = http_get_json(REMOTEOK_API)
    if not isinstance(data, list):
        return []
    posts: list[JobPost] = []
    for row in data:
        if not isinstance(row, dict) or "id" not in row or "position" not in row:
            continue
        tags = row.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        tag_blob = " ".join(str(t) for t in tags).lower()
        # Prefer engineering / AI / backend signals; skip pure design/sales noise when tagged.
        if tags and not re.search(
            r"dev|engineer|software|backend|fullstack|full-stack|python|ai|llm|data|devops|sre|infra",
            tag_blob + " " + str(row.get("position") or "").lower(),
        ):
            continue
        desc = strip_html(str(row.get("description") or ""))
        company = str(row.get("company") or "")
        position = str(row.get("position") or "")
        location = str(row.get("location") or "")
        apply_url = str(row.get("apply_url") or row.get("url") or "")
        url = str(row.get("url") or apply_url)
        text = (
            f"{company} | {position} | Remote | {location}\n"
            f"Tags: {', '.join(str(t) for t in tags)}\n"
            f"Apply: {apply_url}\n\n{desc}"
        ).strip()
        posts.append(
            JobPost(
                source="remoteok",
                object_id=str(row.get("id")),
                title=f"{company}: {position}".strip(": "),
                author=company or "remoteok",
                text=text,
                created_at=str(row.get("date") or ""),
                url=url,
                meta={"location": location, "apply_url": apply_url},
            )
        )
        if len(posts) >= limit:
            break
    return posts


def ingest_and_filter(
    *,
    sources: list[str],
    limit: int | None = None,
) -> tuple[dict[str, Any], list[JobPost], list[JobPost]]:
    story: dict[str, Any] = {"title": "(multi-source)", "objectID": ""}
    raw_posts: list[JobPost] = []

    if "hn" in sources:
        story, hn_posts = ingest_hn()
        raw_posts.extend(hn_posts)
    if "wwr" in sources:
        try:
            raw_posts.extend(ingest_wwr())
        except Exception as exc:  # noqa: BLE001
            print(f"WWR ingest failed: {exc}", file=sys.stderr)
    if "remoteok" in sources:
        try:
            raw_posts.extend(ingest_remoteok())
        except Exception as exc:  # noqa: BLE001
            print(f"RemoteOK ingest failed: {exc}", file=sys.stderr)

    kept: list[JobPost] = []
    dropped: list[JobPost] = []
    for post in raw_posts:
        region_hint = post.meta.get("region") or post.meta.get("location") or ""
        ok, reason = hard_filter(post.text, region_hint=region_hint)
        if not ok:
            post.drop_reason = reason
            dropped.append(post)
            continue
        post.boost_score, post.boost_tags = boost_signals(post.text)
        kept.append(post)

    kept.sort(key=lambda p: (-p.boost_score, p.created_at))
    if limit is not None:
        kept = kept[:limit]
    return story, kept, dropped


# --- LLM ----------------------------------------------------------------------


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


def normalize_engagement_mode(raw: str, text: str) -> str:
    cleaned = (raw or "").strip()
    for mode in ENGAGEMENT_MODES:
        if cleaned.lower() == mode.lower():
            return mode
    low = text.lower()
    if re.search(r"\bfractional\b|\bcontract\b|\bfreelance\b", low):
        return "Contract"
    if re.search(r"\bpart[\s-]time\b", low):
        return "Part-time"
    if re.search(r"\basync\b", low):
        return "Async"
    return "Full-time"


def normalize_cn_insight(raw: str) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    # Prefer exactly two Chinese sentence-ish units ending in 。！？
    parts = [p.strip() for p in re.split(r"(?<=[。！？])", text) if p.strip()]
    if len(parts) >= 2:
        return "".join(parts[:2])
    if parts:
        return parts[0]
    return text


def normalize_cold_email(raw: str) -> str:
    draft = (raw or "").strip()
    if "Subject:" not in draft and "subject:" not in draft:
        draft = f"Subject: Quick note on the role\n\n{draft}"
    return draft


def llm_score_post(post: JobPost, api_key: str, model: str, base_url: str) -> ScoredJob:
    system = (
        "You are a senior technical hiring scout for a China-based engineer hunting "
        "lowest-friction overseas remote USD ($2k–$5k/mo), preferring Part-time / Contract / "
        "light Async FT. Be concrete. Reply with one JSON object only — no markdown fences."
    )
    user = f"""Candidate profile:
{CANDIDATE_PROFILE}

Source: {post.source} | Author/company: {post.author} | URL: {post.url}
Post:
---
{post.text[:6500]}
---

Score on: async friendliness + 0-to-1 systems match + contract/part-time flexibility (1–10).

Return exactly these JSON keys:
{{
  "score": <int 1-10>,
  "engagement_mode": "Contract" | "Part-time" | "Full-time" | "Async",
  "contact_info": "<email or apply URL>",
  "cn_insight": "<exactly 2 plain Chinese sentences: 1) what the company does 2) which firefighting / delivery skill they lack>",
  "cold_email_draft": "<US-style short email: first line 'Subject: ...', then blank line, then exactly 3 sentences: (1) name the pain, (2) US-client + 0-to-1 trust signal, (3) GitHub CTA ({GITHUB_CTA}) + polite ask for 15-min async note or short video>"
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
        "User-Agent": USER_AGENT,
    }
    try:
        data = http_post_json(url, payload, headers)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {exc.code}: {body[:400]}") from exc

    parsed = extract_json_object(data["choices"][0]["message"]["content"])
    score = max(1, min(10, int(parsed.get("score") or 0)))
    return ScoredJob(
        post=post,
        score=score,
        engagement_mode=normalize_engagement_mode(str(parsed.get("engagement_mode") or ""), post.text),
        contact_info=str(parsed.get("contact_info") or "").strip(),
        cn_insight=normalize_cn_insight(str(parsed.get("cn_insight") or "")),
        cold_email_draft=normalize_cold_email(str(parsed.get("cold_email_draft") or "")),
    )


def heuristic_score(post: JobPost) -> ScoredJob:
    """Offline fallback — boost-ranked only; never claims LLM insight."""
    base = 5 + min(4, post.boost_score // 2)
    emails = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", post.text, flags=re.I)
    urls = re.findall(r"https?://[^\s)>\"]+", post.text)
    contact = emails[0] if emails else (post.meta.get("apply_url") or (urls[0] if urls else post.url))
    mode = normalize_engagement_mode("", post.text)
    company = post.author or post.title.split("|")[0][:40]
    return ScoredJob(
        post=post,
        score=base,
        engagement_mode=mode,
        contact_info=contact,
        cn_insight=(
            f"{company} 在招远程工程相关角色，业务与岗位细节需人工核对。"
            f"当前缺口更像交付/救火型工程能力，而非再堆一份标准 JD。"
        ),
        cold_email_draft=(
            f"Subject: {post.title[:70]}\n\n"
            f"I saw your {post.source} post and the bottleneck looks like shipping a 0-to-1 systems cut under real constraints. "
            f"I've spent 15+ years delivering complex systems for US clients in English/async norms. "
            f"Happy to share a 15-minute async note or short video — GitHub: {GITHUB_CTA}."
        ),
    )


# --- Digest -------------------------------------------------------------------


def render_digest(
    story: dict[str, Any],
    scored: list[ScoredJob],
    kept_count: int,
    dropped_count: int,
    mode: str,
    source_counts: dict[str, int],
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sources_line = ", ".join(f"{k}={v}" for k, v in sorted(source_counts.items()))
    story_title = story.get("title") or "multi-source"
    story_id = story.get("objectID")
    source_md = story_title
    if story_id:
        source_md = f"[{story_title}]({HN_ITEM_URL.format(story_id)}) + WWR + RemoteOK"
    lines = [
        f"# AsyncScout Digest — {now}",
        "",
        f"**Mission:** ~15 min morning review for $2k–$5k/mo PT / Contract / Async remote USD.",
        f"**HN thread:** {source_md}",
        f"**Ingested (pre-filter counts):** {sources_line}",
        f"**Mode:** {mode}",
        f"**Pipeline:** {kept_count} passed hard filter · {dropped_count} dropped · "
        f"{len(scored)} kept after score ≥{KEEP_SCORE}",
        "",
        "## Operating rules",
        "",
        "Source over volume. Hard geo/sync blacklist before LLM. Cold outreach over ATS.",
        "",
    ]
    if not scored:
        lines += [f"_No posts scored ≥{KEEP_SCORE} this run._", ""]
        return "\n".join(lines)

    for i, item in enumerate(scored, 1):
        tags = ", ".join(item.post.boost_tags) or "none"
        lines += [
            f"## {i}. Score {item.score}/10 — [{item.post.source}] {item.post.title[:100]}",
            "",
            f"- **Link:** {item.post.url}",
            f"- **Engagement mode:** {item.engagement_mode}",
            f"- **Contact:** {item.contact_info}",
            f"- **Boost tags:** {tags}",
            f"- **中文洞察:** {item.cn_insight}",
            "",
            "### Cold email draft",
            "",
            "```",
            item.cold_email_draft,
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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AsyncScout Step 1 — remote USD opportunity digester")
    p.add_argument("--limit", type=int, default=30, help="Max posts through LLM after hard filter (default 30)")
    p.add_argument("--out", type=Path, default=None, help="Output Markdown path (default digests/digest_YYYY-MM-DD.md)")
    p.add_argument("--heuristic", action="store_true", help="Skip LLM; emit boost-ranked heuristic digest")
    p.add_argument("--filter-report", action="store_true", help="Print hard-filter stats and exit")
    p.add_argument("--model", default=None, help="Chat model (default ASYNCSCOUT_MODEL or gpt-4o-mini)")
    p.add_argument("--keep-below", action="store_true", help=f"Include scores <{KEEP_SCORE} in digest (debug)")
    p.add_argument(
        "--sources",
        default="hn,wwr,remoteok",
        help="Comma list: hn,wwr,remoteok (default all three)",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    for s in sources:
        if s not in {"hn", "wwr", "remoteok"}:
            print(f"Unknown source: {s}", file=sys.stderr)
            return 2

    print(f"Ingesting sources: {', '.join(sources)}…", file=sys.stderr)
    story, kept, dropped = ingest_and_filter(sources=sources)
    source_counts: dict[str, int] = {}
    for post in kept + dropped:
        source_counts[post.source] = source_counts.get(post.source, 0) + 1

    print(
        f"After hard filter: {len(kept)} kept / {len(dropped)} dropped "
        f"(raw by source: {source_counts})",
        file=sys.stderr,
    )
    if story.get("objectID"):
        print(f"HN thread: {story.get('title')} ({story.get('objectID')})", file=sys.stderr)

    if args.filter_report:
        tag_hist: dict[str, int] = {}
        for post in kept:
            for t in post.boost_tags or ["(none)"]:
                tag_hist[t] = tag_hist.get(t, 0) + 1
        reasons: dict[str, int] = {}
        for post in dropped:
            key = (post.drop_reason or "unknown").split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
        by_source_kept = {}
        for post in kept:
            by_source_kept[post.source] = by_source_kept.get(post.source, 0) + 1
        print(
            json.dumps(
                {
                    "kept": len(kept),
                    "dropped": len(dropped),
                    "kept_by_source": by_source_kept,
                    "raw_by_source": source_counts,
                    "boost_tags": tag_hist,
                    "drop_reasons": reasons,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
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
                "Set a key for real LLM scoring.",
                file=sys.stderr,
            )
        mode = "heuristic"
        for post in candidates:
            scored.append(heuristic_score(post))
    else:
        mode = f"llm:{model}"
        for i, post in enumerate(candidates, 1):
            print(f"[{i}/{len(candidates)}] scoring {post.source}:{post.object_id}…", file=sys.stderr)
            try:
                scored.append(llm_score_post(post, api_key=api_key, model=model, base_url=base_url))
            except Exception as exc:  # noqa: BLE001
                print(f"  LLM failed: {exc}", file=sys.stderr)

    scored.sort(key=lambda s: (-s.score, -s.post.boost_score))
    if not args.keep_below:
        scored = [s for s in scored if s.score >= KEEP_SCORE]

    out = args.out
    if out is None:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out = Path("digests") / f"digest_{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    digest = render_digest(
        story,
        scored,
        kept_count=len(kept),
        dropped_count=len(dropped),
        mode=mode,
        source_counts=source_counts,
    )
    out.write_text(digest, encoding="utf-8")
    print(f"Wrote {out} ({len(scored)} opportunities)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
