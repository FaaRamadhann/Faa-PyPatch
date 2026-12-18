from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import PROJECT_ROOT, run_cli, write_patch

import pypatch as pp


def backup_path(stdout: str) -> Path:
    match = re.search(r"Backup: (.+)", stdout)
    assert match, stdout
    return Path(match.group(1).strip())


def test_version_and_help_exit_zero() -> None:
    version = run_cli("--version")
    assert version.returncode == 0
    assert f"pypatch {pp.__version__}" in version.stdout

    help_result = run_cli("-h")
    assert help_result.returncode == 0
    assert "apply" in help_result.stdout


def test_no_command_returns_one() -> None:
    result = run_cli()
    assert result.returncode == 1
    assert "usage" in result.stdout.lower() or "usage" in result.stderr.lower()


def test_preview_success_and_header_only(tmp_path) -> None:
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1+ x\n")
    result = run_cli("preview", str(patch_file), cwd=tmp_path)
    assert result.returncode == 0
    assert "Ringkasan patch" in result.stdout
    assert "File       : 1" in result.stdout

    empty = write_patch(tmp_path, "", name="empty.pypatch")
    result = run_cli("preview", str(empty), cwd=tmp_path)
    assert result.returncode == 0
    assert "File       : 0" in result.stdout


def test_invalid_patch_exit_two_without_traceback(tmp_path) -> None:
    patch_file = tmp_path / "bad.pypatch"
    patch_file.write_text("# wrong header\n", encoding="utf-8")
    result = run_cli("preview", str(patch_file), cwd=tmp_path)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    assert "Header" in result.stderr


def test_invalid_patch_encoding_without_traceback(tmp_path) -> None:
    patch_file = tmp_path / "bad.pypatch"
    patch_file.write_bytes(b"# pypatch v1\n--- a\n+++ a\n1+ \xff\n")
    result = run_cli("preview", str(patch_file), cwd=tmp_path)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_missing_patch_file_exit_one(tmp_path) -> None:
    result = run_cli("preview", str(tmp_path / "missing.pypatch"), cwd=tmp_path)
    assert result.returncode == 1
    assert "tidak ditemukan" in result.stderr.lower()
    assert "Traceback" not in result.stderr


