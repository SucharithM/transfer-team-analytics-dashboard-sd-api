import pytest

from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_content import (
    CHART_CONTENT,
    EVALUATION_TYPE_TABLE,
    KPI_CONTENT,
    PROCESS_GUIDE_DEFINITIONS,
    PresentationContext,
    SECTION_CONTENT,
    SUBMISSION_ACTIVITY_NOTE,
    WORKFLOW_LEGEND,
    WORKFLOW_PHASES,
    WORKBOOK,
)
from workflow_dashboard.dashboard_components import (
    kpi_html as _kpi_html,
    process_guide_html as _process_guide_html,
)

from .test_analytics_cohorts import GENERATED_AT, sample_cases

EXPECTED_KPI_KEYS = {
    "total_records",
    "in_the_works",
    "cases_closed_today",
    "total_cases_closed",
    "typical_wait_time",
    "typical_idle_time",
    "notable_observations",
}

EXPECTED_CHART_KEYS = {
    "in_the_works_by_step",
    "status_mix",
    "aging_by_step",
    "workflow_aging_matrix",
    "age_idle_action_matrix",
    "owner_workload",
    "submitted_by_workload",
    "submitted_by_date_activity",
    "closed_by_month",
    "backlog_trend",
    "daily_closures",
    "age_trend",
    "recent_closures",
}


def test_content_catalog_covers_all_dashboard_components() -> None:
    assert set(KPI_CONTENT) == EXPECTED_KPI_KEYS
    assert set(CHART_CONTENT) == EXPECTED_CHART_KEYS
    assert all(
        item.label.strip()
        and item.format_help(
            valid_count=1,
            total_count=1,
            minimum_completeness="95%",
        ).strip()
        for item in KPI_CONTENT.values()
    )
    assert all(
        item.title.strip() and item.help_text.strip() for item in CHART_CONTENT.values()
    )
    assert set(SECTION_CONTENT) == {
        "overview",
        "operations",
        "risk",
        "evaluation_types",
        "staff",
        "trends",
        "exceptions",
    }
    assert set(WORKBOOK.sheet_names) == {
        "summary",
        "normalized_records",
        "in_the_works",
        "backlog",
        "submitted_by_activity",
        "aging_by_step",
        "daily_closures",
        "closed_by_month",
        "exceptions",
        "history_trends",
        "owner_history",
        "completion_history",
    }


def test_current_open_chart_titles_and_age_help_match_dashboard_presentation() -> None:
    assert CHART_CONTENT["in_the_works_by_step"].title == "Current open cases"
    assert CHART_CONTENT["status_mix"].title == "Cases by status"
    assert "reached End appear as Completed" in CHART_CONTENT["status_mix"].help_text
    assert SECTION_CONTENT["overview"].eyebrow == ""
    assert SECTION_CONTENT["operations"].eyebrow == ""
    assert SECTION_CONTENT["risk"].eyebrow == ""
    assert SECTION_CONTENT["risk"].title == "Risk Overview"
    assert SECTION_CONTENT["evaluation_types"].eyebrow == ""
    assert SECTION_CONTENT["evaluation_types"].title == "Evaluation Types"
    assert SECTION_CONTENT["trends"].eyebrow == ""
    assert SECTION_CONTENT["trends"].title == "Workflow Trends"
    assert SECTION_CONTENT["staff"].eyebrow == ""
    assert SECTION_CONTENT["staff"].title == "Submission Activity"
    assert not (SECTION_CONTENT["staff"].description or "").endswith(".")
    assert "returned by the API" in SUBMISSION_ACTIVITY_NOTE
    assert "not a measure of employee productivity" in SUBMISSION_ACTIVITY_NOTE
    assert CHART_CONTENT["submitted_by_workload"].title == "Submission volume by staff"
    assert (
        CHART_CONTENT["submitted_by_date_activity"].title
        == "Cases submitted by staff and date"
    )
    assert CHART_CONTENT["daily_closures"].title == "Daily completed cases"
    assert CHART_CONTENT["closed_by_month"].title == "Cases completed by month"
    assert (
        CHART_CONTENT["backlog_trend"].title
        == "Backlog trend — open cases over {backlog_age_days:g} days"
    )
    assert CHART_CONTENT["age_trend"].title == "Median open-case age trend"
    assert EVALUATION_TYPE_TABLE.title == "Evaluation progress"
    assert "Completed cases have reached End" in (EVALUATION_TYPE_TABLE.help_text)
    assert EVALUATION_TYPE_TABLE.header_labels["total_count"] == "Total cases"
    assert set(EVALUATION_TYPE_TABLE.header_labels) == {
        "evaluation_type",
        "total_count",
        "in_progress_count",
        "completed_count",
        "completion_rate",
        "backlog_summary",
        "median_open_age_summary",
        "median_completion_summary",
    }
    assert CHART_CONTENT["owner_workload"].title == "Open cases by submitter"
    assert "valid/total" not in CHART_CONTENT["aging_by_step"].help_text
    assert "completeness" not in CHART_CONTENT["aging_by_step"].help_text
    assert (
        "Cases with missing or negative ages" in CHART_CONTENT["workflow_aging_matrix"].help_text
    )
    assert (
        CHART_CONTENT["age_idle_action_matrix"].title
        == "Open cases by age and activity"
    )
    assert "since submission" in (CHART_CONTENT["age_idle_action_matrix"].help_text)
    assert "Select a group or dot" in (
        CHART_CONTENT["age_idle_action_matrix"].help_text
    )
    assert CHART_CONTENT["recent_closures"].title == "Cases completed — last 7 days"
    assert "last report saved" in CHART_CONTENT["backlog_trend"].help_text
    assert "last report saved" in CHART_CONTENT["age_trend"].help_text


