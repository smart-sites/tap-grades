"""Tests for tap-grades with mocked HTTP (no API key or network needed)."""

from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
from click.testing import CliRunner
from singer_sdk.exceptions import FatalAPIError

from tap_grades import __version__
from tap_grades.tap import TapGrades

API = "https://app.grades.com/api/v1"
KEY = "gk_test_not_a_real_key"
C1 = "4b2551e3-0000-4000-8000-000000000001"
C2 = "4b2551e3-0000-4000-8000-000000000002"


def company(uuid: str, name: str) -> dict:
    return {
        "uuid": uuid,
        "name": name,
        "location_nickname": None,
        "address": {"city": "Paramus", "state": "NJ"},
        "website": "https://example.com",
    }


def review(uuid: str, published_at: str | None, rating: int = 5) -> dict:
    return {
        "uuid": uuid,
        "source_name": "Google",
        "site": "google",
        "rating": rating,
        "recommendation": None,
        "author": "A. Customer",
        "text": "Great service.",
        "text_notice": None,
        "published_at": published_at,
        "external_url": "https://example.com/r/" + uuid,
        "response_text": None,
        "needs_reply": True,
        "an_unknown_new_field": "kept",
    }


STATS = {
    "data": {
        "from": "2026-11-25",
        "to": "2026-12-24",
        "total": 3,
        "average_rating": 4.7,
        "responded": 1,
        "unanswered": 2,
        "by_rating": {"1": 0, "2": 0, "3": 0, "4": 1, "5": 2, "unrated": 0},
        "by_platform": [
            {
                "platform": "google",
                "name": "Google",
                "sources": ["google_maps"],
                "count": 3,
                "average_rating": 4.7,
                "responded": 1,
                "unanswered": 2,
            }
        ],
    }
}


def run_tap(capsys: pytest.CaptureFixture, config: dict | None = None, state=None):
    tap = TapGrades(
        config={"api_key": KEY, **(config or {})},
        state=state,
        parse_env_config=False,
    )
    tap.sync_all()
    out = capsys.readouterr().out
    messages = [json.loads(line) for line in out.splitlines() if line.strip()]
    records: dict[str, list[dict]] = {}
    for m in messages:
        if m["type"] == "RECORD":
            records.setdefault(m["stream"], []).append(m["record"])
    states = [m["value"] for m in messages if m["type"] == "STATE"]
    return records, states, messages


def query(request) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}


@pytest.fixture
def api(requests_mock):
    requests_mock.get(
        f"{API}/companies",
        json={"data": [company(C1, "Main St"), company(C2, "Oak Ave")]},
    )
    requests_mock.get(
        re.compile(rf"{API}/companies/[^/]+/reviews"),
        json={"data": [], "meta": {"next_cursor": None}},
    )
    requests_mock.get(re.compile(rf"{API}/companies/[^/]+/stats/period"), json=STATS)
    return requests_mock


def test_about_json():
    result = CliRunner().invoke(TapGrades.cli, ["--about", "--format=json"])
    assert result.exit_code == 0, result.output
    about = json.loads(result.output)
    assert about["name"] == "tap-grades"
    settings = about["settings"]["properties"]
    assert settings["api_key"]["secret"] is True
    assert about["settings"]["required"] == ["api_key"]
    for name in ("start_date", "company_ids", "stats_window_days"):
        assert name in settings
    assert "state" in about["capabilities"]


def test_discover_streams():
    tap = TapGrades(config={"api_key": KEY}, parse_env_config=False)
    streams = tap.streams
    assert sorted(streams) == ["companies", "review_stats", "reviews"]
    assert streams["reviews"].replication_key == "published_at"
    assert streams["reviews"].primary_keys == ("uuid",)
    for stream in streams.values():
        assert stream.schema.get("additionalProperties") is True


def test_end_to_end_all_streams(api, capsys):
    api.get(
        f"{API}/companies/{C1}/reviews",
        json={
            "data": [review("r1", "2026-12-01T10:00:00Z")],
            "meta": {"next_cursor": None},
        },
    )
    records, states, _ = run_tap(capsys)
    assert [r["uuid"] for r in records["companies"]] == [C1, C2]
    assert records["reviews"][0]["uuid"] == "r1"
    assert records["reviews"][0]["company_uuid"] == C1
    assert records["reviews"][0]["needs_reply"] is True
    assert len(records["review_stats"]) == 2
    stats = records["review_stats"][0]
    assert stats["company_uuid"] == C1
    assert stats["total"] == 3
    assert stats["by_platform"][0]["platform"] == "google"
    # Headers on every request: the key as a Bearer token, JSON, our User-Agent.
    for req in api.request_history:
        assert req.headers["Authorization"] == f"Bearer {KEY}"
        assert req.headers["Accept"] == "application/json"
        assert req.headers["User-Agent"] == f"tap-grades/{__version__}"
        assert req.method == "GET"
    # The bookmark for business 1 is the newest published_at.
    bookmarks = states[-1]["bookmarks"]["reviews"]["partitions"]
    by_company = {p["context"]["company_uuid"]: p for p in bookmarks}
    assert by_company[C1]["replication_key_value"] == "2026-12-01T10:00:00Z"


