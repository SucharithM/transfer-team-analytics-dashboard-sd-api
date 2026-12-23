"""Check publication findings in working files, staged blobs, and Git history."""

from pathlib import Path
import subprocess
import sys

import pytest

from tools import check_publication as checker


@pytest.fixture
def publication_repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_publication.py", "--working-tree"])
    return tmp_path


@pytest.mark.parametrize("remove", [False, True])
def test_staged_secret_is_detected_after_working_file_is_cleaned(
    publication_repo, capsys, remove
):
    secret = "ghp_" + "x" * 30
    path = publication_repo / "example.txt"
    path.write_text(secret, encoding="utf-8")
    subprocess.run(["git", "add", "example.txt"], cwd=publication_repo, check=True)
    if remove:
        path.unlink()
    else:
        path.write_text("safe text\n", encoding="utf-8")

    assert checker.main() == 1
    output = capsys.readouterr().out
    assert "index example.txt:1: GitHub token" in output
    assert secret not in output


@pytest.mark.parametrize(
    "name",
    [
        "settings.toml",
        "preferences.json",
        "history.sqlite-wal",
        "history.db-shm",
        "data/private/records.json",
        "report.bak",
        ".PRIVATE/records.csv",
        ".streamlit/secrets.toml",
    ],
)
def test_private_artifacts_are_rejected_when_forced_into_index(
    publication_repo, capsys, name
):
    path = publication_repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("synthetic local data\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", name], cwd=publication_repo, check=True)

    assert checker.main() == 1
    assert "private artifact" in capsys.readouterr().out


def test_placeholder_and_untracked_safe_source_pass(publication_repo, capsys):
    (publication_repo / ".env.example").write_text(
        "WORKFLOW_API_URL=https://tenant.example.test/packages\n"
        "WORKFLOW_API_TOKEN=\n"
        "ETRIEVE_API_TOKEN= # leave blank\n"
        "WORKFLOW_API_TOKEN=<your-workflow-api-token>\n"
        "ETRIEVE_API_TOKEN='your-opaque-token-goes-here'\n"
        "WORKFLOW_API_TOKEN: placeholder-opaque-token\n"
        "ETRIEVE_API_TOKEN=synthetic-opaque-token\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", ".env.example"], cwd=publication_repo, check=True)
    (publication_repo / "app.py").write_text("value = 1\n", encoding="utf-8")

    assert checker.main() == 0
    assert "Inspected 2 publication files" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        ("private key", b"-----BEGIN " + b"RSA PRIVATE KEY-----"),
        ("AWS access key", b"AKIA" + b"X" * 16),
        ("AWS access key", b"ASIA" + b"X" * 16),
        ("GitHub token", b"github_pat_" + b"x" * 30),
        ("Google API key", b"AIza" + b"x" * 30),
        ("Slack token", b"xoxb-" + b"x" * 16),
        ("JWT", b"eyJ" + b"x" * 12 + b".abcdefgh.ijklmnop"),
        ("credential URL", b"HTTPS://" + b"test:secret" + b"@example.test"),
    ],
)
def test_legacy_patterns_still_report_redacted_findings(name, secret):
    assert checker.scan(secret, "fixture") == [f"fixture:1: {name} (value withheld)"]


@pytest.mark.parametrize("variable", ["WORKFLOW_API_TOKEN", "ETRIEVE_API_TOKEN"])
def test_opaque_token_findings_cover_worktree_index_and_commit_message(
    publication_repo, capsys, variable
):
    secret = "p" * 32
    assignment = f'{variable}="{secret}"\n'
    path = publication_repo / "config.txt"
    path.write_text(assignment, encoding="utf-8")
    subprocess.run(["git", "add", path.name], cwd=publication_repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test",
         "-c", "commit.gpgsign=false", "commit", "-q", "-F", "-"],
        cwd=publication_repo, input=assignment.encode("utf-8"), check=True,
    )

    assert checker.main() == 1
    output = capsys.readouterr().out
    finding = "workflow API token (value withheld)"
    assert f"\nconfig.txt:1: {finding}\n" in output
    assert f"index config.txt:1: {finding}" in output
    assert f"config.txt:1: {finding}" in next(
        line for line in output.splitlines() if line.startswith("history blob ")
    )
    assert f"unmapped commit:5: {finding}" in next(
        line for line in output.splitlines() if line.startswith("history commit ")
    )
    assert secret not in output


def test_staged_symlink_requires_review(publication_repo, capsys):
    oid = (
        subprocess.check_output(
            ["git", "hash-object", "-w", "--stdin"],
            cwd=publication_repo,
            input=b"/synthetic/private/config",
        )
        .decode()
        .strip()
    )
    subprocess.run(
        ["git", "update-index", "--add", "--cacheinfo", "120000", oid, "reference"],
        cwd=publication_repo,
        check=True,
    )

    assert checker.main() == 1
    assert (
        "index reference: symlink requires publication review"
        in capsys.readouterr().out
    )