def test_process_guide_uses_case_flow_order() -> None:
    assert [item.title for item in WORKFLOW_LEGEND.items] == [
        "Transcript Evaluator",
        "Faculty Evaluator – Initial Review",
        "Transcript Evaluator – Post-Faculty Review",
        "Transcript Evaluator – Pending Student Syllabi",
        "Faculty Evaluator – Second Review",
        "Transcript Evaluator – Final Review",
    ]


def test_process_guide_copy_phases_and_dynamic_thresholds() -> None:
    assert WORKFLOW_LEGEND.eyebrow == ""
    assert WORKFLOW_LEGEND.title == "Process guide"
    assert not WORKFLOW_LEGEND.description.endswith(".")
    phase_indices = [idx for phase in WORKFLOW_PHASES for idx in phase.step_indices]
    assert phase_indices == list(range(len(WORKFLOW_LEGEND.items)))
    assert len(PROCESS_GUIDE_DEFINITIONS) == 4

    markup = _process_guide_html(
        PresentationContext(backlog_age_days=9, old_age_days=21, stale_idle_days=4)
    )
    assert 'data-role="transcript"' in markup
    assert 'data-role="faculty"' in markup
    assert "Completed (End)" in markup
    assert "Backlog: open &gt; 9 days" in markup
    assert "Aged: 21+ days" in markup
    assert "Idle: 4+ days" in markup
    assert "<dt>Submission activity</dt>" in markup
    assert "not a measure of employee productivity" in markup


def test_dynamic_kpi_help_uses_named_content_values() -> None:
    help_text = KPI_CONTENT["typical_wait_time"].format_help(
        valid_count=1,
        total_count=10,
        minimum_completeness="95%",
    )

    assert "Based on 1 of 10 cases" in help_text
    assert "at least 95% have usable dates" in help_text
    assert "Median means the middle value" in help_text
    assert "including time without activity" in help_text


def test_content_mappings_are_read_only() -> None:
    with pytest.raises(TypeError):
        KPI_CONTENT["new_kpi"] = KPI_CONTENT["total_records"]  # type: ignore[index]


def test_kpi_actions_use_stable_keys_and_labels_remain_display_copy() -> None:
    analytics = build_analytics(
        sample_cases(),
        config=DashboardConfig(),
        generated_at=GENERATED_AT,
    )

    observations = next(
        kpi for kpi in analytics.kpis if kpi.key == "notable_observations"
    )
    kpi_markup = _kpi_html(analytics)

    assert observations.label == "Notable Observations"
    assert kpi_markup.count('href="#problem-rows-table"') == 1


def test_executive_help_avoids_technical_and_timezone_jargon():
    help_texts = [item.help_text for item in CHART_CONTENT.values()] + [
        EVALUATION_TYPE_TABLE.help_text
    ]
    for text in help_texts:
        for phrase in (
            "Eastern",
            "calendar day",
            "square-root",
            "configured",
            "suppressed",
            "interval",
            "completeness",
        ):
            assert phrase not in text


