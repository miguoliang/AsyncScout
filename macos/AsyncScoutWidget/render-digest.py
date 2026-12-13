#!/usr/bin/env python3
"""Turn today's AsyncScout digests into one local web page."""

import html
import re
import sys
from pathlib import Path


def inline(text: str) -> str:
    escaped = html.escape(text, quote=True)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2">\1</a>',
        escaped,
    )
    escaped = re.sub(
        r'(?<!href=")(https?://[^\s<]+)',
        r'<a href="\1">\1</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"^_(.+)_$", r"<em>\1</em>", escaped)
    return escaped


def render_markdown(text: str) -> str:
    parts: list[str] = []
    in_list = False
    in_code = False
    code_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("```"):
            if in_code:
                parts.append("<pre>" + html.escape("\n".join(code_lines)) + "</pre>")
                code_lines = []
                in_code = False
            else:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        if line.startswith("#"):
            if in_list:
                parts.append("</ul>")
                in_list = False
            level = min(len(line) - len(line.lstrip("#")), 3)
            parts.append(f"<h{level}>{inline(line[level:].strip())}</h{level}>")
            continue
        if re.match(r"\s*[-*]\s+", line):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            item = re.sub(r"^\s*[-*]\s+", "", line)
            parts.append(f"<li>{inline(item)}</li>")
            continue
        if not line.strip():
            if in_list:
                parts.append("</ul>")
                in_list = False
            continue
        if in_list:
            parts.append("</ul>")
            in_list = False
        parts.append(f"<p>{inline(line)}</p>")
    if in_code:
        parts.append("<pre>" + html.escape("\n".join(code_lines)) + "</pre>")
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


def section(title: str, path: Path) -> str:
    if not path.is_file():
        return f"<section><h1>{html.escape(title)}</h1><p>今天还没有这份摘要。</p></section>"
    body = path.read_text(encoding="utf-8")
    return f"<section><h1>{html.escape(title)}</h1>{render_markdown(body)}</section>"


def build_page(digests_dir: Path, day: str) -> str:
    digest = digests_dir / f"digest_{day}.md"
    bounty = digests_dir / f"bounty_{day}.md"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AsyncScout {html.escape(day)}</title>
  <style>
    body {{
      margin: 0;
      background: #f6f3ec;
      color: #1d1b16;
      font: 16px/1.55 "PingFang SC", "Noto Sans SC", sans-serif;
    }}
    main {{
      max-width: 46rem;
      margin: 0 auto;
      padding: 2rem 1.2rem 3rem;
    }}
    section {{
      background: #fffdf8;
      border-radius: 14px;
      padding: 1rem 1.1rem 1.2rem;
      margin: 0 0 1rem;
    }}
    h1, h2, h3 {{ line-height: 1.3; }}
    a {{ color: #1d4f8a; }}
    pre, code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      white-space: pre-wrap;
    }}
    pre {{
      background: #f3efe6;
      padding: 0.7rem 0.8rem;
      border-radius: 8px;
    }}
  </style>
</head>
<body>
  <main>
    <p>AsyncScout {html.escape(day)}</p>
    {section("机会摘要", digest)}
    {section("赏金摘要", bounty)}
  </main>
</body>
</html>
"""


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit("usage: render-digest.py DIGESTS_DIR DAY OUTPUT")
    digests_dir = Path(sys.argv[1])
    day = sys.argv[2]
    output = Path(sys.argv[3])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(build_page(digests_dir, day), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
