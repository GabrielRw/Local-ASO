"""Optional local MCP endpoint for ASO tracker queries and actions."""

from __future__ import annotations

import logging
import socket
import threading
import time

import uvicorn
from mcp.server.fastmcp import FastMCP

from local_aso_tracker.reports.fastlane import export_fastlane_for_app
from local_aso_tracker.services import competitors, mcp_actions, mcp_queries, opportunities
from local_aso_tracker.services.audits import AuditWorker, queue_audit

logger = logging.getLogger(__name__)


INSTRUCTIONS = (
    "Local ASO: the user's own App Store keyword tracker, stored in local SQLite. Start with "
    "list_apps to get App Store IDs. Ranks are only what Apple returned: rank null / found "
    "false means outside Apple's result window (show it as >200), never a guess. Popularity "
    "is Apple Ads' 5-100 score when connected; volume and difficulty estimates are local and "
    "must be presented as estimates. Opportunity scores exist only with Apple Ads. Actions "
    "change local tracking data and may call Apple's public search API or the user's local "
    "AI CLI (audits). Nothing here writes to App Store Connect: pushing listings or prices "
    "is done in the dashboard, with its confirmation."
)


def create_mcp_server(*, host: str = "127.0.0.1", port: int = 8766) -> FastMCP:
    """Build the local MCP server and register read and action tools."""

    audit_worker = AuditWorker()
    server = FastMCP(
        "Local ASO Tracker",
        instructions=INSTRUCTIONS,
        host=host,
        port=port,
        streamable_http_path="/mcp",
        stateless_http=True,
    )

    @server.tool()
    def list_apps(include_inactive: bool = False) -> dict[str, object]:
        """List locally configured apps and their numerical App Store IDs."""

        return mcp_queries.list_apps(include_inactive)

    @server.tool()
    def list_storefronts(include_inactive: bool = False) -> dict[str, object]:
        """List App Store countries accepted by this local tracker."""

        return mcp_queries.list_storefronts(include_inactive)

    @server.tool()
    def get_keyword_rankings(
        apple_app_id: int,
        country: str,
        device: str = "iphone",
        keyword: str | None = None,
        limit: int = 100,
    ) -> dict[str, object]:
        """Get latest keyword ranks (favorites first), rating-based estimates, and Top 5
        competitors."""

        return mcp_queries.get_keyword_rankings(
            apple_app_id,
            country,
            device,
            keyword,
            limit,
        )

    @server.tool()
    def get_app_summary(
        apple_app_id: int,
        country: str,
        device: str = "iphone",
    ) -> dict[str, object]:
        """Get visibility totals and 7-day/30-day changes for an app and storefront."""

        return mcp_queries.get_app_summary(apple_app_id, country, device)

    @server.tool()
    def get_listing_coverage(
        apple_app_id: int,
        country: str,
        device: str = "iphone",
    ) -> dict[str, object]:
        """Get saved listing metadata matching and ranking coverage."""

        return mcp_queries.get_listing_coverage(apple_app_id, country, device)

    @server.tool()
    def add_app(apple_app_id: int, country: str = "us") -> dict[str, object]:
        """Add or restore an app using Apple's public lookup data. Mutates local data."""

        return mcp_actions.add_app(apple_app_id, country)

    @server.tool()
    def add_keywords(
        apple_app_id: int,
        keywords: list[str],
        countries: list[str],
        devices: list[str] | None = None,
        check_now: bool = True,
    ) -> dict[str, object]:
        """Add tracking keywords across markets and devices. Mutates local data."""

        return mcp_actions.add_keywords(
            apple_app_id,
            keywords,
            countries,
            devices=devices or ["iphone"],
            check_now=check_now,
        )

    @server.tool()
    def run_checks(
        apple_app_id: int | None = None,
        countries: list[str] | None = None,
        devices: list[str] | None = None,
        keyword: str | None = None,
    ) -> dict[str, object]:
        """Refresh ranks for a bounded target selection using Apple's public API."""

        return mcp_actions.run_rank_checks(
            apple_app_id=apple_app_id,
            countries=countries,
            devices=devices,
            keyword=keyword,
        )

    @server.tool()
    def stop_tracking_keywords(
        apple_app_id: int,
        keywords: list[str],
        countries: list[str] | None = None,
        devices: list[str] | None = None,
    ) -> dict[str, object]:
        """Stop tracking matching keywords while preserving rank history. Mutates local data."""

        return mcp_actions.stop_tracking_keywords(
            apple_app_id,
            keywords,
            countries=countries,
            devices=devices,
        )

    @server.tool()
    def get_opportunities(
        apple_app_id: int, device: str = "iphone", limit: int = 10
    ) -> dict[str, object]:
        """Best keywords to work on across every storefront: quick wins (ranked 11-50), big
        bets (outside the top 50) and competitor names to target with Apple Ads only, each
        summed over the storefronts where it qualifies. Needs Apple Ads popularity."""

        return opportunities.opportunity_overview(apple_app_id, device, limit)

    @server.tool()
    def get_storefront_overview(apple_app_id: int, device: str = "iphone") -> dict[str, object]:
        """Where the app is visible: per storefront, tracked keywords in the top 10, at
        11-50, at 51+ and not ranked, plus the best-ranked keyword."""

        return opportunities.storefront_overview(apple_app_id, device)

    @server.tool()
    def get_competitor_matrix(
        apple_app_id: int, country: str, device: str = "iphone"
    ) -> dict[str, object]:
        """Keyword-by-app rank matrix for the app and the competitors added to it."""

        return competitors.competitor_matrix(apple_app_id, country, device)

    @server.tool()
    def get_audit(
        apple_app_id: int,
        country: str | None = None,
        device: str | None = None,
        run_id: int | None = None,
    ) -> dict[str, object]:
        """Latest audit (or run_id) for a storefront: status, 0-100 score, evidence-backed
        findings and recommended keywords; latestByCountry lists every storefront's last."""

        return mcp_queries.get_audit(apple_app_id, country, device, run_id)

    @server.tool()
    def start_audit(
        apple_app_id: int,
        country: str,
        device: str = "iphone",
        provider: str | None = None,
    ) -> dict[str, object]:
        """Start an audit for one storefront with the user's local AI CLI (several minutes).
        Returns at once; poll get_audit with the run ID until status is success or error.
        Runs while this MCP server is running."""

        queued = queue_audit(
            apple_app_id, country=country, device=device, provider=provider, worker=audit_worker
        )
        return {
            "runId": queued.run_id,
            "alreadyRunning": queued.already_running,
            "next": "Call get_audit with this run_id every 30-60 seconds until it finishes.",
        }

    @server.tool()
    def mark_competitor_name(
        apple_app_id: int, keyword: str, competitor: bool = True
    ) -> dict[str, object]:
        """Mark a tracked keyword as another app's name (or unmark it). App Review guideline
        2.3.7 keeps competitor names out of metadata, so it becomes an Apple Ads target only."""

        return mcp_actions.mark_competitor_name(apple_app_id, keyword, competitor)

    @server.tool()
    def mark_favorite(apple_app_id: int, keyword: str, favorite: bool = True) -> dict[str, object]:
        """Star a tracked keyword as a favorite of the app (or unstar it) in every storefront.
        Favorites come first in get_keyword_rankings and the dashboard. Mutates local data."""

        return mcp_actions.mark_favorite(apple_app_id, keyword, favorite)

    @server.tool()
    def add_competitor(
        apple_app_id: int, competitor_app_id: int, country: str = "us"
    ) -> dict[str, object]:
        """Add an app (by App Store ID, e.g. from topApps) to the competitor matrix."""

        return mcp_actions.add_competitor(apple_app_id, competitor_app_id, country)

    @server.tool()
    def refresh_competitor_ranks(
        apple_app_id: int, country: str, device: str = "iphone"
    ) -> dict[str, object]:
        """Re-check the app's and its competitors' ranks: one Apple search per keyword."""

        return competitors.refresh_competitor_ranks(apple_app_id, country, device)

    @server.tool()
    def refresh_popularity(country: str | None = None, force: bool = False) -> dict[str, object]:
        """Fetch Apple Ads search popularity for tracked keywords missing it or older than 7
        days (read-only Apple Ads; needs it set up in the dashboard)."""

        return mcp_actions.refresh_popularity(country, force)

    @server.tool()
    def export_fastlane(apple_app_id: int, include_unapproved: bool = False) -> dict[str, object]:
        """Write a fastlane deliver metadata folder (main listing + approved localizations)
        under the local exports folder and return its path. Uploads nothing."""

        return export_fastlane_for_app(apple_app_id, include_unapproved=include_unapproved)

    return server


