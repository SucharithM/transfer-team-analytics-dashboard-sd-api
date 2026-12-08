# Metric reference

## Core definitions

- **Case** means one evaluation package, identified by Package ID. A student
  can have several cases.
- **Completion** requires the normalized workflow step `End`. Cases at all
  other steps are open, regardless of status.
- **Backlog** includes open cases with a valid age above the configured
  threshold. At the seven-day default, a case must be older than seven days.
- **Age and idle time** measure elapsed time since `submissionDate` and last
  activity, respectively. Age includes inactivity and spans workflow steps.
- **Completion date** is estimated from `lastActivityDate` for cases at `End`
  because the API omits a completion timestamp. Later activity can change it.
- **Timezone** is `America/New_York`, including daylight saving. Zone-less API
  timestamps use this zone. Normalized CSV timestamps use UTC.

## Staff attribution and compatibility

Staff charts show original submitters with eligible cases, merging names that
differ only in capitalization or spacing. Blank names use `Missing Name Data`.
The heatmap uses cases with valid submission dates. Set `WORKFLOW_TEAM_MEMBERS`
or desktop `team_members` to assign chart colors in list order.

Workbook sheet names, CSV columns, metric keys, source statuses, and environment
variables are stable across presentation wording changes.

## Historical trend definitions

Trend series group snapshots by a metric-definition hash covering source, workflow
and status filters, included workflows, thresholds, submitter grouping, and
timezone. Charts use the latest run per Eastern calendar day. SQLite and workbook
history retain every eligible run.

Increment `METRIC_DEFINITION_VERSION` in `workflow_dashboard/history.py` when
populations or formulas change. Presentation and app version changes share the
existing series. Schema versions are independent. Archive incompatible databases
before running the new version, which rejects them without mutation.

## Numeric precision

Analytics, history, and normalized CSV retain full precision. Displayed
durations and averages round half up to one decimal (`23.05` becomes `23.1`).
CSV prefixes formula-like strings with an apostrophe. Excel stores source
strings as literal text.

Donut percentages use all chart cases, including slices hidden with the legend.
The status chart combines spelling variants such as `NeedsReview` and `Needs Review`.

Normalized data retains negative durations. Observations flag future timestamps
and activity before submission. Invalid timing stays in inventory totals and
is excluded from affected medians, maxima, aging, valid-data counts, and dated
activity metrics. A negative submission-to-activity interval invalidates the
completion duration. Completion counts still use any otherwise valid inferred date.

## Median completeness

Open-age and idle medians use all open cases as the coverage denominator. Age
requires a valid non-negative duration. Idle time requires a parsed activity
timestamp no later than the report time and, when submission is present, no
earlier than submission. Below 95% coverage by default, the report shows
**Insufficient Data** and valid/total counts. Otherwise, coverage is available
in help and the audit workbook.

`WORKFLOW_MIN_WAIT_COMPLETENESS`, `WORKFLOW_MIN_IDLE_COMPLETENESS`, and
`WORKFLOW_MIN_COMPLETION_COMPLETENESS` accept values from 0 to 1. **Age By
Step** checks each step separately and shows **Insufficient Data** with
valid/total counts for under-covered steps. Bars show step medians and the
reference line shows the overall median. Valid zero durations remain zero.

Monthly completion volume counts all eligible `End` cases. Completion-time
medians require both timestamps and a valid non-negative interval. Low coverage
suppresses the median only. The workbook retains snapshot age coverage and
monthly completion coverage from history.

## Aging and action groups

Workflow aging uses lower-inclusive day bands `[0, 3)`, `[3, 7)`, `[7, 14)`,
`[14, 30)`, `[30, 60)`, and `[60, infinity)`. Missing or invalid ages count
toward step totals and appear in hover counts outside the bands.

The age × idle-time matrix uses backlog, aged-case, and stale thresholds of
7, 14, and 3 days by default. A case counts as idle once time since its last
update reaches the stale threshold. Axes use a square-root scale labeled in
days. The coverage line accounts for cases excluded for invalid timing. Action
groups list Package ID, Item Label, workflow step, age, idle time, and last
activity in Eastern time.
Item Label can contain student names and institutions.

## Evaluation-type summary

Labels require three nonempty pipe-delimited fields
(`evaluation type | person | institution`). The summary uses the type with any
trailing `Transcript Evaluation` removed. Malformed labels use `Unclassified`.
Case Observations and exports retain full labels. See [Security](../SECURITY.md).

The table shows total, open, and completed cases. Completion rate divides
completed cases by total cases. Open age runs from submission to report time.
Completion time runs from submission to valid last activity at or before report
time for `End` cases. Each type applies completeness thresholds to its medians.
