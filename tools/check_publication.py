#!/usr/bin/env python3
"""Offline, redacted publication checks for the index, working tree, and Git history."""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private key": rb"-----BEGIN (?:[A-Z ]+)?PRIVATE KEY-----",
    "AWS access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,})\b",
    "Google API key": rb"\bAIza[\w-]{30,}\b",
    "Slack token": rb"\bxox[baprs]-[\w-]{10,}\b",
    "JWT": rb"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
    "credential URL": rb"(?i)\b(?:https?|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s/\"\x27]+:[^\s/\"\x27]+@",
    "workflow API token": (
        rb"""(?<![^\s;"'])(?:WORKFLOW_API_TOKEN|ETRIEVE_API_TOKEN)["']?[ \t]*[:=][ \t]*"""
        rb"""["']?([A-Za-z0-9._~+/=-]{16,})"""
    ),
}
COMPILED = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}
# Each regex match contains at least one of its markers. Cheap byte searches
# avoid running every regex over large blobs that cannot contain a match.
PATTERN_MARKERS = {
    "private key": (b"-----BEGIN ",),
    "AWS access key": (b"AKIA", b"ASIA"),
    "GitHub token": (b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_"),
    "Google API key": (b"AIza",),
    "Slack token": (b"xox",),
    "JWT": (b"eyJ",),
    "credential URL": (b"://",),
    "workflow API token": (b"WORKFLOW_API_TOKEN", b"ETRIEVE_API_TOKEN"),
}
PRIVATE_SUFFIXES = {
    ".db", ".db-journal", ".db-wal", ".db-shm", ".pem", ".key", ".p12", ".pfx",
    ".jks", ".keystore", ".har", ".pcap", ".pcapng", ".pyc", ".log", ".bak",
    ".old", ".orig", ".tmp", ".swp",
}
PRIVATE_DIRECTORIES = {
    ".private", ".publication", ".venv", "venv", "env", "outputs", "build", "dist",
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache",
}
DATED_EXPORT_DIR = re.compile(
    r"^\d{4}-\d{2}-\d{2}_(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\Z"
)
GENERATED_EXPORT_FILE = re.compile(
    r"^(?:normalized_records_.+\.csv|raw_records_.+\.jsonl|"
    r"[a-z0-9_]+_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:-\d{6})?_[a-z0-9+-]+\.(?:html|xlsx|csv|jsonl))\Z"
)
# Synthetic public placeholder templates from commits prior to the rename to
# desktop_settings.toml.example. Pinned by exact blob OID so any real
# desktop_settings.toml in the working tree, index, or future history still fails.
HISTORICAL_PUBLIC_TEMPLATE_BLOBS = {
    ("32334b7b4c0fa83e0386a5583cb92c28f887aa85", "workflow_dashboard/desktop_settings.toml"),
    ("fd61e87be65cd1cd1345ab654086eaf15a7ec67f", "workflow_dashboard/desktop_settings.toml"),
}


def git(*args: str, input: bytes | None = None) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT, input=input)


def cat_file_batch_types(oids: Iterable[str]) -> list[tuple[str, str]]:
    output = git(
        "cat-file", "--batch-check=%(objectname) %(objecttype)",
        input="".join(f"{oid}\n" for oid in oids).encode("ascii"),
    )
    objects = []
    for row in output.decode("ascii").splitlines():
        oid, kind = row.split()
        if kind == "missing":
            raise RuntimeError(f"Git object {oid} is missing")
        objects.append((oid, kind))
    return objects


def cat_file_batch(oids: list[str]) -> Iterator[tuple[str, bytes]]:
    if not oids:
        return
    command = ["git", "cat-file", "--batch"]
    with subprocess.Popen(
        command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    ) as process:
        stdin, stdout = process.stdin, process.stdout
        assert stdin is not None and stdout is not None
        write_errors: list[OSError] = []

        def feed_oids() -> None:
            try:
                with stdin:
                    for oid in oids:
                        stdin.write(oid.encode("ascii") + b"\n")
            except OSError as error:
                write_errors.append(error)

        # Git writes each response before reading more requests. Drain stdout
        # while the writer feeds stdin so neither pipe can block the other.
        writer = Thread(target=feed_oids, daemon=True)
        writer.start()
        try:
            for oid in oids:
                header = stdout.readline().split()
                if len(header) != 3 or header[0] != oid.encode("ascii"):
                    raise RuntimeError(f"Git batch could not read object {oid}")
                _, kind, size_text = header
                size = int(size_text)
                data = stdout.read(size)
                if len(data) != size or stdout.read(1) != b"\n":
                    raise RuntimeError(f"Git batch returned incomplete data for object {oid}")
                yield kind.decode("ascii"), data
            if stdout.read(1):
                raise RuntimeError("Git batch returned unexpected extra data")
            if returncode := process.wait():
                raise subprocess.CalledProcessError(returncode, command)
        finally:
            if process.poll() is None:
                process.kill()
            writer.join()
        if write_errors:
            raise write_errors[0]


