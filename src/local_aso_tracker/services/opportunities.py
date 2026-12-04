"""App-wide keyword opportunities and storefront visibility, for agents (MCP) and reports.

Mirrors the dashboard's Opportunities page and Storefronts card. Scores come only from
Apple Ads popularity (``popularity_opportunity``); without it a keyword gets no score,
never one built from the ratings-based estimate. Ranks are only what Apple returned.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from local_aso_tracker.config import validate_device
from local_aso_tracker.database import session_scope
from local_aso_tracker.repositories.data import competitor_brand_keys, latest_pairs, list_targets
from local_aso_tracker.repositories.keyword_popularity import popularity_lookup
from local_aso_tracker.services.keyword_popularity import (
    popularity_configured,
    popularity_opportunity,
)


@dataclass
class _Market:
    country: str
    rank: int | None
    found: bool
    popularity: int | None
    difficulty: int | None
    opportunity: int | None


@dataclass
class _Group:
    keyword: str
    competitor_brand: bool = False
    markets: list[_Market] = field(default_factory=list)

    @property
    def total(self) -> int | None:
        scores = [item.opportunity for item in self.markets if item.opportunity is not None]
        return sum(scores) if scores else None

    def as_dict(self, markets: list[_Market] | None = None) -> dict[str, object]:
        chosen = markets if markets is not None else self.markets
        ranked = sorted(
            (item for item in self.markets if item.found and item.rank is not None),
            key=lambda item: item.rank or 0,
        )
        scores = [item.opportunity for item in chosen if item.opportunity is not None]
        popularities = [item.popularity for item in self.markets if item.popularity is not None]
        return {
            "keyword": self.keyword,
            "competitorName": self.competitor_brand,
            "opportunity": sum(scores) if scores else None,
            "popularity": max(popularities) if popularities else None,
            "bestRank": {"rank": ranked[0].rank, "country": ranked[0].country} if ranked else None,
            "top10Storefronts": sum(1 for item in ranked if (item.rank or 0) <= 10),
            "storefronts": [
                {
                    "country": item.country,
                    "rank": item.rank if item.found else None,
                    "found": item.found,
                    "popularity": item.popularity,
                    "difficulty": item.difficulty,
                    "opportunity": item.opportunity,
                }
                for item in sorted(chosen, key=lambda item: -(item.opportunity or -1))
            ],
        }


def _groups(apple_app_id: int, device: str) -> tuple[list[_Group], dict[str, int], bool]:
    """Keyword groups over every storefront, tracked counts per storefront, Apple Ads flag."""

    apple_ads = popularity_configured()
    with session_scope() as session:
        targets = list_targets(session, apple_id=apple_app_id, device=device, active_only=True)
        if not targets:
            return [], {}, apple_ads
        pairs = latest_pairs(session, targets)
        lookup = popularity_lookup(
            session,
            (
                (target.keyword.normalized_keyword, target.storefront.country_code.upper())
                for target in targets
            ),
        )
        brands = competitor_brand_keys(session, {target.app_id for target in targets})
        tracked: dict[str, int] = defaultdict(int)
        groups: dict[str, _Group] = {}
        for target in targets:
            country = target.storefront.country_code
            tracked[country] += 1
            pair = pairs.get(target.id)
            if pair is None:
                continue
            latest = pair[0]
            measurement = lookup.get((target.keyword.normalized_keyword, country.upper()))
            popularity = measurement.popularity if measurement else None
            difficulty = latest.estimate.difficulty if latest.estimate else None
            key = target.keyword.normalized_keyword
            group = groups.setdefault(key, _Group(keyword=target.keyword.keyword))
            group.competitor_brand = group.competitor_brand or (target.app_id, key) in brands
            group.markets.append(
                _Market(
                    country=country,
                    rank=latest.rank,
                    found=latest.found,
                    popularity=popularity,
                    difficulty=difficulty,
                    opportunity=popularity_opportunity(
                        popularity, difficulty, rank=latest.rank, found=latest.found
                    ),
                )
            )
    return list(groups.values()), dict(tracked), apple_ads


def _top(groups: list[tuple[_Group, list[_Market]]], size: int) -> list[dict[str, object]]:
    scored = [
        (group, markets)
        for group, markets in groups
        if sum(item.opportunity or 0 for item in markets) > 0
    ]
    scored.sort(key=lambda pair: (-sum(item.opportunity or 0 for item in pair[1]), pair[0].keyword))
    return [group.as_dict(markets) for group, markets in scored[:size]]


def opportunity_overview(
    apple_app_id: int, device: str = "iphone", size: int = 10
) -> dict[str, object]:
    """Quick wins (ranked 11-50), big bets (outside the top 50) and Apple Ads-only competitor
    names, each summed over the storefronts where it qualifies."""

    normalized_device = validate_device(device)
    size = max(1, min(size, 50))
    groups, _tracked, apple_ads = _groups(apple_app_id, normalized_device)

    def within(group: _Group, test: object) -> list[_Market]:
        return [item for item in group.markets if callable(test) and test(item)]

    def quick(item: _Market) -> bool:
        return item.found and item.rank is not None and 10 < item.rank <= 50

    def big(item: _Market) -> bool:
        return not item.found or item.rank is None or item.rank > 50

    own = [group for group in groups if not group.competitor_brand]
    brands = [group for group in groups if group.competitor_brand]
    return {
        "appleAppId": apple_app_id,
        "device": normalized_device,
        "applePopularity": apple_ads,
        "note": None
        if apple_ads
        else (
            "Apple Ads isn't connected, so no keyword has an opportunity score. Connect it in "
            "the dashboard's Paid search view; the ratings-based estimate is never used."
        ),
        "quickWins": _top([(group, within(group, quick)) for group in own], size),
        "bigBets": _top([(group, within(group, big)) for group in own], size),
        "appleAdsOnly": _top([(group, group.markets) for group in brands], size),
        "keywordsTracked": len(groups),
    }


@dataclass
class _Storefront:
    country: str
    tracked: int
    top10: int = 0
    top50: int = 0
    ranked: int = 0
    best_rank: int | None = None
    best_keyword: str | None = None

    def add(self, rank: int, keyword: str) -> None:
        self.ranked += 1
        self.top50 += rank <= 50
        self.top10 += rank <= 10
        if self.best_rank is None or rank < self.best_rank:
            self.best_rank, self.best_keyword = rank, keyword


def storefront_overview(apple_app_id: int, device: str = "iphone") -> dict[str, object]:
    """Per storefront: tracked keywords and how many sit in the top 10, at 11-50 and at 51+."""

    normalized_device = validate_device(device)
    groups, tracked, _apple_ads = _groups(apple_app_id, normalized_device)
    stats = {country: _Storefront(country, count) for country, count in tracked.items()}
    for group in groups:
        for item in group.markets:
            if item.found and item.rank is not None:
                stats[item.country].add(item.rank, group.keyword)
    ordered = sorted(
        stats.values(), key=lambda entry: (-entry.top10, -entry.top50, -entry.ranked, entry.country)
    )
    return {
        "appleAppId": apple_app_id,
        "device": normalized_device,
        "storefronts": [
            {
                "country": entry.country,
                "tracked": entry.tracked,
                "top10": entry.top10,
                "top11to50": entry.top50 - entry.top10,
                "rank51plus": entry.ranked - entry.top50,
                "notRanked": entry.tracked - entry.ranked,
                "best": {"rank": entry.best_rank, "keyword": entry.best_keyword}
                if entry.best_rank is not None
                else None,
            }
            for entry in ordered
        ],
    }
