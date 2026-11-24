# Audit remediation checklist

- [x] 1. Block unvalidated API exports (104 focused tests passed)
- [x] 2. Remove duplicate setup/CSP
- [x] 3. Strengthen keyboard focus
- [x] Checkpoint: data trust and small corrections (104 generation/recovery checks; 10 focused Chrome checks)
- [x] 4. Display Insufficient Data for unavailable metrics
- [x] 5. Replace step-median donut with bars
- [x] 6. Add categorical chart data alternatives
- [x] Checkpoint: metric presentation and categorical charts (focused unit and Chrome checks passed)
- [x] 7. Add synchronized trend data alternatives
- [x] 8. Complete matrix alternatives (20 unit checks; 17 Chrome accessibility/year checks passed)
- [x] 9. Collapse mobile navigation
- [x] Checkpoint: alternatives and navigation (responsive and navigation checks passed)
- [x] 10. Compact mobile overview and charts
- [x] 11. Add observation search/filter/sticky ID (Chrome combined-filter/print test passed)
- [x] 12. Enforce Edge checks before Windows packaging (implementation; Windows execution pending below)
- [x] Final Chrome suite, synthetic previews, publication and dependency checks
- [ ] Windows build and missing-Edge failure verified on Windows
- [ ] Chrome + VoiceOver manual verification

## Evidence

Implementation complete; platform-specific verification remains pending above.

- Source commit f29d343: **608 passed** with Chrome enabled, in 368.39 seconds.
- Full suite includes the 10,000-case mixed and edge scenarios and PDF restoration.
- Separate 5,000-case preview: all seven sections checked at 320/768/1024/1440px, no console errors or external requests; 14 data disclosures.
- Package-ID column remained fixed while horizontally scrolling. Search/reason intersection, reset, and printing all rows passed Chrome checks.
- Publication scan and dependency consistency passed. The completeness-guard mutation was detected by its regression tests; original source restored.
- Synthetic preview and review screenshots are retained under the ignored outputs/audit-fixes directory.
- No live tenant SSO, Windows executable, or Chrome + VoiceOver session was exercised. Windows build/missing-Edge verification and VoiceOver remain required before claiming those checks passed.
