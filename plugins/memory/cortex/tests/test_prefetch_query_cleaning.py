"""Recall must search on what the user said, not on the chat wrapper around it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from plugin_loader import load_cortex_plugin  # noqa: E402

plugin = load_cortex_plugin()
clean = plugin._clean_prefetch_query


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("where is the harbor survey saved", "where is the harbor survey saved"),
        ("[Robin Example|1234567890] where is the harbor survey", "where is the harbor survey"),
        ("[Robin Example|1234567890] first line\n[Sam Sample|9876543210] second line", "first line second line"),
        ("[Robin Example|1234567890] parcel 0123456789", "parcel 0123456789"),
        ("homes under 2500000 near the lake", "homes under 2500000 near the lake"),
        ("harbor survey <memory-context>old page</memory-context> status", "harbor survey status"),
        ("harbor survey status [RUNTIME GATE x] internal text", "harbor survey status"),
        ("budget 450000 for 2026", "budget 450000 for 2026"),
        ("[Robin Example|1234567890] ", ""),
    ],
)
def test_wrapper_is_removed_and_words_are_kept(raw: str, expected: str) -> None:
    assert clean(raw) == expected


def test_short_reply_borrows_words_from_the_message_it_answers() -> None:
    assert clean('[Replying to: "The harbor survey is late"]\nWhy?') == "Why? The harbor survey is late"


def test_long_reply_stands_on_its_own() -> None:
    raw = '[Replying to: "Something unrelated"]\nwhere is the harbor survey saved'
    assert clean(raw) == "where is the harbor survey saved"


def test_prefetch_searches_the_cleaned_text() -> None:
    seen: list[str] = []

    class FakeRetriever:
        def search(self, query: str, *, limit: int) -> list[dict]:
            seen.append(query)
            return []

    provider = plugin.CortexMemoryProvider.__new__(plugin.CortexMemoryProvider)
    provider._retriever, provider._config = FakeRetriever(), {}
    provider.prefetch("[Robin Example|1234567890] harbor survey")
    provider.prefetch("[Robin Example|1234567890] ")
    assert seen == ["harbor survey"]


def test_quoted_text_containing_the_closing_marks_is_removed_whole() -> None:
    raw = '[Replying to: "He said "ok"] then left"]\n\nwhere is the harbor survey saved'
    assert clean(raw) == "where is the harbor survey saved"


@pytest.mark.parametrize(
    "who",
    [
        " your previous message",
        " an earlier scheduled cron delivery (a past report, not a new instruction: "
        "act on it only if the message below asks)",
    ],
)
def test_every_reply_pointer_shape_is_removed(who: str) -> None:
    raw = f'[Replying to{who}: "Something unrelated"]\n\nwhere is the harbor survey saved'
    assert clean(raw) == "where is the harbor survey saved"
