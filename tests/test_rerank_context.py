"""The reranker can see a store and section label before the passage (13h)."""

from __future__ import annotations

from pathlib import Path

from eval.rerank_cache import CachedReranker, ScoreCache, score_profile

from support_agent.config import RetrievalSettings, Settings
from support_agent.retrieval.rerank import BgeReranker, rerank_label, rerank_passages
from support_agent.retrieval.types import RetrievedChunk
from test_rerank_cache import Backend


def _chunk(section_id: str, heading_path: str, title: str, text: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=section_id,
        doc_id=title.lower(),
        section_id=section_id,
        title=title,
        heading_path=heading_path,
        text=text,
        n_tokens=8,
    )


GENERIC = _chunk(
    "returns.maktek_faqs.generic-store.1",
    "Returns > maktek_faqs / Generic store",
    "Returns",
    "Our return policy allows you to return products within 30 days.",
)
FLIPKART = _chunk(
    "orders.flipkart_faqs.cancellations-and-returns.2",
    "Orders > flipkart_faqs / / Cancellations and Returns",
    "Orders",
    "Cancellation happens immediately if the order has not shipped.",
)
CATALOG = _chunk(
    "catalog.hair-dryers.bhd340",
    "Catalog Hair Dryers > Philips BHD340/10",
    "Catalog",
    "BHD340/10: 2100 W, three heat settings.",
)


def _config(context: str) -> RetrievalSettings:
    return Settings().retrieval.model_copy(update={"reranker_context": context})


def test_store_sections_are_labelled_by_the_store_customers_name() -> None:
    config = _config("heading")
    # The dataset id ("maktek_faqs") is not a name any customer uses; the store's is.
    assert rerank_label(GENERIC, config) == "Generic store: Returns"
    assert rerank_label(FLIPKART, config) == "Flipkart: Orders / Cancellations and Returns"
    assert rerank_label(CATALOG, config) == "Catalog Hair Dryers > Philips BHD340/10"
    assert rerank_passages([GENERIC], config) == [
        "Generic store: Returns\n\nOur return policy allows you to return products within 30 days."
    ]


def test_text_mode_scores_the_chunk_text_alone() -> None:
    # 13h kept "heading" as the default; "text" stays available and unchanged.
    assert Settings().retrieval.reranker_context == "heading"
    chunks = [GENERIC, FLIPKART, CATALOG]
    assert rerank_passages(chunks, _config("text")) == [chunk.text for chunk in chunks]


def test_both_rerankers_feed_the_label_and_keep_the_modes_apart(tmp_path: Path) -> None:
    for context in ("text", "heading"):
        backend = Backend()
        BgeReranker(_config(context), backend=backend).rerank("q", [GENERIC])
        assert backend.calls == [[("q", rerank_passages([GENERIC], _config(context))[0])]]
    # The cached path (release checks, e2e speed) sees the same passages; the key hashes
    # the passage, so a text-mode logit is never read back for a labelled pair.
    cache = ScoreCache(tmp_path / "scores.sqlite", score_profile(Settings(), lambda _name: "1"))
    plain = CachedReranker(BgeReranker(_config("text"), backend=Backend()), cache)
    plain.rerank("q", [GENERIC])
    backend = Backend()
    labelled = CachedReranker(BgeReranker(_config("heading"), backend=backend), cache)
    labelled.rerank("q", [GENERIC])
    assert labelled.scored == 1 and labelled.from_cache == 0
    assert backend.calls == [[("q", "Generic store: Returns\n\n" + GENERIC.text)]]
