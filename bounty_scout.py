#!/usr/bin/env python3
"""AsyncScout bounty digest — multi-source freelance/bounty scout → hard filter → LLM.

Sources: HN Freelancer (Algolia), Reddit (r/forhire, r/freelance_forhire, r/SideProject),
optional CUSTOM_BOUNTY_RSS. Stdlib only. OpenAI-compatible chat API for structured scoring.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from seen_items import drop_repeats, load_seen, remember, save_seen, today_blocks

ALGOLIA_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={}"
REDDIT_SUBS = ("forhire", "freelance_forhire", "SideProject")
# Realistic browser UA helps residential/local Reddit .json; datacenter IPs often still 403.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
REDDIT_JSON_HOSTS = (
    "https://www.reddit.com",
    "https://old.reddit.com",
)
REDDIT_SUB_SLEEP_SEC = 1.5
# OAuth-free public mirror used when reddit.com returns 403 (common on cloud/datacenter egress).
REDDIT_MIRROR_SEARCH = "https://arctic-shift.photon-reddit.com/api/posts/search"
HN_CLIENT_HEADER = re.compile(
    r"^\s*(?:\*\*|__)?\s*(?:"
    r"seeking\s+freelancer|seeking\s+freelancers|seeking\s+dev(?:eloper)?s?|"
    r"seeking\s+contractor|looking\s+to\s+hire|looking\s+for\s+(?:a\s+)?"
    r"(?:freelancer|developer|engineer|contractor)|\[hiring\])\b",
    re.I,
)
HN_SEEKER_HEADER = re.compile(
    r"^\s*(?:\*\*|__)?\s*(?:seeking\s+work|available\s+for\s+hire|\[for\s*hire\]|\[hire\s*me\])\b",
    re.I,
)
HN_CLIENT_BODY = re.compile(
    r"(?:"
    r"seeking\s+freelancer|seeking\s+freelancers|seeking\s+dev(?:eloper)?s?|"
    r"looking\s+to\s+hire|looking\s+for\s+(?:a\s+)?(?:freelancer|developer|engineer|contractor)|"
    r"\[hiring\]|need(?:s)?\s+(?:a\s+)?(?:freelancer|developer|engineer|dev)\b|"
    r"hire\s+(?:a\s+)?(?:freelancer|developer|engineer|dev)\b"
    r")",
    re.I,
)
HN_SEEKER_BODY = re.compile(
    r"seeking\s+work|available\s+for\s+hire|\[for\s*hire\]|\[hire\s*me\]",
    re.I,
)
# r/SideProject is mostly show-HN noise — require an explicit hire/bounty/pay signal.
# Avoid bare "hiring" so phrases like "No hiring" / "not hiring" do not pass.
SIDEPROJECT_HIRE_SIGNAL = re.compile(
    r"(?:"
    r"\[hiring\]|"
    r"\b(?:we(?:'re| are)?\s+)?hiring\s+(?:a|an|for|someone)\b|"
    r"\bbounty\b|\bbudget\b|\bpaid\b|\bpay(?:s|ing|ment)?\b|"
    r"will\s+pay|\bfixed[\s-]?price|\bmilestone\b|"
    r"looking\s+for\s+(?:a\s+)?(?:dev|developer|engineer|freelancer|contractor|someone)|"
    r"seeking\s+(?:a\s+)?(?:dev|developer|engineer|freelancer|contractor)|"
    r"need(?:s)?\s+(?:a\s+)?(?:dev|developer|engineer|freelancer|contractor)|"
    r"\$\s*\d"
    r")",
    re.I,
)
DEPOSIT_CONTEXT = re.compile(
    r"(?:deposit|down[\s-]?payment|retainer|up[\s-]?front|upfront)",
    re.I,
)
TOTAL_CONTEXT = re.compile(
    r"(?:budget|total|overall|project|milestones?|fixed[\s-]?(?:price|fee|rate)|cap|ceiling)",
    re.I,
)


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
SOFT_SCORE_CAP = 6  # demotions must not reach morning-send threshold
GITHUB_CTA = os.environ.get("ASYNCSCOUT_GITHUB", "https://github.com/miguoliang")
SHANGHAI = ZoneInfo("Asia/Shanghai")
FRESHNESS_DAYS = 14
MIN_BUDGET_TOTAL = 1000
MIN_HOURLY = 40

CANDIDATE_PROFILE = (
    "China-based (UTC+8) senior full-stack / AI engineer hunting $1,000–$5,000+ "
    "0-to-1 delivery bounties (AI Agent/workflows, full-stack Web/SaaS MVP, "
    "scraping/data pipelines). Prefer 1–4 week fixed-price or milestone gigs. "
    "Unfair advantage: 15+ years shipping complex systems; prior US-client delivery; "
    "fluent English/async norms; actively building AI Agent skills. "
    "Morning review budget ~15 minutes."
)

# Seekers / "for hire" supply posts — keep hiring/client demand only.
SEEKER_DROP = [
    r"\[for\s*hire\]",
    r"\[hire\s*me\]",
    r"\bseeking\s+work\b",
    r"\bavailable\s+for\s+hire\b",
    r"\blooking\s+for\s+work\b",
    r"\blooking\s+for\s+(?:a\s+)?(?:gigs?|clients?|projects?)\b",
    r"\bi(?:'m| am) (?:a |an )?(?:available|freelance|freelancer)\b.{0,40}\bhire\b",
    r"\bhire me\b",
    r"\bopen (?:to|for) (?:work|contracts?|gigs?)\b",
]

# Hard drop: geo lock / compliance / on-site / equity-only traps.
GEO_COMPLIANCE_DROP = [
    r"\bus[\s-]?only\b",
    r"\bunited states only\b",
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
    r"\bonsite only\b",
    r"\bon[\s-]?site only\b",
    r"\bin[\s-]?office only\b",
    r"\bno remote\b",
    r"\bnot remote\b",
    r"\b(?:must be |requires? |need(?:s)? to be )?on[\s-]?site\b",
    r"\b(?:must be |requires? )?in[\s-]?office\b",
    r"\bw2\b",
    r"\bssn\b",
    r"\bsocial security number\b",
    r"\bequity[\s-]?only\b",
    r"\brev(?:enue)?[\s-]?share[\s-]?only\b",
    r"\bunpaid\s+trial\b",
    r"\bfree\s+trial\s+(?:period|project)\b",
]

CLOSED_DROP = [
    r"\b(?:the |this )?(?:gig|project|role|position|job|bounty|listing) is now closed\b",
    r"\b(?:gig|project|role|position|job|bounty|listing) (?:is |has been )?(?:now )?closed\b",
    r"\bno longer (?:accepting|looking|hiring)\b",
    r"\b(?:we've|we have) (?:filled|closed|hired)\b",
    r"\b(?:position|gig|project|role) (?:has been |is )?filled\b",
    r"\bhiring (?:for this )?(?:gig|project|role )?is closed\b",
    r"\bthis (?:gig|project|role) has been filled\b",
    r"\b(?:taken|filled|closed)\s*[!.]?\s*$",
]

BOOST_PATTERNS = [
    (r"\bmvp\b", 2, "mvp"),
    (r"\b0[\s-]?to[\s-]?1\b|\bzero[\s-]to[\s-]one\b|\bfrom scratch\b|\bgreen[\s-]?field\b", 3, "0-to-1"),
    (r"\bprototype\b", 2, "prototype"),
    (r"\bai\s+agents?\b|\bagentic\b|\bllm\b|\blangchain\b|\brag\b", 3, "ai-agent"),
    (r"\bworkflow\b", 2, "workflow"),
    (r"\bscrap(?:e|ing|er)\b", 2, "scraping"),
    (r"\bdata\s+pipeline\b|\betl\b", 2, "data-pipeline"),
    (r"\bfixed[\s-]price\b|\bfixed[\s-]fee\b|\bflat\s+(?:rate|fee)\b", 2, "fixed-price"),
    (r"\bmilestone\b", 2, "milestone"),
    (r"\bfull[\s-]?stack\b|\bsaas\b", 1, "fullstack-saas"),
]

CLARITY_LEVELS = ("Clear Spec", "Idea Stage")


@dataclass
class BountyPost:
    source: str  # hn_freelancer | reddit | rss
    object_id: str
    title: str
    author: str
    text: str
    created_at: str
    url: str
    boost_score: int = 0
    boost_tags: list[str] = field(default_factory=list)
    demote_tags: list[str] = field(default_factory=list)
    score_cap: int | None = None
    drop_reason: str | None = None
    meta: dict[str, str] = field(default_factory=dict)


@dataclass
class ScoredBounty:
    post: BountyPost
    score: int
    estimated_budget: str
    clarity_level: str
    contact_info: str
    cn_insight: str
    proposal_draft: str


def default_http_headers(*, json_accept: bool = False) -> dict[str, str]:
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "application/json" if json_accept else "*/*",
        "Connection": "close",
    }
    return hdrs


def http_get_bytes(url: str, timeout: float = 45.0, headers: dict[str, str] | None = None) -> bytes:
    hdrs = default_http_headers(json_accept=url.rstrip("/").endswith(".json") or "raw_json=" in url)
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_json(url: str, timeout: float = 45.0, headers: dict[str, str] | None = None) -> Any:
    return json.loads(http_get_bytes(url, timeout=timeout, headers=headers).decode("utf-8"))


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 90.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_reddit_block(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError) and exc.code in {401, 403, 429, 503}:
        return True
    msg = str(exc).lower()
    return "blocked" in msg or "forbidden" in msg


def strip_html(raw: str) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def today_shanghai(now: datetime | None = None) -> date:
    when = now or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(SHANGHAI).date()


def parse_created_at(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        try:
            return datetime.fromtimestamp(int(raw), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(value).astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


def has_closed_signal(text: str) -> bool:
    low = text.lower()
    return any(re.search(pat, low, re.I) for pat in CLOSED_DROP)


def is_seeker_post(title: str, text: str) -> bool:
    blob = f"{title}\n{text}".lower()
    # Explicit hiring / looking-for-dev signals win over generic "available".
    hiring = bool(
        re.search(
            r"\[hiring\]|\b(?:looking|seeking)\s+for\s+(?:a\s+)?(?:dev|developer|engineer|freelancer|"
            r"contractor|full[\s-]?stack|someone)\b|\b(?:need|needs|wanted)\s+(?:a\s+)?(?:dev|developer|"
            r"engineer|freelancer)\b|\bhiring\b",
            blob,
            re.I,
        )
    )
    if hiring and not re.search(r"\[for\s*hire\]|\[hire\s*me\]", blob, re.I):
        return False
    return any(re.search(pat, blob, re.I) for pat in SEEKER_DROP)


def _money_value(num: str, k_suffix: str | None) -> float:
    val = float(num)
    if k_suffix:
        val *= 1000
    return val


def _nearest_context_dist(
    text: str,
    span: tuple[int, int],
    pattern: re.Pattern[str],
    window: int = 56,
) -> int | None:
    a = max(0, span[0] - window)
    b = min(len(text), span[1] + window)
    chunk = text[a:b]
    best: int | None = None
    for match in pattern.finditer(chunk):
        abs_start = a + match.start()
        abs_end = a + match.end()
        if abs_end < span[0]:
            dist = span[0] - abs_end
        elif abs_start > span[1]:
            dist = abs_start - span[1]
        else:
            dist = 0
        best = dist if best is None else min(best, dist)
    return best


def _amount_label(text: str, span: tuple[int, int]) -> str:
    """Classify a $amount as deposit / preferred total / other using closest cue."""
    dep = _nearest_context_dist(text, span, DEPOSIT_CONTEXT)
    tot = _nearest_context_dist(text, span, TOTAL_CONTEXT)
    if dep is not None and (tot is None or dep < tot):
        return "deposit"
    if tot is not None:
        return "total"
    return "other"


def _duration_multiplier(text: str, span: tuple[int, int], *, per: str) -> float | None:
    """Find weeks/months near a period rate; return how many period units the gig covers."""
    a = max(0, span[0] - 70)
    b = min(len(text), span[1] + 70)
    window = text[a:b]
    if per == "week":
        match = re.search(r"(?:for|over|across|×|x)?\s*~?\s*(\d+)\s*(?:[-–]\s*\d+\s*)?weeks?\b", window, re.I)
        if match:
            return float(match.group(1))
        match = re.search(r"(?:for|over)?\s*~?\s*(\d+)\s*(?:[-–]\s*\d+\s*)?months?\b", window, re.I)
        if match:
            return float(match.group(1)) * 4.0
    if per == "month":
        match = re.search(r"(?:for|over|across|×|x)?\s*~?\s*(\d+)\s*(?:[-–]\s*\d+\s*)?months?\b", window, re.I)
        if match:
            return float(match.group(1))
        match = re.search(r"(?:for|over)?\s*~?\s*(\d+)\s*(?:[-–]\s*\d+\s*)?weeks?\b", window, re.I)
        if match:
            return max(1.0, float(match.group(1)) / 4.0)
    return None


def extract_budget_signals(text: str) -> tuple[float | None, float | None]:
    """Return (total_budget_usd, hourly_usd) best-effort from free text.

    Prefer labeled totals / milestone caps and weekly×duration projections.
    Do not treat deposits or bare weekly rates as the project total used for hard drops.
    """
    low = text.lower().replace(",", "")
    hourly: float | None = None
    hourly_spans: list[tuple[int, int]] = []
    preferred_totals: list[float] = []
    other_totals: list[float] = []
    deposits: list[float] = []
    period_projections: list[float] = []
    skip_spans: list[tuple[int, int]] = []

    for match in re.finditer(
        r"\$\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?\s*(?:[-–/to]\s*\$?\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?)?\s*"
        r"(?:/\s*hr|/hr|/hour|per\s*hour|an\s*hour|hourly)",
        low,
        re.I,
    ):
        lo = _money_value(match.group(1), match.group(2))
        hi = _money_value(match.group(3), match.group(4)) if match.group(3) else lo
        hourly = hi if hourly is None else max(hourly, hi)
        hourly_spans.append(match.span())
        skip_spans.append(match.span())

    def overlaps(span: tuple[int, int], pools: list[tuple[int, int]]) -> bool:
        a, b = span
        return any(a < hb and b > ha for ha, hb in pools)

    # Weekly / monthly rates → project only when duration is present.
    for match in re.finditer(
        r"\$\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?\s*(?:[-–/to]\s*\$?\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?)?\s*"
        r"(?:/\s*week|/week|per\s*week|a\s*week|weekly)",
        low,
        re.I,
    ):
        lo = _money_value(match.group(1), match.group(2))
        hi = _money_value(match.group(3), match.group(4)) if match.group(3) else lo
        rate = max(lo, hi)
        skip_spans.append(match.span())
        mult = _duration_multiplier(low, match.span(), per="week")
        if mult is not None:
            period_projections.append(rate * mult)

    for match in re.finditer(
        r"\$\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?\s*(?:[-–/to]\s*\$?\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?)?\s*"
        r"(?:/\s*mo|/month|per\s*month|a\s*month|monthly)",
        low,
        re.I,
    ):
        lo = _money_value(match.group(1), match.group(2))
        hi = _money_value(match.group(3), match.group(4)) if match.group(3) else lo
        rate = max(lo, hi)
        skip_spans.append(match.span())
        mult = _duration_multiplier(low, match.span(), per="month")
        if mult is not None:
            period_projections.append(rate * mult)

    for match in re.finditer(
        r"\$\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?(?:\s*[-–to]\s*\$?\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?)?"
        r"(?!\s*(?:/\s*hr|/hr|/hour|per\s*hour|an\s*hour|hourly|/\s*week|/week|per\s*week|a\s*week|weekly|"
        r"/\s*mo|/month|per\s*month|a\s*month|monthly))",
        low,
        re.I,
    ):
        if overlaps(match.span(), skip_spans) or overlaps(match.span(), hourly_spans):
            continue
        lo = _money_value(match.group(1), match.group(2))
        hi = _money_value(match.group(3), match.group(4)) if match.group(3) else lo
        candidate = max(lo, hi)
        if candidate < 50 and (preferred_totals or other_totals or period_projections):
            continue
        label = _amount_label(low, match.span())
        if label == "deposit":
            deposits.append(candidate)
            continue
        if label == "total":
            preferred_totals.append(candidate)
        else:
            other_totals.append(candidate)

    # "budget is 800" / "budget: 1500 USD" without $
    for match in re.finditer(
        r"\bbudget(?:\s+is|\s*[:=])?\s*\$?\s*(\d+(?:\.\d+)?)(?!\d)\s*(k\b)?(?:\s*(?:usd|dollars?))?\b",
        low,
        re.I,
    ):
        val = _money_value(match.group(1), match.group(2))
        preferred_totals.append(val)

    candidates = preferred_totals + period_projections
    if not candidates:
        # Bare dollar amounts OK; deposits alone are NOT treated as project totals
        # (avoids false-killing "$500 deposit … overall $3k" when total parse misses).
        candidates = other_totals
    total = max(candidates) if candidates else None
    return total, hourly


def hard_filter_bounty(
    title: str,
    text: str,
    *,
    created_at: str = "",
    today: date | None = None,
    meta: dict[str, str] | None = None,
) -> tuple[bool, str | None]:
    """Return (keep, drop_reason). True means pass to LLM stage.

    Freshness uses the post/comment ``created_at`` only — never the parent HN story age —
    so end-of-month Freelancer comments on a month-start thread still pass within 14d.
    """
    today = today or today_shanghai()
    meta = meta or {}
    blob = f"{title}\n{text}"
    low = blob.lower()

    if is_seeker_post(title, text):
        return False, "role:seeker-for-hire"

    if str(meta.get("subreddit") or "").lower() == "sideproject" and not SIDEPROJECT_HIRE_SIGNAL.search(blob):
        return False, "role:sideproject-no-hire-signal"

    for pat in GEO_COMPLIANCE_DROP:
        if re.search(pat, low, re.I):
            return False, f"geo-compliance:{pat}"

    if has_closed_signal(blob):
        return False, "closed:filled-or-closed-signal"

    total, hourly = extract_budget_signals(blob)
    if total is not None and total < MIN_BUDGET_TOTAL:
        return False, f"budget:total-below-{MIN_BUDGET_TOTAL}:{total:g}"
    if hourly is not None and hourly < MIN_HOURLY:
        return False, f"budget:hourly-below-{MIN_HOURLY}:{hourly:g}"

    # Comment/post timestamp only (HN monthly story age must not drive staleness).
    created = parse_created_at(created_at)
    if created is not None:
        age_days = (today - created.astimezone(SHANGHAI).date()).days
        if age_days > FRESHNESS_DAYS:
            return False, f"stale:older-than-{FRESHNESS_DAYS}d:{age_days}d"

    return True, None


def soft_demote_bounty(text: str) -> tuple[int | None, list[str]]:
    """Cap CSS polish / WP-Shopify installs / unlabeled data-entry grunt."""
    low = text.lower()
    cap: int | None = None
    tags: list[str] = []

    def tighten(new_cap: int, tag: str) -> None:
        nonlocal cap
        cap = new_cap if cap is None else min(cap, new_cap)
        if tag not in tags:
            tags.append(tag)

    if re.search(
        r"\b(?:css\s+only|pure\s+css|front[\s-]?end\s+polish|ui\s+polish|pixel[\s-]?perfect|"
        r"style(?:sheet)?\s+tweak|cosmetic\s+(?:fix|tweaks?))\b",
        low,
    ) and not re.search(r"\b(?:full[\s-]?stack|backend|api|mvp|0[\s-]?to[\s-]?1|ai\s+agent)\b", low):
        tighten(SOFT_SCORE_CAP, "css-front-polish")

    if re.search(
        r"\b(?:wordpress|wp[\s-]?theme|shopify\s+theme|shopify\s+template|"
        r"elementor|wix|squarespace)\b",
        low,
    ) and re.search(r"\b(?:install|theme|template|plugin|setup|configure)\b", low):
        if not re.search(r"\b(?:custom\s+app|saas|api|automation|ai\s+agent|from\s+scratch)\b", low):
            tighten(SOFT_SCORE_CAP, "wp-shopify-template")

    if re.search(
        r"\b(?:data[\s-]?entry|copy[\s-]?paste|manual\s+label(?:l?ing)?|"
        r"unlabeled\s+data|spreadsheet\s+cleanup)\b",
        low,
    ) and not re.search(r"\b(?:pipeline|etl|scrap(?:e|ing)|automation|ml|ai)\b", low):
        tighten(SOFT_SCORE_CAP, "data-entry-grunt")

    return cap, tags


def boost_signals(text: str) -> tuple[int, list[str]]:
    low = text.lower()
    score = 0
    tags: list[str] = []
    for pat, pts, tag in BOOST_PATTERNS:
        if re.search(pat, low, re.I):
            score += pts
            if tag not in tags:
                tags.append(tag)
    return score, tags


def apply_score_cap(score: int, cap: int | None) -> int:
    if cap is None:
        return score
    return max(1, min(score, cap))


# --- Ingestion -----------------------------------------------------------------


def find_latest_freelancer_thread() -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "query": "Freelancer Seeking freelancer",
            "tags": "story,ask_hn",
            "hitsPerPage": "30",
        }
    )
    data = http_get_json(f"{ALGOLIA_SEARCH}?{params}")
    for hit in data.get("hits", []):
        title = hit.get("title") or ""
        low = title.lower()
        if "who wants to be hired" in low or "who is hiring" in low:
            continue
        if re.search(r"freelancer\?", low) or re.search(r"seeking\s+freelancer", low):
            return hit
    # Fallback: monthly Freelancer? threads often titled "Ask HN: Freelancer? ..."
    params2 = urllib.parse.urlencode({"query": "Ask HN: Freelancer?", "tags": "story", "hitsPerPage": "20"})
    data2 = http_get_json(f"{ALGOLIA_SEARCH}?{params2}")
    for hit in data2.get("hits", []):
        title = (hit.get("title") or "").lower()
        if "freelancer?" in title and "who wants to be hired" not in title:
            return hit
    raise RuntimeError("No Ask HN Freelancer? / Seeking freelancer? story found via Algolia")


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


def is_top_level_post(hit: dict[str, Any], story_id: str) -> bool:
    parent = hit.get("parent_id")
    try:
        return int(parent) == int(story_id)
    except (TypeError, ValueError):
        return False


def find_top_level_comment_id(
    hit: dict[str, Any],
    story_id: str,
    by_id: dict[str, dict[str, Any]],
) -> str | None:
    cur: dict[str, Any] | None = hit
    for _ in range(32):
        if cur is None:
            return None
        parent = cur.get("parent_id")
        try:
            if int(parent) == int(story_id):
                return str(cur.get("objectID"))
        except (TypeError, ValueError):
            return None
        cur = by_id.get(str(parent))
    return None


def closed_top_level_ids(hits: list[dict[str, Any]], story_id: str) -> set[str]:
    by_id = {str(h.get("objectID")): h for h in hits if h.get("objectID") is not None}
    closed: set[str] = set()
    for hit in hits:
        text = strip_html(hit.get("comment_text") or "")
        if not has_closed_signal(text):
            continue
        top_id = find_top_level_comment_id(hit, story_id, by_id)
        if top_id:
            closed.add(top_id)
    return closed


def is_hn_client_post(text: str) -> bool:
    """HN Freelancer threads mix SEEKING WORK and SEEKING FREELANCER — keep client side.

    Prefer the leading monthly-thread header. Do not treat generic seeker bios that
    merely mention project/MVP/budget as client demand.
    """
    cleaned = strip_html(text or "").strip()
    if not cleaned:
        return False
    first_line = cleaned.split("\n", 1)[0].strip()
    if HN_CLIENT_HEADER.search(first_line) or HN_CLIENT_HEADER.search(cleaned):
        # Client header wins unless a seeker header appears earlier on the same line/body.
        client_at = HN_CLIENT_HEADER.search(cleaned)
        seeker_at = HN_SEEKER_HEADER.search(cleaned) or HN_SEEKER_BODY.search(cleaned)
        if client_at and seeker_at and seeker_at.start() < client_at.start():
            return False
        return True
    if HN_SEEKER_HEADER.search(first_line) or HN_SEEKER_HEADER.search(cleaned):
        return False
    if HN_SEEKER_BODY.search(cleaned):
        client_at = HN_CLIENT_BODY.search(cleaned)
        seeker_at = HN_SEEKER_BODY.search(cleaned)
        if client_at and seeker_at and client_at.start() < seeker_at.start():
            return True
        return False
    # No explicit header: keep only clear hire/client phrasing (not bare "project").
    return bool(HN_CLIENT_BODY.search(cleaned))


def _hn_posts_from_thread(story: dict[str, Any]) -> list[BountyPost]:
    story_id = str(story["objectID"])
    hits = fetch_thread_comments(story_id)
    closed_ids = closed_top_level_ids(hits, story_id)
    posts: list[BountyPost] = []
    for hit in hits:
        if not is_top_level_post(hit, story_id):
            continue
        text = strip_html(hit.get("comment_text") or "")
        if len(text) < 80:
            continue
        if not is_hn_client_post(text):
            continue
        first = text.split("\n", 1)[0][:140]
        oid = str(hit.get("objectID"))
        # Freshness must key off comment created_at — keep story age only as metadata.
        comment_created = str(hit.get("created_at") or "")
        meta = {
            "story_id": story_id,
            "story_title": str(story.get("title") or ""),
            "story_created_at": str(story.get("created_at") or ""),
        }
        if oid in closed_ids:
            meta["thread_closed"] = "1"
        posts.append(
            BountyPost(
                source="hn_freelancer",
                object_id=oid,
                title=first,
                author=str(hit.get("author") or ""),
                text=text,
                created_at=comment_created,
                url=HN_ITEM_URL.format(hit.get("objectID")),
                meta=meta,
            )
        )
    return posts


def find_recent_freelancer_threads(limit: int = 4) -> list[dict[str, Any]]:
    """Return newest Ask HN Freelancer? stories (latest first)."""
    params = urllib.parse.urlencode(
        {
            "query": "Freelancer Seeking freelancer",
            "tags": "story,ask_hn",
            "hitsPerPage": "30",
        }
    )
    data = http_get_json(f"{ALGOLIA_SEARCH}?{params}")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in data.get("hits", []):
        title = hit.get("title") or ""
        low = title.lower()
        if "who wants to be hired" in low or "who is hiring" in low:
            continue
        if not (re.search(r"freelancer\?", low) or re.search(r"seeking\s+freelancer", low)):
            continue
        oid = str(hit.get("objectID") or "")
        if not oid or oid in seen:
            continue
        seen.add(oid)
        out.append(hit)
        if len(out) >= limit:
            break
    if out:
        return out
    return [find_latest_freelancer_thread()]


def ingest_hn_freelancer() -> tuple[dict[str, Any], list[BountyPost]]:
    """Ingest client posts from the latest Freelancer thread plus a few prior months.

    Recent months are often seeker-heavy; scanning a short window still respects the
    14-day hard-filter freshness cut while catching sparse SEEKING FREELANCER posts.
    """
    threads = find_recent_freelancer_threads(limit=4)
    story = threads[0]
    posts: list[BountyPost] = []
    seen: set[str] = set()
    for thread in threads:
        for post in _hn_posts_from_thread(thread):
            if post.object_id in seen:
                continue
            seen.add(post.object_id)
            posts.append(post)
    return story, posts


def _reddit_created_at(created: Any) -> str:
    if created is None:
        return ""
    try:
        return datetime.fromtimestamp(float(created), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return str(created)


def _reddit_posts_from_listing_rows(rows: list[dict[str, Any]], subreddit: str) -> list[BountyPost]:
    posts: list[BountyPost] = []
    for row in rows:
        if row.get("stickied"):
            continue
        title = str(row.get("title") or "")
        body = strip_html(str(row.get("selftext") or ""))
        text = f"{title}\n\n{body}".strip()
        created_at = _reddit_created_at(row.get("created_utc"))
        permalink = str(row.get("permalink") or "")
        link = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else str(row.get("url") or "")
        posts.append(
            BountyPost(
                source="reddit",
                object_id=str(row.get("id") or link or title),
                title=title or f"r/{subreddit} post",
                author=str(row.get("author") or "reddit"),
                text=text,
                created_at=created_at,
                url=link,
                meta={"subreddit": subreddit},
            )
        )
    return posts


def _ingest_reddit_official(subreddit: str, limit: int) -> list[BountyPost]:
    last_exc: Exception | None = None
    for host in REDDIT_JSON_HOSTS:
        url = f"{host}/r/{subreddit}/new.json?limit={limit}&raw_json=1"
        try:
            data = http_get_json(
                url,
                headers={
                    **default_http_headers(json_accept=True),
                    "Accept": "application/json, text/plain, */*",
                },
            )
            children = (((data or {}).get("data") or {}).get("children")) or []
            rows = [child.get("data") or {} for child in children if isinstance(child, dict)]
            return _reddit_posts_from_listing_rows(rows, subreddit)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_reddit_block(exc):
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return []


def _ingest_reddit_mirror(subreddit: str, limit: int) -> list[BountyPost]:
    """OAuth-free arctic-shift mirror — used when reddit.com blocks datacenter egress."""
    now = int(datetime.now(timezone.utc).timestamp())
    after = now - FRESHNESS_DAYS * 86400
    params = urllib.parse.urlencode(
        {
            "subreddit": subreddit,
            "limit": str(min(max(limit, 1), 100)),
            "after": str(after),
            "before": str(now),
            "sort": "desc",
        }
    )
    url = f"{REDDIT_MIRROR_SEARCH}?{params}"
    headers = default_http_headers(json_accept=True)
    data: Any = None
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            data = http_get_json(url, headers=headers)
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            # arctic-shift returns 422 Timeout when hammered; back off and retry.
            if isinstance(exc, urllib.error.HTTPError) and exc.code in {422, 429, 503}:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    if data is None:
        assert last_exc is not None
        raise last_exc
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        rows = []
    posts = _reddit_posts_from_listing_rows([r for r in rows if isinstance(r, dict)], subreddit)
    for post in posts:
        post.meta["reddit_via"] = "arctic-shift"
    return posts


def ingest_reddit(subreddit: str, limit: int = 50) -> list[BountyPost]:
    """Fetch r/<sub>/new.json; fall back to arctic-shift if Reddit returns 403/Blocked."""
    try:
        return _ingest_reddit_official(subreddit, limit)
    except Exception as exc:  # noqa: BLE001
        if not _is_reddit_block(exc):
            raise
        print(
            f"Reddit r/{subreddit}: official .json blocked ({exc}); trying arctic-shift mirror…",
            file=sys.stderr,
        )
        return _ingest_reddit_mirror(subreddit, limit)


def _rss_text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    if el.text:
        return el.text.strip()
    # Atom often nests text in child nodes.
    parts = [t.strip() for t in el.itertext() if t and t.strip()]
    return " ".join(parts)


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def ingest_custom_rss(feed_url: str, limit: int = 40) -> list[BountyPost]:
    raw = http_get_bytes(feed_url)
    root = ET.fromstring(raw)
    posts: list[BountyPost] = []

    # RSS 2.0
    channel = None
    for el in root.iter():
        if _local(el.tag) == "channel":
            channel = el
            break
    if channel is not None:
        items = [c for c in list(channel) if _local(c.tag) == "item"]
        for item in items[:limit]:
            title = desc = link = pub = ""
            for child in list(item):
                name = _local(child.tag)
                if name == "title":
                    title = _rss_text(child)
                elif name == "description":
                    desc = strip_html(_rss_text(child))
                elif name == "link":
                    link = _rss_text(child)
                elif name == "pubDate":
                    pub = _rss_text(child)
            created = ""
            if pub:
                try:
                    created = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
                except (TypeError, ValueError, IndexError):
                    created = pub
            text = f"{title}\n\n{desc}".strip()
            posts.append(
                BountyPost(
                    source="rss",
                    object_id=link or title,
                    title=title or "RSS bounty",
                    author="rss",
                    text=text,
                    created_at=created,
                    url=link,
                    meta={"feed": feed_url},
                )
            )
        return posts

    # Atom
    entries = [el for el in root.iter() if _local(el.tag) == "entry"]
    for entry in entries[:limit]:
        title = summary = link = updated = ""
        for child in list(entry):
            name = _local(child.tag)
            if name == "title":
                title = _rss_text(child)
            elif name in {"summary", "content"}:
                summary = strip_html(_rss_text(child))
            elif name == "link":
                href = child.attrib.get("href") or _rss_text(child)
                if href and (not link or child.attrib.get("rel") == "alternate"):
                    link = href
            elif name in {"updated", "published"}:
                updated = _rss_text(child)
        text = f"{title}\n\n{summary}".strip()
        posts.append(
            BountyPost(
                source="rss",
                object_id=link or title,
                title=title or "Atom bounty",
                author="rss",
                text=text,
                created_at=updated,
                url=link,
                meta={"feed": feed_url},
            )
        )
    return posts


def ingest_and_filter(
    *,
    sources: list[str],
    limit: int | None = None,
) -> tuple[dict[str, Any], list[BountyPost], list[BountyPost]]:
    story: dict[str, Any] = {"title": "(multi-source bounty)", "objectID": ""}
    raw_posts: list[BountyPost] = []

    if "hn" in sources or "hn_freelancer" in sources:
        try:
            story, hn_posts = ingest_hn_freelancer()
            raw_posts.extend(hn_posts)
        except Exception as exc:  # noqa: BLE001
            print(f"HN Freelancer ingest failed: {exc}", file=sys.stderr)

    if "reddit" in sources:
        for i, sub in enumerate(REDDIT_SUBS):
            if i:
                time.sleep(REDDIT_SUB_SLEEP_SEC)
            try:
                raw_posts.extend(ingest_reddit(sub))
            except urllib.error.HTTPError as exc:
                # Per-subreddit 403/429 must not abort HN / other Reddit subs.
                print(f"Reddit r/{sub} HTTP {exc.code}: {exc.reason}; continuing", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001
                print(f"Reddit r/{sub} ingest failed: {exc}", file=sys.stderr)

    if "rss" in sources:
        feed = (os.environ.get("CUSTOM_BOUNTY_RSS") or "").strip()
        if feed:
            try:
                raw_posts.extend(ingest_custom_rss(feed))
            except Exception as exc:  # noqa: BLE001
                print(f"CUSTOM_BOUNTY_RSS ingest failed: {exc}", file=sys.stderr)

    kept: list[BountyPost] = []
    dropped: list[BountyPost] = []
    today = today_shanghai()
    for post in raw_posts:
        if post.meta.get("thread_closed") == "1":
            post.drop_reason = "closed:thread-reply-filled"
            dropped.append(post)
            continue
        ok, reason = hard_filter_bounty(
            post.title,
            post.text,
            created_at=post.created_at,
            today=today,
            meta=post.meta,
        )
        if not ok:
            post.drop_reason = reason
            dropped.append(post)
            continue
        post.boost_score, post.boost_tags = boost_signals(f"{post.title}\n{post.text}")
        post.score_cap, post.demote_tags = soft_demote_bounty(f"{post.title}\n{post.text}")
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


def normalize_clarity_level(raw: str, text: str) -> str:
    cleaned = (raw or "").strip().lower()
    if "idea" in cleaned:
        return "Idea Stage"
    if "clear" in cleaned:
        return "Clear Spec"
    # Heuristic fallback
    low = text.lower()
    if re.search(r"\b(?:not sure|vague|exploring|brainstorm|idea stage|early idea)\b", low):
        return "Idea Stage"
    if re.search(r"\b(?:mvp|milestone|spec|requirements?|deliverables?|fixed[\s-]price)\b", low):
        return "Clear Spec"
    return "Idea Stage"


def normalize_cn_insight(raw: str) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    parts = [p.strip() for p in re.split(r"(?<=[。！？])", text) if p.strip()]
    if len(parts) >= 2:
        return "".join(parts[:2])
    if parts:
        return parts[0]
    return text


def normalize_proposal(raw: str, clarity: str) -> str:
    draft = (raw or "").strip()
    if "Subject:" not in draft and "subject:" not in draft:
        if clarity == "Idea Stage":
            draft = f"Subject: Paid architecture step before full build\n\n{draft}"
        else:
            draft = f"Subject: Milestone plan for your MVP\n\n{draft}"
    return draft


def llm_score_bounty(post: BountyPost, api_key: str, model: str, base_url: str) -> ScoredBounty:
    system = (
        "You are a senior bounty scout for a China-based (UTC+8) full-stack/AI engineer hunting "
        "$1,000–$5,000+ 0-to-1 delivery gigs (AI Agent/workflows, Web/SaaS MVP, scraping/pipelines), "
        "preferring 1–4 week fixed-price or milestone work. Be concrete. Reply with one JSON object "
        "only — no markdown fences. Never invent emails or contacts not present in the post. "
        "Score ≥7 ONLY for real 0-to-1 delivery value at that budget band. If no budget is stated, "
        "estimate a fair market range in estimated_budget; tiny-worth CSS/WP/data-entry work must "
        "score ≤6. clarity_level must be exactly 'Clear Spec' or 'Idea Stage'."
    )
    demote_note = ""
    if post.demote_tags:
        demote_note = (
            f"\nHeuristic demote tags already flagged: {', '.join(post.demote_tags)} "
            f"(treat as ≤{SOFT_SCORE_CAP} unless clearly wrong).\n"
        )
    user = f"""Candidate profile:
{CANDIDATE_PROFILE}

