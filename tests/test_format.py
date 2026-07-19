from pathlib import Path

from continue_chat_export.format_chat import format_file, inspect_file
from continue_chat_export.sanitize import sanitize_bytes
from continue_chat_export.sources import extract_web_sources, render_source_blockquotes


FIXTURE = Path(__file__).parent / "fixtures" / "sample_export.md"


def test_sanitize_strips_nul():
    raw = b"hello\x00world"
    text, st = sanitize_bytes(raw)
    assert "\x00" not in text
    assert "helloworld" in text.replace("\n", "")
    assert st.nulls_removed >= 1


def test_utf16_run():
    raw = b"pre " + "Hi".encode("utf-16-le") + b" post"
    text, st = sanitize_bytes(raw)
    assert "\x00" not in text
    assert "Hi" in text
    assert st.utf16_runs_decoded >= 1


def test_extract_and_blockquote():
    blob = (
        "Title: Example Doc\n"
        "URL: https://example.com/doc\n"
        "Published: N/A\n"
        "Author: N/A\n"
        "Highlights:\n"
        "Some highlight text\n"
        "...\n"
    )
    srcs = extract_web_sources(blob)
    assert len(srcs) == 1
    assert srcs[0].url.endswith("/doc")
    md = render_source_blockquotes(srcs)
    assert md.startswith("> **Example Doc**")
    assert "> https://example.com/doc" in md
    assert "> Some highlight text" in md


def test_format_fixture(tmp_path: Path):
    out = tmp_path / "out.chat.md"
    st = format_file(FIXTURE, output_path=out, collapse_tools=False)
    assert st.ok
    assert st.user_turns == 1
    assert st.assistant_turns == 1
    assert st.sources >= 1
    body = out.read_text(encoding="utf-8")
    assert "\x00" not in body
    assert "## User" in body
    assert "## Assistant" in body
    assert "### Answer" in body
    assert "Final answer" in body or "real reply" in body
    assert "### Sources" in body
    assert "> **Example Doc**" in body
    assert "https://example.com/doc" in body
    assert "<details>" not in body
    d = st.as_public_dict()
    assert "Hello world" not in str(d.values())


def test_inspect_no_body():
    d = inspect_file(FIXTURE)
    assert d["ok"]
    assert "user_turns" in d
    assert all(not isinstance(v, str) or len(v) < 500 for v in d.values())