def test_observation_chips_preserve_labels_and_escape_html():
    import pandas as pd
    from workflow_dashboard.dashboard_observations import (
        observation_table_html as _table_html,
    )

    statuses = ["In Progress", "InProgress", "Needs Review", "NeedsReview", "Completed",
                '<Unknown & "pending">', None, pd.NA, float("nan"), ""]
    markup = _table_html(pd.DataFrame({
        "status": statuses,
        "step_name": ['<Workflow & "review">'] * 6 + [None, pd.NA, float("nan"), ""],
        "exception_reasons": ["Idle >= 3 days; Missing submitter"] * 6 + [None, pd.NA, float("nan"), ""],
    }))
    assert markup.count('class="observation-step"') == 6
    assert markup.count('class="role-dot" data-role="other"') == 6
    assert markup.count('class="observation-status status-progress"') == 2
    assert markup.count('class="observation-status status-review"') == 2
    assert markup.count('class="observation-status status-completed"') == 1
    assert markup.count('class="observation-status status-unknown"') == 1
    assert 'observation-status-dot' not in markup
    assert markup.count('data-reason-kind="timing">Idle ≥ 3 days</span>') == 6
    assert markup.count('data-reason-kind="data">Missing submitter</span>') == 6
    for label in ["In Progress", "Needs Review", "Completed"]:
        assert f">{label}</span>" in markup
    assert '&lt;Unknown &amp; &quot;pending&quot;&gt;' in markup
    assert '&lt;Workflow &amp; &quot;review&quot;&gt;' in markup
    assert '<Unknown' not in markup and '<Workflow' not in markup
    assert markup.count('<td data-field="step_name"></td><td data-field="status"></td>') == 4
    assert markup.count('<tr data-package-id=') == len(statuses)
    assert 'style=' not in markup
    assert '<col data-field="step_name">' in markup
    assert '<col data-field="status">' in markup
    assert markup.index('data-field="step_name"') < markup.index('data-field="status"')
    assert 'empty-table' in _table_html(pd.DataFrame())


def test_overview_reuses_metrics_and_seven_complete_days(monkeypatch, tmp_path):
    import pandas as pd
    from workflow_dashboard import dashboard_html
    from workflow_dashboard.charts import embed
    from .test_analytics_cohorts import GENERATED_AT, sample_cases

    cases = sample_cases()
    analytics = build_analytics(cases, config=DashboardConfig(backlog_age_days=9), generated_at=GENERATED_AT)
    figures = {}

    def capture(fig, **kwargs):
        figures[kwargs['div_id']] = fig
        return ''

    monkeypatch.setattr(embed, 'to_html', capture)
    history = pd.DataFrame({
        'generated_at': pd.date_range(end=GENERATED_AT, periods=40, freq='D'),
        'backlog_count': range(40),
        'median_age_days': [2] * 40,
    })
    dashboard_html.render_dashboard(
        df=cases,
        analytics=analytics,
        history=history,
        owner_history=pd.DataFrame(),
        output_path=tmp_path / 'overview.html',
    )
    assert len(figures) == 14
    assert not hasattr(dashboard_html, '_plot_divs')
    assert 'plot-overview-backlog' not in figures
    assert 'plot-backlog-trend' in figures
    weekly = figures['plot-overview-completions'].data[0]
    assert len(weekly.x) == 7
    assert pd.Timestamp(weekly.x[-1]).date() < GENERATED_AT.tz_convert('America/New_York').date()
    markup = _kpi_html(analytics)
    assert 'older than 9 days' in markup
    assert f'<strong>{analytics.snapshot_metrics["backlog_count"]:,}</strong>' in markup
    assert 'kpi-help-backlog' in markup
    assert len(analytics.kpis) == 7


@pytest.mark.parametrize('backlog,idle,expected', [(7, 3, 2), (9, 4, 1), (7, 100, 0)])
def test_overview_actions_count_eligible_cases_and_use_configured_threshold(backlog, idle, expected):
    import re
    from workflow_dashboard.dashboard_components import (
        overview_actions_html as _overview_actions_html,
    )
    from .test_age_idle_action_matrix import _case, _analytics

    cases = [
        _case('recent-backlog', age_days=8, idle_days=3),
        _case('older-backlog', age_days=10, idle_days=4),
        _case('active', age_days=8, idle_days=2),
        _case('missing-age', age_days=None, idle_days=4),
        _case('missing-idle', age_days=10, idle_days=None),
        _case('future', age_days=-1, idle_days=3),
        _case('invalid-idle', age_days=10, idle_days=-1),
    ]
    analytics = _analytics(cases, DashboardConfig(backlog_age_days=backlog, stale_idle_days=idle))
    markup = _overview_actions_html(analytics)
    assert re.findall(r'class="action-count">([^<]+)', markup) == [str(expected), str(len(analytics.exceptions))]
    assert f'activity for {idle}+ days' in markup
    assert ('href="#action-group-backlog_stale"' in markup) == bool(expected)
    assert ('aria-disabled="true"' in markup) == (expected == 0)
    assert 'href="#problem-rows-table"' in markup


