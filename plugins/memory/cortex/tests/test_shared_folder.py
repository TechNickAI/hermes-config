"""Two stores linked to one ``shared/`` folder see each other's shared pages, and nothing else."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))

from nightly_doctor import count_markdown  # noqa: E402
from retrieval import CortexRetriever  # noqa: E402
from store import CortexStore  # noqa: E402


class FakeEmbedder:
    dimensions = 2
    model = "fake"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] if "harbor" in t.lower() else [0.0, 1.0] for t in texts]


@pytest.fixture
def pair(tmp_path: Path) -> tuple[CortexStore, CortexStore]:
    common = tmp_path / "common"
    common.mkdir()
    stores = []
    for name in ("a", "b"):
        root = tmp_path / name
        root.mkdir()
        (root / "shared").symlink_to(common)
        stores.append(CortexStore(root, embedder=FakeEmbedder()))
    return stores[0], stores[1]


def _paths(store: CortexStore, query: str) -> list[str]:
    return [r["rel_path"] for r in CortexRetriever(store).search(query)]


def test_page_written_by_one_agent_is_found_by_the_other(pair) -> None:
    a, b = pair
    a.write_page("shared", "handoff", "pangolin")
    assert _paths(b, "pangolin")[0] == "shared/handoff.md"
    assert b.get_page("shared/handoff.md") is not None


def test_private_pages_stay_private(pair) -> None:
    a, b = pair
    a.write_page("topics", "mine", "quokka")
    assert "topics/mine.md" not in _paths(b, "quokka")
    assert b.get_page("topics/mine.md") is None


def test_new_and_edited_shared_pages_get_vectors_on_search(pair) -> None:
    a, b = pair
    a.write_page("shared", "handoff", "meet at the harbor")
    CortexRetriever(b).search("anything")
    row = "SELECT content_hash FROM page_embeddings WHERE rel_path = 'shared/handoff.md'"
    first = b._conn.execute(row).fetchone()
    assert first is not None
    a.write_page("shared", "handoff", "meet at the harbor, north side")
    CortexRetriever(b).search("anything")
    second = b._conn.execute(row).fetchone()
    assert second is not None and second["content_hash"] != first["content_hash"]


def test_other_links_and_traversal_are_still_rejected(pair, tmp_path: Path) -> None:
    a, b = pair
    b.write_page("topics", "private", "quokka")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.md").write_text("walrus", encoding="utf-8")
    (a.store_path / "other").symlink_to(outside)
    a._reindex_changed()
    assert "other/x.md" not in _paths(a, "walrus")
    for rel in ("other/x.md", "shared/../../outside/x.md", "../b/topics/private.md"):
        assert a.get_page(rel) is None
        with pytest.raises(ValueError):
            a._resolve_rel(rel)


def test_lint_and_doctor_count_shared_pages(pair) -> None:
    a, _ = pair
    a.write_page("shared", "handoff", "See [[shared/second]].")
    a.write_page("shared", "second", "See [[shared/handoff]].")
    assert a.lint(write_catalog=False, log=False)["broken_links"]["count"] == 0
    assert count_markdown(a.store_path) == a.count() == 2


def test_search_does_not_embed_without_a_shared_link(tmp_path: Path) -> None:
    store = CortexStore(tmp_path / "solo", embedder=FakeEmbedder())
    store.write_page("topics", "note", "harbor")
    CortexRetriever(store).search("harbor")
    assert store._conn.execute("SELECT count(*) FROM page_embeddings").fetchone()[0] == 0


def test_title_match_outranks_a_body_mention(tmp_path: Path) -> None:
    store = CortexStore(tmp_path / "solo")
    filler = "Plain words about the weekly plan and the open list."
    store.write_page("topics", "marzipan", filler, title="Marzipan")
    store.write_page("topics", "other", f"marzipan marzipan. {filler}", title="Weekly plan")
    assert _paths(store, "marzipan")[0] == "topics/marzipan.md"


def _ranked(retriever: CortexRetriever, by_words: list[dict], by_meaning: list[dict]) -> list[dict]:
    """Search with fixed word-match and meaning-match lists, honoring the requested limit."""
    retriever._fts_search = lambda q, *, limit, **kw: [dict(r, fts_score=-1.0) for r in by_words[:limit]]
    retriever.store.vector_search = lambda q, *, limit, **kw: [
        dict(r, vector_score=0.5) for r in by_meaning[:limit]
    ]
    return retriever.search("test word for the other agent", limit=5)


def _page(rel_path: str, title: str = "Unrelated") -> dict:
    return {"rel_path": rel_path, "category": rel_path.split("/")[0], "title": title}


def test_short_shared_note_past_the_candidate_cut_is_found(pair) -> None:
    others = [_page(f"topics/p{i}.md") for i in range(59)]
    note = _page("shared/note.md", "Test word")
    rows = _ranked(CortexRetriever(pair[0]), others[:24] + [note] + others[24:], [note, *others])
    assert "shared/note.md" in [r["rel_path"] for r in rows]
    assert not any("_rank" in r for r in rows)


def test_private_page_past_the_candidate_cut_gets_no_extra_reach(pair) -> None:
    others = [_page(f"topics/p{i}.md") for i in range(59)]
    deep = _page("people/deep.md")
    rows = _ranked(CortexRetriever(pair[0]), others[:24] + [deep] + others[24:], [deep, *others])
    assert "people/deep.md" not in [r["rel_path"] for r in rows]


def test_title_match_lifts_shared_notes_only(pair) -> None:
    first = _page("topics/first.md")
    for category, expected in (("shared", 0), ("topics", 1)):
        named = _page(f"{category}/named.md", "Test word")
        rows = _ranked(CortexRetriever(pair[0]), [first, named], [first, named])
        assert [r["rel_path"] for r in rows].index(named["rel_path"]) == expected


def test_ordinary_folder_named_shared_gets_no_title_lift(tmp_path: Path) -> None:
    store = CortexStore(store_path=tmp_path / "solo")
    first, named = _page("topics/first.md"), _page("shared/named.md", "Test word")
    rows = _ranked(CortexRetriever(store), [first, named], [first, named])
    assert rows[0]["rel_path"] == "topics/first.md"


def test_file_link_out_of_the_shared_folder_is_never_indexed(pair, tmp_path: Path) -> None:
    a, b = pair
    b.write_page("topics", "private", "quokka")
    outside = tmp_path / "outside.md"
    outside.write_text("walrus", encoding="utf-8")
    (a.store_path / "shared" / "leak.md").symlink_to(b.store_path / "topics" / "private.md")
    (a.store_path / "shared" / "out.md").symlink_to(outside)
    assert _paths(a, "quokka") == [] and _paths(a, "walrus") == []
    assert "shared/leak.md" not in _paths(b, "quokka")
    assert count_markdown(a.store_path) == a.count() == 0


def test_page_replaced_by_an_escaping_link_leaves_the_index(pair, tmp_path: Path) -> None:
    a, _ = pair
    a.write_page("shared", "note", "pangolin")
    outside = tmp_path / "outside.md"
    outside.write_text("walrus", encoding="utf-8")
    note = a.store_path / "shared" / "note.md"
    note.unlink()
    note.symlink_to(outside)
    assert _paths(a, "pangolin") == [] and _paths(a, "walrus") == []


def test_write_does_not_follow_a_link_out_of_the_shared_folder(pair) -> None:
    a, b = pair
    b.write_page("topics", "private", "quokka")
    private = b.store_path / "topics" / "private.md"
    (a.store_path / "shared" / "leak.md").symlink_to(private)
    with pytest.raises(ValueError):
        a.write_page("shared", "leak", "overwritten")
    assert "quokka" in private.read_text(encoding="utf-8")
