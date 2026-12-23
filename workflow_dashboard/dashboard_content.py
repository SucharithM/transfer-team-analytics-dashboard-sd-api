"""Centralized user-facing copy for dashboard and workbook outputs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .config import DEFAULT_OFFICE_NAME, DEFAULT_TEAM_NAME, DEFAULT_UNIVERSITY_NAME

KpiKey = Literal[
    "total_records",
    "in_the_works",
    "cases_closed_today",
    "total_cases_closed",
    "typical_wait_time",
    "typical_idle_time",
    "notable_observations",
]

ChartKey = Literal[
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
]


@dataclass(frozen=True)
class KpiContent:
    """Display copy for one KPI."""

    label: str
    help_template: str

    def format_help(self, **values: object) -> str:
        """Render dynamic help text with named values."""

        return self.help_template.format(**values)


@dataclass(frozen=True)
class PresentationContext:
    """Report labels, thresholds and scope used in display copy."""

    backlog_age_days: float = 7.0
    old_age_days: float = 14.0
    stale_idle_days: float = 3.0
    status_filters: tuple[str, ...] = ()
    source: str = "fixture"
    undated_completed_count: int = 0
    university_name: str = DEFAULT_UNIVERSITY_NAME
    office_name: str = DEFAULT_OFFICE_NAME
    team_name: str = DEFAULT_TEAM_NAME

    @property
    def office_team(self) -> str:
        return f"{self.office_name} · {self.team_name}"

    def format(self, text: str) -> str:
        return text.format(
            office_name=self.office_name,
            team_name=self.team_name,
            backlog_age_days=self.backlog_age_days,
            old_age_days=self.old_age_days,
            stale_idle_days=self.stale_idle_days,
        )


DEFAULT_PRESENTATION_CONTEXT = PresentationContext()


@dataclass(frozen=True)
class ChartContent:
    """Display copy for one chart card."""

    title: str
    help_text: str

    def formatted(self, context: PresentationContext) -> "ChartContent":
        return ChartContent(context.format(self.title), context.format(self.help_text))


@dataclass(frozen=True)
class SectionContent:
    """Display copy for one dashboard section."""

    eyebrow: str
    title: str
    description: str | None = None


@dataclass(frozen=True)
class LegendItemContent:
    """One item in the workflow process guide."""

    title: str
    description: str


@dataclass(frozen=True)
class LegendContent:
    """Display copy for the workflow process guide."""

    eyebrow: str
    title: str
    description: str
    items: tuple[LegendItemContent, ...]


@dataclass(frozen=True)
class ProcessPhaseContent:
    """One phase column in the workflow process guide."""

    title: str
    step_range: str
    step_indices: tuple[int, ...]
    outcome_label: str
    outcome_note: str


@dataclass(frozen=True)
class GuideDefinitionContent:
    """One key definition shown in the process guide."""

    term: str
    description_template: str

    def formatted(self, context: PresentationContext) -> "GuideDefinitionContent":
        return GuideDefinitionContent(self.term, context.format(self.description_template))


@dataclass(frozen=True)
class PageContent:
    """Top-level and navigational dashboard copy."""

    generated_prefix: str
    header_intro: str
    authorship_prefix: str
    author_name: str
    intro_paragraphs: tuple[str, ...]
    jump_to_top: str
    save_pdf: str
    save_pdf_hint: str
    preparing_pdf: str
    pdf_error: str


@dataclass(frozen=True)
class CommonContent:
    """Short labels shared across dashboard components."""

    about_label_template: str
    empty_figure: str
    missing_value: str
    no_submitters: str
    no_step: str
    no_status: str
    unclassified_evaluation_type: str
    other_statuses_template: str
    month_to_date_suffix: str
    view_list: str
    valid_count_template: str
    insufficient_data: str = "Insufficient Data"


@dataclass(frozen=True)
class ChartLabels:
    """Human-readable chart axis, series, and hover labels."""

    age_unavailable: str
    age_since_step_submission: str
    action_group: str
    aging_band: str
    backlog: str
    cases_closed: str
    close_date: str
    closed_cases: str
    close_month: str
    completion_coverage: str
    coverage: str
    daily_closures: str
    date: str
    days: str
    median_age: str
    median_completion: str
    idle_time: str
    last_activity: str
    open_cases: str
    package_id: str
    records: str
    seven_day_average: str
    share: str
    staff: str
    status: str
    step_total: str
    submissions: str
    submitted_date: str
    submitter: str
    workflow_step: str


@dataclass(frozen=True)
class ObservationTableContent:
    """Display copy for the notable-observations table."""

    title: str
    help_text: str
    empty_message: str
    summary_template: str
    header_labels: Mapping[str, str]


@dataclass(frozen=True)
class EvaluationTypeTableContent:
    """Display copy for the evaluation-type summary table."""

    title: str
    help_text: str
    empty_message: str
    header_labels: Mapping[str, str]


@dataclass(frozen=True)
class WorkbookContent:
    """Copy used by the audit workbook."""

    recent_trends_heading: str
    empty_trends_message: str
    sheet_names: Mapping[str, str]


PAGE = PageContent(
    generated_prefix="Generated",
    header_intro=(
        "A clear snapshot of transfer credit workload, progress, and cases to review."
    ),
    authorship_prefix="Developed by",
    author_name="Sucharith Madhusoodana",
    intro_paragraphs=(
        "This report tracks transfer credit evaluation cases submitted to the {office_name} "
        "through Softdocs Etrieve Central Submissions. A single student may have multiple "
        "evaluation cases. Use the sidebar sections to review open volume, aging and idle time, "
        "submitter activity, completion trends, and cases flagged for review.",
    ),
    jump_to_top="Jump to top",
    save_pdf="Print / PDF",
    save_pdf_hint="Opens the print dialog. Choose Save as PDF.",
    preparing_pdf="Preparing…",
    pdf_error="Couldn’t prepare the report. Please try again.",
)

COMMON = CommonContent(
    about_label_template="About {label}",
    empty_figure="No data available",
    missing_value="Missing",
    no_submitters="No submitters",
    no_step="No step",
    no_status="No status",
    unclassified_evaluation_type="Unclassified",
    other_statuses_template="Other ({count} statuses)",
    month_to_date_suffix=" (MTD)",
    view_list="View list",
    valid_count_template="{valid}/{total} valid",
)

CHART_LABELS = ChartLabels(
    age_unavailable="Age unavailable",
    age_since_step_submission="Case age (days)",
    action_group="Action group",
    aging_band="Aging band",
    backlog="Backlog cases",
    cases_closed="Completed cases",
    close_date="Estimated completion date",
    closed_cases="Completed cases",
    close_month="Estimated completion month",
    completion_coverage="Cases with usable dates",
    coverage="Coverage",
    daily_closures="Daily completed cases",
    date="Date",
    days="Days",
    median_age="Median case-open age",
    median_completion="Median completion time",
    idle_time="Days since last activity",
    last_activity="Last activity",
    open_cases="Open cases",
    package_id="Package ID",
    records="Cases",
    seven_day_average="7-day average",
    share="Share",
    staff="Staff",
    status="Status",
    step_total="Step total",
    submissions="Cases",
    submitted_date="Case submission date",
    submitter="Submitter",
    workflow_step="Workflow step",
)

KPI_CONTENT: Mapping[KpiKey, KpiContent] = MappingProxyType(
    {
        "total_records": KpiContent(
            label="Total Evaluation Cases",
            help_template=(
                "Every workflow case included in this report, whether it is "
                "still being worked on or already finished."
            ),
        ),
        "in_the_works": KpiContent(
            label="Open Cases",
            help_template=(
                "Cases still moving through the workflow. A case counts as completed when it reaches "
                "the End step."
            ),
        ),
        "cases_closed_today": KpiContent(
            label="Cases Completed Today",
            help_template=(
                "Completed cases with a last update today. That update is our best available estimate "
                "of when each case finished."
            ),
        ),
        "total_cases_closed": KpiContent(
            label="Total Completed Cases",
            help_template=(
                "Cases in this report that have reached the End step of the workflow."
            ),
        ),
        "typical_wait_time": KpiContent(
            label="Median Case-Open Age",
            help_template=(
                "How long cases have been open since submission, including time without "
                "activity. Median means the middle value. Based on {valid_count} of {total_count} "
                "cases; shown when at least {minimum_completeness} have usable dates."
            ),
        ),
        "typical_idle_time": KpiContent(
            label="Typical Idle Time",
            help_template=(
                "How long open cases have gone without an update. Typical means the middle value. "
                "Based on {valid_count} of {total_count} cases; shown when at least "
                "{minimum_completeness} have usable dates."
            ),
        ),
        "notable_observations": KpiContent(
            label="Notable Observations",
            help_template=(
                "Cases worth reviewing because they have been open or inactive for a long time, or "
                "have missing or inconsistent information."
            ),
        ),
    }
)

MISSING_SUBMITTER = "Missing Name Data"


def status_display_label(value: str) -> str:
    text = value.strip()
    key = "".join(text.casefold().split())
    return {
        "inprogress": "In Progress",
        "needsreview": "Needs Review",
        "completed": "Completed",
    }.get(key, text)


CHART_CONTENT: Mapping[ChartKey, ChartContent] = MappingProxyType(
    {
        "in_the_works_by_step": ChartContent(
            title="Current open cases",
            help_text=(
                "Where open cases are in the evaluation process. Longer bars mean more cases at "
                "that step; colors group Transcript Evaluator and Faculty Evaluator steps."
            ),
        ),
        "status_mix": ChartContent(
            title="Cases by status",
            help_text=(
                "How cases are divided across their current statuses. Cases that have reached End "
                "appear as Completed. Less common statuses may be grouped as Other."
            ),
        ),
        "aging_by_step": ChartContent(
            title="Median open-case age by workflow step",
            help_text=(
                "The bars show the median age since submission of open cases at each workflow step, "
                "including time without activity. Steps with older cases appear first. The reference "
                "line shows the overall median when enough cases have usable dates."
            ),
        ),
        "workflow_aging_matrix": ChartContent(
            title="Progress and aging of open cases",
            help_text=(
                "Counts open cases by workflow step and submission age. Cell labels and row totals "
                "show volume; colors progress from lower-risk recently opened cases to higher-risk "
                "aged / older cases, with color intensity scaled consistently across the matrix. "
                "Cases with missing or negative ages are excluded from the bands and reported as "
                "Age unavailable in hover details. Backlog means open for more than "
                "{backlog_age_days:g} days since submission."
            ),
        ),
        "age_idle_action_matrix": ChartContent(
            title="Open cases by age and activity",
            help_text=(
                "See which cases have been open longer since submission and which have had no "
                "recent activity. Backlog means open for over {backlog_age_days:g} days since submission; idle "
                "means no update for {stale_idle_days:g} days or more. The {old_age_days:g}-day "
                "marker highlights longer-running cases. Select a group or dot to see its cases."
            ),
        ),
        "owner_workload": ChartContent(
            title="Open cases by submitter",
            help_text=(
                "Open cases grouped by the person who originally submitted them, not the current assignee. "
                f"{MISSING_SUBMITTER} means the submitter is missing."
            ),
        ),
        "submitted_by_workload": ChartContent(
            title="Submission volume by staff",
            help_text=(
                "Open and completed cases in this report, grouped by original submitter rather than current assignee. "
                "Open cases sit on the left to compare intake volume and remaining open cases across submitters. "
                f"{MISSING_SUBMITTER} appears at the bottom when a submitter is missing. "
                "Select a bar or choose a submitter to inspect open cases."
            ),
        ),
        "submitted_by_date_activity": ChartContent(
            title="Cases submitted by staff and date",
            help_text=(
                "When cases were submitted, grouped by submitter. Full-year views group submissions "
                "by month; Last 30 days shows daily counts through the report date. Darker cells mean "
                f"more cases. {MISSING_SUBMITTER} appears at the bottom when a submitter is missing. "
                "Cases without usable submission dates are left out."
            ),
        ),
        "closed_by_month": ChartContent(
            title="Cases completed by month",
            help_text=(
                "Completed cases by month, using their last update as the estimated completion date. "
                "The current month shows progress so far. Hover for the median time from case submission "
                "to estimated completion, using the last update for cases at End."
            ),
        ),
        "backlog_trend": ChartContent(
            title="Backlog trend — open cases over {backlog_age_days:g} days",
            help_text=(
                "How many cases have been open for more than {backlog_age_days:g} days since "
                "submission. Each point uses the last report saved that day. Cases at exactly "
                "{backlog_age_days:g} days are not yet backlog."
            ),
        ),
        "daily_closures": ChartContent(
            title="Daily completed cases",
            help_text=(
                "Daily completions through yesterday. The line shows the seven-day average once a "
                "full week is available. See Cases Completed Today for today's progress."
            ),
        ),
        "age_trend": ChartContent(
            title="Median open-case age trend",
            help_text=(
                "The median age of open cases since submission, based on the last report "
                "saved each day. Median means the middle value; time without activity is included."
            ),
        ),
        "recent_closures": ChartContent(
            title="Cases completed — last 7 days",
            help_text=(
                "Completions over the seven days ending yesterday. A zero means no recorded completions "
                "with a usable date that day; today is shown separately in Cases Completed Today."
            ),
        ),
    }
)

SECTION_CONTENT: Mapping[str, SectionContent] = MappingProxyType(
    {
        "overview": SectionContent(
            eyebrow="",
            title="Cases Overview",
        ),
        "operations": SectionContent(
            eyebrow="",
            title="Operational Workload",
            description=(
                "Where open cases are concentrated and how long they have been open since submission"
            ),
        ),
        "risk": SectionContent(
            eyebrow="",
            title="Risk Overview",
            description=(
                "Open cases plotted by age since submission and days since last activity"
            ),
        ),
        "evaluation_types": SectionContent(
            eyebrow="",
            title="Evaluation Types",
            description=(
                "Open and completed cases, backlog, and median timing across evaluation types"
            ),
        ),
        "staff": SectionContent(
            eyebrow="",
            title="Submission Activity",
            description="Case volume by submitter and submission patterns over time",
        ),
        "trends": SectionContent(
            eyebrow="",
            title="Workflow Trends",
            description="How completions, backlog, and open-case age change over time",
        ),
        "exceptions": SectionContent(
            eyebrow="",
            title=KPI_CONTENT["notable_observations"].label,
            description="Cases flagged for extended age, inactivity, or incomplete data",
        ),
    }
)

WORKFLOW_STEP_ORDER = (
    "Transcript Evaluator",
    "Faculty Evaluator - Initial Review",
    "Transcript Evaluator - Post-Faculty Review",
    "Transcript Evaluator - Pending Student Syllabi",
    "Faculty Evaluator - Second Review",
    "Transcript Evaluator - Final Review",
)

WORKFLOW_LEGEND = LegendContent(
    eyebrow="",
    title="Process guide",
    description="How transfer credit cases move between the {team_name} and faculty evaluators",
    items=(
        LegendItemContent(
            title="Transcript Evaluator",
            description=(
                "Staff from the {team_name} review each transcript and identify "
                "courses that need faculty evaluation."
            ),
        ),
        LegendItemContent(
            title="Faculty Evaluator – Initial Review",
            description="Evaluation cases sent to faculty by the {office_name}.",
        ),
        LegendItemContent(
            title="Transcript Evaluator – Post-Faculty Review",
            description=(
                "Forms return to the {team_name} for possible entry into the Dictionary. "
                "Forms with missing information go back to faculty."
            ),
        ),
        LegendItemContent(
            title="Transcript Evaluator – Pending Student Syllabi",
            description=(
                "Cases placed on hold after the student has been emailed "
                "through Salesforce."
            ),
        ),
        LegendItemContent(
            title="Faculty Evaluator – Second Review",
            description=(
                "Cases returned to faculty after the student supplies a "
                "requested syllabus or course description."
            ),
        ),
        LegendItemContent(
            title="Transcript Evaluator – Final Review",
            description=(
                "Forms returned to the {team_name} for final review "
                "before entry into the Dictionary."
            ),
        ),
    ),
)

WORKFLOW_PHASES: tuple[ProcessPhaseContent, ...] = (
    ProcessPhaseContent(
        title="Standard review",
        step_range="Steps 1–3",
        step_indices=(0, 1, 2),
        outcome_label="Completed (End)",
        outcome_note="Ready for Dictionary entry, or hold at step 4 if a syllabus is needed",
    ),
    ProcessPhaseContent(
        title="Syllabus follow-up",
        step_range="Steps 4–6",
        step_indices=(3, 4, 5),
        outcome_label="Completed (End)",
        outcome_note="Entered into the Dictionary after final review",
    ),
)

PROCESS_GUIDE_DEFINITIONS: tuple[GuideDefinitionContent, ...] = (
    GuideDefinitionContent(
        term="Completion",
        description_template=(
            "Cases count as completed only at the End step; "
            "completion dates use the last recorded update as an estimate."
        ),
    ),
    GuideDefinitionContent(
        term="Timing thresholds",
        description_template=(
            "Backlog: open > {backlog_age_days:g} days · Aged: {old_age_days:g}+ days · "
            "Idle: {stale_idle_days:g}+ days without activity. Case age includes idle time."
        ),
    ),
    GuideDefinitionContent(
        term="Evaluation types",
        description_template=(
            "No-Rule, International, Military, and Continuing Student, parsed from Item Label "
            "(unmatched labels appear as Unclassified)."
        ),
    ),
    GuideDefinitionContent(
        term="Submission activity",
        description_template=(
            "Submission counts reflect records returned by the API and are not a "
            "measure of employee productivity. Each case is attributed to its original "
            "submitter, not to everyone who reviewed, processed, or completed it."
        ),
    ),
)

EVALUATION_TYPE_TABLE = EvaluationTypeTableContent(
    title="Evaluation progress",
    help_text=(
        "Compare volume, backlog, and timing across evaluation types. Completed cases have "
        "reached End; % completed is the completed share of cases returned under the active "
        "status filters, not a fixed-cohort processing speed. Backlog means open for more than "
        "{backlog_age_days:g} days since submission. Median means the middle value. Open age runs "
        "from case submission to this report. Completion time runs from case submission to the "
        "last recorded update for completed cases; that update is our estimate of completion. "
        "Both include waiting and inactivity. A dash means there are no cases in that group; "
        "Insufficient Data appears when not enough dates are usable. Click any column header to "
        "sort, or select an evaluation type to inspect its open cases."
    ),
    empty_message="No evaluation-type cases were identified for this run.",
    header_labels=MappingProxyType(
        {
            "evaluation_type": "Evaluation type",
            "total_count": "Total cases",
            "in_progress_count": "Open cases",
            "completed_count": "Completed",
            "completion_rate": "% completed",
            "backlog_summary": "Backlog",
            "median_open_age_summary": "Median open age",
            "median_completion_summary": "Median completion time",
        }
    ),
)

OBSERVATION_TABLE = ObservationTableContent(
    title="Case observations",
    help_text=(
        "Cases that may need attention because of long waits, inactivity, "
        "or missing or inconsistent information. Completed cases may appear if their information needs review. "
        "Select a reason to filter, or click a column header to sort."
    ),
    empty_message="No case observations were identified for this run.",
    summary_template="Showing {shown:,} of {total:,} observations",
    header_labels=MappingProxyType(
        {
            "record_id": "Package ID",
            "item_label": "Item label",
            "exception_reasons": "Observation reasons",
            "age_days": "Case age",
            "idle_days": "Idle time",
            "step_name": "Workflow step",
            "status": "Status",
            "owner": "Submitter",
            "submitted_at": "Case submitted",
            "last_activity_at": "Last activity",
        }
    ),
)

EXCEPTION_REASON_TEXT: Mapping[str, str] = MappingProxyType(
    {
        "submitted_after_report": "Case submission after report generation",
        "activity_after_report": "Last activity after report generation",
        "activity_before_submission": "Last activity before case submission",
        "missing_activity": "Missing last activity",
        "unusable_activity": "Unusable last activity date",
        "idle_at_least_days": "Idle >= {days} days",
        "age_at_least_days": "Case age >= {days} days",
        "missing_submission": "Missing case submission date",
        "unusable_submission": "Unusable case submission date",
        "missing_owner": "Missing submitter",
        "missing_status": "Missing status",
        "missing_step": "Missing step",
        "conflicting_fields": "Conflicting source field values",
    }
)

WORKBOOK = WorkbookContent(
    recent_trends_heading="Recent trend snapshots",
    empty_trends_message="Trend history starts after the first run.",
    sheet_names=MappingProxyType(
        {
            "summary": "Summary",
            "normalized_records": "Normalized Records",
            "in_the_works": "In The Works",
            "backlog": "Backlog",
            "aging_by_step": "Age By Step",
            "submitted_by_activity": "Submitted By Activity",
            "daily_closures": "Daily Closures",
            "closed_by_month": "Closed By Month",
            "exceptions": "Exceptions",
            "history_trends": "History Trends",
            "owner_history": "Owner History",
            "completion_history": "Completion History",
        }
    ),
)

COMPLETION_DATE_NOTE = "Completion dates are estimated from the last recorded update"
SUBMISSION_ACTIVITY_NOTE = (
    "These figures reflect submission records returned by the API and are not a "
    "measure of employee productivity. Counts attribute each case to its original "
    "submitter, not to everyone who reviewed, processed, or completed it."
)

def action_bucket_labels(backlog_days: float) -> dict[str, str]:
    """Use the actual day boundary rather than an unexplained age threshold."""
    return {
        "young_active": f"Up to {backlog_days:g} days · Active",
        "young_stale": f"Up to {backlog_days:g} days · Idle",
        "backlog_active": f"Over {backlog_days:g} days · Active",
        "backlog_stale": f"Over {backlog_days:g} days · Idle",
    }
