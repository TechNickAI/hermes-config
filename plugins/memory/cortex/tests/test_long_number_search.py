"""A long number names one thing exactly; extra words must not bury its page."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from retrieval import CortexRetriever  # noqa: E402
from store import CortexStore  # noqa: E402

NUMBER = "7304412985"


class WordEmbedder:
    """Vectors that only see the topic words, as a real embedder mostly does with ids."""
    model = "fake"
    dimensions = 2
    url = "fake"

    def embed(self, texts):
        return [[1.0, 0.0] if "measurements" in t.lower() else [0.6, 0.8] for t in texts]


@pytest.fixture
def retriever(tmp_path):
    root = tmp_path / "kb"
    (root / "topics").mkdir(parents=True)
    for i in range(30):
        (root / "topics" / f"m{i}.md").write_text(f"---\ntitle: Measurements {i}\n---\nMeasurements of room {i}. Measurements again.\n")
    (root / "topics" / "target.md").write_text(f"---\ntitle: Survey log\n---\n{'Filler text here. ' * 60}\nParcel {NUMBER} noted.\n")
    store = CortexStore(store_path=root, embedder=WordEmbedder())
    store.backfill_embeddings()
    return CortexRetriever(store)


def paths(rows):
    return [r["rel_path"] for r in rows]


def test_number_with_words_finds_its_page(retriever):
    assert "topics/target.md" in paths(retriever.search(f"measurements room {NUMBER}", limit=5))[:2]


def test_short_numbers_and_plain_words_do_not_trigger_it(retriever, monkeypatch):
    calls = []
    real = retriever._fts_search
    monkeypatch.setattr(retriever, "_fts_search", lambda *a, **k: (calls.append(k.get("must")), real(*a, **k))[1])
    retriever.search("measurements room 2026", limit=5)
    retriever.search("measurements room", limit=5)
    assert calls == [None, None]


def test_unknown_number_still_returns_word_matches(retriever):
    assert retriever.search("measurements 9999999999", limit=5)


@pytest.mark.parametrize("semantic", [True, False])
def test_number_after_many_words_still_finds_its_page(retriever, semantic):
    if not semantic:
        retriever.store.embedder = None
    query = f"please find measurements room kitchen window cabinet ceiling hallway door for {NUMBER}"
    assert "topics/target.md" in paths(retriever.search(query, limit=5))[:2]


def test_number_gets_priority_without_embeddings(tmp_path):
    root = tmp_path / "kb"
    (root / "topics").mkdir(parents=True)
    words = "kitchen window cabinet ceiling hallway"
    # Eight short pages match every other word; the rest make those words rare enough to score.
    for i in range(8):
        (root / "topics" / f"m{i}.md").write_text(f"---\ntitle: {words} {i}\n---\n{words}\n")
    for i in range(100):
        (root / "topics" / f"other{i}.md").write_text(f"---\ntitle: Other {i}\n---\nUnrelated page {i}.\n")
    (root / "topics" / "target.md").write_text(f"---\ntitle: Survey log\n---\n{'Filler text here. ' * 600}\nParcel {NUMBER} noted.\n")
    found = paths(CortexRetriever(CortexStore(store_path=root)).search(f"{words} {NUMBER}", limit=5))
    assert "topics/target.md" in found[:2]


@pytest.fixture
def crowded(tmp_path):
    """Twenty pages match the other words by keyword and meaning; one page has the number."""
    root = tmp_path / "kb"
    (root / "topics").mkdir(parents=True)
    for i in range(20):
        (root / "topics" / f"m{i}.md").write_text(f"---\ntitle: Kitchen measurements {i}\n---\nKitchen measurements and floor plan notes {i}.\n")
    (root / "topics" / "target.md").write_text(f"---\ntitle: Survey log\n---\n{'Filler text here. ' * 3000}\nParcel {NUMBER} noted.\n")
    for i in range(200):
        (root / "topics" / f"other{i}.md").write_text(f"---\ntitle: Other {i}\n---\nUnrelated page {i}.\n")
    store = CortexStore(store_path=root, embedder=WordEmbedder())
    store.backfill_embeddings()
    return CortexRetriever(store)


@pytest.mark.parametrize("query", [
    "kitchen measurements floor plan notes {}",  # words that suit other pages better
    "kitchen measurements -{}",  # chat ids start with a dash
    "kitchen measurements ANSWER-LOG-{}",  # joined to a file name
    "kitchen measurements answer_log_{}.md",
])
def test_page_with_a_rare_number_comes_first(crowded, query):
    assert paths(crowded.search(query.format(NUMBER), limit=5))[0] == "topics/target.md"


def test_common_number_leaves_the_choice_to_the_words(tmp_path):
    root = tmp_path / "kb"
    (root / "topics").mkdir(parents=True)
    for i in range(12):
        (root / "topics" / f"log{i}.md").write_text(f"---\ntitle: Log {i}\n---\nChat {NUMBER} log {i}.\n")
    (root / "topics" / "reminder.md").write_text(f"---\ntitle: Reminder moved\n---\nReminder moved to chat {NUMBER}.\n")
    found = paths(CortexRetriever(CortexStore(store_path=root)).search(f"reminder moved {NUMBER}", limit=5))
    assert found[0] == "topics/reminder.md"


def test_dashed_word_does_not_break_keyword_search(tmp_path):
    root = tmp_path / "kb"
    (root / "topics").mkdir(parents=True)
    (root / "topics" / "rental.md").write_text("---\ntitle: Rental\n---\nRules for a short-term rental permit.\n")
    retriever = CortexRetriever(CortexStore(store_path=root))
    for query in ("short-term rental permit", "short-term", "-rental"):
        assert paths(retriever.search(query, limit=5)) == ["topics/rental.md"], query
