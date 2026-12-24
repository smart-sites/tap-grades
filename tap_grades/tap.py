"""Grades.com tap class."""

from __future__ import annotations

import sys

from singer_sdk import Tap
from singer_sdk import typing as th

from tap_grades import streams
from tap_grades.client import DEFAULT_API_URL

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override


class TapGrades(Tap):
    """Singer tap for Grades.com reviews: businesses, reviews and review totals."""

    name = "tap-grades"

    config_jsonschema = th.PropertiesList(
        th.Property(
            "api_key",
            th.StringType(nullable=False),
            required=True,
            secret=True,
            title="API Key",
            description=(
                "A Grades.com API key with the scopes reviews:read and "
                "companies:read. Create one at https://my.grades.com/connect."
            ),
        ),
        th.Property(
            "start_date",
            th.DateTimeType(nullable=True),
            title="Start Date",
            description=(
                "Sync reviews published on or after this date. Empty = every review."
            ),
        ),
        th.Property(
            "company_ids",
            th.ArrayType(th.StringType),
            title="Company IDs",
            description=(
                "Optional: the uuids of the businesses to sync (the companies "
                "stream lists them). Empty = every business the key reaches."
            ),
        ),
        th.Property(
            "stats_window_days",
            th.IntegerType(nullable=True),
            default=streams.DEFAULT_STATS_WINDOW_DAYS,
            title="Review Stats Window (Days)",
            description=(
                "The review_stats stream covers this many days, ending today "
                "(UTC). 1 to 366, default 30."
            ),
        ),
        th.Property(
            "api_url",
            th.StringType(nullable=True),
            default=DEFAULT_API_URL,
            title="API URL",
            description="The Grades.com API base URL. Change only for testing.",
        ),
    ).to_dict()

    @override
    def discover_streams(self) -> list[streams.GradesStream]:
        return [
            streams.CompaniesStream(self),
            streams.ReviewsStream(self),
            streams.ReviewStatsStream(self),
        ]


if __name__ == "__main__":
    TapGrades.cli()