def test_check_success_and_failure(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n")
    ok = run_cli("check", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert ok.returncode == 0
    assert "Semua blok" in ok.stdout

    mismatch = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- wrong\n1+ X\n", name="bad.pypatch")
    bad = run_cli("check", str(mismatch), "-d", str(tmp_path), cwd=tmp_path)
    assert bad.returncode == 1
    assert "gagal" in bad.stderr.lower() or "gagal" in bad.stdout.lower()
    assert target.read_bytes() == b"one\n"


def test_apply_dry_run_changes_nothing(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1+ two\n")
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path), "--dry-run", cwd=tmp_path
    )
    assert result.returncode == 0
    assert "Dry-run" in result.stdout
    assert "Backup:" not in result.stdout
    assert target.read_bytes() == b"one\n"


def test_apply_backup_and_undo(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n")
    applied = run_cli("apply", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert applied.returncode == 0
    assert target.read_bytes() == b"ONE\n"
    backup = backup_path(applied.stdout)
    assert backup.exists()

    undone = run_cli("undo", str(backup), cwd=tmp_path)
    assert undone.returncode == 0
    assert target.read_bytes() == b"one\n"


def test_apply_no_backup(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1+ two\n")
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path), "--no-backup", cwd=tmp_path
    )
    assert result.returncode == 0
    assert "Backup:" not in result.stdout
    assert target.read_bytes() == b"one\ntwo\n"


def test_apply_validation_failure_is_all_or_nothing(tmp_path) -> None:
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_bytes(b"a\n")
    second.write_bytes(b"b\n")
    patch_file = write_patch(
        tmp_path,
        "--- a.txt\n+++ a.txt\n1- a\n1+ A\n"
        "--- b.txt\n+++ b.txt\n1- wrong\n1+ B\n",
    )
    result = run_cli("apply", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 1
    assert first.read_bytes() == b"a\n"
    assert second.read_bytes() == b"b\n"
    assert "tidak ada file yang diubah" in result.stderr.lower()
    assert "Backup:" not in result.stdout


def test_apply_new_file_collision(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"KEEP\n")
    patch_file = write_patch(
        tmp_path, "--- a.txt\n+++ a.txt\nnew file\n1+ NEW\n"
    )
    result = run_cli("apply", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 1
    assert target.read_bytes() == b"KEEP\n"
    assert "sudah ada" in result.stderr


def test_apply_path_traversal_is_rejected(tmp_path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret\n")
    root = tmp_path / "root"
    root.mkdir()
    patch_file = write_patch(
        tmp_path, "--- ../outside.txt\n+++ ../outside.txt\n1- secret\n1+ pwn\n"
    )
    result = run_cli("apply", str(patch_file), "-d", str(root), cwd=tmp_path)
    assert result.returncode == 2
    assert outside.read_bytes() == b"secret\n"
    assert "traversal" in result.stderr


def test_apply_invalid_target_directory(tmp_path) -> None:
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1+ x\n")
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path / "missing"), cwd=tmp_path
    )
    assert result.returncode == 1
    assert "tidak ditemukan" in result.stderr.lower()
    assert "Traceback" not in result.stderr


def test_json_output_shape_and_whitespace(tmp_path) -> None:
    patch_file = write_patch(
        tmp_path,
        "--- café.txt\n+++ café.txt\n1- old   \n1+ new   \n",
    )
    result = run_cli("json", str(patch_file), cwd=tmp_path)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["format"] == "pypatch"
    assert payload["format_version"] == 1
    assert payload["files"][0]["old_path"] == "café.txt"
    assert payload["files"][0]["ops"][0]["text"] == "old   "
    assert payload["files"][0]["ops"][1]["text"] == "new   "


def test_convert_zero_context_stdout(tmp_path) -> None:
    patch_file = write_patch(tmp_path, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n")
    result = run_cli("convert", str(patch_file), cwd=tmp_path)
    assert result.returncode == 0
    assert "diff --git a/f.txt b/f.txt" in result.stdout
    assert "@@ -2,1 +2,1 @@" in result.stdout


def test_convert_context_with_dir(tmp_path) -> None:
    (tmp_path / "f.txt").write_bytes(b"a\nb\nc\n")
    patch_file = write_patch(tmp_path, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n")
    result = run_cli("convert", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 0
    assert " a" in result.stdout
    assert "-b" in result.stdout
    assert "+B" in result.stdout


def test_undo_missing_and_corrupt_backup(tmp_path) -> None:
    missing = run_cli("undo", str(tmp_path / "nope"), cwd=tmp_path)
    assert missing.returncode == 1
    assert "tidak ditemukan" in missing.stderr.lower()

    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n")
    applied = run_cli("apply", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    backup = backup_path(applied.stdout)
    (backup / pp.BACKUP_MARKER).write_text("{broken", encoding="utf-8")
    result = run_cli("undo", str(backup), cwd=tmp_path)
    assert result.returncode == 1
    assert "rusak" in result.stderr
    assert "Traceback" not in result.stderr


def test_invalid_arguments_exit_two(tmp_path) -> None:
    result = run_cli("apply", cwd=tmp_path)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_stop_on_error_shows_only_first_error(tmp_path) -> None:
    patch_file = write_patch(
        tmp_path,
        "--- a.txt\n+++ a.txt\n1- a\n1+ A\n"
        "--- b.txt\n+++ b.txt\n1- b\n1+ B\n",
    )
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path), "--stop-on-error", cwd=tmp_path
    )
    assert result.returncode == 1
    assert "a.txt" in result.stderr
    assert "b.txt" not in result.stderr


def test_interactive_select_applies_only_chosen_block(tmp_path) -> None:
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_bytes(b"a\n")
    second.write_bytes(b"b\n")
    patch_file = write_patch(
        tmp_path,
        "--- a.txt\n+++ a.txt\n1- a\n1+ A\n"
        "--- b.txt\n+++ b.txt\n1- b\n1+ B\n",
    )
    result = run_cli(
        "apply",
        str(patch_file),
        "-d",
        str(tmp_path),
        "-i",
        cwd=tmp_path,
        input_text="n\ny\n",
    )
    assert result.returncode == 0
    assert first.read_bytes() == b"a\n"
    assert second.read_bytes() == b"B\n"


def test_undo_cleanup_flag(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n")
    applied = run_cli("apply", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    backup = backup_path(applied.stdout)
    result = run_cli("undo", str(backup), "--cleanup", cwd=tmp_path)
    assert result.returncode == 0
    assert not backup.exists()
    assert target.read_bytes() == b"one\n"


def test_broken_pipe_is_handled(monkeypatch, tmp_path) -> None:
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1+ x\n")

    class DummyStdout:
        def close(self) -> None:
            pass

        def reconfigure(self, **_kwargs) -> None:
            pass

        def isatty(self) -> bool:
            return False

        def write(self, _text: str) -> int:
            return 0

        def flush(self) -> None:
            pass

    monkeypatch.setattr(pp.sys, "stdout", DummyStdout())
    monkeypatch.setattr(
        "builtins.print",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(BrokenPipeError()),
    )
    assert pp.main(["preview", str(patch_file)]) == 1


def _redirected_convert(tmp_path: Path, body: str, *extra: str) -> bytes:
    patch_file = write_patch(tmp_path, body)
    out = tmp_path / "out.patch"
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    with out.open("wb") as fh:
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "pypatch.py"),
                "convert",
                str(patch_file),
                *extra,
            ],
            cwd=str(tmp_path),
            stdout=fh,
            stderr=subprocess.PIPE,
            env=env,
            timeout=120,
            check=False,
        )
    assert result.returncode == 0, result.stderr
    return out.read_bytes()


def test_convert_redirected_output_uses_lf(tmp_path) -> None:
    (tmp_path / "f.txt").write_bytes(b"a\nb\nc\n")
    data = _redirected_convert(
        tmp_path, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n3+ tail\n", "-d", str(tmp_path)
    )
    assert b"\r\n" not in data
    assert b"@@ -1,3 +1,4 @@" in data


def test_convert_redirected_output_applies_with_git(tmp_path) -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git tidak tersedia")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_bytes(b"a\nb\nc\n")
    data = _redirected_convert(
        repo, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n3+ tail\n", "-d", str(repo)
    )
    patch_path = tmp_path / "out.patch"
    patch_path.write_bytes(data)
    applied = subprocess.run(
        [git, "-C", str(repo), "apply", str(patch_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert applied.returncode == 0, applied.stderr
    assert (repo / "f.txt").read_bytes() == b"a\nB\nc\ntail\n"


def test_convert_redirected_zero_context_applies_with_git(tmp_path) -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git tidak tersedia")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_bytes(b"a\nb\nc\n")
    data = _redirected_convert(repo, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n")
    assert b"\r\n" not in data
    patch_path = tmp_path / "zero.patch"
    patch_path.write_bytes(data)
    applied = subprocess.run(
        [git, "-C", str(repo), "apply", "--unidiff-zero", str(patch_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert applied.returncode == 0, applied.stderr
    assert (repo / "f.txt").read_bytes() == b"a\nB\nc\n"
