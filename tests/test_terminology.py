"""Presentation changes must respect configured semantics and audit compatibility."""
import html
from dataclasses import replace

import pandas as pd
import pytest
from openpyxl import load_workbook

from workflow_dashboard.analytics import build_analytics
from workflow_dashboard.config import DashboardConfig, load_config
from workflow_dashboard.dashboard_content import COMPLETION_DATE_NOTE
from workflow_dashboard.dashboard_html import render_dashboard
from workflow_dashboard.desktop import desktop_config
from workflow_dashboard.excel_export import export_workbook
from workflow_dashboard.history import build_metric_definition
from .test_analytics_cohorts import GENERATED_AT, sample_cases


def _render(tmp_path, config, df=None):
    df = sample_cases() if df is None else df
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    path = tmp_path / 'dashboard.html'
    render_dashboard(df=df, analytics=analytics, history=pd.DataFrame(),
                     owner_history=pd.DataFrame(), output_path=path)
    return analytics, path.read_text(encoding='utf-8')


@pytest.mark.parametrize('title', ['Transfer Credit Evaluation Executive Dashboard', 'Review <Cases> & Timing'])
def test_browser_title_is_exact_configured_title_and_escaped(tmp_path, title):
    _, markup = _render(tmp_path, DashboardConfig(dashboard_title=title))
    assert f'<title>{html.escape(title)}</title>' in markup
    assert f'<h1>{html.escape(title)}</h1>' in markup
    assert 'Dashboard Dashboard' not in markup


def test_report_labels_are_shared_by_cli_desktop_and_rendered_copy(tmp_path, monkeypatch):
    labels = {
        'university_name': 'Lakeside <University>',
        'office_name': 'Office of Records & Registration',
        'team_name': "Student's {Review} Team",
        'dashboard_title': 'Case Review & Timing',
    }
    env = tmp_path / '.env'
    settings = tmp_path / 'settings.toml'
    for key in labels:
        monkeypatch.delenv(f'WORKFLOW_{key.upper()}', raising=False)
    env.write_text(''.join(f'WORKFLOW_{k.upper()}="{v}"\n' for k, v in labels.items()), encoding="utf-8")
    settings.write_text('workflow_filter = "Example"\n' +
                        ''.join(f'{k} = "{v}"\n' for k, v in labels.items()), encoding="utf-8")
    cli = load_config(env_file=env)
    desktop = desktop_config(settings)
    for config in (cli, desktop):
        assert {key: getattr(config, key) for key in labels} == labels

    analytics, markup = _render(tmp_path, cli)
    office = html.escape(cli.office_name)
    team = html.escape(cli.team_name)
    assert f'<span class="university-name">{html.escape(cli.university_name)}</span>' in markup
    for selector in ('university-team', 'report-about-meta'):
        assert f'<span class="{selector}">{office} · {team}</span>' in markup
    assert f'<span class="eyebrow">{team}</span>' in markup
    guide = markup.split('<dialog class="workflow-guide"', 1)[1].split('</dialog>', 1)[0]
    assert guide.count(team) == 5  # subtitle, steps 1, 3 and 6, report details
    assert guide.count(office) == 3  # step 2, report details and description
    assert f'<h1>{html.escape(cli.dashboard_title)}</h1>' in markup
    assert analytics.dashboard_title == cli.dashboard_title
    assert 'UMass Lowell' not in markup
    assert 'Registrar' not in markup
    assert 'Transfer Credit Team' not in markup
    assert 'Transfer Credits Team' not in markup
    monkeypatch.setenv('WORKFLOW_TEAM_NAME', 'Override Team')
    assert load_config(env_file=env).team_name == 'Override Team'
    assert desktop_config(settings).team_name == cli.team_name


