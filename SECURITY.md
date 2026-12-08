# Security

Keep credentials, live records, browser traces, and student or staff data out
of public issues and releases. Configure authorized HTTPS endpoints and staff
names in ignored local settings. Use synthetic data in bundled examples.

Browser sign-in uses a fresh context and captures credentials only for the
configured endpoint. Live API modes reject redirects and credential echoes.
Disable browser and network tracing during live authentication.

HTML, CSV, Excel, and SQLite files can contain student names and institutions.
Restrict access to output folders and keep exports only as long as needed.

HTML reports use hashed embedded scripts. Their Content Security Policy blocks
network connections, external scripts, objects, base URL changes, and form
submissions. Inline styles and data/blob images support charts and printing.
Regenerate reports to apply policy changes.

## Diagnostics

**Send Error Logs** opens a read-only preview. **Copy Logs** copies it for
manual sharing. Diagnostics stay in memory for the session, capped at ten
affected attempts, 256 events per attempt, and 64 KiB per report. The operating
system clipboard can retain copied logs after the app closes.

Allow only catalogued events and validated technical fields covering app and
code identity, runtime and browser versions, timestamps, stage outcomes,
approved error categories, lifecycle events, and numeric HTTP/system/process
codes. Reject unknown fields and validate at both ends of the worker exchange.
Invalid messages abort the exchange without retaining their content.

Exclude credentials, cookies, headers, tenant URLs, workflow and staff names,
records and counts, user and host names, paths, settings, environment dumps,
screenshots, raw exceptions, and tracebacks. Keep generic exception logging,
request/response dumps, and tracing disabled. Fingerprint application source only.

## Before publishing

Review the staged diff and run these checks.

```bash
python tools/check_publication.py --working-tree
python -m pytest -q
git status --short
git diff --cached --stat
```

The checker scans staged, tracked, and eligible untracked files plus reachable
Git history, including commit messages and annotated tags. Use `--all-objects`
to include unreachable objects. Output redacts matched credentials. Also use
a maintained secret scanner and check current dependency advisories.
