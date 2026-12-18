from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import patch_text, run_cli, write_patch

import pypatch as pp

GIT = shutil.which("git")


def make_plan(root: Path, body: str) -> pp.Plan:
    plan = pp.build_plan(pp.parse(patch_text(body)), root)
    if plan.errors:
        raise pp.PlanError(plan.errors)
    return plan


def read_manifest(backup_dir: Path) -> dict:
    return json.loads((backup_dir / pp.BACKUP_MARKER).read_text(encoding="utf-8"))


def write_manifest(backup_dir: Path, payload: dict) -> None:
    (backup_dir / pp.BACKUP_MARKER).write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


def make_symlink(src: Path, dst: Path, *, directory: bool = False) -> None:
    try:
        os.symlink(src, dst, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")


def make_backup(root: Path, body: str) -> tuple[Path, pp.Plan]:
    plan = make_plan(root, body)
    return pp.create_backup(plan), plan


def test_utf16_nul_character_rejected() -> None:
    data = b"\xff\xfe" + "a\x00\n".encode("utf-16-le")
    with pytest.raises(pp.PatchFileError, match="NUL"):
        pp.decode_text_document(data, "u16.txt")


def test_encode_document_length_mismatch_rejected() -> None:
    doc = pp.decode_text_document(b"a\n", "f.txt")
    with pytest.raises(pp.PatchApplyError):
        pp._encode_document(doc, ["a"], [])


def test_converter_rejects_new_file_collision_with_dir(tmp_path) -> None:
    (tmp_path / "exists.txt").write_bytes(b"KEEP\n")
    patch = pp.parse(
        patch_text("--- exists.txt\n+++ exists.txt\nnew file\n1+ NEW\n")
    )
    with pytest.raises(pp.ConversionError, match="sudah ada"):
        pp.to_unified_diff(patch, tmp_path)
    assert (tmp_path / "exists.txt").read_bytes() == b"KEEP\n"


def test_quote_diff_path_uses_git_c_escaping() -> None:
    assert pp._quote_diff_path("plain.txt") == "plain.txt"
    assert pp._quote_diff_path('a"b c.txt') == '"a\\"b c.txt"'
    assert pp._quote_diff_path("a\\b.txt") == '"a\\\\b.txt"'
    assert pp._quote_diff_path("a\x7fb") == '"a\\177b"'


def test_parser_rejects_duplicate_normalized_paths() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="ganda"):
        pp.parse(
            patch_text(
                "--- a/b\n+++ a/b\n1+ x\n"
                "--- ./a//b\n+++ ./a//b\n1+ y\n"
            )
        )


