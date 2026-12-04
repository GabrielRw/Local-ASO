"""Agent-facing MCP tools: opportunities, storefront overview, competitor names, favorites,
stdio."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from local_aso_tracker.database import run_migrations, session_scope
from local_aso_tracker.models import KeywordPopularity, RankCheck, RankEstimate
from local_aso_tracker.repositories.data import list_targets, seed_catalog, seed_targets
from local_aso_tracker.services import mcp_actions, mcp_queries, opportunities

APP = 6771773264


@pytest.fixture
def ranked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Four US keywords: #20 (quick win), outside the window (big bet), #1, and a rival name."""

    monkeypatch.setenv("ASO_DATA_DIR", str(tmp_path))
    run_migrations()
    with session_scope() as session:
        seed_catalog(session)
        seed_targets(session)
        targets = list_targets(
            session, apple_id=APP, country="us", device="iphone", active_only=True
        )
        cases = [
            (20, True, 40, 50),
            (None, False, 20, 40),
            (1, True, 30, 60),
            (None, False, 10, 70),
        ]
        for target, (rank, found, difficulty, popularity) in zip(targets[:4], cases, strict=True):
            check = RankCheck(
                tracking_target_id=target.id,
                checked_at=datetime.now(UTC),
                rank=rank,
                found=found,
                result_limit=200,
                response_time_ms=1,
                status="success",
            )
            check.estimate = RankEstimate(
                volume=None, difficulty=difficulty, sample_size=10, model_version="test"
            )
            session.add(check)
            session.add(
                KeywordPopularity(
                    normalized_keyword=target.keyword.normalized_keyword,
                    country_code="US",
                    popularity=popularity,
                )
            )
        keywords = [target.keyword.keyword for target in targets[:4]]
    monkeypatch.setenv("LOCAL_ASO_TEST_KEYWORDS", "|".join(keywords))
    return tmp_path


def _keywords() -> list[str]:
    return os.environ["LOCAL_ASO_TEST_KEYWORDS"].split("|")


def test_opportunities_need_apple_ads_and_never_use_estimates(
    ranked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opportunities, "popularity_configured", lambda: False)
    overview = opportunities.opportunity_overview(APP)
    assert overview["applePopularity"] is False and overview["note"]


def test_opportunities_split_quick_wins_big_bets_and_competitor_names(
    ranked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    quick, big, top, rival = _keywords()
    monkeypatch.setattr(opportunities, "popularity_configured", lambda: True)
    mcp_actions.mark_competitor_name(APP, rival)
    overview = opportunities.opportunity_overview(APP, "iphone", 10)
    names = {
        key: [item["keyword"] for item in overview[key]]  # type: ignore[union-attr]
        for key in ("quickWins", "bigBets", "appleAdsOnly")
    }
    assert names["quickWins"] == [quick]
    assert names["bigBets"] == [big]  # the competitor name is not a big bet
    assert names["appleAdsOnly"] == [rival]
    assert all(top not in items for items in names.values())  # #1 has nothing left to win
    first = overview["quickWins"][0]  # type: ignore[index]
    assert first["bestRank"] == {"rank": 20, "country": "us"}
    # 50 x (100 - 40) / 100 x (1 - 20^-1.2) = 29
    assert first["opportunity"] == 29


def test_storefront_overview_counts_rank_bands(ranked: Path) -> None:
    overview = opportunities.storefront_overview(APP)
    us = next(item for item in overview["storefronts"] if item["country"] == "us")  # type: ignore[union-attr]
    assert us["top10"] == 1 and us["top11to50"] == 1 and us["rank51plus"] == 0
    assert us["notRanked"] == us["tracked"] - 2
    assert us["best"] == {"rank": 1, "keyword": _keywords()[2]}


def test_marking_an_untracked_keyword_is_refused(ranked: Path) -> None:
    with pytest.raises(ValueError, match="isn't tracked"):
        mcp_actions.mark_competitor_name(APP, "not a tracked phrase")
    marked = mcp_actions.mark_competitor_name(APP, _keywords()[0], competitor=False)
    assert marked["competitorName"] is False


def test_a_favorite_is_listed_first_even_past_the_limit(ranked: Path) -> None:
    quick, _big, top, _rival = _keywords()
    before = mcp_queries.get_keyword_rankings(APP, "us", limit=1)
    assert [item["keyword"] for item in before["rankings"]] == [top]  # type: ignore[index]
    assert before["rankings"][0]["favorite"] is False  # type: ignore[index]

    marked = mcp_actions.mark_favorite(APP, quick.upper())  # matched like any keyword
    assert marked["favorite"] is True and marked["targets"] >= 1
    after = mcp_queries.get_keyword_rankings(APP, "us", limit=1)
    assert [item["keyword"] for item in after["rankings"]] == [quick]  # type: ignore[index]
    assert after["rankings"][0]["favorite"] is True  # type: ignore[index]

    mcp_actions.mark_favorite(APP, quick, favorite=False)
    again = mcp_queries.get_keyword_rankings(APP, "us", limit=1)
    assert again["rankings"][0]["keyword"] == top  # type: ignore[index]
    with pytest.raises(ValueError, match="isn't tracked"):
        mcp_actions.mark_favorite(APP, "not a tracked phrase")


@pytest.mark.asyncio
async def test_aso_mcp_serves_every_tool_over_stdio(ranked: Path) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "local_aso_tracker", "mcp"],
        env={**os.environ, "ASO_DATA_DIR": str(ranked)},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        tools = await client.list_tools()
        names = {tool.name for tool in tools.tools}
        assert len(names) == 20
        assert {"get_opportunities", "start_audit", "mark_competitor_name"} <= names
        assert not any("push" in name for name in names)  # no App Store Connect writes
        result = await client.call_tool("get_storefront_overview", {"apple_app_id": APP})
        assert result.isError is False