def test_embed_figures_validates_inventory_and_is_order_independent() -> None:
    import plotly.graph_objects as go
    from workflow_dashboard.charts.embed import (
        FIGURE_ORDER,
        embed_figures,
        validate_figure_inventory,
    )
    from workflow_dashboard.dashboard_assets import ScriptRegistry

    base_figures = {key: go.Figure() for key in FIGURE_ORDER}
    permuted_figures = {key: go.Figure() for key in reversed(FIGURE_ORDER)}

    scripts_a = ScriptRegistry()
    scripts_b = ScriptRegistry()
    divs_a = embed_figures(base_figures, scripts=scripts_a)
    divs_b = embed_figures(permuted_figures, scripts=scripts_b)
    assert list(divs_a) == list(FIGURE_ORDER)
    assert divs_a == divs_b
    assert scripts_a.policy() == scripts_b.policy()

    # Missing key rejected.
    missing = dict(base_figures)
    missing.pop(FIGURE_ORDER[-1])
    with pytest.raises(ValueError, match="Missing required figure keys"):
        validate_figure_inventory(missing)

    # Unexpected key rejected.
    extra = {**base_figures, "unexpected_chart": go.Figure()}
    with pytest.raises(ValueError, match="Unexpected figure keys"):
        validate_figure_inventory(extra)

    # Repeated inventory entry rejected.
    with pytest.raises(ValueError, match="Repeated figure inventory entries"):
        validate_figure_inventory(base_figures, expected_order=(*FIGURE_ORDER, FIGURE_ORDER[0]))

    # Duplicate derived div ID (e.g. a_b vs a-b) rejected.
    with pytest.raises(ValueError, match="Duplicate derived plot div IDs"):
        validate_figure_inventory(
            {"a_b": go.Figure(), "a-b": go.Figure()},
            expected_order=("a_b", "a-b"),
        )


def test_real_renderer_validates_figure_inventory_before_key_projection(monkeypatch) -> None:
    import pandas as pd
    import plotly.graph_objects as go
    from workflow_dashboard import dashboard_html
    from workflow_dashboard.charts.embed import FIGURE_ORDER
    from .test_age_idle_action_matrix import _analytics, _case

    analytics = _analytics([_case("c1", age_days=5, idle_days=1)], DashboardConfig())
    original_builder = dashboard_html._build_report_figures

    # 1. Injecting an unexpected figure key into the original mapping must raise ValueError, not drop it.
    monkeypatch.setattr(
        dashboard_html,
        "_build_report_figures",
        lambda *args, **kwargs: {
            **original_builder(*args, **kwargs),
            "unexpected_chart": go.Figure(),
        },
    )
    with pytest.raises(ValueError, match="Unexpected figure keys"):
        dashboard_html._plot_components(analytics, pd.DataFrame())

    # 2. Removing the first required key must raise validation ValueError, not raw KeyError.
    monkeypatch.setattr(
        dashboard_html,
        "_build_report_figures",
        lambda *args, **kwargs: {
            k: v
            for k, v in original_builder(*args, **kwargs).items()
            if k != FIGURE_ORDER[0]
        },
    )
    with pytest.raises(ValueError, match="Missing required figure keys"):
        dashboard_html._plot_components(analytics, pd.DataFrame())


def test_build_report_figures_type_hints_resolve_cleanly() -> None:
    import typing
    import plotly.graph_objects as go
    from workflow_dashboard import dashboard_content, dashboard_html

    hints = typing.get_type_hints(dashboard_html._build_report_figures)
    assert hints["chart_content"] == dict[str, dashboard_content.ChartContent]
    assert hints["staff_activity_views"] == dict[str, go.Figure]
    assert hints["return"] == dict[str, go.Figure]


def test_overview_header_intro_comes_from_page_content_and_is_escaped(monkeypatch) -> None:
    from dataclasses import replace
    from workflow_dashboard import dashboard_content, dashboard_sections

    analytics = build_analytics(sample_cases(), config=DashboardConfig(), generated_at=GENERATED_AT)
    divs = {"overview_steps": "<div></div>", "overview_completions": "<div></div>"}

    default_markup = dashboard_sections.render_overview_section(
        analytics, divs, open_role_legend=""
    )
    assert (
        '<p class="header-intro">A clear snapshot of transfer credit workload, '
        "progress, and cases to review.</p>"
    ) in default_markup

    custom_intro = 'Snapshot of <workload> & "cases" to review.'
    monkeypatch.setattr(
        dashboard_content,
        "PAGE",
        replace(dashboard_content.PAGE, header_intro=custom_intro),
    )
    custom_markup = dashboard_sections.render_overview_section(
        analytics, divs, open_role_legend=""
    )
    assert (
        '<p class="header-intro">Snapshot of &lt;workload&gt; &amp; &quot;cases&quot; '
        "to review.</p>"
    ) in custom_markup
