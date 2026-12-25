import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pytest
import requests

from workflow_dashboard import __main__ as cli
from workflow_dashboard import api_client as api_client_module
from workflow_dashboard import diagnostics
from workflow_dashboard.api_client import (
    ApiResourceLimitError,
    PagePayload,
    PaginationIntegrityError,
    WorkflowApiClient,
    extract_page_payload,
    records_from_source,
)
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.normalization import normalize_records


def _record(record_id: object, *, key: str = "packageID") -> dict[str, object]:
    return {key: record_id}


def _client(*, take: int = 100) -> WorkflowApiClient:
    return WorkflowApiClient(DashboardConfig(api_token="test-token", api_take=take))


def _recognized_page(
    records: list[dict[str, object]],
    *,
    total: int | None,
    raw: object = None,
) -> PagePayload:
    return PagePayload(
        records=records,
        total=total,
        raw=raw,
        schema_recognized=True,
    )


def test_list_payload_does_not_infer_an_overall_total() -> None:
    page = extract_page_payload([_record("one"), _record("two")])

    assert len(page.records) == 2
    assert page.total is None
    assert page.schema_recognized is True


@pytest.mark.parametrize(
    "raw",
    [
        {"unexpected": "shape"},
        {"arbitrary": []},
        {"total": 1},
        {"total": "not-a-number", "records": []},
        {"records": ["not-an-object"]},
        None,
        "not-an-envelope",
    ],
)
def test_unrecognized_or_malformed_payloads_are_flagged(raw) -> None:
    page = extract_page_payload(raw)

    assert page.records == []
    assert page.schema_recognized is False


@pytest.mark.parametrize(
    ("raw", "expected_total"),
    [
        ([], None),
        ({"items": []}, None),
        ({"data": {"records": []}}, None),
        ({"total": 0}, 0),
        ({"Item1": "0"}, 0),
    ],
)
def test_supported_empty_payloads_are_recognized(raw, expected_total) -> None:
    page = extract_page_payload(raw)

    assert page.records == []
    assert page.total == expected_total
    assert page.schema_recognized is True


def test_inspection_reports_schema_recognition() -> None:
    summary = cli.inspect_payload({"unexpected": "shape"}, source="api")

    assert summary["schema_recognized"] is False


@pytest.mark.parametrize("outer,inner", [(1, 2), (2, 1), (0, 1)])
def test_conflicting_nested_totals_abort_fetch(monkeypatch, outer, inner):
    client = _client()
    page = extract_page_payload({"total": outer, "data": {
        "total": inner, "records": [_record("one")],
    }})
    assert not page.schema_recognized
    monkeypatch.setattr(client, "fetch_page", lambda **kwargs: page)
    with pytest.raises(PaginationIntegrityError):
        client.fetch_all_records()


@pytest.mark.parametrize("outer,inner", [(1, 1), (None, 1), (1, None)])
def test_consistent_nested_totals_remain_supported(outer, inner):
    nested = {"records": [_record("one")]}
    if inner is not None:
        nested["total"] = inner
    raw = {"data": nested}
    if outer is not None:
        raw["total"] = outer
    page = extract_page_payload(raw)
    assert page.schema_recognized
    assert page.total == 1


@pytest.mark.parametrize("missing", [None, "", "  ", "null", "nan"])
def test_valid_fallback_id_survives_fetch_and_normalization(monkeypatch, missing):
    record = {"packageID": missing, "ID": " Real-ID "}
    client = _client()
    monkeypatch.setattr(client, "fetch_page", lambda **kwargs:
                        extract_page_payload({"total": 1, "records": [record]}))
    records, meta = client.fetch_all_records()
    normalized = normalize_records(records, DashboardConfig(),
                                   generated_at=pd.Timestamp("2026-11-03T17:00:00Z"))
    assert meta["pagination_validated"]
    assert normalized.iloc[0]["record_id"] == "Real-ID"


