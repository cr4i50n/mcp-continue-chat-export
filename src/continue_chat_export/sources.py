"""Extract web/search citation records from Continue tool dumps."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class WebSource:
    title: str
    url: str
    highlights: str = ""
    published: str = ""
    author: str = ""


# One result: Title + URL, optional metadata + Highlights body until next Title or end
_RESULT_RE = re.compile(
    r"(?ms)"
    r"^Title:\s*(?P<title>.+?)\s*\n"
    r"URL:\s*(?P<url>\S+)\s*\n"
    r"(?:Published:\s*(?P<published>.*?)\s*\n)?"
    r"(?:Author:\s*(?P<author>.*?)\s*\n)?"
    r"(?:Highlights:\s*\n(?P<highlights>.*?))?"
    r"(?=^Title:\s|\Z)"
)

# Fetch-style: markdown H1 + URL line
_FETCH_RE = re.compile(
    r"(?ms)"
    r"^#\s+(?P<title>.+?)\s*\n"
    r"URL:\s*(?P<url>\S+)\s*\n"
    r"(?P<body>.*?)"
    r"(?=^#\s+|\Z)"
)

_TITLE_LINE = re.compile(r"(?m)^Title:\s+")
_URL_LINE = re.compile(r"(?m)^URL:\s+\S+")


def looks_like_search_dump(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if _TITLE_LINE.search(t) and _URL_LINE.search(t):
        return True
    if re.search(r"(?m)^# .+\nURL:\s+\S+", t):
        return True
    return False


def extract_web_sources(text: str) -> list[WebSource]:
    """Pull structured citations out of a tool/search fragment."""
    t = text.strip()
    if not t:
        return []

    out: list[WebSource] = []
    for m in _RESULT_RE.finditer(t):
        hl = (m.group("highlights") or "").strip()
        # trim trailing --- separators / ellipsis-only noise lightly
        hl = re.sub(r"\n---\s*$", "", hl).strip()
        out.append(
            WebSource(
                title=(m.group("title") or "").strip(),
                url=(m.group("url") or "").strip(),
                highlights=hl,
                published=(m.group("published") or "").strip(),
                author=(m.group("author") or "").strip(),
            )
        )

    if out:
        return out

    for m in _FETCH_RE.finditer(t):
        body = (m.group("body") or "").strip()
        # use first ~1200 chars of body as highlight/snippet
        if len(body) > 1200:
            body = body[:1200].rstrip() + "\n…"
        out.append(
            WebSource(
                title=(m.group("title") or "").strip(),
                url=(m.group("url") or "").strip(),
                highlights=body,
            )
        )
    return out


def render_source_blockquotes(
    sources: list[WebSource],
    *,
    max_highlight_chars: int = 1500,
) -> str:
    """Always-visible Markdown blockquotes (Cherry-style-ish)."""
    if not sources:
        return ""
    chunks: list[str] = []
    for s in sources:
        lines = [f"> **{s.title}**" if s.title else "> **Source**"]
        if s.url:
            lines.append(f"> {s.url}")
        meta = []
        if s.author and s.author.upper() != "N/A":
            meta.append(s.author)
        if s.published and s.published.upper() != "N/A":
            meta.append(s.published)
        if meta:
            lines.append(f"> _{', '.join(meta)}_")
        hl = s.highlights.strip()
        if hl:
            if max_highlight_chars > 0 and len(hl) > max_highlight_chars:
                hl = hl[:max_highlight_chars].rstrip() + "\n…"
            lines.append(">")
            for hl_line in hl.splitlines() or [""]:
                # skip pure ellipsis separators from Continue
                if hl_line.strip() in {".", "...", "…"}:
                    continue
                lines.append(f"> {hl_line}" if hl_line else ">")
        chunks.append("\n".join(lines))
    return "\n\n".join(chunks)
