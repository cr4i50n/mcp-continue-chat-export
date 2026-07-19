"""Parse Continue markdown session exports into structured turns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .sources import looks_like_search_dump


class FragmentKind(str, Enum):
    NARRATION = "narration"
    TOOL_RESULT = "tool_result"
    FINAL_ANSWER = "final_answer"
    OTHER = "other"


@dataclass
class Fragment:
    kind: FragmentKind
    text: str


@dataclass
class Turn:
    role: str  # "user" | "assistant"
    fragments: list[Fragment] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(f.text for f in self.fragments if f.text.strip()).strip()


@dataclass
class SessionDoc:
    title: str
    exported: str | None
    preamble: str
    turns: list[Turn]
    source_format: str


_HEADER_USER = re.compile(r"^####\s+_User_\s*$", re.M)
_HEADER_ASST = re.compile(r"^####\s+_Assistant_\s*$", re.M)
_HEADER_USER2 = re.compile(r"^##\s+User\s*$", re.M)
_HEADER_ASST2 = re.compile(r"^##\s+Assistant\s*$", re.M)
_ROLE_SPLIT = re.compile(
    r"(?=^(?:####\s+_(?:User|Assistant)_|##\s+(?:User|Assistant))\s*$)",
    re.M,
)
_EXPORTED = re.compile(r"Exported:\s*(.+)", re.I)


def _strip_blockquotes(body: str) -> str:
    lines = []
    for line in body.split("\n"):
        if line.startswith("> "):
            lines.append(line[2:])
        elif line == ">":
            lines.append("")
        else:
            lines.append(line)
    return "\n".join(lines).strip("\n")


def _role_from_header(header: str) -> str | None:
    h = header.strip()
    if h in ("#### _User_", "## User"):
        return "user"
    if h in ("#### _Assistant_", "## Assistant"):
        return "assistant"
    return None


def classify_fragment(text: str) -> FragmentKind:
    """Deterministic local heuristics — no model."""
    t = text.strip()
    if not t:
        return FragmentKind.OTHER

    n = len(t)

    # Search / fetch dumps win over "looks like markdown answer"
    if looks_like_search_dump(t):
        return FragmentKind.TOOL_RESULT

    path_lines = sum(
        1
        for line in t.splitlines()
        if line.startswith("/") or line.startswith("=== ") or line.startswith("---")
    )
    line_count = max(t.count("\n") + 1, 1)
    path_ratio = path_lines / line_count

    if n >= 2500 and path_ratio >= 0.15:
        return FragmentKind.TOOL_RESULT
    if n >= 8000 and t.count("```") >= 2:
        return FragmentKind.TOOL_RESULT

    low = t.lower()
    narration_starts = (
        "i'll ",
        "i will ",
        "i have ",
        "let me ",
        "checking ",
        "fetching ",
        "searching ",
        "the user ",
        "i need to ",
        "i can ",
        "looking ",
    )
    if n < 500 and any(low.startswith(s) or f"\n{s}" in low[:200] for s in narration_starts):
        return FragmentKind.NARRATION
    if n < 400 and not t.lstrip().startswith("#") and t.count("\n") < 6:
        if any(
            p in low
            for p in (
                "search",
                "fetch",
                "check",
                "look",
                "enough information",
                "good search",
                "solid information",
            )
        ):
            return FragmentKind.NARRATION

    if t.lstrip().startswith("#") or t.count("\n- ") >= 3 or t.count("\n## ") >= 1:
        return FragmentKind.FINAL_ANSWER

    if n >= 600:
        return FragmentKind.FINAL_ANSWER

    return FragmentKind.OTHER


def parse_session_markdown(text: str) -> SessionDoc:
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    if _HEADER_USER.search(text) or _HEADER_ASST.search(text):
        source_format = "continue_md_quoted"
    elif _HEADER_USER2.search(text) or _HEADER_ASST2.search(text):
        source_format = "continue_md_headers"
    else:
        source_format = "unknown"

    if text.lstrip().startswith("---") and "type: continue-chat" in text[:500]:
        source_format = "already_chat"

    parts = _ROLE_SPLIT.split(text)
    preamble = ""
    turns: list[Turn] = []
    title = "Continue session"
    exported = None

    if parts:
        head = parts[0]
        m = _EXPORTED.search(head)
        if m:
            exported = m.group(1).strip()
        for line in head.splitlines():
            if line.startswith("#"):
                title = line.lstrip("#").strip() or title
                break
        preamble = head.strip()

    for part in parts[1:]:
        lines = part.splitlines()
        if not lines:
            continue
        role = _role_from_header(lines[0])
        if role is None:
            continue
        body = "\n".join(lines[1:])
        body = _strip_blockquotes(body).strip()
        if not body and role == "assistant":
            continue
        kind = FragmentKind.OTHER if role == "user" else classify_fragment(body)
        frag = Fragment(kind=kind, text=body)
        if turns and turns[-1].role == role:
            turns[-1].fragments.append(frag)
        else:
            turns.append(Turn(role=role, fragments=[frag]))

    # Never promote tool dumps to final answer.
    for turn in turns:
        if turn.role != "assistant":
            continue
        # Re-tag any mis-ordered: if final_answer still looks like search, fix it
        for f in turn.fragments:
            if f.kind != FragmentKind.TOOL_RESULT and looks_like_search_dump(f.text):
                f.kind = FragmentKind.TOOL_RESULT

        if any(f.kind == FragmentKind.FINAL_ANSWER for f in turn.fragments):
            continue
        candidates = [
            f
            for f in turn.fragments
            if f.kind not in (FragmentKind.TOOL_RESULT, FragmentKind.NARRATION)
        ]
        if not candidates:
            # Prefer not to use tool dumps as the answer
            candidates = [f for f in turn.fragments if f.kind == FragmentKind.OTHER]
        if not candidates:
            # last resort: still leave no final_answer; renderer handles empty
            continue
        best = max(candidates, key=lambda f: len(f.text))
        best.kind = FragmentKind.FINAL_ANSWER

    return SessionDoc(
        title=title,
        exported=exported,
        preamble=preamble,
        turns=turns,
        source_format=source_format,
    )
