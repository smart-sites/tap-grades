"""Stream type classes for tap-grades."""

from __future__ import annotations

import datetime as dt
import sys
import typing as t

from singer_sdk import StreamSchema

from tap_grades.client import SCHEMAS, CompanyChildStream, GradesStream

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override

if t.TYPE_CHECKING:
    from singer_sdk.helpers.types import Context
    from singer_sdk.pagination import BaseAPIPaginator

DEFAULT_STATS_WINDOW_DAYS = 30


class CompaniesStream(GradesStream):
    """The businesses (locations) the API key can reach: GET /companies."""

    name = "companies"
    path = "/companies"
    primary_keys = ("uuid",)
    replication_key = None
    schema = StreamSchema(SCHEMAS)

    @override
    def post_process(
        self,
        row: dict,
        context: Context | None = None,
    ) -> dict | None:
        wanted = self.config.get("company_ids") or []
        if wanted and row.get("uuid") not in wanted:
            return None
        return row

    @override
    def get_child_context(self, record: dict, context: Context | None) -> dict:
        return {"company_uuid": record["uuid"]}


class ReviewsStream(CompanyChildStream):
    """Reviews of one business from every connected review site.

    Incremental on ``published_at``: each sync asks only for reviews published
    on or after the bookmark (or ``start_date``) with ``published_from``.
    """

    name = "reviews"
    parent_stream_type = CompaniesStream
    path = "/companies/{company_uuid}/reviews"
    primary_keys = ("uuid",)
    replication_key = "published_at"
    # Pages come oldest first, but reviews without a publish date can appear,
    # so the bookmark is only written at the end of each business.
    is_sorted = False
    schema = StreamSchema(SCHEMAS)

    @override
    def get_url_params(
        self,
        context: Context | None,
        next_page_token: str | None,
    ) -> dict[str, t.Any]:
        params = super().get_url_params(context, next_page_token)
        params["sort"] = "oldest"
        params["include_removed"] = "true"
        start = self.get_starting_timestamp(context)
        if start is not None:
            if start.tzinfo is None:
                start = start.replace(tzinfo=dt.timezone.utc)
            params["published_from"] = start.astimezone(dt.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ",
            )
        return params


class ReviewStatsStream(CompanyChildStream):
    """Review totals of one business for a window of days: GET /stats/period.

    One row per business and sync: total reviews, average rating, replies,
    unanswered reviews, counts per star rating and per review site.
    """

    name = "review_stats"
    parent_stream_type = CompaniesStream
    path = "/companies/{company_uuid}/stats/period"
    primary_keys = ("company_uuid", "from", "to")
    replication_key = None
    records_jsonpath = "$.data"
    schema = StreamSchema(SCHEMAS)

    def _window(self) -> tuple[dt.date, dt.date]:
        days = int(self.config.get("stats_window_days") or DEFAULT_STATS_WINDOW_DAYS)
        days = max(1, min(days, 366))
        today = dt.datetime.now(dt.timezone.utc).date()
        return today - dt.timedelta(days=days - 1), today

    @override
    def get_url_params(
        self,
        context: Context | None,
        next_page_token: str | None,
    ) -> dict[str, t.Any]:
        start, end = self._window()
        return {"from": start.isoformat(), "to": end.isoformat()}

    @override
    def get_new_paginator(self) -> BaseAPIPaginator | None:
        return None
