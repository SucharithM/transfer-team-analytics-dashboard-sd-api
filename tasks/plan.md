# Audit remediation plan

Approved in chat on November 24, 2026. Tasks are tracked in [todo.md](todo.md).

## Decisions

- Block live exports without validated completeness, before writing anything.
- Display **Insufficient Data** for unavailable numeric metrics; preserve valid zeros and specific empty-report messages.
- Show four primary mobile metrics; put four supporting metrics under **More metrics**.
- Replace the step-median donut with horizontal bars and an overall-median reference.
- Keep Python, Plotly, self-contained offline HTML, current formulas, storage schemas, and privacy boundaries.
- Keep chart-data disclosures out of print; print all observations regardless of screen filters.

## Ordered tasks and acceptance

1. **Block unvalidated API exports** (audit 1, medium). Shared generation guard; clear CLI/desktop errors; preserve files/history. Verify API, atomicity, CLI and recovery tests.
2. **Remove duplicate setup/CSP** (audit 3, small). Exactly one setup pass and CSP meta tag. Verify policy/security/print tests.
3. **Opaque keyboard focus** (audit 5, small). Default focus contrast at least 3:1. Verify keyboard behavior and computed colors.
4. **Unavailable metric presentation** (audit 7, medium; depends on 2). Central display text, coverage help, consistent summary output; no formula changes. Verify threshold, zero and empty cases.
5. **Step-median bars** (audit 6, medium; depends on 4). Descending medians, missing steps retained, overall reference when available. Verify rounding, coverage and chart export.
6. **Categorical chart data** (audit 4, medium; depends on 4–5). Native disclosures/tables, captions/headers, escaped source text, category synchronization and no-JS fallback.
7. **Trend chart data** (audit 4, medium; depends on 4,6). Date/value/average tables track independent year controls; retain unavailable periods as gaps.
8. **Matrix alternatives** (audit 4, medium; depends on 6). Step/band/totals/exclusions and date/submitter/count tables; existing risk lists remain ID-only.
9. **Mobile navigation** (audit 8, medium; depends on 3). Collapsed Sections at <=900px, selection/escape focus, desktop/deep-link/history/fallback preserved.
10. **Mobile overview/charts** (audit 8, medium; depends on 4,5,9). Compact primary grid, More metrics, scrollable 480px chart canvases below 520px, all metrics printed.
11. **Observation lookup** (audit 9, medium; depends on 2,3). Trimmed case-insensitive package-ID substring search AND exact reason filter; clear/no-match/counts; sticky ID; print all and retain screen state.
12. **Windows browser release gate** (audit 2, medium; depends on 1–11). Explicit Edge suite, fail packaging if browser/tests fail, restore environment, document verification. Windows execution remains required before distribution.

Checkpoints after tasks 3, 6, 9 and 12: focused tests, fresh offline report, keyboard and visual review appropriate to the completed slice.

## Final acceptance

- Full pytest suite with Chrome; previous baseline: 594 passing tests.
- Empty, sample, 10,000-case mixed and edge previews; responsive checks at 320/768/1024/1440px.
- Printing and restoration, zero unexpected console errors/network requests, publication scan and dependency consistency.
- Verify affected flows with Chrome + VoiceOver if available; record unavailable manual checks honestly.
- Windows build and missing-Edge failure verification require Windows; do not mark those checks complete on macOS.
- Regenerate reports to apply updates; retained exports are snapshots. No schema migration or metric-definition bump.