def test_reviews_cursor_pagination(api, capsys):
    url = f"{API}/companies/{C1}/reviews"

    def page(request, context):
        q = query(request)
        if q.get("cursor") == "abc":
            return {
                "data": [review("r3", "2026-12-03T00:00:00Z")],
                "meta": {"next_cursor": None},
            }
        return {
            "data": [
                review("r1", "2026-12-01T00:00:00Z"),
                review("r2", "2026-12-02T00:00:00Z"),
            ],
            "meta": {"next_cursor": "abc"},
        }

    api.get(url, json=page)
    records, _, _ = run_tap(capsys, {"company_ids": [C1]})
    assert [r["uuid"] for r in records["reviews"]] == ["r1", "r2", "r3"]
    calls = [query(r) for r in api.request_history if r.url.startswith(url)]
    assert len(calls) == 2
    assert "cursor" not in calls[0]
    assert calls[1]["cursor"] == "abc"
    for q in calls:
        assert q["limit"] == "100"
        assert q["sort"] == "oldest"


def test_companies_cursor_pagination(requests_mock, capsys):
    def page(request, context):
        if query(request).get("cursor") == "next1":
            return {"data": [company(C2, "Oak Ave")], "meta": {"next_cursor": None}}
        return {"data": [company(C1, "Main St")], "meta": {"next_cursor": "next1"}}

    requests_mock.get(f"{API}/companies", json=page)
    requests_mock.get(
        re.compile(rf"{API}/companies/[^/]+/reviews"),
        json={"data": [], "meta": {"next_cursor": None}},
    )
    requests_mock.get(re.compile(rf"{API}/companies/[^/]+/stats/period"), json=STATS)
    records, _, _ = run_tap(capsys)
    assert [r["uuid"] for r in records["companies"]] == [C1, C2]


def test_company_ids_filter(api, capsys):
    records, _, _ = run_tap(capsys, {"company_ids": [C2]})
    assert [r["uuid"] for r in records["companies"]] == [C2]
    called = {urlparse(r.url).path for r in api.request_history}
    assert f"/api/v1/companies/{C1}/reviews" not in called
    assert f"/api/v1/companies/{C2}/reviews" in called


def test_start_date_sends_published_from(api, capsys):
    run_tap(capsys, {"start_date": "2025-06-01T00:00:00Z", "company_ids": [C1]})
    calls = [query(r) for r in api.request_history if r.path.endswith("/reviews")]
    assert calls[0]["published_from"] == "2025-06-01T00:00:00Z"


def test_no_start_date_reads_everything(api, capsys):
    run_tap(capsys, {"company_ids": [C1]})
    calls = [query(r) for r in api.request_history if r.path.endswith("/reviews")]
    assert "published_from" not in calls[0]


def test_state_bookmark_is_used(api, capsys):
    state = {
        "bookmarks": {
            "reviews": {
                "partitions": [
                    {
                        "context": {"company_uuid": C1},
                        "replication_key": "published_at",
                        "replication_key_value": "2026-12-10T08:30:00Z",
                    }
                ]
            }
        }
    }
    run_tap(
        capsys,
        {"start_date": "2020-01-01T00:00:00Z", "company_ids": [C1]},
        state=state,
    )
    calls = [query(r) for r in api.request_history if r.path.endswith("/reviews")]
    assert calls[0]["published_from"] == "2026-12-10T08:30:00Z"


def test_reviews_without_publish_date_are_kept(api, capsys):
    api.get(
        f"{API}/companies/{C1}/reviews",
        json={
            "data": [review("r0", None), review("r1", "2026-12-01T00:00:00Z")],
            "meta": {"next_cursor": None},
        },
    )
    records, states, _ = run_tap(capsys, {"company_ids": [C1]})
    assert [r["uuid"] for r in records["reviews"]] == ["r0", "r1"]
    part = states[-1]["bookmarks"]["reviews"]["partitions"][0]
    assert part["replication_key_value"] == "2026-12-01T00:00:00Z"


