import json
import pandas as pd
from workflow_dashboard.dashboard_observations import (
    observation_table_html as _table_html,
)
from workflow_dashboard.dashboard_sections import (
    age_idle_action_matrix_card as _age_idle_action_matrix_card,
)
from workflow_dashboard.dashboard_observations import observation_controls
from .test_age_idle_action_matrix import _analytics, _case


def test_observations_have_readable_statuses_and_complete_filters():
    rows = pd.DataFrame([dict(record_id='A', item_label='A <label>', step_name='Review', status='InProgress', owner='Submitter', age_days=20, idle_days=4, exception_reasons='Idle >= 3 days')])
    markup = _table_html(rows)
    assert 'In Progress' in markup
    assert markup.index('data-field="record_id"') < markup.index('data-field="exception_reasons"') < markup.index('data-field="age_days"') < markup.index('data-field="step_name"')
    controls = observation_controls(rows)
    for label in ('Search', 'Workflow step', 'Status', 'Submitter', 'All observations', 'Idle ≥ 3 days'):
        assert label in controls
    assert 'data-item-label="A &lt;label&gt;"' in markup


def test_risk_drilldown_includes_label_without_changing_hover_fields():
    table = _analytics([_case('A', age_days=30, idle_days=8, item_label='<student>')]).chart_tables['age_idle_action_matrix']
    markup = _age_idle_action_matrix_card('', table)
    payload = json.loads(markup.split('id="age-idle-action-data">')[1].split('</script>')[0])
    assert payload[0]['item_label'] == '<student>'
    assert '<th>Item label</th>' in markup


def test_pastel_labels_and_outlines_have_sufficient_contrast():
    from workflow_dashboard import theme
    from workflow_dashboard.charts.common import CATEGORY_TOKENS
    def luminance(color):
        rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                   for w, v in zip((.2126, .7152, .0722), rgb))
    def ratio(first, second):
        low, high = sorted([luminance(theme.value(first)), luminance(theme.value(second))])
        return (high + .05) / (low + .05)
    for background in [*CATEGORY_TOKENS, *(f'risk-{i}' for i in range(1, 7))]:
        assert ratio('text', background) >= 4.5
        assert ratio('primary-dark', background) >= 3


def test_missing_filter_options_and_labels_are_safe():
    rows = pd.DataFrame({'record_id': ['A'], 'item_label': [None], 'status': [None],
                         'owner': [None], 'step_name': [None], 'exception_reasons': ['Missing status']})
    markup = observation_controls(rows)
    assert 'No status' in markup
    assert 'Missing Name Data' in markup
    assert 'No step' in markup
    assert 'data-item-label=""' in _table_html(rows)
    assert '<td data-field="owner" class="is-missing">Missing Name Data</td>' in _table_html(rows)


def test_workflow_role_colors_stay_consistent_when_counts_change():
    from workflow_dashboard.charts.workload import workload_bar_chart as _workload_bar_chart
    def colors(counts):
        chart = _workload_bar_chart(
            pd.DataFrame({'step': ['Transcript Evaluator', 'Faculty Evaluator - Initial Review'], 'count': counts}),
            'step', 'count', 'Steps', color_dimension='workflow_role',
        )
        return dict(zip((label.replace('<br>', ' ') for label in chart.data[0].y), chart.data[0].marker.color))
    assert colors([5, 2]) == colors([2, 5])
    assert len(set(colors([5, 2]).values())) == 2