@pytest.mark.parametrize('key', ['university_name', 'office_name', 'team_name', 'dashboard_title'])
@pytest.mark.parametrize('value', ['"   "', '123'])
def test_desktop_rejects_invalid_report_labels(tmp_path, key, value):
    settings = tmp_path / 'settings.toml'
    settings.write_text(f'workflow_filter = "Example"\n{key} = {value}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        desktop_config(settings)


def test_nondefault_threshold_copy_matches_backlog_boundary(tmp_path):
    config = DashboardConfig(backlog_age_days=8, old_age_days=20, stale_idle_days=5)
    analytics, markup = _render(tmp_path, config)
    assert 'old-outsider' not in set(analytics.backlog.record_id)  # exactly eight days
    assert 'Backlog trend — open cases over 8 days' in markup
    assert 'Cases at exactly 8 days are not yet backlog' in markup
    assert 'The 20-day marker highlights longer-running cases' in markup
    assert 'idle means no update for 5 days or more' in markup
    assert 'Age unavailable in hover details. Backlog means open for more than 8 days since submission.' in markup
    assert '{backlog_age_days' not in markup
    assert '{old_age_days' not in markup
    assert '{stale_idle_days' not in markup
    assert markup.count(COMPLETION_DATE_NOTE) == 2


def test_presentation_context_does_not_change_metrics_or_definition(tmp_path):
    config = DashboardConfig()
    df = sample_cases()
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    metrics_before = dict(analytics.snapshot_metrics)
    tables_before = {key: table.copy(deep=True) for key, table in analytics.chart_tables.items()}
    definition_before = build_metric_definition(config, df, source='fixture').definition_hash
    render_dashboard(df=df, analytics=analytics, history=pd.DataFrame(),
                     owner_history=pd.DataFrame(), output_path=tmp_path / 'dashboard.html')
    assert analytics.snapshot_metrics == metrics_before
    for key, table in tables_before.items():
        pd.testing.assert_frame_equal(analytics.chart_tables[key], table)
    renamed = replace(config, dashboard_title='New label', university_name='New University',
                      office_name='New Office', team_name='New Team')
    assert build_metric_definition(renamed, df, source='fixture').definition_hash == definition_before


def test_summary_copy_changes_without_renaming_audit_tabs_or_columns(tmp_path):
    analytics, markup = _render(tmp_path, DashboardConfig())
    path = tmp_path / 'audit.xlsx'
    export_workbook(df=sample_cases(), analytics=analytics, history=pd.DataFrame(),
                    owner_history=pd.DataFrame(), output_path=path)
    workbook = load_workbook(path, read_only=True)
    assert workbook.sheetnames == ['Summary', 'Normalized Records', 'In The Works',
                                  'Backlog', 'Age By Step', 'Submitted By Activity', 'Daily Closures',
                                  'Closed By Month', 'Exceptions', 'History Trends',
                                  'Owner History', 'Completion History']
    assert workbook['Summary']['A5'].value == 'Open Cases'
    assert workbook['Summary']['A8'].value == 'Median Case-Open Age'
    assert workbook['Summary']['A9'].value == 'Typical Idle Time'
    assert '<span>Median open age</span>' in markup
    assert [c.value for c in next(workbook['Daily Closures'].rows)] == [
        'closed_date', 'closed_count', 'rolling_7_day_avg']
    for field, label in (
        ('owner', 'Submitter'),
        ('step_name', 'Workflow step'),
        ('age_days', 'Case age'),
        ('idle_days', 'Idle time'),
        ('submitted_at', 'Case submitted'),
        ('record_id', 'Package ID'),
    ):
        assert f'data-field="{field}"' in markup
        assert f'<span>{label}</span>' in markup
    assert 'Selected cases' in markup
    assert 'Median completion time' in markup
    assert 'from case submission to the last recorded update' in markup
    assert 'Typical Time in Final Step' not in markup
    for misleading in ('current-step', 'at their current step', 'entering End',
                       'Entered Current Step', 'Time in Step'):
        assert misleading.casefold() not in markup.casefold()
    workbook.close()