def test_overfilled_pages_advance_by_actual_response_length(monkeypatch) -> None:
    client = _client(take=100)
    calls: list[int] = []

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        calls.append(offset)
        page_sizes = {0: 101, 101: 101, 202: 3}
        records = [_record(index) for index in range(offset, offset + page_sizes[offset])]
        return _recognized_page(records, total=205, raw={})

    monkeypatch.setattr(client, "fetch_page", fetch_page)

    records, meta = client.fetch_all_records()

    assert calls == [0, 101, 202]
    assert len(records) == 205
    assert len({record["packageID"] for record in records}) == 205
    assert meta == {
        "pages": 3,
        "attempts": 1,
        "requested_take": 100,
        "reported_total": 205,
        "retrieved_records": 205,
        "unique_records": 205,
        "duplicate_records": 0,
        "pagination_validated": True,
        "session_scope": None,
    }


def test_unknown_total_continues_through_short_page_until_empty(monkeypatch) -> None:
    client = _client(take=100)
    calls: list[int] = []
    pages = {
        0: [_record("one"), _record("two")],
        2: [_record("three")],
        3: [],
    }

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        calls.append(offset)
        return _recognized_page(
            pages[offset], total=None, raw=pages[offset]
        )

    monkeypatch.setattr(client, "fetch_page", fetch_page)

    records, meta = client.fetch_all_records()

    assert calls == [0, 2, 3]
    assert [record["packageID"] for record in records] == ["one", "two", "three"]
    assert meta["reported_total"] is None
    assert meta["unique_records"] == 3
    assert meta["pagination_validated"] is False


def test_explicit_zero_total_is_a_validated_empty_result(monkeypatch) -> None:
    client = _client()

    monkeypatch.setattr(
        client,
        "fetch_page",
        lambda *, offset, take: extract_page_payload({"total": 0}),
    )

    records, meta = client.fetch_all_records()

    assert records == []
    assert meta["reported_total"] == 0
    assert meta["pagination_validated"] is True


def test_boundary_overlap_restarts_the_full_fetch_once(monkeypatch) -> None:
    client = _client(take=2)
    calls: list[int] = []
    passes = 0

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        nonlocal passes
        calls.append(offset)
        if offset == 0:
            passes += 1
            return _recognized_page(
                [_record("one"), _record("two")], total=3, raw={}
            )
        if passes == 1:
            return _recognized_page(
                [_record("two"), _record("three")], total=3, raw={}
            )
        return _recognized_page([_record("three")], total=3, raw={})

    monkeypatch.setattr(client, "fetch_page", fetch_page)

    records, meta = client.fetch_all_records()

    assert calls == [0, 2, 0, 2]
    assert [record["packageID"] for record in records] == ["one", "two", "three"]
    assert meta["attempts"] == 2


@pytest.mark.parametrize(
    ("take", "fetch_page", "message"),
    [
        (
            2,
            lambda offset, take: _recognized_page(
                records=[_record("one"), _record("one")], total=2, raw={}
            ),
            "duplicate package ID",
        ),
        (
            2,
            lambda offset, take: _recognized_page(
                records=[{"packageName": "missing"}], total=1, raw={}
            ),
            "has no package ID",
        ),
        (
            2,
            lambda offset, take: _recognized_page(
                records=[_record(offset), _record(offset + 1)],
                total=4 if offset == 0 else 3,
                raw={},
            ),
            "Reported total changed",
        ),
        (
            2,
            lambda offset, take: _recognized_page(
                records=[_record("one"), _record("two"), _record("three")],
                total=2,
                raw={},
            ),
            "exceeding reported total",
        ),
        (
            3,
            lambda offset, take: _recognized_page(
                records=[_record("one"), _record("two")], total=4, raw={}
            ),
            "reported records remain",
        ),
        (
            2,
            lambda offset, take: _recognized_page(
                records=[_record("one"), _record("two")] if offset == 0 else [],
                total=4,
                raw={},
            ),
            "Pagination ended",
        ),
        (
            2,
            lambda offset, take: _recognized_page(
                records=(
                    [_record("one"), _record("two")]
                    if offset == 0
                    else [_record("three"), _record("one")]
                ),
                total=4,
                raw={},
            ),
            "repeats package ID",
        ),
    ],
)
def test_integrity_failures_retry_once_then_raise(
    monkeypatch, take, fetch_page, message
) -> None:
    client = _client(take=take)
    offsets: list[int] = []

    def tracked_fetch_page(*, offset: int, take: int) -> PagePayload:
        offsets.append(offset)
        return fetch_page(offset, take)

    monkeypatch.setattr(client, "fetch_page", tracked_fetch_page)

    with pytest.raises(PaginationIntegrityError, match=message):
        client.fetch_all_records()

    assert offsets.count(0) == 2


