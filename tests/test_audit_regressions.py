"""Regression cases from the repository audit."""
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from workflow_dashboard import __version__
from workflow_dashboard.config import DashboardConfig, load_config
from workflow_dashboard.desktop import desktop_config
from workflow_dashboard.charts.aging import aging_by_step_chart as _aging_by_step_chart
from workflow_dashboard.generation import generate_dashboard
from workflow_dashboard.history import build_metric_definition, load_history, store_snapshot
from .test_analytics_cohorts import build_sample_analytics


def test_decimal_aging_bar_keeps_raw_values_and_shared_display_strings():
    fig = _aging_by_step_chart(
        pd.DataFrame({'step_name': ['Review'], 'age_days': [23.15], 'age_valid_count': [1], 'age_total_count': [1]}),
        overall_age_days=23.15,
    )
    assert list(fig.data[0].x) == [23.15]
    assert fig.data[0].customdata[0][0] == '23.2 days'
    annotations = [a.text for a in fig.layout.annotations]
    assert '23.2 days' in annotations
    assert 'Overall median: 23.2 days' in annotations


def test_case_only_workflow_changes_keep_saved_history(tmp_path):
    config = DashboardConfig(workflow_filter='Example')
    first = build_metric_definition(config, pd.DataFrame({'workflow_name': ['Example']}), source='api')
    second = build_metric_definition(config, pd.DataFrame({'workflow_name': [' EXAMPLE ', 'example']}), source='api')
    assert first.definition_hash == second.definition_hash
    db = tmp_path / 'history.sqlite'
    run = store_snapshot(db, build_sample_analytics(), first, source='api', pagination_validated=True)
    history, _, _ = load_history(db, source='api', definition_hash=second.definition_hash)
    assert list(history.run_id) == [run]


def test_unusable_date_and_control_text_still_generate_all_outputs(tmp_path):
    config = DashboardConfig(output_dir=tmp_path / 'reports', history_db_path=tmp_path / 'history.sqlite',
                             dashboard_title='Dashboard\x0bTitle')
    record = {'packageID': 'one', 'workflowName': 'Example', 'stepName': 'Review',
              'packageName': 'Evaluation\x0bName | Demo Person | Demo School',
              'submissionDate': '0001-01-01T00:00:00', 'lastActivityDate': '2026-11-01T12:00:00Z'}
    result = generate_dashboard(config, [record], {'pagination_validated': True},
                                generated_at=pd.Timestamp('2026-11-03T18:00:00Z'))
    assert all(Path(result['outputs'][kind]).is_file() for kind in ('html', 'excel', 'csv'))
    csv = pd.read_csv(result['outputs']['csv'])
    assert pd.isna(csv.loc[0, 'submitted_at'])
    assert csv.loc[0, 'item_label'] == record['packageName']
    workbook = load_workbook(result['outputs']['excel'])
    try:
        assert workbook['Summary']['A1'].value == 'DashboardTitle'
        rows = list(workbook['Normalized Records'].values)
        assert rows[1][rows[0].index('item_label')] == 'EvaluationName | Demo Person | Demo School'
    finally:
        workbook.close()


@pytest.mark.parametrize('value', [-1, float('nan'), float('inf'), True, '7'])
def test_invalid_backlog_threshold_is_rejected(value):
    with pytest.raises(ValueError, match='backlog_age_days'):
        DashboardConfig(backlog_age_days=value)


def test_desktop_rejects_invalid_backlog_before_signin(tmp_path):
    settings = tmp_path / 'settings.toml'
    settings.write_text('workflow_filter="Example"\nbacklog_age_days=-1\n', encoding='utf-8')
    with pytest.raises(ValueError, match='backlog_age_days'):
        desktop_config(settings)
    assert replace(DashboardConfig(), backlog_age_days=0).backlog_age_days == 0


@pytest.mark.parametrize('field,value', [
    ('stale_idle_days', 0),
    ('stale_idle_days', True),
    ('old_age_days', -1),
    ('old_age_days', '14'),
])
def test_invalid_integer_thresholds_are_rejected(field, value):
    with pytest.raises(ValueError, match=field):
        DashboardConfig(**{field: value})


@pytest.mark.parametrize('raw_take', ['abc', '0', '-5'])
def test_load_config_rejects_invalid_api_take(monkeypatch, tmp_path, raw_take):
    monkeypatch.setenv('WORKFLOW_API_TAKE', raw_take)
    with pytest.raises(ValueError, match='WORKFLOW_API_TAKE'):
        load_config(env_file=tmp_path / 'missing.env')


