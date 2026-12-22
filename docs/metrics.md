# Metric reference

## Core definitions

A case is one evaluation package identified by Package ID; a single student can
have multiple cases. A case counts as completed only when its normalized
workflow step is `End`. Cases at all other steps are open, regardless of status.

Backlog counts open cases whose valid age exceeds the configured threshold
(strictly greater than 7 days by default). Age measures elapsed time since
`submissionDate`, and idle time measures elapsed time since last activity; age
includes inactivity and spans workflow steps.

Because the API has no completion timestamp, completion dates are estimated
from `lastActivityDate` for cases at `End` and can shift if later activity is
recorded. Dashboard timestamps use `America/New_York` (including daylight
saving), which is also assumed for zone-less API timestamps. Normalized CSV
timestamps use UTC.

## Staff attribution

Staff views group eligible cases by original submitter, merging names that
differ only in capitalization or whitespace. Blank submitters map to
`Missing Name Data` and appear below named staff. Non-blank submitter text in
the `Missing Name Data` collision family is mapped with a reversible,
population-independent shift (case- and whitespace-insensitively): literal
`Missing Name Data` maps to `Missing Name Data (named)`, literal
`Missing Name Data (named)` maps to `Missing Name Data (named 2)`, and literal
`Missing Name Data (named N)` (for a canonical ASCII decimal integer `N >= 2`
without leading zeros) maps to `Missing Name Data (named N+1)` via decimal
string increment. Other literal text, including suffixes containing leading
zeros or non-ASCII digits, is left unchanged. This guarantees blank and named
submitters never merge and keep stable historical identities across snapshots
even when other names appear or disappear, while raw source CSV exports remain
unchanged.
Dated submission activity uses only cases with valid submission dates and applies
square-root intensity scaling across the heatmap. `WORKFLOW_TEAM_MEMBERS` and
desktop `team_members` remain supported configuration settings.

Submission Activity metrics reflect case submission records returned by the API
and are not a measure of employee productivity: counts attribute each case to
its original submitter rather than to everyone who reviewed, processed, or
completed it.

## Historical trend definitions

Trend series group snapshots by a metric-definition hash covering source,
workflow and status filters, included workflows, authenticated/configured history
scope, thresholds, submitter grouping, and timezone. Charts plot the latest run
per Eastern calendar day, while SQLite and workbook history retain every eligible
run.

Increment `METRIC_DEFINITION_VERSION` in `workflow_dashboard/history.py` when
populations or formulas change. Presentation wording and app version updates
share the existing series, and workbook sheet names, CSV columns, metric keys,
source statuses, and environment variables remain stable across wording changes.
Schema versions are independent; archive incompatible databases before running
a new version, which rejects them without modifying the file.

### Metric definition v15 upgrade and rollback behavior

Metric definition v15 (`submitter_grouping = individual_submitters_and_stable_distinct_missing`)
starts a fresh historical trend series on the first v15 run, even when a dataset
contains no ambiguous submitter names. Previous v13 snapshots and any earlier
pre-release v14 snapshots (`submitter_grouping = individual_submitters_and_distinct_missing`,
which used population-dependent collision labels) remain untouched in SQLite
under their original definition hashes rather than being deleted, rewritten, or
merged across incompatible definitions. Rolling back to an earlier v13 or v14
release resumes reading its own prior series without data loss. Legacy
`Not recorded` owner translation applies only to pre-v14 snapshots
(`metric_definition_version <= 13`), so a real submitter named `Not recorded`
remains distinct from blank submitters in v14 and v15+ exports and reloaded
history.

## Numeric precision and invalid timing

Analytics, history, and normalized CSV retain full precision. Displayed
durations and averages round half up to one decimal (`23.05` becomes `23.1`).
CSV prefixes formula-like strings with an apostrophe, and Excel stores source
strings as literal text.

Workload bar and status percentages use all cases in each chart as the
denominator. Status totals merge spelling variants such as `NeedsReview` and
`Needs Review`.

Normalized data retains negative durations, and observations flag future
timestamps and activity before submission. Invalid timing stays in inventory
totals but is excluded from affected medians, maxima, aging bands, valid-data
counts, and dated activity metrics. A negative submission-to-activity interval
invalidates completion duration, while completion counts still use any
otherwise valid inferred completion date.

## Median completeness

Open-age and idle medians use all open cases as the coverage denominator. Valid
age requires a non-negative duration; valid idle time requires a parsed
activity timestamp at or before report time and, when submission is present, at
or after submission. Below 95% coverage (the default), the report shows
Insufficient Data with valid/total counts; otherwise coverage appears in help
and the audit workbook.

`WORKFLOW_MIN_WAIT_COMPLETENESS`, `WORKFLOW_MIN_IDLE_COMPLETENESS`, and
`WORKFLOW_MIN_COMPLETION_COMPLETENESS` accept values from 0 to 1. Workflow step
aging checks each step separately and shows Insufficient Data with valid/total
counts for under-covered steps. Valid zero durations remain zero.

Monthly completion volume counts all eligible `End` cases, while
completion-time medians require both timestamps and a valid non-negative
interval. Low coverage suppresses only the median; the workbook retains
snapshot age coverage and monthly completion coverage from history.

## Aging bands and risk thresholds

Workflow aging uses lower-inclusive day bands: `[0, 3)`, `[3, 7)`, `[7, 14)`,
`[14, 30)`, `[30, 60)`, and `[60, infinity)`. Missing or invalid ages count
toward step totals and appear in hover details outside the bands.

The age × idle-time risk matrix uses default thresholds of 7 days (backlog),
14 days (aged), and 3 days (idle, inclusive at the threshold), plotted on
square-root day axes with an exclusion note for cases lacking valid timing.

## Evaluation-type summary

Evaluation types parse from three nonempty pipe-delimited fields in Item Label
(`evaluation type | person | institution`), stripping any trailing
`Transcript Evaluation` and mapping malformed labels to `Unclassified`. Full
Item Labels, which can contain student names and institutions, are retained in
Case observations, drilldowns, and exports; see [Security](../SECURITY.md).

Completion rate divides completed cases by total cases. Open age runs from
submission to report time, and completion time runs from submission to valid
last activity at or before report time for `End` cases. Each evaluation type
applies completeness thresholds to its medians, showing valid/total coverage
when dates are missing or below threshold and a dash when a group has no cases.