def run_stdio() -> None:
    """Serve the MCP tools over stdin/stdout, for Claude Code plugins and other clients."""

    create_mcp_server().run("stdio")


class MCPRuntime:
    """Run the streamable HTTP MCP server in a background thread."""

    def __init__(self, *, host: str = "127.0.0.1", port: int = 8766) -> None:
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("MCP server must bind to a loopback host")
        self.host = host
        self.port = port
        self._server = create_mcp_server(host=host, port=port)
        self._uvicorn: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host == "localhost" else self.host
        return f"http://{host}:{self.port}/mcp"

    def start(self, *, timeout: float = 5.0) -> bool:
        """Start the MCP endpoint and wait briefly for Uvicorn readiness."""

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((self.host, self.port))
            except OSError:
                return False
        config = uvicorn.Config(
            self._server.streamable_http_app(),
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(
            target=server.run,
            name="local-aso-mcp",
            daemon=True,
        )
        thread.start()
        self._uvicorn = server
        self._thread = thread
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if server.started:
                return True
            if not thread.is_alive():
                return False
            time.sleep(0.05)
        self.stop()
        return False

    def stop(self) -> None:
        """Stop the MCP server if it is running."""

        if self._uvicorn is not None:
            self._uvicorn.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._uvicorn = None
        self._thread = None