@pytest.mark.parametrize("kind", ["commit", "tag"])
@pytest.mark.parametrize("reachable", [False, True])
@pytest.mark.parametrize("all_objects", [False, True])
def test_history_metadata_secrets_are_detected_and_redacted(
    publication_repo, monkeypatch, capsys, kind, reachable, all_objects
):
    def git(*args, input=None):
        return subprocess.check_output(
            ["git", "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test", *args],
            cwd=publication_repo, input=input,
        ).strip()

    secret = "ghp_" + "x" * 30
    tree = git("mktree", input=b"")
    oid = git("commit-tree", tree.decode(), input=(secret if kind == "commit" else "Safe commit").encode())
    if kind == "tag":
        oid = git("mktag", input=(
            f"object {oid.decode()}\ntype commit\ntag audit\n"
            f"tagger Audit Test <audit@example.test> 0 +0000\n\n{secret}\n"
        ).encode())
    if reachable:
        git("update-ref", "refs/tags/audit" if kind == "tag" else "refs/heads/audit", oid.decode())
    monkeypatch.setattr(sys, "argv", ["check_publication.py"] + (["--all-objects"] if all_objects else []))

    assert checker.main() == int(reachable or all_objects)
    output = capsys.readouterr().out
    assert secret not in output
    if reachable or all_objects:
        assert f"history {kind} {oid.decode()[:12]}" in output
        assert "GitHub token (value withheld)" in output


def test_safe_commit_and_annotated_tag_pass(publication_repo, capsys):
    subprocess.run(
        ["git", "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test",
         "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "Safe commit"],
        cwd=publication_repo, check=True,
    )
    subprocess.run(
        ["git", "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test",
         "-c", "tag.gpgsign=false", "tag", "-a", "audit", "-m", "Safe annotation"],
        cwd=publication_repo, check=True,
    )

    assert checker.main() == 0
    assert "2 Git objects" in capsys.readouterr().out


@pytest.mark.parametrize("test_file", [False, True])
def test_unreachable_test_url_exception_requires_a_known_test_path(
    publication_repo, monkeypatch, capsys, test_file
):
    name = "tests/test_url.py" if test_file else "app.py"
    path = publication_repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'url = "https://' + 'user:pass@configured.example.test/packages"\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", name], cwd=publication_repo, check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=publication_repo).decode().strip()
    subprocess.run(
        ["git", "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test",
         "commit-tree", tree, "-m", "Unreachable commit"],
        cwd=publication_repo, check=True, capture_output=True,
    )
    subprocess.run(["git", "update-index", "--force-remove", name], cwd=publication_repo, check=True)
    path.unlink()
    monkeypatch.setattr(sys, "argv", ["check_publication.py", "--all-objects"])

    assert checker.main() == int(not test_file)
    output = capsys.readouterr().out
    assert "user:pass" not in output
    if not test_file:
        assert "credential URL (value withheld)" in output


def test_test_file_token_fixture_passes_in_worktree_index_and_unreachable_history(
    publication_repo, monkeypatch, capsys
):
    name = "tests/test_tokens.py"
    path = publication_repo / name
    path.parent.mkdir()
    secret = "p" * 32
    path.write_text(
        f'WORKFLOW_API_TOKEN = "{secret}"\nETRIEVE_API_TOKEN = "{secret}"\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", name], cwd=publication_repo, check=True)
    tree = checker.git("write-tree").decode().strip()
    checker.git(
        "-c", "user.name=Audit Test", "-c", "user.email=audit@example.test",
        "-c", "commit.gpgsign=false", "commit-tree", tree, "-m", "Unreachable test fixture",
    )
    monkeypatch.setattr(sys, "argv", ["check_publication.py", "--all-objects"])

    assert checker.main() == 0
    assert "Inspected 1 publication files and 2 Git objects" in capsys.readouterr().out


@pytest.mark.parametrize("include_secret", [False, True])
def test_large_batch_scans_last_blob_without_deadlock(publication_repo, include_secret):
    blob_count = 2_300
    secret = "q" * 32
    commands = bytearray(
        b"commit refs/heads/audit\ncommitter Audit Test <audit@example.test> 0 +0000\ndata 0\n"
    )
    for index in range(blob_count):
        # Include NUL and LF bytes and omit a final LF within each blob.
        content = f"fixture\n\0{index}".encode("ascii")
        if include_secret and index == blob_count - 1:
            content += f"\nETRIEVE_API_TOKEN={secret}".encode("ascii")
        commands.extend(f"M 100644 inline file-{index:04}.txt\ndata {len(content)}\n".encode("ascii"))
        commands.extend(content + b"\n")
    checker.git("fast-import", "--quiet", input=bytes(commands))
    checker.git("read-tree", "refs/heads/audit")

    # Run out of process so a pipe-buffer regression fails with a timeout.
    result = subprocess.run(
        [sys.executable, "-c", """
from pathlib import Path
import sys
from tools import check_publication

check_publication.ROOT = Path(sys.argv.pop(1))
raise SystemExit(check_publication.main())
""", str(publication_repo)],
        cwd=Path(checker.__file__).resolve().parents[1], capture_output=True, text=True, timeout=30,
    )

    assert result.returncode == int(include_secret), result.stdout + result.stderr
    assert f"Inspected {blob_count} publication files and {blob_count + 1} Git objects" in result.stdout
    assert secret not in result.stdout
    if include_secret:
        last_file = f"file-{blob_count - 1:04}.txt"
        finding = f"{last_file}:3: workflow API token (value withheld)"
        assert f"index {finding}" in result.stdout
        assert any(
            line.startswith("history blob ") and line.endswith(finding)
            for line in result.stdout.splitlines()
        )
    else:
        assert "PASS:" in result.stdout
