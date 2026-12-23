import pandas as pd

from workflow_dashboard.config import DEFAULT_DASHBOARD_TITLE
from workflow_dashboard.generation import (
    MAX_DASHBOARD_SLUG_LENGTH,
    _run_output_paths,
)


def test_dashboard_outputs_share_title_based_filename(tmp_path) -> None:
    generated_at = pd.Timestamp("2026-07-21T16:30:45.123456Z")

    csv_path, html_path, xlsx_path = _run_output_paths(
        tmp_path,
        generated_at,
        "Transfer Credit Executive Overview",
    )

    assert csv_path.name == "normalized_records_2026-07-21_12-30-45-123456_EDT.csv"
    expected_stem = (
        "transfer_credit_executive_overview_2026-07-21_12-30-45-123456_EDT"
    )
    assert html_path.name == f"{expected_stem}.html"
    assert xlsx_path.name == f"{expected_stem}.xlsx"
    assert html_path.parent == xlsx_path.parent == csv_path.parent


def test_dashboard_filename_has_safe_fallback(tmp_path) -> None:
    _, html_path, xlsx_path = _run_output_paths(
        tmp_path,
        pd.Timestamp("2026-07-21T16:30:45Z"),
        "---",
    )

    assert html_path.name.startswith("workflow_dashboard_")
    assert xlsx_path.name.startswith("workflow_dashboard_")


def test_default_dashboard_title_slug_is_preserved_verbatim(tmp_path) -> None:
    generated_at = pd.Timestamp("2026-09-30T16:00:00Z")
    _, html_path, xlsx_path = _run_output_paths(
        tmp_path,
        generated_at,
        DEFAULT_DASHBOARD_TITLE,
    )

    expected_slug = "transfer_credit_evaluation_executive_dashboard"
    assert len(expected_slug) == 46
    assert len(expected_slug) <= MAX_DASHBOARD_SLUG_LENGTH
    timestamp = "2026-09-30_12-00-00-000000_EDT"
    assert html_path.name == f"{expected_slug}_{timestamp}.html"
    assert xlsx_path.name == f"{expected_slug}_{timestamp}.xlsx"


def test_long_custom_dashboard_title_slug_is_bounded_without_trailing_underscore(
    tmp_path,
) -> None:
    generated_at = pd.Timestamp("2026-09-30T16:00:00Z")
    title = ("a" * 49) + " " + ("b" * 130)
    assert len(title) == 180

    _, html_path, xlsx_path = _run_output_paths(tmp_path, generated_at, title)

    timestamp = "2026-09-30_12-00-00-000000_EDT"
    html_slug = html_path.name.removesuffix(f"_{timestamp}.html")
    xlsx_slug = xlsx_path.name.removesuffix(f"_{timestamp}.xlsx")
    assert html_slug == xlsx_slug == "a" * 49
    assert len(html_slug) <= MAX_DASHBOARD_SLUG_LENGTH
    assert not html_slug.endswith("_")
    assert html_path.suffix == ".html"
    assert xlsx_path.suffix == ".xlsx"