def test_review_stats_window(api, capsys):
    run_tap(capsys, {"company_ids": [C1], "stats_window_days": 7})
    calls = [query(r) for r in api.request_history if r.path.endswith("/stats/period")]
    today = dt.datetime.now(dt.timezone.utc).date()
    assert calls[0]["to"] == today.isoformat()
    assert calls[0]["from"] == (today - dt.timedelta(days=6)).isoformat()
    assert "limit" not in calls[0]


def test_review_stats_default_window_is_30_days(api, capsys):
    run_tap(capsys, {"company_ids": [C1]})
    q = [query(r) for r in api.request_history if r.path.endswith("/stats/period")][0]
    span = dt.date.fromisoformat(q["to"]) - dt.date.fromisoformat(q["from"])
    assert span.days == 29


def test_401_fails_with_key_message_and_no_secret(requests_mock, capsys):
    requests_mock.get(
        f"{API}/companies",
        status_code=401,
        json={"title": "Unauthenticated", "detail": "Invalid API key."},
    )
    with pytest.raises(FatalAPIError) as err:
        run_tap(capsys)
    message = str(err.value)
    assert "my.grades.com/connect" in message
    assert KEY not in message
    assert requests_mock.call_count == 1  # never retried


def test_429_waits_for_retry_after_then_succeeds(requests_mock, capsys):
    requests_mock.get(
        f"{API}/companies",
        [
            {
                "status_code": 429,
                "headers": {"Retry-After": "0"},
                "json": {"title": "Too Many Requests"},
            },
            {"status_code": 200, "json": {"data": [company(C1, "Main St")]}},
        ],
    )
    requests_mock.get(
        re.compile(rf"{API}/companies/[^/]+/reviews"),
        json={"data": [], "meta": {"next_cursor": None}},
    )
    requests_mock.get(re.compile(rf"{API}/companies/[^/]+/stats/period"), json=STATS)
    records, _, _ = run_tap(capsys)
    assert [r["uuid"] for r in records["companies"]] == [C1]
    company_calls = [
        r for r in requests_mock.request_history if r.path == "/api/v1/companies"
    ]
    assert len(company_calls) == 2


def test_429_wait_comes_from_retry_after():
    import requests

    tap = TapGrades(config={"api_key": KEY}, parse_env_config=False)
    stream = tap.streams["companies"]
    response = requests.Response()
    response.status_code = 429
    response.headers["Retry-After"] = "17"
    assert stream.backoff_wait_from_response(response) == 17


@pytest.mark.parametrize("status", [402, 409])
def test_business_skipped_on_plan_or_group_errors(api, capsys, status):
    api.get(
        f"{API}/companies/{C1}/reviews",
        status_code=status,
        json={"title": "Not available", "detail": "Not on this plan."},
    )
    api.get(
        f"{API}/companies/{C2}/reviews",
        json={
            "data": [review("r9", "2026-12-05T00:00:00Z")],
            "meta": {"next_cursor": None},
        },
    )
    records, _, _ = run_tap(capsys)
    assert [r["uuid"] for r in records["reviews"]] == ["r9"]


def test_403_missing_scope_fails(api, capsys):
    api.get(
        f"{API}/companies/{C1}/reviews",
        status_code=403,
        json={"detail": "Missing scope.", "required_scopes": ["reviews:read"]},
    )
    with pytest.raises(FatalAPIError):
        run_tap(capsys, {"company_ids": [C1]})


def test_tap_never_writes(api, capsys):
    run_tap(capsys)
    assert {r.method for r in api.request_history} == {"GET"}


def test_cli_discover_and_sync_end_to_end(api, tmp_path):
    api.get(
        f"{API}/companies/{C1}/reviews",
        json={
            "data": [review("r1", "2026-12-01T10:00:00Z")],
            "meta": {"next_cursor": None},
        },
    )
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"api_key": KEY}))
    runner = CliRunner()
    discovered = runner.invoke(TapGrades.cli, ["--config", str(config), "--discover"])
    assert discovered.exit_code == 0, discovered.output
    catalog = json.loads(discovered.output)
    names = sorted(s["tap_stream_id"] for s in catalog["streams"])
    assert names == ["companies", "review_stats", "reviews"]
    catalog_file = tmp_path / "catalog.json"
    catalog_file.write_text(discovered.output)
    synced = runner.invoke(
        TapGrades.cli,
        ["--config", str(config), "--catalog", str(catalog_file)],
    )
    assert synced.exit_code == 0, synced.output
    messages = [json.loads(x) for x in synced.output.splitlines() if x.startswith("{")]
    counts: dict[str, int] = {}
    for m in messages:
        if m["type"] == "RECORD":
            counts[m["stream"]] = counts.get(m["stream"], 0) + 1
    assert counts == {"companies": 2, "reviews": 1, "review_stats": 2}
    assert KEY not in synced.output
