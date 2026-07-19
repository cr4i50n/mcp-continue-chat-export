"""Render SessionDoc → Obsidian chat markdown; disk orchestration."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .parse import FragmentKind, SessionDoc, Turn, parse_session_markdown
from .sanitize import SanitizeStats, sanitize_bytes
from .sources import extract_web_sources, render_source_blockquotes


@dataclass
class FormatStats:
    ok: bool
    input_path: str
    output_path: str
    bytes_in: int = 0
    bytes_out: int = 0
    nulls_removed: int = 0
    ansi_removed: int = 0
    utf16_runs_decoded: int = 0
    controls_stripped: int = 0
    user_turns: int = 0
    assistant_turns: int = 0
    assistant_fragments_in: int = 0
    tool_blocks_collapsed: int = 0
    narration_blocks: int = 0
    sources: int = 0
    source_format: str = ""
    error: str | None = None

    def as_public_dict(self) -> dict[str, Any]:
        """Metadata only — no transcript body fields exist on this type."""
        d = asdict(self)
        # belt-and-suspenders: drop anything huge/stringly unexpected
        for k, v in list(d.items()):
            if isinstance(v, str) and k not in {
                "input_path",
                "output_path",
                "source_format",
                "error",
            }:
                if len(v) > 500:
                    d[k] = v[:200] + "…"
        return d


def _yaml_escape(s: str) -> str:
    return s.replace('"', '\\"')


def _collapse_blank(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"



def looks_like_mostly_sources(text: str, extracted: list) -> bool:
    """True if fragment is essentially a search dump, not a written answer."""
    if not extracted:
        return False
    t = text.strip()
    if re.match(r"(?is)^title:\s+", t) or re.match(r"(?s)^# .+\nURL:\s+\S+", t):
        return True
    title_n = len(re.findall(r"(?m)^Title:\s+", t))
    if title_n >= 2:
        return True
    if title_n == 1 and len(t) < 5000:
        return True
    return False


def render_chat_markdown(
    doc: SessionDoc,
    *,
    source_name: str,
    include_narration: bool = False,
    collapse_tools: bool = False,
    max_tool_chars: int = 12_000,
    max_highlight_chars: int = 1500,
) -> tuple[str, dict[str, int]]:
    """Return markdown string + small counters (no body in counters).

    Sources (web/search hits) are always visible as blockquotes under
    ``### Sources``. ``collapse_tools`` only affects non-web tool dumps
    (shell listings, etc.).
    """
    tool_collapsed = 0
    narration_n = 0
    user_n = 0
    asst_n = 0
    frags_in = 0
    sources_n = 0

    lines: list[str] = []
    lines.append("---")
    lines.append("type: continue-chat")
    lines.append(f'source: "{_yaml_escape(source_name)}"')
    if doc.exported:
        lines.append(f'exported: "{_yaml_escape(doc.exported)}"')
    lines.append(f"source_format: {doc.source_format}")
    lines.append("sanitized: true")
    lines.append("---")
    lines.append("")
    title = doc.title if doc.title else "Continue session"
    lines.append(f"# {title}")
    if doc.exported:
        lines.append("")
        lines.append(f"_Exported: {doc.exported}_")
    lines.append("")

    for turn in doc.turns:
        if turn.role == "user":
            user_n += 1
            body = _collapse_blank(turn.text).rstrip()
            lines.append("## User")
            lines.append("")
            lines.append(body)
            lines.append("")
            lines.append("---")
            lines.append("")
            continue

        asst_n += 1
        frags_in += len(turn.fragments)
        answers = [f for f in turn.fragments if f.kind == FragmentKind.FINAL_ANSWER]
        tools = [f for f in turn.fragments if f.kind == FragmentKind.TOOL_RESULT]
        narr = [f for f in turn.fragments if f.kind == FragmentKind.NARRATION]
        other = [f for f in turn.fragments if f.kind == FragmentKind.OTHER]
        narration_n += len(narr)

        # Collect web sources from tool fragments (and peel from answers if any)
        web_sources = []
        nonweb_tools = []
        for f in tools:
            extracted = extract_web_sources(f.text)
            if extracted:
                web_sources.extend(extracted)
            else:
                nonweb_tools.append(f)

        cleaned_answers: list[str] = []
        for f in answers:
            extracted = extract_web_sources(f.text)
            if extracted and looks_like_mostly_sources(f.text, extracted):
                web_sources.extend(extracted)
            else:
                if extracted:
                    # mixed: keep text but still show citations found
                    web_sources.extend(extracted)
                cleaned_answers.append(f.text.strip())

        sources_n += len(web_sources)
        tool_collapsed += len(nonweb_tools)

        lines.append("## Assistant")
        lines.append("")

        answer_parts = [a for a in cleaned_answers if a]
        if not answer_parts:
            pool = [
                f
                for f in turn.fragments
                if f.kind not in (FragmentKind.TOOL_RESULT, FragmentKind.NARRATION)
            ]
            pool = [f for f in pool if f.text.strip()]
            if pool:
                # skip if pool item is only sources
                cand = max(pool, key=lambda f: len(f.text))
                ex = extract_web_sources(cand.text)
                if not (ex and looks_like_mostly_sources(cand.text, ex)):
                    answer_parts = [cand.text.strip()]

        if answer_parts:
            lines.append("### Answer")
            lines.append("")
            lines.append(_collapse_blank("\n\n".join(answer_parts)).rstrip())
            lines.append("")

        if include_narration and narr:
            lines.append("### Notes")
            lines.append("")
            for f in narr:
                lines.append(f"- {f.text.strip().replace(chr(10), ' ')}")
            lines.append("")

        # Always-visible sources
        if web_sources:
            # de-dupe by url+title
            seen: set[tuple[str, str]] = set()
            uniq = []
            for s in web_sources:
                key = (s.url, s.title)
                if key in seen:
                    continue
                seen.add(key)
                uniq.append(s)
            lines.append("### Sources")
            lines.append("")
            lines.append(
                render_source_blockquotes(
                    uniq, max_highlight_chars=max_highlight_chars
                )
            )
            lines.append("")

        # Non-web tool dumps
        if nonweb_tools and collapse_tools:
            lines.append("<details>")
            lines.append(
                f"<summary>Other tool output ({len(nonweb_tools)} block"
                f"{'s' if len(nonweb_tools) != 1 else ''})</summary>"
            )
            lines.append("")
            for i, f in enumerate(nonweb_tools, 1):
                body = f.text.strip()
                if max_tool_chars > 0 and len(body) > max_tool_chars:
                    body = body[:max_tool_chars] + "\n\n… [truncated in export]"
                first = body.split("\n", 1)[0][:120]
                lines.append(f"{i}. `{first}`")
                lines.append("")
                lines.append("```text")
                lines.append(body)
                lines.append("```")
                lines.append("")
            lines.append("</details>")
            lines.append("")
        elif nonweb_tools and not collapse_tools:
            lines.append("### Tool output")
            lines.append("")
            for f in nonweb_tools:
                body = f.text.strip()
                if max_tool_chars > 0 and len(body) > max_tool_chars:
                    body = body[:max_tool_chars] + "\n\n… [truncated in export]"
                lines.append("```text")
                lines.append(body)
                lines.append("```")
                lines.append("")

        if other and include_narration:
            for f in other:
                if f.text.strip() and f.text.strip() not in answer_parts:
                    lines.append(f.text.strip())
                    lines.append("")

        lines.append("---")
        lines.append("")

    md = _collapse_blank("\n".join(lines))
    md = md.replace(
        "sanitized: true\n---",
        f"sanitized: true\n"
        f"user_turns: {user_n}\n"
        f"assistant_turns: {asst_n}\n"
        f"sources: {sources_n}\n"
        f"---",
        1,
    )
    counters = {
        "user_turns": user_n,
        "assistant_turns": asst_n,
        "assistant_fragments_in": frags_in,
        "tool_blocks_collapsed": tool_collapsed,
        "narration_blocks": narration_n,
        "sources": sources_n,
    }
    return md, counters




def default_output_path(input_path: Path) -> Path:
    # foo.md -> foo.chat.md ; foo.chat.md -> foo.chat.formatted.md
    if input_path.name.endswith(".chat.md"):
        return input_path.with_name(input_path.name[: -len(".chat.md")] + ".chat.formatted.md")
    if input_path.suffix.lower() == ".md":
        return input_path.with_suffix("").with_name(input_path.stem + ".chat.md")
    return input_path.with_name(input_path.name + ".chat.md")


def format_file(
    input_path: Path,
    *,
    output_path: Path | None = None,
    in_place: bool = False,
    include_narration: bool = False,
    collapse_tools: bool = False,
    max_tool_chars: int = 12_000,
    max_highlight_chars: int = 1500,
    backup_suffix: str = ".bak_continue_export",
) -> FormatStats:
    input_path = input_path.expanduser().resolve()
    try:
        raw = input_path.read_bytes()
    except OSError as e:
        return FormatStats(
            ok=False,
            input_path=str(input_path),
            output_path="",
            error=f"{type(e).__name__}: read failed",
        )

    try:
        text, sstats = sanitize_bytes(raw)
        doc = parse_session_markdown(text)
        md, counters = render_chat_markdown(
            doc,
            source_name=input_path.name,
            include_narration=include_narration,
            collapse_tools=collapse_tools,
            max_tool_chars=max_tool_chars,
            max_highlight_chars=max_highlight_chars,
        )
        if "\x00" in md:
            md = md.replace("\x00", "")

        if in_place:
            out = input_path
            bak = input_path.with_name(input_path.name + backup_suffix)
            if not bak.exists():
                bak.write_bytes(raw)
        else:
            out = (output_path or default_output_path(input_path)).expanduser().resolve()

        out.parent.mkdir(parents=True, exist_ok=True)
        out_b = md.encode("utf-8")
        out.write_bytes(out_b)

        return FormatStats(
            ok=True,
            input_path=str(input_path),
            output_path=str(out),
            bytes_in=sstats.bytes_in,
            bytes_out=len(out_b),
            nulls_removed=sstats.nulls_removed,
            ansi_removed=sstats.ansi_removed,
            utf16_runs_decoded=sstats.utf16_runs_decoded,
            controls_stripped=sstats.controls_stripped,
            user_turns=counters["user_turns"],
            assistant_turns=counters["assistant_turns"],
            assistant_fragments_in=counters["assistant_fragments_in"],
            tool_blocks_collapsed=counters["tool_blocks_collapsed"],
            narration_blocks=counters["narration_blocks"],
            sources=counters.get("sources", 0),
            source_format=doc.source_format,
            error=None,
        )
    except Exception as e:  # noqa: BLE001 — surface type only to MCP
        return FormatStats(
            ok=False,
            input_path=str(input_path),
            output_path=str(output_path or ""),
            bytes_in=len(raw),
            error=f"{type(e).__name__}: format failed",
        )


def inspect_file(input_path: Path) -> dict[str, Any]:
    """Stats only — never returns body text."""
    input_path = input_path.expanduser().resolve()
    try:
        raw = input_path.read_bytes()
    except OSError as e:
        return {
            "ok": False,
            "input_path": str(input_path),
            "error": f"{type(e).__name__}: read failed",
        }
    nulls = raw.count(0)
    text, sstats = sanitize_bytes(raw)
    doc = parse_session_markdown(text)
    asst_frags = sum(len(t.fragments) for t in doc.turns if t.role == "assistant")
    return {
        "ok": True,
        "input_path": str(input_path),
        "size_bytes": len(raw),
        "null_count": nulls,
        "ansi_removed_if_sanitized": sstats.ansi_removed,
        "source_format": doc.source_format,
        "user_turns": sum(1 for t in doc.turns if t.role == "user"),
        "assistant_turns": sum(1 for t in doc.turns if t.role == "assistant"),
        "assistant_fragments": asst_frags,
    }


def list_exports(root: Path, glob: str = "**/*_session.md", max_files: int = 200) -> dict[str, Any]:
    root = root.expanduser().resolve()
    if not root.is_dir():
        return {"ok": False, "error": "root is not a directory", "root": str(root), "files": []}
    files = []
    for i, p in enumerate(sorted(root.glob(glob))):
        if i >= max_files:
            break
        if not p.is_file():
            continue
        try:
            b = p.read_bytes()
            files.append(
                {
                    "path": str(p),
                    "size": len(b),
                    "mtime": int(p.stat().st_mtime),
                    "null_count": b.count(0),
                }
            )
        except OSError:
            files.append({"path": str(p), "error": "stat/read failed"})
    return {"ok": True, "root": str(root), "glob": glob, "n": len(files), "files": files}
