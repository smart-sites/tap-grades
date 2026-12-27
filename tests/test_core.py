"""The Meltano Singer SDK's standard tap tests, run against mocked HTTP."""

from __future__ import annotations

import re

import pytest
import requests_mock
from singer_sdk.testing import SuiteConfig, get_tap_test_class

from tap_grades.tap import TapGrades

API = "https://app.grades.com/api/v1"
C1 = "4b2551e3-0000-4000-8000-000000000001"

COMPANY = {
    "uuid": C1,
    "name": "Main St",
    "location_nickname": None,
    "address": {"city": "Paramus", "state": "NJ"},
    "website": "https://example.com",
    "created_at": "2026-11-12T15:04:05Z",
}

REVIEWS = [
    {
        "uuid": f"9c0e0000-0000-4000-8000-00000000000{n}",
        "source_name": "Google",
        "site": "google",
        "rating": 5 - n,
        "author": "A. Customer",
        "text": "Great service.",
        "published_at": f"2026-12-0{n}T10:00:00Z",
        "created_at": f"2026-12-0{n}T11:00:00Z",
        "external_url": f"https://example.com/r/{n}",
        "needs_reply": n == 2,
    }
    for n in (1, 2)
]

STATS = {
    "from": "2026-11-25",
    "to": "2026-12-24",
    "timezone": "America/New_York",
    "total": 2,
    "average_rating": 3.5,
    "responded": 1,
    "unanswered": 1,
    "by_rating": {"1": 0, "2": 0, "3": 1, "4": 1, "5": 0, "unrated": 0},
    "by_platform": [],
}


@pytest.fixture(scope="module", autouse=True)
def mocked_api():
    """One mock for the whole module: the standard suite syncs once per class."""
    with requests_mock.Mocker() as mock:
        mock.get(f"{API}/companies", json={"data": [COMPANY], "meta": {}})
        mock.get(
            re.compile(rf"{API}/companies/[^/]+/reviews"),
            json={"data": REVIEWS, "meta": {"next_cursor": None}},
        )
        mock.get(
            re.compile(rf"{API}/companies/[^/]+/stats/period"), json={"data": STATS}
        )
        yield mock


TestTapGrades = get_tap_test_class(
    tap_class=TapGrades,
    config={"api_key": "gk_test_not_a_real_key", "start_date": "2026-01-01T00:00:00Z"},
    suite_config=SuiteConfig(max_records_limit=50),
)
