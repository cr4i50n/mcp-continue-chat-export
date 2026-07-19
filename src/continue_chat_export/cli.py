"""CLI entry: continue-chat-export"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .format_chat import format_file, inspect_file


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="continue-chat-export",
        description=(
            "Sanitize Continue session exports and write Obsidian chat markdown. "
            "Does not print transcript body."
        ),
    )
    p.add_argument("inputs", nargs="+", type=Path, help="Input .md export path(s)")
    p.add_argument("-o", "--output", type=Path, default=None, help="Output path (single input only)")
    p.add_argument("--in-place", action="store_true", help="Overwrite input (writes .bak_continue_export first)")
    p.add_argument("--include-narration", action="store_true")
    p.add_argument(
        "--collapse-tools",
        action="store_true",
        help="Put non-web tool dumps in <details> (web Sources stay always visible)",
    )
    p.add_argument("--max-tool-chars", type=int, default=12_000)
    p.add_argument("--inspect", action="store_true", help="Stats only; do not write")
    p.add_argument("--json", action="store_true", help="Print stats JSON to stdout")
    args = p.parse_args(argv)

    if args.output and len(args.inputs) != 1:
        print("error: --output requires exactly one input", file=sys.stderr)
        return 2

    results = []
    rc = 0
    for inp in args.inputs:
        if args.inspect:
            stats = inspect_file(inp)
            ok = bool(stats.get("ok"))
        else:
            st = format_file(
                inp,
                output_path=args.output,
                in_place=args.in_place,
                include_narration=args.include_narration,
                collapse_tools=args.collapse_tools,
                max_tool_chars=args.max_tool_chars,
            )
            stats = st.as_public_dict()
            ok = st.ok
        results.append(stats)
        if not ok:
            rc = 1
        if args.json:
            continue
        # human one-liner (paths + counts only)
        if stats.get("ok"):
            if args.inspect:
                print(
                    f"OK  {stats.get('input_path')}  "
                    f"nulls={stats.get('null_count')}  "
                    f"format={stats.get('source_format')}  "
                    f"user={stats.get('user_turns')} asst={stats.get('assistant_turns')} "
                    f"frags={stats.get('assistant_fragments')}"
                )
            else:
                print(
                    f"OK  {stats.get('input_path')} -> {stats.get('output_path')}  "
                    f"nulls_removed={stats.get('nulls_removed')}  "
                    f"user={stats.get('user_turns')} asst={stats.get('assistant_turns')}  "
                    f"tools_collapsed={stats.get('tool_blocks_collapsed')}"
                )
        else:
            print(f"FAIL {stats.get('input_path')}: {stats.get('error')}", file=sys.stderr)

    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