Source: {post.source} | Author: {post.author} | URL: {post.url}
Post:
---
{post.text[:6500]}
---
{demote_note}
Return exactly these JSON keys:
{{
  "score": <int 1-10>,
  "estimated_budget": "<stated budget or your market estimate, e.g. '$2.5k–$4k fixed' or '$80/hr'>",
  "clarity_level": "Clear Spec" | "Idea Stage",
  "contact_info": "<email or apply URL from the post only; empty string if none>",
  "cn_insight": "<exactly 2 plain Chinese sentences: 1) what the client needs 2) delivery risk / missing skill>",
  "proposal_draft": "<US-style short note: first line 'Subject: ...', then blank line, then 3–4 sentences. If Clear Spec: propose 2–3 milestones + GitHub CTA ({GITHUB_CTA}). If Idea Stage: propose a $400–$600 paid architecture/MVP prototype step first, then full build + GitHub CTA.>"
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
    score = apply_score_cap(score, post.score_cap)
    clarity = normalize_clarity_level(str(parsed.get("clarity_level") or ""), post.text)
    return ScoredBounty(
        post=post,
        score=score,
        estimated_budget=str(parsed.get("estimated_budget") or "").strip() or "unspecified",
        clarity_level=clarity,
        contact_info=str(parsed.get("contact_info") or "").strip(),
        cn_insight=normalize_cn_insight(str(parsed.get("cn_insight") or "")),
        proposal_draft=normalize_proposal(str(parsed.get("proposal_draft") or ""), clarity),
    )


def heuristic_score_bounty(post: BountyPost) -> ScoredBounty:
    """Offline fallback — boost-ranked only; never claims LLM insight."""
    base = 5 + min(4, max(0, post.boost_score) // 2)
    # Strong AI / 0-to-1 / MVP signals without a stated budget still deserve morning review.
    if any(t in post.boost_tags for t in ("ai-agent", "0-to-1", "mvp", "scraping", "data-pipeline")):
        base = max(base, KEEP_SCORE)
    base = apply_score_cap(base, post.score_cap)
    emails = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", post.text, flags=re.I)
    urls = re.findall(r"https?://[^\s)>\"]+", post.text)
    contact = emails[0] if emails else (urls[0] if urls else post.url)
    clarity = normalize_clarity_level("", f"{post.title}\n{post.text}")
    total, hourly = extract_budget_signals(f"{post.title}\n{post.text}")
    if total is not None:
        budget = f"${total:g} (stated)"
    elif hourly is not None:
        budget = f"${hourly:g}/hr (stated)"
    else:
        budget = "$1.5k–$4k fixed (heuristic estimate)"

    if clarity == "Clear Spec":
        proposal = (
            f"Subject: Milestone plan for {post.title[:60]}\n\n"
            f"I can ship this as a fixed-price 0-to-1 cut with clear milestones "
            f"(scope lock → core build → handoff). "
            f"I've delivered complex systems for US clients for 15+ years under English/async norms. "
            f"Happy to share a short milestone plan — GitHub: {GITHUB_CTA}."
        )
    else:
        proposal = (
            f"Subject: Paid architecture/MVP prototype step\n\n"
            f"This still looks idea-stage, so I'd start with a $400–$600 paid architecture/"
            f"MVP prototype step to lock scope before a full build. "
            f"That keeps risk low and produces a concrete quote for the full build. "
            f"Happy to outline the paid discovery cut — GitHub: {GITHUB_CTA}."
        )

    company = post.author or post.title[:40]
    return ScoredBounty(
        post=post,
        score=base,
        estimated_budget=budget,
        clarity_level=clarity,
        contact_info=contact,
        cn_insight=(
            f"{company} 在找可交付的外包/赏金型开发，细节需人工核对。"
            f"当前更缺能独立拆里程碑并落地的 0-to-1 工程能力。"
        ),
        proposal_draft=proposal,
    )


# --- Digest -------------------------------------------------------------------


def render_bounty_block(item: ScoredBounty) -> str:
    tags = ", ".join(item.post.boost_tags) or "none"
    lines = [
        f"## Score {item.score}/10 — [{item.post.source}] {item.post.title[:100]}",
        "",
        f"- **Link:** {item.post.url}",
        f"- **Estimated budget:** {item.estimated_budget}",
        f"- **Clarity:** {item.clarity_level}",
        f"- **Contact:** {item.contact_info}",
        f"- **Boost tags:** {tags}",
        f"- **中文洞察:** {item.cn_insight}",
        "",
        "### Proposal draft",
        "",
        "```",
        item.proposal_draft,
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


def render_digest(
    story: dict[str, Any],
    scored: list[ScoredBounty],
    kept_count: int,
    dropped_count: int,
    mode: str,
    source_counts: dict[str, int],
    earlier_today: list[tuple[int, str]] | None = None,
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sources_line = ", ".join(f"{k}={v}" for k, v in sorted(source_counts.items()))
    story_title = story.get("title") or "multi-source bounty"
    story_id = story.get("objectID")
    source_md = story_title
    if story_id:
        source_md = f"[{story_title}]({HN_ITEM_URL.format(story_id)}) + Reddit + optional RSS"
    lines = [
        f"# AsyncScout Bounty Digest — {now}",
        "",
        f"**Mission:** ~15 min morning review for $1k–$5k+ 0-to-1 delivery bounties "
        f"(AI Agent / Web-SaaS MVP / scraping pipelines).",
        f"**HN Freelancer thread:** {source_md}",
        f"**Ingested (pre-filter counts):** {sources_line}",
        f"**Mode:** {mode}",
        f"**Pipeline:** {kept_count} passed hard filter · {dropped_count} dropped · "
        f"{len(scored) + len(earlier_today or [])} kept after score ≥{KEEP_SCORE}",
        "",
        "## Operating rules",
        "",
        "Client posts only. Hard-drop seekers, geo/compliance locks, sub-$1k / <$40/hr, "
        "and >14d stale. Soft-cap CSS polish / WP-Shopify installs / data-entry. "
        "Clear Spec → milestones; Idea Stage → paid architecture step.",
        "",
    ]
    blocks = [(item.score, render_bounty_block(item)) for item in scored]
    blocks.extend(earlier_today or [])
    blocks.sort(key=lambda row: -row[0])
    if not blocks:
        lines += [f"_No new bounties scored ≥{KEEP_SCORE} this run._", ""]
        return "\n".join(lines)

    for i, (_, block) in enumerate(blocks, 1):
        numbered = re.sub(r"^## (?:\d+\. )?Score ", f"## {i}. Score ", block, count=1)
        lines.append(numbered.rstrip())
        lines.append("")
    return "\n".join(lines)


# Offline fixtures: first three blocked/demoted; last two high score + correct proposal strategy.
SELF_TEST_FIXTURES: list[tuple[str, str, str, str]] = [
    (
        "for-hire-seeker",
        "[For Hire] Senior React developer available for hire — seeking work, open for contracts.",
        "drop",
        "",
    ),
    (
        "wp-300",
        "[Hiring] Need WordPress theme install and Shopify template setup. Budget $300 flat.",
        "drop",
        "",
    ),
    (
        "us-only",
        "[Hiring] Full-stack SaaS MVP, fixed price $3,000. US only, must have US work authorization. Remote OK otherwise.",
        "drop",
        "",
    ),
    (
        "ai-agent-mvp",
        "[Hiring] Build an AI Agent workflow MVP from scratch — LangChain + scraping pipeline + admin dashboard. "
        "Clear requirements doc ready. Fixed-price milestones, 3 weeks. Email: founder@example.com",
        "keep",
        "Clear Spec",
    ),
    (
        "idea-saas",
        "[Hiring] Have an early idea for a SaaS around AI agents for sales teams — not sure on scope yet. "
        "Looking for someone to help shape and then build. Worldwide remote OK. DM me.",
        "keep",
        "Idea Stage",
    ),
]

# Hazard fixtures: (name, title, text, created_at|None, meta, expect keep|drop, reason_prefix|None)
# (1) comment freshness vs story age, (3) SideProject hire signal, (4) deposit/weekly budget.
HAZARD_FILTER_FIXTURES: list[tuple[str, str, str, str | None, dict[str, str], str, str | None]] = [
    (
        "fresh-comment-old-thread",
        "SEEKING FREELANCER | AI Agent MVP",
        "SEEKING FREELANCER looking for a freelancer to build an AI Agent MVP. "
        "Worldwide remote. Fixed-price milestones, budget $2500. Email: hire@example.com",
        # Comment is 5 days old; parent monthly story could be 20+ days — must KEEP.
        None,  # filled with today-5d in run_self_test
        {"story_created_at": "STORY_OLD"},
        "keep",
        None,
    ),
    (
        "stale-comment",
        "SEEKING FREELANCER | AI Agent MVP",
        "SEEKING FREELANCER looking for a freelancer to build an AI Agent MVP. "
        "Worldwide remote. Fixed-price milestones, budget $2500. Email: hire@example.com",
        None,  # filled with today-30d
        {"story_created_at": "STORY_OLD"},
        "drop",
        "stale:",
    ),
    (
        "sideproject-showoff",
        "I built a free directory of 570+ startup perks",
        "Showcasing my Side Project directory. Feedback welcome. No hiring.",
        "FRESH",
        {"subreddit": "SideProject"},
        "drop",
        "role:sideproject-no-hire-signal",
    ),
    (
        "sideproject-hiring",
        "Looking for a developer to help finish my Side Project SaaS",
        "Looking for a developer / freelancer for a paid MVP build. Budget $2,000. Worldwide OK.",
        "FRESH",
        {"subreddit": "SideProject"},
        "keep",
        None,
    ),
    (
        "budget-deposit-plus-total",
        "[Hiring] Full-stack MVP",
        "[Hiring] Need a full-stack engineer. $500 deposit to start; overall project budget $3,000. "
        "Worldwide remote. Email: founder@example.com",
        "FRESH",
        {},
        "keep",
        None,
    ),
    (
        "budget-weekly-times-weeks",
        "[Hiring] SaaS build",
        "[Hiring] Paying $600/week for 4 weeks building a SaaS MVP. Looking for a developer. "
        "Worldwide remote. Email: founder@example.com",
        "FRESH",
        {},
        "keep",
        None,
    ),
    (
        "budget-truly-small",
        "[Hiring] Tiny tweak",
        "[Hiring] Need a WordPress CSS tweak. Budget $400 flat.",
        "FRESH",
        {},
        "drop",
        "budget:total-below-",
    ),
]

# Live HN Freelancer samples (truncated) for is_hn_client_post — June 2026 client + Dec 2026 seeker.
HN_CLIENT_FIXTURES: list[tuple[str, str, bool]] = [
    (
        "hn-client-june-2026",
        "SEEKING FREELANCER | Remote Stack: Vue3, Ruby+Sinatra, Postgres, Railway, Cloudflare "
        "We've built a new platform in the electronic music space, currently in limited beta, and we are "
        "seeking freelancers who love electronic music to help us with design, UI/UX, and infrastructure. "
        "Please email founder@example.com if this sounds like a fit.",
        True,
    ),
    (
        "hn-client-looking-to-hire",
        "Looking to hire a full-stack engineer for a 3-week AI Agent MVP. Worldwide remote. "
        "Fixed-price milestones. Email: hire@example.com",
        True,
    ),
    (
        "hn-seeker-dec-2026",
        "SEEKING WORK | India | Remote Software engineer and close partner to small teams. "
        "I build the parts of the product people see and use, and the clients I work with tend to keep me around. "
        "Portfolio: https://example.com/ Email: seeker@example.com",
        False,
    ),
    (
        "hn-seeker-for-hire-tag",
        "[For Hire] Available for hire — React/Node freelancer seeking work on MVP projects with budget.",
        False,
    ),
]


def run_self_test(*, today: date | None = None) -> int:
    """Hard-filter + HN client + hazard fixtures (freshness / SideProject / budget)."""
    today = today or today_shanghai()
    # Fresh timestamps so keepers are not stale-filtered.
    fresh_dt = datetime.now(timezone.utc)
    fresh = fresh_dt.isoformat()
    failures: list[str] = []
    results: list[dict[str, Any]] = []

    for name, text, expect_client in HN_CLIENT_FIXTURES:
        got = is_hn_client_post(text)
        results.append(
            {
                "name": name,
                "kind": "hn_client",
                "expect_client": expect_client,
                "got_client": got,
            }
        )
        if got != expect_client:
            failures.append(
                f"{name}: is_hn_client_post expected {expect_client}, got {got}"
            )

    for name, title, text, created_token, meta, expect, reason_prefix in HAZARD_FILTER_FIXTURES:
        if name.startswith("fresh-"):
            created_at = (fresh_dt - timedelta(days=5)).isoformat()
        elif name.startswith("stale-"):
            created_at = (fresh_dt - timedelta(days=30)).isoformat()
        elif created_token == "FRESH":
            created_at = fresh
        else:
            created_at = created_token or fresh
        if meta.get("story_created_at") == "STORY_OLD":
            meta = {
                **meta,
                "story_created_at": (fresh_dt - timedelta(days=25)).isoformat(),
            }
        ok, reason = hard_filter_bounty(
            title, text, created_at=created_at, today=today, meta=meta
        )
        status = "keep" if ok else "drop"
        results.append(
            {
                "name": name,
                "kind": "hazard",
                "expect": expect,
                "status": status,
                "reason": reason,
                "created_at": created_at,
                "meta": meta,
            }
        )
        if expect == "keep" and not ok:
            failures.append(f"{name}: expected keep, dropped ({reason})")
        if expect == "drop" and ok:
            failures.append(f"{name}: expected drop, kept")
        if expect == "drop" and reason_prefix and not (reason or "").startswith(reason_prefix):
            failures.append(
                f"{name}: expected drop reason prefix {reason_prefix!r}, got {reason!r}"
            )
        if name == "budget-weekly-times-weeks":
            total, _ = extract_budget_signals(text)
            if total is None or total < MIN_BUDGET_TOTAL:
                failures.append(
                    f"{name}: weekly×duration total expected ≥{MIN_BUDGET_TOTAL}, got {total}"
                )
        if name == "budget-deposit-plus-total":
            total, _ = extract_budget_signals(text)
            if total is None or total < MIN_BUDGET_TOTAL:
                failures.append(
                    f"{name}: deposit+overall total expected ≥{MIN_BUDGET_TOTAL}, got {total}"
                )

    for name, text, expect, expect_clarity in SELF_TEST_FIXTURES:
        title = text.split("\n", 1)[0][:140]
        ok, reason = hard_filter_bounty(title, text, created_at=fresh, today=today)
        cap, demote = soft_demote_bounty(text)
        boost, tags = boost_signals(text)
        fake = BountyPost(
            source="fixture",
            object_id=name,
            title=title,
            author=name,
            text=text,
            created_at=fresh,
            url="",
            boost_score=boost,
            boost_tags=tags,
            demote_tags=demote,
            score_cap=cap,
        )
        heur = heuristic_score_bounty(fake) if ok else None
        status = "keep" if ok else "drop"
        row: dict[str, Any] = {
            "name": name,
            "expect": expect,
            "status": status,
            "reason": reason,
            "score_cap": cap,
            "demote_tags": demote,
            "boost_tags": tags,
        }
        if heur is not None:
            row["heuristic_score"] = heur.score
            row["clarity_level"] = heur.clarity_level
            if re.search(r"\$400|\$600|paid architecture|prototype step", heur.proposal_draft, re.I):
                row["proposal_strategy"] = "paid-architecture"
            elif "milestone" in heur.proposal_draft.lower():
                row["proposal_strategy"] = "milestones"
            else:
                row["proposal_strategy"] = "other"
        results.append(row)

        if expect == "drop" and ok:
            failures.append(f"{name}: expected drop, kept (cap={cap}, demote={demote})")
        if expect == "keep" and not ok:
            failures.append(f"{name}: expected keep, dropped ({reason})")
        if expect == "keep" and ok and heur is not None:
            if heur.score < KEEP_SCORE:
                failures.append(f"{name}: expected high score ≥{KEEP_SCORE}, got {heur.score}")
            if expect_clarity and heur.clarity_level != expect_clarity:
                failures.append(
                    f"{name}: expected clarity {expect_clarity!r}, got {heur.clarity_level!r}"
                )
            if expect_clarity == "Clear Spec" and "milestone" not in heur.proposal_draft.lower():
                failures.append(f"{name}: Clear Spec proposal missing milestones")
            if expect_clarity == "Idea Stage" and not re.search(
                r"\$400|\$600|architecture|prototype", heur.proposal_draft, re.I
            ):
                failures.append(f"{name}: Idea Stage proposal missing paid architecture step")

    payload = {"ok": not failures, "failures": failures, "results": results}
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if not failures else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AsyncScout bounty digest — $1k–$5k+ 0-to-1 gigs")
    p.add_argument("--limit", type=int, default=30, help="Max posts through LLM after hard filter (default 30)")
    p.add_argument("--out", type=Path, default=None, help="Output Markdown path (default digests/bounty_YYYY-MM-DD.md)")
    p.add_argument("--heuristic", action="store_true", help="Skip LLM; emit boost-ranked heuristic digest")
    p.add_argument("--filter-report", action="store_true", help="Print hard-filter stats and exit")
    p.add_argument(
        "--self-test",
        action="store_true",
        help="Run offline hard-filter + HN client/seeker fixtures and exit",
    )
    p.add_argument("--model", default=None, help="Chat model (default ASYNCSCOUT_MODEL or gpt-4o-mini)")
    p.add_argument("--keep-below", action="store_true", help=f"Include scores <{KEEP_SCORE} in digest (debug)")
    p.add_argument(
        "--sources",
        default="hn,reddit,rss",
        help="Comma list: hn,reddit,rss (default all; rss needs CUSTOM_BOUNTY_RSS)",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    if args.self_test:
        return run_self_test()

    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    allowed = {"hn", "hn_freelancer", "reddit", "rss"}
    for s in sources:
        if s not in allowed:
            print(f"Unknown source: {s}", file=sys.stderr)
            return 2

    print(f"Ingesting bounty sources: {', '.join(sources)}…", file=sys.stderr)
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
        print(f"HN Freelancer thread: {story.get('title')} ({story.get('objectID')})", file=sys.stderr)

    if args.filter_report:
        tag_hist: dict[str, int] = {}
        demote_hist: dict[str, int] = {}
        capped = 0
        for post in kept:
            for t in post.boost_tags or ["(none)"]:
                tag_hist[t] = tag_hist.get(t, 0) + 1
            for t in post.demote_tags or []:
                demote_hist[t] = demote_hist.get(t, 0) + 1
            if post.score_cap is not None:
                capped += 1
        reasons: dict[str, int] = {}
        for post in dropped:
            key = (post.drop_reason or "unknown").split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
        by_source_kept: dict[str, int] = {}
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
                    "demote_tags": demote_hist,
                    "score_capped": capped,
                    "drop_reasons": reasons,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    seen = load_seen("bounties")
    review_day = today_shanghai()
    kept = drop_repeats(kept, seen, review_day)
    candidates = sorted(kept, key=lambda p: (-p.boost_score, p.created_at))[: args.limit]
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ASYNCSCOUT_API_KEY")
    model = args.model or DEFAULT_MODEL
    base_url = os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL)
    use_heuristic = args.heuristic or not api_key

    scored: list[ScoredBounty] = []
    if use_heuristic:
        if not args.heuristic and not api_key:
            print(
                "No OPENAI_API_KEY / ASYNCSCOUT_API_KEY — using heuristic mode. "
                "Set a key for real LLM scoring.",
                file=sys.stderr,
            )
        mode = "heuristic"
        for post in candidates:
            scored.append(heuristic_score_bounty(post))
    else:
        mode = f"llm:{model}"
        for i, post in enumerate(candidates, 1):
            print(f"[{i}/{len(candidates)}] scoring {post.source}:{post.object_id}…", file=sys.stderr)
            try:
                scored.append(llm_score_bounty(post, api_key=api_key, model=model, base_url=base_url))
            except Exception as exc:  # noqa: BLE001
                print(f"  LLM failed: {exc}", file=sys.stderr)

    scored.sort(key=lambda s: (-s.score, -s.post.boost_score))
    if not args.keep_below:
        scored = [s for s in scored if s.score >= KEEP_SCORE]

    out = args.out
    if out is None:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out = Path("digests") / f"bounty_{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    earlier_today = today_blocks(seen, review_day)
    digest = render_digest(
        story,
        scored,
        kept_count=len(kept),
        dropped_count=len(dropped),
        mode=mode,
        source_counts=source_counts,
        earlier_today=earlier_today,
    )
    out.write_text(digest, encoding="utf-8")
    for item in scored:
        remember(
            seen,
            today=review_day,
            source=item.post.source,
            object_id=item.post.object_id,
            url=item.post.url,
            title=item.post.title,
            score=item.score,
            block=render_bounty_block(item),
        )
    save_seen("bounties", seen, review_day)
    print(f"Wrote {out} ({len(scored) + len(earlier_today)} bounties)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
