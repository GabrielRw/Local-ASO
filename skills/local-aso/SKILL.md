---
name: local-aso
description: App Store Optimization with the user's own Local ASO tracker. Use when the user asks about their iOS app's App Store keyword rankings, which keywords to target, ASO opportunities, an app audit, competitors, storefront visibility, or tracking new keywords in one or more countries.
allowed-tools:
  - mcp__plugin_local-aso_aso__list_apps
  - mcp__plugin_local-aso_aso__list_storefronts
  - mcp__plugin_local-aso_aso__get_keyword_rankings
  - mcp__plugin_local-aso_aso__get_app_summary
  - mcp__plugin_local-aso_aso__get_listing_coverage
  - mcp__plugin_local-aso_aso__get_opportunities
  - mcp__plugin_local-aso_aso__get_storefront_overview
  - mcp__plugin_local-aso_aso__get_competitor_matrix
  - mcp__plugin_local-aso_aso__get_audit
---

# Local ASO

Local ASO is the user's own App Store keyword tracker. Its data lives in SQLite on their Mac, and its MCP server (`aso`) gives you that data plus a few local actions. Everything comes from Apple: public search results, and Apple Ads popularity when the user connected it. Nothing comes from a third-party ASO service.

## First steps

1. Call `list_apps` to get the app's numerical `appleAppId`; every other tool needs it. If the app isn't there, offer `add_app` with its App Store ID (the number after `id` in its App Store URL).
2. Call `list_storefronts` to see which countries are tracked.
3. Pick the tool for the question (below). Default to iPhone unless the user mentions iPad.

## Which tool for which question

| The user wants… | Call |
|---|---|
| Where they rank for their keywords in one country | `get_keyword_rankings` (sorted by rank, includes the Top 5 apps for each keyword) |
| How visibility is trending | `get_app_summary` (Top 10 / Top 50 / average rank, 7- and 30-day changes) |
| Where in the world they're visible | `get_storefront_overview` |
| What to work on next | `get_opportunities` (quick wins ranked 11–50, big bets outside the top 50, competitor names for Apple Ads) |
| A full diagnosis of one country | `get_audit`, or `start_audit` then poll `get_audit` |
| How they compare with rivals | `get_competitor_matrix`; add rivals with `add_competitor` (App Store ID, often from `topApps`), refresh with `refresh_competitor_ranks` |
| Whether their name, subtitle and keyword field cover tracked terms | `get_listing_coverage` |
| To track new keywords | `add_keywords` (several countries and devices at once; the first rank check runs automatically) |
| Fresh ranks | `run_checks` (bounded to 50 searches per call; split bigger jobs) |
| Fresh Apple popularity | `refresh_popularity` (only if Apple Ads is set up) |
| A competitor's brand searched for | `mark_competitor_name`: it becomes an Apple Ads target only |
| Keywords the user cares most about | `mark_favorite`: starred in every storefront, listed first in `get_keyword_rankings` |
| A fastlane metadata folder | `export_fastlane` (writes locally, uploads nothing) |

Actions (`add_*`, `run_checks`, `start_audit`, `mark_competitor_name`, `mark_favorite`, `refresh_*`, `stop_tracking_keywords`, `export_fastlane`) change local data or call Apple's public API. Say what you're about to do before calling them, and batch keywords instead of calling once per keyword.

## Audits

`start_audit` runs the user's local AI CLI (Claude, Codex, Gemini, OpenCode or Ollama) and takes a few minutes. It returns a run ID at once. Poll `get_audit` with that `run_id` every 30–60 seconds until `run.status` is `success` or `error`, then summarize:
- the 0–100 score and its components;
- the findings, in order;
- the recommended keywords worth tracking.

If an audit fails because the AI CLI is signed out, tell the user to run that CLI in a terminal and sign in, then retry.

## Reading the numbers honestly

These rules come from the project and matter to the user:

- **Ranks are only what Apple returned.** `rank: null` / `found: false` means the app wasn't in Apple's result window. Write `>200` (or `>resultLimit`), never "unranked at #201" or a guess.
- **Popularity** is Apple Ads' own 5–100 score for the exact query. 5 is Apple's floor: say "Low", not "5 searches". It is not a search count.
- **Estimates are estimates.** `volumeEstimate` and `difficultyEstimate` are local, built from the ratings of the apps Apple returned. Always label them as estimates (the dashboard prefixes them with `~`), and never present them as Apple data, search volume or downloads.
- **Opportunity** = popularity × (100 − difficulty) ÷ 100 × (1 − rank^−1.2). It exists only with Apple Ads. If `applePopularity` is false, say opportunities need Apple Ads (set up in the dashboard's **Paid search** view), and don't invent a ranking from estimates.
- **Competitor names** (`competitorName: true`) are Apple Ads targets only: App Review guideline 2.3.7 keeps other apps' names out of the name, subtitle and keyword field. Never suggest putting them in metadata.

## What you can't do here

Pushing localized listings or price changes to App Store Connect is deliberately not available to agents. It happens in the Local ASO dashboard, which shows a confirmation listing every change. If the user wants that, point them to **Optimize** in the dashboard (`uv run aso dashboard`, or the Mac app).

## Good answers

- Lead with the decision: which 3–5 keywords to act on and why, citing rank, popularity and opportunity.
- Group by country only when it changes the advice. Use `get_opportunities` totals to spot keywords that pay off in several storefronts at once.
- For metadata advice, respect the limits: name and subtitle 30 characters, keyword field 100, no repeated words across the three, brand term placement per the user's strategy.
- Offer the next action ("track these 4 in FR and DE?") rather than doing it unasked.
