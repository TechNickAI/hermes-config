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
