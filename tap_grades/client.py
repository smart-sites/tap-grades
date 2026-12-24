"""REST client for the Grades.com Reviews API: the GradesStream base classes."""

from __future__ import annotations

import sys
import typing as t
from http import HTTPStatus

from singer_sdk import SchemaDirectory
from singer_sdk.authenticators import BearerTokenAuthenticator
from singer_sdk.exceptions import FatalAPIError
from singer_sdk.streams import RESTStream

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override

if t.TYPE_CHECKING:
    import requests
    from singer_sdk.helpers.types import Context

from tap_grades import __version__, schemas

SCHEMAS = SchemaDirectory(schemas)

DEFAULT_API_URL = "https://app.grades.com/api/v1"
PAGE_SIZE = 100
KEY_MESSAGE = (
    "Grades.com refused the API key (unknown, expired or revoked). "
    "Create a key at https://my.grades.com/connect with the scopes "
    "reviews:read and companies:read."
)


class GradesStream(RESTStream[str]):
    """Grades.com stream class: Bearer key auth, JSON, cursor pagination."""

    records_jsonpath = "$.data[*]"
    # The v1 cursor: pass meta.next_cursor back as `cursor` until it is null.
    next_page_token_jsonpath = "$.meta.next_cursor"  # noqa: S105
    allow_redirects = False

    @override
    @property
    def url_base(self) -> str:
        return str(self.config.get("api_url") or DEFAULT_API_URL).rstrip("/")

    @override
    @property
    def authenticator(self) -> BearerTokenAuthenticator:
        return BearerTokenAuthenticator(token=str(self.config["api_key"]).strip())

    @override
    @property
    def user_agent(self) -> str:
        return f"tap-grades/{__version__}"

    @override
    @property
    def http_headers(self) -> dict:
        return {"Accept": "application/json"}

    @override
    def get_url_params(
        self,
        context: Context | None,
        next_page_token: str | None,
    ) -> dict[str, t.Any]:
        params: dict[str, t.Any] = {"limit": PAGE_SIZE}
        if next_page_token:
            params["cursor"] = next_page_token
        return params

    @override
    def response_error_message(self, response: requests.Response) -> str:
        """Short message from the JSON error body. Never contains the API key."""
        detail = ""
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            detail = str(body.get("detail") or body.get("title") or "")[:500]
        return (
            f"{detail or response.reason or 'The request did not work.'} "
            f"(Grades.com, error {response.status_code}, path {self.path})"
        )

    @override
    def validate_response(self, response: requests.Response) -> None:
        if response.status_code == HTTPStatus.UNAUTHORIZED:
            raise FatalAPIError(KEY_MESSAGE)
        super().validate_response(response)


class CompanyChildStream(GradesStream):
    """A stream read once per business (company) of the companies stream.

    A business is skipped (with a warning) instead of failing the sync when the
    business's plan does not include the data (402), the caller's role is not
    enough (403 without a missing scope) or the business is a location whose
    group view lives on its HQ (409).
    """

    skipped_statuses: t.ClassVar[tuple[int, ...]] = (402, 403, 409)

    def _is_skipped(self, response: requests.Response) -> bool:
        if response.status_code not in self.skipped_statuses:
            return False
        if response.status_code == HTTPStatus.FORBIDDEN:
            try:
                body = response.json()
            except ValueError:
                body = None
            # A missing scope is a key problem: fail loudly, never skip.
            if isinstance(body, dict) and "required_scopes" in body:
                return False
        return True

    @override
    def validate_response(self, response: requests.Response) -> None:
        if self._is_skipped(response):
            self.logger.warning(
                "Skipped one business for stream %s: %s",
                self.name,
                self.response_error_message(response),
            )
            return
        super().validate_response(response)

    @override
    def parse_response(self, response: requests.Response) -> t.Iterable[dict]:
        if self._is_skipped(response):
            return []
        return super().parse_response(response)

    @override
    def post_process(
        self,
        row: dict,
        context: Context | None = None,
    ) -> dict | None:
        if context:
            row["company_uuid"] = context["company_uuid"]
        return row
