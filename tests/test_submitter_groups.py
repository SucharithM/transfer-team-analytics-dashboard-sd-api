"""Staff inventory must reconcile while preserving meaningful submitter groups."""
import math
from dataclasses import replace

import pandas as pd

from workflow_dashboard import theme

from workflow_dashboard.analytics import (
    _submitted_by_date_activity,
    _submitter_counts,
    _submitter_names,
    build_analytics,
)
from workflow_dashboard.config import DashboardConfig
from workflow_dashboard.dashboard_content import action_bucket_labels
from workflow_dashboard.dashboard_html import _category_color, _workload_bar_chart, _age_idle_action_matrix_chart
from workflow_dashboard.history import (
    build_metric_definition,
    load_history,
    prepare_snapshot,
    store_prepared_snapshot,
    store_snapshot,
)
from .test_analytics_cohorts import GENERATED_AT, sample_cases


def test_submitter_counts_keep_all_names_and_group_spelling_variants_and_missing():
    df = pd.DataFrame({'owner': [' Team, Member ', 'team,  member', 'Outside A',
                                 'Outside B', None, '', '   ', pd.NA]})
    table = _submitter_counts(_submitter_names(df))
    assert table.set_index('owner')['count'].to_dict() == {
        'Team, Member': 2, 'Outside A': 1, 'Outside B': 1, 'Missing Name Data': 4}
    assert table['count'].sum() == len(df)
    assert _submitter_counts(_submitter_names(df.drop(columns='owner'))).set_index('owner')['count'].to_dict() == {
        'Missing Name Data': 8}


def test_dated_staff_groups_include_only_observed_eligible_pairs():
    date = GENERATED_AT - pd.Timedelta(days=1)
    df = pd.DataFrame({'owner': ['Team', 'Outside', None, 'Missing Date', 'Future Date'],
                       'submitted_at': [date, date - pd.Timedelta(days=1), date,
                                        pd.NaT, GENERATED_AT + pd.Timedelta(days=1)]})
    table = _submitted_by_date_activity(df, _submitter_names(df), GENERATED_AT)
    assert table.groupby('owner')['count'].sum().to_dict() == {
        'Team': 1, 'Outside': 1, 'Missing Name Data': 1}
    assert table['count'].sum() == 3
    assert table['count'].eq(0).sum() == 0
    assert len(table) == 3


def test_missing_submitter_color_is_fixed_and_named_submitters_get_colors():
    order = DashboardConfig().team_members
    assert _category_color('Missing Name Data', 'staff', category_order=order) == theme.value("staff-missing")
    table = _submitter_counts(_submitter_names(pd.DataFrame({'owner': ['External', None, order[0]]})))
    chart = _workload_bar_chart(table, 'owner', 'count', 'Staff', color_dimension='staff_uniform', category_order=order)
    labels = [label.replace('<br>', ' ') for label in chart.data[0].y]
    colors = dict(zip(labels, chart.data[0].marker.color))
    named_labels = [label for label in labels if label != 'Missing Name Data']
    assert [colors[label] for label in named_labels] == list(
        theme.generate_shades(theme.value("workload-staff"), len(named_labels))
    )
    assert colors['Missing Name Data'] == theme.value("workload-staff-missing")
    assert sum(chart.data[0].x) == 3


def test_new_staff_definition_round_trips_groups_without_mixing_old_series(tmp_path):
    df = sample_cases()
    df.loc[df.index[0], 'owner'] = None
    config = DashboardConfig()
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    definition = build_metric_definition(config, df, source='fixture')
    assert definition.metric_definition_version == 13
    assert definition.values['metrics']['submitter_grouping'] == 'individual_submitters_and_not_recorded'
    db = tmp_path / 'history.sqlite'
    store_snapshot(db, analytics, definition, source='fixture')
    _, owners, _ = load_history(db, source='fixture', definition_hash=definition.definition_hash)
    assert {'Outside, Person', 'Missing Name Data'}.issubset(set(owners.owner))
    assert owners.in_the_works_count.sum() == len(analytics.in_the_works)
    old_hash = build_metric_definition(config, df, source='fixture', metric_definition_version=11).definition_hash
    old_history, _, _ = load_history(db, source='fixture', definition_hash=old_hash)
    assert old_history.empty


def test_earlier_missing_name_labels_keep_the_same_history_series(tmp_path):
    df = sample_cases()
    df.loc[df.index[0], 'owner'] = None
    config = DashboardConfig()
    analytics = build_analytics(df, config=config, generated_at=GENERATED_AT)
    definition = build_metric_definition(config, df, source='fixture')
    prepared = prepare_snapshot(analytics, definition, source='fixture')
    earlier = replace(prepared, owner_counts=(("Not recorded", 1),))
    db = tmp_path / 'history.sqlite'
    store_prepared_snapshot(db, earlier)
    current = store_snapshot(db, analytics, definition, source='fixture')

    snapshots, owners, _ = load_history(db, source='fixture', definition_hash=definition.definition_hash)
    assert set(snapshots.run_id) == {prepared.run_id, current}
    missing = owners.loc[owners.owner.eq('Missing Name Data')]
    assert set(missing.run_id) == {prepared.run_id, current}
    assert missing.in_the_works_count.tolist() == [1, 1]
    assert 'Not recorded' not in set(owners.owner)


def test_action_day_labels_match_nondefault_threshold_in_plot_and_hover():
    analytics = build_analytics(
        sample_cases(),
        config=DashboardConfig(backlog_age_days=8, stale_idle_days=4, old_age_days=16),
        generated_at=GENERATED_AT,
    )
    chart = _age_idle_action_matrix_chart(analytics.chart_tables['age_idle_action_matrix'])
    labels = action_bucket_labels(8)
    assert labels['young_active'] == 'Up to 8 days · Active'
    assert labels['backlog_stale'] == 'Over 8 days · Idle'
    annotations = [a.text for a in chart.layout.annotations]
    assert "Backlog >8 days" in annotations
    assert "Idle ≥4 days" in annotations
    assert "16-day age reference" in annotations
    priority_region, = [shape for shape in chart.layout.shapes if shape.type == "rect"]
    assert priority_region.x0 == math.sqrt(8)
    assert priority_region.y0 == math.sqrt(4)
    from workflow_dashboard.dashboard_html import _age_idle_action_matrix_card
    card = _age_idle_action_matrix_card('', analytics.chart_tables['age_idle_action_matrix'])
    assert 'Up to 8 days · Active' in card
    assert 'Over 8 days · Idle' in card
    for trace in chart.data:
        for row in trace.customdata:
            assert row[6] == labels[row[5]]
