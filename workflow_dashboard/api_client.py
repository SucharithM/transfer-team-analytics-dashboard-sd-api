"""API and fixture loading utilities."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from requests.auth import AuthBase

from .config import DashboardConfig, is_secure_api_url
from .diagnostics import emit, operation
from .normalization import record_identity


RECORD_LIST_KEYS = ("Item2", "items", "records", "results", "data", "packages", "value")
# Explicit overall-total keys only; ambiguous "count" is excluded.
TOTAL_KEYS = ("Item1", "total", "totalCount", "recordsTotal")
_JWT_SCOPE_CLAIMS = ("iss", "tid", "oid", "sub", "aud")


class ApiConfigurationError(RuntimeError):
    """Raised when live API execution is requested without required config."""


class ApiCredentialDisclosureError(ApiConfigurationError):
    """Raised when an API response contains the credential used to fetch it."""


class PaginationIntegrityError(RuntimeError):
    """Raised when paginated API records cannot be proven complete and unique."""


class ApiResourceLimitError(PaginationIntegrityError):
    """Raised when an API response or pagination pass exceeds configured limits."""


@dataclass(frozen=True)
class PagePayload:
    records: list[dict[str, Any]]
    total: int | None
    raw: Any
    schema_recognized: bool = False


class _BearerAuth(AuthBase):
    """Explicit Bearer auth taking precedence over .netrc while keeping trust_env."""

    def __init__(self, token: str):
        self._token: str | None = token

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        if self._token is not None:
            request.headers["Authorization"] = f"Bearer {self._token}"
        return request

    def clear(self) -> None:
        self._token = None


def derive_session_scope(token: str | None) -> str | None:
    """Derive a stable, irreversible nonsecret scope hash from JWT identity claims.

    Returns None for opaque (non-JWT) tokens or tokens lacking stable subject claims
    so rotating session tokens never fragment trend history.
    """

    if not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3 or not parts[1]:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        claims = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(claims, dict):
        return None

    identity: dict[str, Any] = {}
    for key in _JWT_SCOPE_CLAIMS:
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            identity[key] = value.strip()
        elif (
            key == "aud"
            and isinstance(value, list)
            and all(isinstance(item, str) and item.strip() for item in value)
            and value
        ):
            identity[key] = sorted(item.strip() for item in value)

    if "oid" not in identity and "sub" not in identity:
        return None

    canonical = json.dumps(
        identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    digest = hashlib.sha256(f"jwt-scope-v1:{canonical}".encode("utf-8")).hexdigest()
    return f"jwt:{digest}"


def contains_secret(value: Any, secret: str) -> bool:
    """Iteratively check decoded JSON values and keys for an echoed credential."""

    if not secret:
        return False
    stack: list[Any] = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if secret in item:
                return True
        elif isinstance(item, dict):
            for key, entry in item.items():
                if isinstance(key, str) and secret in key:
                    return True
                stack.append(entry)
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return False


def load_fixture(path: Path) -> Any:
    """Load a JSON fixture response from disk."""

    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _extract_total(raw: dict[str, Any]) -> tuple[int | None, bool]:
    """Return a consistent explicit overall total and whether declared totals are valid."""

    totals: list[int] = []
    for key in TOTAL_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, bool):
            return None, False
        if isinstance(value, int):
            totals.append(value)
            continue
        if isinstance(value, str) and value.isdigit():
            try:
                totals.append(int(value))
            except ValueError:
                return None, False
            continue
        return None, False

    if not totals:
        return None, True
    if len(set(totals)) != 1:
        return None, False
    return totals[0], True


def _validated_records(items: list[Any]) -> list[dict[str, Any]] | None:
    """Return object records, rejecting lists containing any other JSON type."""

    if not all(isinstance(item, dict) for item in items):
        return None
    return list(items)


def extract_page_payload(raw: Any) -> PagePayload:
    """Extract records and total from supported API response shapes."""

    if isinstance(raw, list):
        records = _validated_records(raw)
        return PagePayload(
            records=records or [],
            total=None,
            raw=raw,
            schema_recognized=records is not None,
        )

    if not isinstance(raw, dict):
        return PagePayload(
            records=[], total=None, raw=raw, schema_recognized=False
        )

    total, total_is_valid = _extract_total(raw)
    if not total_is_valid:
        return PagePayload(
            records=[], total=None, raw=raw, schema_recognized=False
        )

    matched_keys = [key for key in RECORD_LIST_KEYS if key in raw]
    if len(matched_keys) > 1:
        return PagePayload(
            records=[], total=None, raw=raw, schema_recognized=False
        )

    if len(matched_keys) == 1:
        value = raw[matched_keys[0]]
        if isinstance(value, list):
            records = _validated_records(value)
            return PagePayload(
                records=records or [],
                total=total,
                raw=raw,
                schema_recognized=records is not None,
            )
        if isinstance(value, dict):
            nested = extract_page_payload(value)
            if nested.schema_recognized and (
                total is None or nested.total is None or total == nested.total
            ):
                nested_total = total if total is not None else nested.total
                return PagePayload(
                    records=nested.records,
                    total=nested_total,
                    raw=raw,
                    schema_recognized=True,
                )
            return PagePayload(
                records=[], total=total, raw=raw, schema_recognized=False
            )
        return PagePayload(
            records=[], total=total, raw=raw, schema_recognized=False
        )

    return PagePayload(
        records=[],
        total=total,
        raw=raw,
        schema_recognized=total == 0,
    )


def inspect_payload(raw: Any, *, source: str) -> dict[str, Any]:
    """Return a compact shape summary for inspect command output."""

    page = extract_page_payload(raw)
    first_record = page.records[0] if page.records else {}
    top_level_keys = list(raw.keys()) if isinstance(raw, dict) else None
    record_keys = sorted(first_record.keys()) if isinstance(first_record, dict) else []
    return {
        "source": source,
        "top_level_type": type(raw).__name__,
        "top_level_keys": top_level_keys,
        "record_count_in_payload": len(page.records),
        "reported_total": page.total,
        "schema_recognized": page.schema_recognized,
        "record_keys": record_keys,
    }


def _read_bounded_json(
    response: requests.Response,
    *,
    max_bytes: int,
    deadline: float | None = None,
) -> Any:
    """Read a streamed HTTP response within byte and deadline limits and decode JSON."""

    headers = getattr(response, "headers", None)
    if headers and isinstance(headers, dict) or hasattr(headers, "get"):
        content_length = headers.get("Content-Length") or headers.get("content-length")
        if isinstance(content_length, str) and content_length.strip().isdigit():
            if int(content_length.strip()) > max_bytes:
                raise ApiResourceLimitError(
                    f"API response Content-Length exceeds the {max_bytes}-byte limit."
                )

    chunks: list[bytes] = []
    total_bytes = 0
    for chunk in response.iter_content(chunk_size=65536):
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("API fetch deadline exceeded while reading response.")
        if not chunk:
            continue
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise ApiResourceLimitError(
                f"API page response exceeded the {max_bytes}-byte limit."
            )
        chunks.append(chunk)

    body = b"".join(chunks)
    try:
        return json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise requests.exceptions.JSONDecodeError(
            "Invalid JSON response body", "", 0
        ) from exc


class WorkflowApiClient:
    """Reusable keep-alive client for offset/take workflow APIs."""

    def __init__(
        self,
        config: DashboardConfig,
        *,
        bearer_token: str | None = None,
        before_request=None,
        deadline: float | None = None,
    ):
        self.config = config
        self._bearer_token = bearer_token or config.api_token
        self._session_scope = derive_session_scope(self._bearer_token)
        self._before_request = before_request
        self._deadline = deadline
        self._auth = _BearerAuth(self._bearer_token) if self._bearer_token else None
        self._session: requests.Session | None = None

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
        return self._session

    @operation("api.request")
    def fetch_page(
        self,
        *,
        offset: int = 0,
        take: int | None = None,
    ) -> PagePayload:
        if not is_secure_api_url(self.config.api_url):
            raise ApiConfigurationError(
                "Configure an HTTPS API endpoint without credentials, query parameters, or fragments."
            )
        if self._before_request is not None:
            self._before_request()
        if not self._bearer_token:
            raise ApiConfigurationError("WORKFLOW_API_TOKEN is required for --source api")

        deadline = self._deadline
        timeout: float = float(self.config.request_timeout_seconds)
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("API fetch deadline exceeded before request.")
            timeout = min(timeout, remaining)

        page_size = take or self.config.api_take
        params: list[tuple[str, Any]] = [("offset", offset), ("take", page_size)]
        params.extend(("statusFilters", status) for status in self.config.status_filters)
        headers = {
            k: v
            for k, v in self.config.headers.items()
            if k.casefold() != "authorization"
        }
        if self._auth is None:
            self._auth = _BearerAuth(self._bearer_token)

        session = self._get_session()
        response = session.get(
            self.config.api_url,
            headers=headers,
            params=params,
            auth=self._auth,
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )
        try:
            if type(response.status_code) is int and 100 <= response.status_code <= 599:
                emit("api.response", http_status=response.status_code)
            if 300 <= response.status_code < 400:
                raise ApiConfigurationError(
                    "API redirected instead of returning records; sign in again."
                )
            response.raise_for_status()
            raw = _read_bounded_json(
                response,
                max_bytes=self.config.max_response_bytes,
                deadline=deadline,
            )
            # Check the entire decoded envelope before inspection or export can consume it.
            if contains_secret(raw, self._bearer_token):
                raise ApiCredentialDisclosureError(
                    "The API response contained authentication material and was rejected."
                )
            return extract_page_payload(raw)
        finally:
            response.close()

    def close(self) -> None:
        """Release the session and credential references."""
        if self._auth is not None:
            self._auth.clear()
            self._auth = None
        if self._session is not None:
            self._session.close()
            self._session = None
        self._bearer_token = None

    @staticmethod
    def _record_id(record: dict[str, Any]) -> str | None:
        """Return a normalized package identity using the canonical ID aliases."""

        identity = record_identity(record)
        return identity.casefold() if identity is not None else None

    @classmethod
    def _validate_page_payload(
        cls, page: PagePayload, *, page_number: int
    ) -> None:
        """Reject unrecognized schemas and records without unambiguous scalar package IDs."""

        if not page.schema_recognized:
            raise PaginationIntegrityError(
                f"Page {page_number} response schema is unrecognized or malformed"
            )
        for index, record in enumerate(page.records, start=1):
            if not isinstance(record, dict):
                raise PaginationIntegrityError(
                    f"Page {page_number} record {index} is not an object"
                )
            if cls._record_id(record) is None:
                raise PaginationIntegrityError(
                    f"Page {page_number} record {index} has no package ID"
                )

    def _fetch_all_records_once(
        self, *, attempt: int, deadline: float
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Fetch and validate one complete pagination pass within configured bounds."""

        offset = 0
        take = self.config.api_take
        records: list[dict[str, Any]] = []
        record_ids: set[str] = set()
        total: int | None = None
        pages = 0
        previous_last_id: str | None = None

        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("API fetch deadline exceeded.")
            if pages >= self.config.max_pages:
                raise ApiResourceLimitError(
                    f"Pagination exceeded the configured limit of {self.config.max_pages} pages"
                )

            page = self.fetch_page(offset=offset, take=take)
            pages += 1
            self._validate_page_payload(page, page_number=pages)
            if page.total is not None:
                if page.total < 0:
                    raise PaginationIntegrityError(
                        f"Page {pages} reported a negative total ({page.total})"
                    )
                if page.total > self.config.max_records:
                    raise ApiResourceLimitError(
                        f"Reported total ({page.total}) exceeds configured limit "
                        f"of {self.config.max_records} records"
                    )
                if total is None:
                    total = page.total
                elif page.total != total:
                    raise PaginationIntegrityError(
                        f"Reported total changed from {total} to {page.total} "
                        f"on page {pages}"
                    )

            if not page.records:
                if total is not None and len(record_ids) != total:
                    raise PaginationIntegrityError(
                        f"Pagination ended at {len(record_ids)} unique records; "
                        f"reported total is {total}"
                    )
                break

            if len(records) + len(page.records) > self.config.max_records:
                raise ApiResourceLimitError(
                    f"Retrieved records exceeded configured limit of {self.config.max_records}"
                )

            page_ids: list[str] = []
            page_seen: set[str] = set()
            for record in page.records:
                record_id = self._record_id(record)
                assert record_id is not None
                if record_id in page_seen:
                    raise PaginationIntegrityError(
                        f"Page {pages} contains duplicate package ID {record_id}"
                    )
                page_seen.add(record_id)
                page_ids.append(record_id)

            if previous_last_id is not None and page_ids[0] == previous_last_id:
                raise PaginationIntegrityError(
                    f"Page-boundary overlap at offset {offset}: package ID "
                    f"{page_ids[0]} is both the prior page's last record and "
                    "the current page's first record"
                )

            cross_page_duplicates = record_ids.intersection(page_seen)
            if cross_page_duplicates:
                duplicate = sorted(cross_page_duplicates)[0]
                raise PaginationIntegrityError(
                    f"Page {pages} repeats package ID {duplicate} from an earlier page"
                )

            records.extend(page.records)
            record_ids.update(page_seen)
            previous_last_id = page_ids[-1]

            if total is not None:
                if len(record_ids) > total:
                    raise PaginationIntegrityError(
                        f"Retrieved {len(record_ids)} unique records, exceeding "
                        f"reported total {total}"
                    )
                if len(record_ids) == total:
                    break
                if len(page.records) < take:
                    raise PaginationIntegrityError(
                        f"Page {pages} returned only {len(page.records)} records "
                        f"while {total - len(record_ids)} reported records remain"
                    )

            offset += len(page.records)

        return records, {
            "pages": pages,
            "attempts": attempt,
            "requested_take": take,
            "reported_total": total,
            "retrieved_records": len(records),
            "unique_records": len(record_ids),
            "duplicate_records": 0,
            "pagination_validated": total is not None,
            "session_scope": self._session_scope,
        }

    @operation("api.fetch")
    def fetch_all_records(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Fetch all records, retrying one failed integrity check from offset zero."""

        previous_deadline = self._deadline
        effective_deadline = (
            previous_deadline
            if previous_deadline is not None
            else time.monotonic() + self.config.fetch_timeout_seconds
        )
        self._deadline = effective_deadline
        last_error: PaginationIntegrityError | None = None
        try:
            for attempt in (1, 2):
                try:
                    return self._fetch_all_records_once(
                        attempt=attempt, deadline=effective_deadline
                    )
                except ApiResourceLimitError:
                    emit("api.validate.failed")
                    raise
                except PaginationIntegrityError as exc:
                    emit("api.validate.failed")
                    last_error = exc
        finally:
            self._deadline = previous_deadline

        assert last_error is not None
        raise PaginationIntegrityError(
            f"Pagination validation failed after 2 attempts: {last_error}"
        ) from last_error


def records_from_source(
    source: str,
    config: DashboardConfig,
    *,
    allow_partial_fixture: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any], Any]:
    """Load and validate records from fixture or live API."""

    if source == "fixture":
        raw = load_fixture(config.fixture_path)
        page = extract_page_payload(raw)
        WorkflowApiClient._validate_page_payload(page, page_number=1)
        seen_ids: set[str] = set()
        for record in page.records:
            record_id = WorkflowApiClient._record_id(record)
            assert record_id is not None
            if record_id in seen_ids:
                raise PaginationIntegrityError(
                    f"Fixture contains duplicate package ID {record_id}"
                )
            seen_ids.add(record_id)
        if page.total is not None:
            if page.total < 0:
                raise PaginationIntegrityError(
                    f"Fixture reported a negative total ({page.total})"
                )
            if not allow_partial_fixture and len(page.records) != page.total:
                raise PaginationIntegrityError(
                    f"Fixture contains {len(page.records)} unique records; "
                    f"declared total is {page.total}"
                )
        meta = {
            "pages": 1,
            "attempts": 1,
            "requested_take": None,
            "reported_total": page.total,
            "retrieved_records": len(page.records),
            "unique_records": len(seen_ids),
            "duplicate_records": 0,
            "pagination_validated": False,
        }
        return page.records, meta, raw

    client = WorkflowApiClient(config)
    try:
        records, meta = client.fetch_all_records()
        return records, meta, {"records": records}
    finally:
        client.close()