def test_load_config_threshold_overrides_and_default_definition_hash(monkeypatch, tmp_path):
    env_file = tmp_path / 'missing.env'
    for var in (
        'WORKFLOW_API_TAKE',
        'WORKFLOW_BACKLOG_AGE_DAYS',
        'WORKFLOW_STALE_IDLE_DAYS',
        'WORKFLOW_OLD_AGE_DAYS',
    ):
        monkeypatch.delenv(var, raising=False)

    default_cfg = load_config(env_file=env_file)
    assert default_cfg.backlog_age_days == 7.0
    assert default_cfg.stale_idle_days == 3
    assert default_cfg.old_age_days == 14
    sample_df = pd.DataFrame({'workflow_name': ['Example']})
    default_def = build_metric_definition(default_cfg, sample_df, source='api')
    assert default_def.metric_definition_version == 15
    assert default_def.definition_hash == build_metric_definition(
        DashboardConfig(), sample_df, source='api'
    ).definition_hash
    assert default_def.definition_hash == (
        '22b0b28cc3d1de77a95cbd8b8f87f00dda65868c91ee6f10c1fc55959aa74a88'
    )

    monkeypatch.setenv('WORKFLOW_BACKLOG_AGE_DAYS', '0')
    monkeypatch.setenv('WORKFLOW_STALE_IDLE_DAYS', '5')
    monkeypatch.setenv('WORKFLOW_OLD_AGE_DAYS', '21')
    custom_cfg = load_config(env_file=env_file)
    assert custom_cfg.backlog_age_days == 0.0
    assert custom_cfg.stale_idle_days == 5
    assert custom_cfg.old_age_days == 21


@pytest.mark.parametrize('var,value', [
    ('WORKFLOW_BACKLOG_AGE_DAYS', '-1'),
    ('WORKFLOW_BACKLOG_AGE_DAYS', 'nan'),
    ('WORKFLOW_BACKLOG_AGE_DAYS', 'abc'),
    ('WORKFLOW_STALE_IDLE_DAYS', '0'),
    ('WORKFLOW_OLD_AGE_DAYS', '-2'),
])
def test_load_config_rejects_invalid_threshold_env_vars(monkeypatch, tmp_path, var, value):
    monkeypatch.setenv(var, value)
    with pytest.raises(ValueError, match=var):
        load_config(env_file=tmp_path / 'missing.env')


def test_user_agent_matches_package_version(tmp_path):
    expected_ua = f'workflow-operations-dashboard/{__version__}'
    assert load_config(env_file=tmp_path / 'missing.env').headers['User-Agent'] == expected_ua
    settings = tmp_path / 'settings.toml'
    settings.write_text('workflow_filter="Example"\n', encoding='utf-8')
    assert desktop_config(settings).headers['User-Agent'] == expected_ua


@pytest.mark.parametrize('value', [0, -1, 17, True, '4'])
def test_invalid_api_concurrency_is_rejected(value):
    with pytest.raises(ValueError, match='api_concurrency'):
        DashboardConfig(api_concurrency=value)


@pytest.mark.parametrize('raw', ['0', '-2', '17', 'abc'])
def test_load_config_rejects_invalid_api_concurrency(monkeypatch, tmp_path, raw):
    monkeypatch.setenv('WORKFLOW_API_CONCURRENCY', raw)
    with pytest.raises(ValueError, match='WORKFLOW_API_CONCURRENCY'):
        load_config(env_file=tmp_path / 'missing.env')


def test_desktop_and_cli_api_concurrency_validation_and_v15_hash(monkeypatch, tmp_path):
    monkeypatch.setenv('WORKFLOW_API_CONCURRENCY', '8')
    cfg = load_config(env_file=tmp_path / 'missing.env')
    assert cfg.api_concurrency == 8
    sample_df = pd.DataFrame({'workflow_name': ['Example']})
    assert build_metric_definition(cfg, sample_df, source='api').definition_hash == (
        '22b0b28cc3d1de77a95cbd8b8f87f00dda65868c91ee6f10c1fc55959aa74a88'
    )

    valid_settings = tmp_path / 'valid.toml'
    valid_settings.write_text('workflow_filter="Example"\napi_concurrency = 6\n', encoding='utf-8')
    assert desktop_config(valid_settings).api_concurrency == 6

    for bad_line in ('api_concurrency = 0', 'api_concurrency = 17', 'api_concurrency = true', 'api_concurrency = "4"'):
        bad_settings = tmp_path / 'bad.toml'
        bad_settings.write_text(f'workflow_filter="Example"\n{bad_line}\n', encoding='utf-8')
        with pytest.raises(ValueError, match='api_concurrency'):
            desktop_config(bad_settings)
