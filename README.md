# tap-grades

`tap-grades` is a [Singer](https://www.singer.io/) tap for [Grades.com](https://www.grades.com) reviews, built with the [Meltano Singer SDK](https://sdk.meltano.com).

Grades.com collects a business's reviews from Google and other review sites in one place: read them, see totals, draft replies and ask customers for reviews. This tap copies the businesses, their reviews and their review totals into any Singer target (Postgres, Snowflake, BigQuery, DuckDB, CSV and more), usually through [Meltano](https://meltano.com).

The tap is read-only: it never replies to, changes or sends anything.

## Streams

| Stream | Endpoint | Primary key | Replication |
|---|---|---|---|
| `companies` | `GET /companies` | `uuid` | full table |
| `reviews` | `GET /companies/{uuid}/reviews` (per business) | `uuid` | incremental on `published_at` |
| `review_stats` | `GET /companies/{uuid}/stats/period` (per business) | `company_uuid`, `from`, `to` | full table (one row per business and window) |

- `companies`: the businesses (locations) the API key can reach. An agency key reaches every client location.
- `reviews`: every review of each business, from every connected review site, with rating, text, author, publish date, link and the business's reply. Removed reviews are included (`removed_at` set). Each sync asks only for reviews published on or after the last bookmark (`published_from`), oldest first.
- `review_stats`: the review totals of each business for the last `stats_window_days` days (default 30): total reviews, average rating, replied and unanswered reviews, counts per star rating and per review site.

Every row of `reviews` and `review_stats` carries `company_uuid`. Pages are read with the API's cursor (`meta.next_cursor`). A business whose plan or role does not include a stream is skipped with a warning instead of failing the sync.

## Installation

Until the package is on PyPI, install from GitHub:

```bash
pipx install git+https://github.com/smart-sites/tap-grades.git
```

or add it to a Meltano project (from [Meltano Hub](https://hub.meltano.com/extractors/tap-grades)):

```bash
meltano add extractor tap-grades
```

## Configuration

### Get an API key

Sign in at [my.grades.com/connect](https://my.grades.com/connect) and create an API key with the scopes `reviews:read` and `companies:read`. Keep it secret: put it in an environment variable or `.env`, never in a committed file.

### Settings

| Setting | Required | Default | Description |
|---|---|---|---|
| `api_key` | yes | | Grades.com API key (secret). |
| `start_date` | no | all reviews | Sync reviews published on or after this date, e.g. `2025-01-01T00:00:00Z`. |
| `company_ids` | no | every business | List of business uuids to sync (the `companies` stream lists them). |
| `stats_window_days` | no | `30` | Days covered by `review_stats`, ending today (UTC). 1 to 366. |
| `api_url` | no | `https://app.grades.com/api/v1` | API base URL. Change only for testing. |

A full list of settings and capabilities:

```bash
tap-grades --about
```

Settings can also come from environment variables with `--config=ENV`, for example `TAP_GRADES_API_KEY`.

### Errors

- 401: the key is unknown, expired or revoked. The sync stops with a message that says how to create a new key.
- 429: the tap waits for the `Retry-After` header and tries again.
- 5xx and network errors: retried with exponential backoff.

## Usage

### With Meltano

```yaml
# meltano.yml
plugins:
  extractors:
    - name: tap-grades
      variant: smart-sites
      pip_url: git+https://github.com/smart-sites/tap-grades.git
      config:
        start_date: "2025-01-01T00:00:00Z"
        stats_window_days: 30
      select:
        - companies.*
        - reviews.*
        - review_stats.*
```

```bash
meltano config tap-grades set api_key   # prompts; stored in .env
meltano run tap-grades target-jsonl
```

An example project file is in [`meltano.yml`](meltano.yml).

### On its own

```bash
echo '{"api_key": "YOUR_KEY", "start_date": "2025-01-01T00:00:00Z"}' > config.json
tap-grades --config config.json --discover > catalog.json
tap-grades --config config.json --catalog catalog.json > output.jsonl
```

Pass `--state state.json` on later runs so `reviews` only reads new reviews.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
uv run tap-grades --about --format=json
```

Tests use mocked HTTP only (no API key needed): pagination, incremental reads, 401, 429 with `Retry-After`, skipped businesses, an end-to-end run of all three streams, and the Meltano Singer SDK's standard tap tests (`tests/test_core.py`).

## Links

- Grades.com: https://www.grades.com
- Developer docs: https://www.grades.com/developers
- OpenAPI: https://app.grades.com/openapi.json
- API keys: https://my.grades.com/connect
- Support: support@grades.com

## License

[MIT](LICENSE)
