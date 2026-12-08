"""Research helpers: gathering, scoring and citations over synthetic chunks."""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from reelix_brain.research import MAX_FILE_BYTES, extract_citations, gather, retrieve

ROOT = Path(__file__).resolve().parents[2]
TMP_ROOT = ROOT / ".tmp"


@pytest.fixture()
def workdir() -> Iterator[Path]:
    """Scratch project under D:\\no-slop\\.tmp - never the system temp dir."""
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TMP_ROOT / f"research-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def chunk(source: str, text: str, kind: str = "md") -> dict:
    return {"source": source, "text": text, "kind": kind}


# -- retrieve -----------------------------------------------------------------


def test_retrieve_empty_inputs():
    assert retrieve([], "anything") == []
    assert retrieve([chunk("a.md", "alpha beta gamma")], "") == []
    assert retrieve([chunk("a.md", "alpha beta gamma")], "the of and") == []
    assert retrieve([chunk("a.md", "alpha beta gamma")], "alpha", k=0) == []


def test_retrieve_ranks_matching_chunk_first():
    chunks = [
        chunk("noise.md", "weather forecast tomorrow rain"),
        chunk("alpha.md", "alpha beta gamma delta"),
        chunk("mixed.md", "alpha appears once here"),
    ]
    got = retrieve(chunks, "alpha beta gamma")
    assert [c["source"] for c in got][0] == "alpha.md"


def test_repeated_query_term_does_not_dominate():
    chunks = [
        chunk("alpha_only.md", "alpha " * 40),
        chunk("both.md", "alpha beta"),
    ]
    got = retrieve(chunks, "alpha alpha alpha alpha beta")
    # "alpha" repeated in the query is one unique term, and 40x in the chunk
    # saturates: the chunk matching both query terms must win.
    assert [c["source"] for c in got] == ["both.md", "alpha_only.md"]


def test_retrieve_length_normalization():
    long_noise = "filler " * 200 + "alpha"
    short = "alpha"
    got = retrieve([chunk("long.md", long_noise), chunk("short.md", short)], "alpha")
    assert [c["source"] for c in got] == ["short.md", "long.md"]


def test_retrieve_tie_break_is_deterministic():
    chunks = [chunk("first.md", "alpha beta"), chunk("second.md", "alpha beta")]
    first = retrieve(chunks, "alpha")
    assert [c["source"] for c in first] == ["first.md", "second.md"]
    assert retrieve(chunks, "alpha") == first
    assert set(first[0]) == {"source", "text", "kind"}


# -- extract_citations --------------------------------------------------------


def test_extract_citations_unique_in_retrieval_order():
    chunks = [
        chunk("b.md", "x"),
        chunk("a.md", "y"),
        chunk("b.md", "z"),
        chunk("", "no source"),
        chunk("c.md", "w"),
    ]
    assert extract_citations(chunks) == ["b.md", "a.md", "c.md"]


def test_extract_citations_empty():
    assert extract_citations([]) == []


# -- gather -------------------------------------------------------------------


def test_gather_supports_text_suffixes_and_skips_binary(workdir: Path):
    src = workdir / "research" / "sources"
    src.mkdir(parents=True)
    (src / "notes.md").write_text("markdown notes", encoding="utf-8")
    (src / "plain.txt").write_text("plain text", encoding="utf-8")
    (src / "doc.rst").write_text("rst doc", encoding="utf-8")
    (src / "data.jsonl").write_text('{"title": "one"}\n{"title": "two"}\n', encoding="utf-8")
    (src / "binary.md").write_bytes(b"text\x00more")
    (src / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    chunks = gather(workdir, "reels")
    sources = {c["source"] for c in chunks}
    assert "research/sources/notes.md" in sources
    assert "research/sources/plain.txt" in sources
    assert "research/sources/doc.rst" in sources
    assert "research/sources/data.jsonl" in sources
    assert "research/sources/binary.md" not in sources
    assert "research/sources/image.png" not in sources
    kinds = {c["kind"] for c in chunks}
    assert kinds == {"md", "txt", "rst", "jsonl"}

    jsonl_texts = [c["text"] for c in chunks if c["source"].endswith("data.jsonl")]
    assert jsonl_texts == ['{"title": "one"}', '{"title": "two"}']


def test_gather_caps_file_size(workdir: Path):
    src = workdir / "research" / "sources"
    src.mkdir(parents=True)
    (src / "big.md").write_text("word " * 600_000, encoding="utf-8")  # ~3 MB

    chunks = gather(workdir, "reels")
    big = "".join(c["text"] for c in chunks if c["source"].endswith("big.md"))
    assert len(big) <= MAX_FILE_BYTES
    assert len(big) > MAX_FILE_BYTES - 10  # it really read up to the cap


def test_gather_web_only_when_allowed(workdir: Path, monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    def fake_fetch(url: str, timeout: float = 20.0) -> str:
        calls.append(url)
        return "fetched page body"

    monkeypatch.setattr("reelix_brain.research.fetch_url", fake_fetch)
    topic = "read https://example.com/page. and https://example.com/page again"

    assert gather(workdir, topic, allow_web=False) == []
    assert calls == []

    chunks = gather(workdir, topic, allow_web=True)
    assert calls == ["https://example.com/page"]  # trailing dot stripped, de-duplicated
    assert chunks
    assert all(c["kind"] == "web" for c in chunks)
    assert chunks[0]["source"] == "https://example.com/page"