def test_package_id_lookup_is_case_insensitive_and_uses_known_aliases(monkeypatch) -> None:
    client = _client(take=2)

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        return _recognized_page(
            records=[_record(" ONE ", key="PACKAGEid"), _record("two", key="requestId")],
            total=2,
            raw={},
        )

    monkeypatch.setattr(client, "fetch_page", fetch_page)

    records, meta = client.fetch_all_records()

    assert len(records) == 2
    assert meta["unique_records"] == 2


def test_unrecognized_schema_retries_once_then_raises(monkeypatch) -> None:
    client = _client()
    calls = 0

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        nonlocal calls
        calls += 1
        return extract_page_payload({"unexpected": "shape"})

    monkeypatch.setattr(client, "fetch_page", fetch_page)

    with pytest.raises(PaginationIntegrityError, match="schema is unrecognized"):
        client.fetch_all_records()

    assert calls == 2


def test_fixture_source_rejects_unrecognized_schema(tmp_path) -> None:
    fixture_path = tmp_path / "unknown.json"
    fixture_path.write_text('{"unexpected": "shape"}', encoding="utf-8")
    config = DashboardConfig(fixture_path=fixture_path)

    with pytest.raises(PaginationIntegrityError, match="schema is unrecognized"):
        records_from_source("fixture", config)


def test_cli_integrity_failure_writes_no_outputs_or_history(
    monkeypatch, tmp_path, capsys
) -> None:
    output_dir = tmp_path / "outputs"
    history_db = tmp_path / "history.sqlite"

    def fail_records_from_source(source, config):
        raise PaginationIntegrityError("duplicate IDs remain")

    monkeypatch.setattr(cli, "records_from_source", fail_records_from_source)
    args = argparse.Namespace(
        source="api",
        output_dir=output_dir,
        fixture_path=None,
        history_db=history_db,
    )

    assert cli.run_command(args) == 2
    output = capsys.readouterr().out
    assert "incomplete or malformed records" in output
    assert "duplicate IDs remain" not in output
    assert not output_dir.exists()
    assert not history_db.exists()


def test_cli_unrecognized_success_response_writes_no_outputs_or_history(
    monkeypatch, tmp_path, capsys
) -> None:
    output_dir = tmp_path / "outputs"
    history_db = tmp_path / "history.sqlite"
    config = DashboardConfig(
        api_token="test-token",
        output_dir=output_dir,
        history_db_path=history_db,
    )

    monkeypatch.setattr(cli, "load_config", lambda **kwargs: config)
    monkeypatch.setattr(
        WorkflowApiClient,
        "fetch_page",
        lambda self, *, offset, take: extract_page_payload(
            {"unexpected": "shape"}
        ),
    )
    args = argparse.Namespace(
        source="api",
        output_dir=output_dir,
        fixture_path=None,
        history_db=history_db,
    )

    assert cli.run_command(args) == 2
    assert "incomplete or malformed records" in capsys.readouterr().out
    assert not output_dir.exists()
    assert not history_db.exists()


