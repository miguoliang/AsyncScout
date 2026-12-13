"""Remember digest items that were already shown, so later runs skip repeats."""

from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

KEEP_DAYS = 180


def seen_path(kind: str) -> Path:
    root = Path(os.environ.get("ASYNCSCOUT_SEEN_DIR", "digests"))
    return root / f"seen_{kind}.json"


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    host = parts.netloc.lower()
    path = parts.path.rstrip("/")
    query = parts.query
    if host.endswith("news.ycombinator.com"):
        query = "&".join(
            piece for piece in query.split("&") if piece.startswith("id=")
        )
    else:
        query = ""
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))


def normalize_title(title: str) -> str:
    text = re.sub(r"\s+", " ", (title or "").strip().lower())
    return re.sub(r"[^\w\u4e00-\u9fff ]+", "", text).strip()


def item_keys(source: str, object_id: str, url: str, title: str) -> list[str]:
    keys = [f"id:{source}:{object_id}"]
    normalized = normalize_url(url)
    if normalized:
        keys.append(f"url:{normalized}")
    title_key = normalize_title(title)
    if len(title_key) >= 24:
        keys.append(f"title:{title_key}")
    return keys


def _empty() -> dict[str, Any]:
    return {"items": []}


def load_seen(kind: str) -> dict[str, Any]:
    path = seen_path(kind)
    if not path.is_file():
        data = _empty()
        _seed_from_digests(kind, data)
        return data
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"Could not read {path}; skipping repeats only within this run.", flush=True)
        return _empty()
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return _empty()
    return payload


def save_seen(kind: str, data: dict[str, Any], today: date) -> None:
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    kept = []
    for item in data.get("items", []):
        if not isinstance(item, dict):
            continue
        first = str(item.get("first_seen") or "")
        if first and first < cutoff:
            continue
        if first < today.isoformat():
            item = dict(item)
            item.pop("block", None)
        kept.append(item)
    path = seen_path(kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"items": kept}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _keys_of(item: dict[str, Any]) -> list[str]:
    keys = item.get("keys") or []
    return [str(key) for key in keys]


def previously_shown_keys(data: dict[str, Any], today: date) -> set[str]:
    today_s = today.isoformat()
    keys: set[str] = set()
    for item in data.get("items", []):
        if not isinstance(item, dict):
            continue
        if str(item.get("first_seen") or "") < today_s:
            keys.update(_keys_of(item))
    return keys


def shown_today(data: dict[str, Any], today: date) -> list[dict[str, Any]]:
    today_s = today.isoformat()
    return [
        item
        for item in data.get("items", [])
        if isinstance(item, dict) and str(item.get("first_seen") or "") == today_s
    ]


def matches_any(keys: list[str], known: set[str]) -> bool:
    return any(key in known for key in keys)


def drop_repeats(posts: list[Any], data: dict[str, Any], today: date) -> list[Any]:
    """Drop posts already shown on an earlier day, and duplicates inside this run.

    Posts already shown today stay out of scoring; their saved text is added back
    when the digest is written, so the day's page still shows each item once.
    """
    earlier = previously_shown_keys(data, today)
    today_keys: set[str] = set()
    for item in shown_today(data, today):
        today_keys.update(_keys_of(item))
    fresh: list[Any] = []
    batch: set[str] = set()
    for post in posts:
        keys = item_keys(post.source, post.object_id, post.url, post.title)
        if matches_any(keys, earlier) or matches_any(keys, today_keys) or matches_any(keys, batch):
            continue
        batch.update(keys)
        fresh.append(post)
    return fresh


def remember(
    data: dict[str, Any],
    *,
    today: date,
    source: str,
    object_id: str,
    url: str,
    title: str,
    score: int,
    block: str,
) -> None:
    keys = item_keys(source, object_id, url, title)
    known = set()
    for item in data.get("items", []):
        if isinstance(item, dict):
            known.update(_keys_of(item))
    if matches_any(keys, known):
        return
    data.setdefault("items", []).append(
        {
            "keys": keys,
            "first_seen": today.isoformat(),
            "score": score,
            "block": block,
        }
    )


def today_blocks(data: dict[str, Any], today: date) -> list[tuple[int, str]]:
    rows = []
    for item in shown_today(data, today):
        block = item.get("block")
        if isinstance(block, str) and block.strip():
            rows.append((int(item.get("score") or 0), block))
    return rows


_HEAD = re.compile(r"^## \d+\. Score (\d+)/10 — \[([^\]]+)\] (.+)$")
_LINK = re.compile(r"^- \*\*Link:\*\* (.+)$")


def _seed_from_digests(kind: str, data: dict[str, Any]) -> None:
    folder = seen_path(kind).parent
    if not folder.is_dir():
        return
    prefix = "digest_" if kind == "jobs" else "bounty_"
    files = sorted(folder.glob(f"{prefix}*.md"))
    for path in files:
        day = path.stem[len(prefix) :]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        current: dict[str, Any] | None = None
        block_lines: list[str] = []

        def finish() -> None:
            if current is None:
                return
            current["block"] = "\n".join(block_lines).strip()
            data["items"].append(current)

        for line in text.splitlines():
            head = _HEAD.match(line)
            if head:
                finish()
                score = int(head.group(1))
                source = head.group(2)
                title = head.group(3)
                current = {
                    "keys": item_keys(source, title, "", title),
                    "first_seen": day,
                    "score": score,
                    "block": "",
                    "_source": source,
                    "_title": title,
                }
                block_lines = [line]
                continue
            if current is None:
                continue
            if line.startswith("## "):
                finish()
                current = None
                block_lines = []
                continue
            block_lines.append(line)
            link = _LINK.match(line)
            if link and current is not None:
                url = link.group(1).strip()
                current["keys"] = item_keys(
                    str(current.get("_source") or ""),
                    url or str(current.get("_title") or ""),
                    url,
                    str(current.get("_title") or ""),
                )
        finish()
    for item in data["items"]:
        item.pop("_source", None)
        item.pop("_title", None)
