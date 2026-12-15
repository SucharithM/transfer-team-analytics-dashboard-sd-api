# Security

Keep credentials, live records, browser traces, and student or staff data out
of public issues and releases. Put authorized HTTPS endpoints and staff names in
ignored local settings, and use synthetic data for bundled examples.

Browser sign-in runs in a fresh, sandboxed context (`chromium_sandbox=True`) and
captures credentials only for the configured endpoint. Live API modes bind Bearer
auth ahead of `.netrc`, reject redirects and credential echoes, enforce response
size/page/record/time limits, and reject mismatched `.env` token overrides. Keep
browser and network tracing disabled during live authentication.

HTML, CSV, Excel, and SQLite exports can contain student names and institutions.
Routine exports include only allowlisted canonical fields (omitting raw API
payloads unless `--include-raw-export` is requested explicitly on the CLI). New
private folders and files default to owner-only permissions on POSIX, and the
Windows desktop app displays a non-blocking privacy notice if a selected export
folder grants broad local read/write access. Restrict access to output folders
and retain exports only as long as needed.

HTML reports use SHA-256 hashed inline scripts with a Content Security Policy
that blocks network connections, external scripts, objects, base URL changes,
and form submissions. Inline styles and data/blob images are allowed for charts
and printing. Regenerate reports to apply policy updates.

## Diagnostics

Send Error Logs opens a read-only preview and Copy Logs copies it for manual
sharing. Diagnostics stay in memory for the current session only, capped at 10
affected attempts, 256 events per attempt, and 64 KiB per report. The operating
system clipboard can retain copied logs after the app closes.

Worker messages validate at both ends and accept only catalogued events and
approved technical fields: app and code identity, runtime and browser versions,
timestamps, stage outcomes, approved error categories, lifecycle events, and
numeric HTTP, system, or process codes. Unknown fields are rejected, and
invalid messages abort the exchange without keeping their content.

Diagnostics exclude credentials, cookies, headers, tenant URLs, workflow and
staff names, records and counts, user and host names, paths, settings,
environment dumps, screenshots, raw exceptions, and tracebacks. Keep generic
exception logging, request/response dumps, and tracing disabled, and
fingerprint application source only.

## Before publishing

Review your staged diff and run the publication check and test suite:

```bash
python tools/check_publication.py --working-tree
python -m pytest -q
```

The checker scans staged, tracked, and eligible untracked files along with
reachable Git history, commit messages, and annotated tags, redacting matched
credentials in output. Pass `--all-objects` to include unreachable Git objects.
Run a maintained secret scanner and check current dependency advisories as well.