def test_concurrent_pagination_preserves_order_and_beats_sequential_latency(
    monkeypatch,
) -> None:
    total = 95
    take = 10
    delay_seconds = 0.05
    all_records = [_record(f"pkg-{idx:04d}") for idx in range(total)]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            qs = parse_qs(urlparse(self.path).query)
            offset = int(qs.get("offset", ["0"])[0])
            page_take = int(qs.get("take", [str(take)])[0])
            time.sleep(delay_seconds)
            batch = all_records[offset : min(offset + page_take, total)]
            body = json.dumps({"Item1": total, "Item2": batch}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(api_client_module, "is_secure_api_url", lambda url: True)
    url = f"http://127.0.0.1:{port}/flow/api/user-dashboard/packages"
    try:
        seq_client = WorkflowApiClient(
            DashboardConfig(
                api_url=url,
                api_token="synthetic-token",
                api_take=take,
                api_concurrency=1,
            )
        )
        t0 = time.perf_counter()
        seq_records, seq_meta = seq_client.fetch_all_records()
        seq_elapsed = time.perf_counter() - t0
        seq_client.close()

        events: list[dict[str, object]] = []
        conc_client = WorkflowApiClient(
            DashboardConfig(
                api_url=url,
                api_token="synthetic-token",
                api_take=take,
                api_concurrency=4,
            )
        )
        with diagnostics.capture(events.append, bounded=True):
            t1 = time.perf_counter()
            conc_records, conc_meta = conc_client.fetch_all_records()
            conc_elapsed = time.perf_counter() - t1
        assert len(conc_client._sessions) >= 2
        conc_client.close()
        assert conc_client._sessions == []
    finally:
        server.shutdown()
        server.server_close()

    assert conc_records == seq_records == all_records
    assert conc_meta == seq_meta
    assert conc_meta["pages"] == 10
    assert conc_meta["pagination_validated"] is True
    assert conc_elapsed < seq_elapsed * 0.65
    response_events = [e for e in events if e["code"] == "api.response"]
    assert len(response_events) == 10
    assert all(e["details"].get("http_status") == 200 for e in response_events)


def test_concurrent_429_downgrades_to_sequential_and_propagates_persistent_429(
    monkeypatch,
) -> None:
    total = 24
    take = 2
    lock = threading.Lock()
    active = 0
    max_in_fallback = 0
    saw_429 = False
    in_fallback = False
    fallback_offsets: list[int] = []

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        nonlocal active, max_in_fallback, saw_429, in_fallback
        with lock:
            active += 1
            trigger_429 = not saw_429 and offset == 4
            if trigger_429:
                saw_429 = True
            elif saw_429 and offset == 4:
                in_fallback = True
            if in_fallback:
                fallback_offsets.append(offset)
                if active > max_in_fallback:
                    max_in_fallback = active
        try:
            time.sleep(0.01)
            if trigger_429:
                resp = SimpleNamespace(status_code=429, headers={"Retry-After": "0"})
                raise requests.HTTPError("rate limited", response=resp)
            batch = [_record(f"r-{idx}") for idx in range(offset, min(offset + take, total))]
            return _recognized_page(batch, total=total, raw={})
        finally:
            with lock:
                active -= 1

    client = WorkflowApiClient(
        DashboardConfig(api_token="tok", api_take=take, api_concurrency=4)
    )
    monkeypatch.setattr(client, "fetch_page", fetch_page)
    records, meta = client.fetch_all_records()

    assert saw_429 is True
    assert in_fallback is True
    assert max_in_fallback == 1
    assert fallback_offsets == list(range(4, total, take))
    assert [r["packageID"] for r in records] == [f"r-{i}" for i in range(total)]
    assert meta["pages"] == total // take
    assert meta["attempts"] == 1
    assert meta["pagination_validated"] is True

    # Persistent 429 after downgrade to sequential must propagate HTTPError cleanly.
    persistent_client = WorkflowApiClient(
        DashboardConfig(api_token="tok", api_take=take, api_concurrency=4)
    )

    def always_429_after_zero(*, offset: int, take: int) -> PagePayload:
        if offset == 0:
            return _recognized_page([_record("r-0"), _record("r-1")], total=10, raw={})
        resp = SimpleNamespace(status_code=429, headers={"Retry-After": "0"})
        raise requests.HTTPError("still limited", response=resp)

    monkeypatch.setattr(persistent_client, "fetch_page", always_429_after_zero)
    with pytest.raises(requests.HTTPError) as exc_info:
        persistent_client.fetch_all_records()
    assert exc_info.value.response.status_code == 429


def test_concurrent_max_pages_aborts_before_worker_fanout(monkeypatch) -> None:
    calls: list[int] = []
    client = WorkflowApiClient(
        DashboardConfig(api_token="tok", api_take=2, api_concurrency=4, max_pages=2)
    )

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        calls.append(offset)
        return _recognized_page(
            [_record(f"p-{offset}"), _record(f"p-{offset + 1}")],
            total=10,
            raw={},
        )

    monkeypatch.setattr(client, "fetch_page", fetch_page)
    with pytest.raises(ApiResourceLimitError, match="2 pages"):
        client.fetch_all_records()
    assert calls == [0]


def test_concurrent_integrity_failure_retries_sequentially_on_attempt_two(
    monkeypatch,
) -> None:
    calls: list[tuple[int, int]] = []
    lock = threading.Lock()
    passes = 0
    active = 0
    attempt2_max_active = 0

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        nonlocal passes, active, attempt2_max_active
        with lock:
            if offset == 0:
                passes += 1
            current_pass = passes
            calls.append((current_pass, offset))
            active += 1
            if current_pass == 2 and active > attempt2_max_active:
                attempt2_max_active = active
        try:
            time.sleep(0.01)
            if current_pass == 1 and offset == 4:
                # Duplicate ID from page 0 triggers PaginationIntegrityError on attempt 1.
                return _recognized_page([_record("p-0"), _record("p-5")], total=8, raw={})
            return _recognized_page(
                [_record(f"p-{offset}"), _record(f"p-{offset + 1}")],
                total=8,
                raw={},
            )
        finally:
            with lock:
                active -= 1

    client = WorkflowApiClient(
        DashboardConfig(api_token="tok", api_take=2, api_concurrency=4)
    )
    monkeypatch.setattr(client, "fetch_page", fetch_page)
    records, meta = client.fetch_all_records()

    assert [r["packageID"] for r in records] == [f"p-{i}" for i in range(8)]
    assert meta["attempts"] == 2
    assert attempt2_max_active == 1
    assert [off for p, off in calls if p == 2] == [0, 2, 4, 6]


def test_concurrent_cancellation_halts_unstarted_offsets(monkeypatch) -> None:
    cancelled = threading.Event()
    calls: list[int] = []
    lock = threading.Lock()

    def before_request() -> None:
        if cancelled.is_set():
            raise RuntimeError("cancelled")

    client = WorkflowApiClient(
        DashboardConfig(api_token="tok", api_take=2, api_concurrency=3),
        before_request=before_request,
    )

    def fetch_page(*, offset: int, take: int) -> PagePayload:
        client._run_before_request()
        with lock:
            calls.append(offset)
        if offset == 2:
            cancelled.set()
            raise RuntimeError("cancelled")
        time.sleep(0.02)
        return _recognized_page(
            [_record(f"p-{offset}"), _record(f"p-{offset + 1}")],
            total=40,
            raw={},
        )

    monkeypatch.setattr(client, "fetch_page", fetch_page)
    with pytest.raises(RuntimeError, match="cancelled"):
        client.fetch_all_records()
    # Out of 20 pages total, only page 0 plus the initial concurrent window should run.
    assert len(calls) < 10
