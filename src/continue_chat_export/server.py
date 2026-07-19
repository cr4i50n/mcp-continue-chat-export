"""MCP server: metadata-only tools for Continue chat export formatting."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .format_chat import format_file, inspect_file, list_exports

mcp = FastMCP(
    "continue-chat-export",
    instructions=(
        "Format Continue session transcript exports to Obsidian chat markdown on disk. "
        "All tools return paths and counts only — never transcript body text. "
        "Open the written *.chat.md yourself; do not ask this server for file contents."
    ),
)


def _public(stats_obj: Any) -> dict[str, Any]:
    if hasattr(stats_obj, "as_public_dict"):
        return stats_obj.as_public_dict()
    if isinstance(stats_obj, dict):
        # reject accidental large string values
        out = {}
        for k, v in stats_obj.items():
            if isinstance(v, str) and k not in {
                "input_path",
                "output_path",
                "source_format",
                "error",
                "root",
                "glob",
                "path",
            }:
                if len(v) > 300:
                    continue
            if isinstance(v, list):
                # list_exports files: only allow known keys
                cleaned = []
                for item in v:
                    if isinstance(item, dict):
                        cleaned.append(
                            {
                                kk: item[kk]
                                for kk in (
                                    "path",
                                    "size",
                                    "mtime",
                                    "null_count",
                                    "error",
                                )
                                if kk in item
                            }
                        )
                out[k] = cleaned
            else:
                out[k] = v
        return out
    return {"ok": False, "error": "internal: bad stats type"}


@mcp.tool()
def format_continue_export(
    input_path: str,
    output_path: str | None = None,
    in_place: bool = False,
    include_narration: bool = False,
    collapse_tools: bool = True,
    max_tool_chars: int = 12000,
) -> dict[str, Any]:
    """Sanitize + format one Continue export to chat markdown on disk.

    Returns metadata only (paths, counts). Never returns transcript text.
    Default output: <stem>.chat.md beside the input.
    """
    st = format_file(
        Path(input_path),
        output_path=Path(output_path) if output_path else None,
        in_place=in_place,
        include_narration=include_narration,
        collapse_tools=collapse_tools,
        max_tool_chars=max_tool_chars,
    )
    return _public(st)


@mcp.tool()
def format_continue_export_batch(
    paths: list[str] | None = None,
    root: str | None = None,
    glob: str = "**/*_session.md",
    max_files: int = 50,
    include_narration: bool = False,
    collapse_tools: bool = True,
    max_tool_chars: int = 12000,
) -> dict[str, Any]:
    """Batch-format exports. Returns per-file stats only (no bodies)."""
    targets: list[Path] = []
    if paths:
        targets.extend(Path(p) for p in paths)
    if root:
        r = Path(root).expanduser()
        for i, p in enumerate(sorted(r.glob(glob))):
            if i >= max_files:
                break
            if p.is_file():
                targets.append(p)
    # dedupe
    seen: set[str] = set()
    uniq: list[Path] = []
    for t in targets:
        key = str(t.expanduser().resolve())
        if key not in seen:
            seen.add(key)
            uniq.append(t)
    uniq = uniq[:max_files]

    results = []
    n_ok = 0
    n_fail = 0
    for t in uniq:
        st = format_file(
            t,
            include_narration=include_narration,
            collapse_tools=collapse_tools,
            max_tool_chars=max_tool_chars,
        )
        d = _public(st)
        results.append(d)
        if st.ok:
            n_ok += 1
        else:
            n_fail += 1
    return {
        "ok": n_fail == 0,
        "n_ok": n_ok,
        "n_fail": n_fail,
        "results": results,
    }


@mcp.tool()
def inspect_continue_export(input_path: str) -> dict[str, Any]:
    """Inspect an export: size, nulls, turn counts, format. No text returned."""
    return _public(inspect_file(Path(input_path)))


@mcp.tool()
def list_session_exports(
    root: str,
    glob: str = "**/*_session.md",
    max_files: int = 200,
) -> dict[str, Any]:
    """List session export files under root with size/mtime/null_count only."""
    return _public(list_exports(Path(root), glob=glob, max_files=max_files))


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