def private_path(name: str) -> bool:
    path = Path(name.casefold())
    return (
        any(
            part in PRIVATE_DIRECTORIES
            or part.startswith(".workflow-run-")
            or bool(DATED_EXPORT_DIR.fullmatch(part))
            for part in path.parts
        )
        or path.parts[:2] == ("data", "private")
        or path.name in {
            ".ds_store",
            ".pypirc",
            "preferences.json",
            "local_settings.py",
            ".workflow-publish.lock",
        }
        or (path.name.endswith("settings.toml") and path.name != "desktop_settings.toml.example")
        or bool(GENERATED_EXPORT_FILE.fullmatch(path.name))
        or (path.name.startswith(".env") and path.name != ".env.example")
        or path.name.endswith((".local.toml", "~"))
        or path.suffix.startswith(".sqlite")
        or path.suffix in PRIVATE_SUFFIXES
        or ".abstra" in path.parts
        or path.parts[-2:] == (".streamlit", "secrets.toml")
    )


def scan(data: bytes, label: str, *, test_file: bool = False) -> list[str]:
    findings = []
    for name, pattern in COMPILED.items():
        markers = PATTERN_MARKERS.get(name)
        if markers and not any(marker in data for marker in markers):
            continue
        for match in pattern.finditer(data):
            # Literal credentials used solely in URL rejection tests are synthetic.
            if name == "credential URL" and test_file and match.group() == b"https://" + b"user:pass@":
                continue
            if name == "workflow API token":
                token = match[1]
                if (
                    test_file
                    or token.startswith((b"synthetic-", b"<", b"your-", b"placeholder"))
                    or COMPILED["JWT"].fullmatch(token)
                ):
                    continue
            line = data.count(b"\n", 0, match.start()) + 1
            findings.append(f"{label}:{line}: {name} (value withheld)")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--working-tree", action="store_true", help="Also inspect unignored untracked files")
    parser.add_argument("--all-objects", action="store_true", help="Include unreachable Git files, commits, and annotated tags")
    args = parser.parse_args()
    staged = []
    for entry in git("ls-files", "--stage", "-z").decode().split("\0"):
        if entry:
            metadata, name = entry.split("\t", 1)
            mode, oid, _ = metadata.split()
            staged.append((mode, oid, name))
    files = {name for _, _, name in staged}
    if args.working_tree:
        files.update(filter(None, git("ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")))
    findings = []
    staged_blobs = []
    for mode, oid, name in staged:
        if mode == "120000":
            findings.append(f"index {name}: symlink requires publication review")
        elif mode == "160000":
            findings.append(f"index {name}: submodule requires publication review")
        else:
            staged_blobs.append((oid, name))
    with closing(cat_file_batch([oid for oid, _ in staged_blobs])) as batch:
        for (_, name), (kind, data) in zip(staged_blobs, batch, strict=True):
            if kind != "blob":
                raise RuntimeError(f"Git index entry for {name} is not a blob")
            findings += scan(data, f"index {name}", test_file=name.startswith("tests/"))
    for name in sorted(files):
        if private_path(name):
            findings.append(f"{name}: private artifact is tracked or eligible for publication")
        path = ROOT / name
        if path.is_symlink():
            findings.append(f"{name}: symlink requires publication review")
        elif path.is_file():
            findings += scan(path.read_bytes(), name, test_file=name.startswith("tests/"))

    history_rows = git("rev-list", "--objects", "--all", "--reflog").decode().splitlines()
    if args.all_objects:
        objects = [tuple(row.split()) for row in git(
            "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)"
        ).decode().splitlines()]
        # Recover test paths from unreachable commits for synthetic credential exceptions.
        commits = "\n".join(oid for oid, kind in objects if kind == "commit")
        if commits:
            history_rows += git("rev-list", "--objects", "--stdin", input=commits.encode()).decode().splitlines()
    historical = {}
    for row in history_rows:
        oid, _, name = row.partition(" ")
        if name or oid not in historical:
            historical[oid] = name
        if name and private_path(name) and (oid, name) not in HISTORICAL_PUBLIC_TEMPLATE_BLOBS:
            findings.append(f"history {oid[:12]} {name}: private artifact exists in Git history")
    if not args.all_objects:
        objects = cat_file_batch_types(historical)
    scanned = [oid for oid, kind in objects if kind in {"blob", "commit", "tag"}]
    with closing(cat_file_batch(scanned)) as batch:
        for oid, (kind, data) in zip(scanned, batch, strict=True):
            name = historical.get(oid) or f"unmapped {kind}"
            findings += scan(data, f"history {kind} {oid[:12]} {name}",
                             test_file=kind == "blob" and name.startswith("tests/"))
    findings = sorted(set(findings))
    print(f"Inspected {len(files)} publication files and {len(scanned)} Git objects (files, commits, and annotated tags).")
    for finding in findings:
        print(finding)
    if findings:
        print(f"FAIL: {len(findings)} publication findings require review.")
        return 1
    print("PASS: no private paths or supported secret-pattern matches found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