@pytest.mark.skipif(os.name == "nt", reason="nama file dengan kutip tidak valid di Windows")
def test_context_diff_with_quoted_filename_applies_with_git(tmp_path) -> None:
    if GIT is None:
        pytest.skip("git tidak tersedia")
    repo = tmp_path / "repo"
    repo.mkdir()
    name = 'a"b c.txt'
    (repo / name).write_bytes(b"a\nb\nc\n")
    patch = pp.parse(patch_text(f"--- {name}\n+++ {name}\n2- b\n2+ B\n"))
    diff = pp.to_unified_diff(patch, repo)
    (repo / "p.patch").write_bytes(diff.encode("utf-8"))
    result = subprocess.run(
        [GIT, "-C", str(repo), "apply", "p.patch"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr + "\n" + diff
    assert (repo / name).read_bytes() == b"a\nB\nc\n"


def test_zero_context_delete_then_later_add_applies_with_git(tmp_path) -> None:
    if GIT is None:
        pytest.skip("git tidak tersedia")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_bytes(b"a\nb\nc\nd\n")
    patch = pp.parse(patch_text("--- f.txt\n+++ f.txt\n1- a\n3+ x\n"))
    diff = pp.to_unified_diff(patch)
    (repo / "p.patch").write_bytes(diff.encode("utf-8"))
    result = subprocess.run(
        [GIT, "-C", str(repo), "apply", "--unidiff-zero", "p.patch"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr + "\n" + diff
    assert (repo / "f.txt").read_bytes() == b"b\nc\nx\nd\n"


def test_commit_aborts_when_parent_becomes_symlink(tmp_path) -> None:
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (sub / "f.txt").write_bytes(b"data\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.txt").write_bytes(b"data\n")
    plan = make_plan(root, "--- sub/f.txt\n+++ sub/f.txt\n1- data\n1+ PWNED\n")
    (sub / "f.txt").unlink()
    sub.rmdir()
    make_symlink(outside, sub, directory=True)
    with pytest.raises(pp.PatchApplyError):
        pp.commit_plan(plan)
    assert (outside / "f.txt").read_bytes() == b"data\n"


def test_create_aborts_when_parent_becomes_symlink(tmp_path) -> None:
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)
    plan = make_plan(
        root, "--- sub/new.txt\n+++ sub/new.txt\nnew file\n1+ PWNED\n"
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    sub.rmdir()
    make_symlink(outside, sub, directory=True)
    with pytest.raises(pp.PatchApplyError):
        pp.commit_plan(plan)
    assert not (outside / "new.txt").exists()


def test_undo_rejects_symlink_parent_after_patch(tmp_path) -> None:
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (sub / "f.txt").write_bytes(b"before\n")
    backup, plan = make_backup(root, "--- sub/f.txt\n+++ sub/f.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.txt").write_bytes(b"keep\n")
    (sub / "f.txt").unlink()
    sub.rmdir()
    make_symlink(outside, sub, directory=True)
    with pytest.raises(pp.BackupError):
        pp.undo_backup(backup)
    assert (outside / "f.txt").read_bytes() == b"keep\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_undo_rejects_symlink_target_in_manifest(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    link = tmp_path / "link"
    make_symlink(root, link, directory=True)
    manifest = read_manifest(backup)
    manifest["target"] = str(link)
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="symlink"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_rejects_format_without_version(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    manifest = read_manifest(backup)
    manifest.pop("version")
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="bersama"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_rejects_version_without_format(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    manifest = read_manifest(backup)
    manifest.pop("format")
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="bersama"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_size_limit_rejected(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    monkeypatch.setattr(pp, "MAX_BACKUP_MANIFEST_BYTES", 64)
    with pytest.raises(pp.BackupError, match="terlalu besar"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_invalid_mode_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    manifest["files"][0]["mode"] = 0o10000
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="mode"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_duplicate_normalized_paths_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    manifest["files"].append({"path": "./a.txt", "existed": False})
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="ganda"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_symlink_backup_file_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, plan = make_backup(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    stored = backup / "a.txt"
    sibling = backup / "a-copy.txt"
    sibling.write_bytes(b"before\n")
    stored.unlink()
    make_symlink(sibling, stored)
    with pytest.raises(pp.BackupError, match="symlink"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_hard_link_modify_does_not_change_other_link(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    original = root / "a.txt"
    original.write_bytes(b"before\n")
    other = root / "alias.txt"
    try:
        os.link(original, other)
    except (OSError, NotImplementedError):
        pytest.skip("hard link tidak didukung")
    plan = make_plan(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    pp.commit_plan(plan)
    assert original.read_bytes() == b"after\n"
    assert other.read_bytes() == b"before\n"


@pytest.mark.parametrize(
    "command", ["apply", "check", "convert", "json", "preview", "undo"]
)
def test_every_command_has_help(command: str) -> None:
    result = run_cli(command, "-h")
    assert result.returncode == 0
    assert "usage" in result.stdout.lower()


def test_convert_to_unified_explicit(tmp_path) -> None:
    patch_file = write_patch(tmp_path, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n")
    result = run_cli("convert", str(patch_file), "--to", "unified", cwd=tmp_path)
    assert result.returncode == 0
    assert "diff --git a/f.txt b/f.txt" in result.stdout


def test_interactive_cancel_applies_nothing(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"a\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- a\n1+ A\n")
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path), "-i", cwd=tmp_path, input_text="q\n"
    )
    assert result.returncode == 0
    assert target.read_bytes() == b"a\n"


def test_interactive_empty_selection_exits_zero(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"a\n")
    patch_file = write_patch(tmp_path, "--- a.txt\n+++ a.txt\n1- a\n1+ A\n")
    result = run_cli(
        "apply", str(patch_file), "-d", str(tmp_path), "-i", cwd=tmp_path, input_text="n\n"
    )
    assert result.returncode == 0
    assert "Tidak ada yang dipilih" in result.stdout
    assert target.read_bytes() == b"a\n"


def test_parent_child_conflict_detected_across_levels(tmp_path) -> None:
    patch = pp.parse(
        patch_text(
            "--- a\n+++ a\nnew file\n1+ x\n"
            "--- a/b\n+++ a/b\nnew file\n1+ y\n"
            "--- a/b/c\n+++ a/b/c\nnew file\n1+ z\n"
        )
    )
    plan = pp.build_plan(patch, tmp_path)
    assert plan.errors
    messages = [message for _rel, message in plan.errors]
    assert any("a/b" in message and "a/b/c" in message for message in messages)
