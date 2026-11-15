"""No string in the verified peer file reproduces a run of a report's own words.

The reports are third-party and their licences do not let us redistribute passages
(docs/SOURCES.md); the verified file is the one place peer content is committed, so it holds
figures, labels, page citations and the author's own paraphrase, and nothing longer from a
report. This compares every string in the file with every stored chunk and fails on a
shared run of more than MAX_RUN words. It needs the chunk store, so it skips without
DATABASE_URL, like the other database-backed tests.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator

import pytest

from carbon_r.config import get_settings
from carbon_r.peer_disclosures_file import VERIFIED_FILE

MAX_RUN = 15


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()


def _strings(node: object, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(value, f"{path}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _strings(value, f"{path}[{i}]")


def _shingles(words: list[str]) -> set[str]:
    size = MAX_RUN + 1
    return {" ".join(words[i : i + size]) for i in range(len(words) - size + 1)}


def test_a_run_of_sixteen_words_is_flagged_and_fifteen_is_not():
    report = _words(" ".join(f"w{i}" for i in range(40)))
    index = _shingles(report)
    assert _shingles(report[:16]) & index
    assert not _shingles(report[:15]) & index


@pytest.mark.skipif(not get_settings().database_configured, reason="DATABASE_URL not configured")
def test_no_string_in_the_verified_file_shares_a_long_run_with_a_report():
    from carbon_r.db import connect

    with connect() as conn:
        chunks = conn.execute("select text from document_chunks").fetchall()
    index: set[str] = set()
    for (text,) in chunks:
        index |= _shingles(_words(text))
    assert index, "no chunks stored: the check would pass for nothing"

    offenders = []
    for path, value in _strings(json.loads(VERIFIED_FILE.read_text(encoding="utf-8"))):
        if _shingles(_words(value)) & index:
            offenders.append(path)
    assert offenders == [], f"strings sharing more than {MAX_RUN} words with a report"
