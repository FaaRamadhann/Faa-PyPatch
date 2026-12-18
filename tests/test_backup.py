from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from conftest import patch_text

import pypatch as pp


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


def test_backup_contains_hashes_and_target(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\ntwo\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n2- two\n2+ TWO\n")
    backup = pp.create_backup(plan)
    try:
        assert (tmp_path / "a.txt").read_bytes() == b"one\ntwo\n"
        manifest = read_manifest(backup)
        assert manifest["format"] == pp.BACKUP_FORMAT
        assert manifest["version"] == pp.BACKUP_VERSION
        assert Path(manifest["target"]) == tmp_path.resolve()
        assert manifest["files"][0]["sha256"]
        assert (backup / "a.txt").read_bytes() == b"one\ntwo\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_undo_restores_modified_deleted_and_removes_new(tmp_path) -> None:
    (tmp_path / "mod.txt").write_bytes(b"before\n")
    (tmp_path / "del.txt").write_bytes(b"gone\n")
    plan = make_plan(
        tmp_path,
        "--- mod.txt\n+++ mod.txt\n1- before\n1+ after\n"
        "--- del.txt\n+++ del.txt\ndelete file\n1- gone\n"
        "--- new.txt\n+++ new.txt\nnew file\n1+ created\n",
    )
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    assert (tmp_path / "mod.txt").read_bytes() == b"after\n"
    assert not (tmp_path / "del.txt").exists()
    assert (tmp_path / "new.txt").read_bytes() == b"created\n"

    assert pp.undo_backup(backup) == 0
    assert (tmp_path / "mod.txt").read_bytes() == b"before\n"
    assert (tmp_path / "del.txt").read_bytes() == b"gone\n"
    assert not (tmp_path / "new.txt").exists()
    shutil.rmtree(backup, ignore_errors=True)


def test_undo_with_cleanup_removes_backup_dir(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    assert pp.undo_backup(backup, cleanup=True) == 0
    assert not backup.exists()
    assert (tmp_path / "a.txt").read_bytes() == b"before\n"


def test_undo_refuses_cleanup_when_backup_is_target_parent(tmp_path, monkeypatch) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    manifest["target"] = str(backup)
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="Menolak --cleanup"):
        pp.undo_backup(backup, cleanup=True)
    assert backup.exists()
    shutil.rmtree(backup, ignore_errors=True)


def test_missing_backup_file_is_rejected_before_mutation(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    (backup / "a.txt").unlink()
    with pytest.raises(pp.BackupError, match="hilang"):
        pp.undo_backup(backup)
    assert (tmp_path / "a.txt").read_bytes() == b"after\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_corrupt_manifest_rejected(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    (backup / pp.BACKUP_MARKER).write_text("{not json", encoding="utf-8")
    with pytest.raises(pp.BackupError, match="rusak"):
        pp.undo_backup(backup)
    assert (tmp_path / "a.txt").read_bytes() == b"after\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_corrupt_backup_checksum_rejected(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    manifest["files"][0]["sha256"] = "0" * 64
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="checksum"):
        pp.undo_backup(backup)
    assert (tmp_path / "a.txt").read_bytes() == b"after\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_path_traversal_rejected(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    manifest["files"][0]["path"] = "../evil.txt"
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError):
        pp.undo_backup(backup)
    assert not (tmp_path.parent / "evil.txt").exists()
    shutil.rmtree(backup, ignore_errors=True)


def test_legacy_manifest_without_checksum_is_supported(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    manifest = read_manifest(backup)
    legacy = {
        "root": str(backup),
        "target": manifest["target"],
        "files": [{"path": "a.txt", "existed": True}],
    }
    write_manifest(backup, legacy)
    assert pp.undo_backup(backup) == 0
    assert (tmp_path / "a.txt").read_bytes() == b"before\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_manifest_target_must_be_absolute(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    manifest = read_manifest(backup)
    manifest["target"] = "relative/path"
    write_manifest(backup, manifest)
    with pytest.raises(pp.BackupError, match="absolut"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)


def test_prevalidation_failure_changes_nothing(tmp_path) -> None:
    good = tmp_path / "good.txt"
    good.write_bytes(b"good\n")
    plan = pp.build_plan(
        pp.parse(
            patch_text(
                "--- good.txt\n+++ good.txt\n1- good\n1+ changed\n"
                "--- missing.txt\n+++ missing.txt\n1- nope\n1+ x\n"
            )
        ),
        tmp_path,
    )
    assert plan.errors
    with pytest.raises(pp.PlanError):
        pp.commit_plan(plan)
    assert good.read_bytes() == b"good\n"


def test_commit_failure_rolls_back_everything(tmp_path, monkeypatch) -> None:
    (tmp_path / "a.txt").write_bytes(b"a1\na2\n")
    (tmp_path / "b.txt").write_bytes(b"b1\nb2\n")
    plan = make_plan(
        tmp_path,
        "--- a.txt\n+++ a.txt\n1- a1\n1+ A1\n"
        "--- b.txt\n+++ b.txt\n1- b1\n1+ B1\n",
    )
    original = pp._atomic_write_bytes
    calls = {"count": 0}

    def flaky(path, data, mode=None):
        calls["count"] += 1
        original(path, data, mode)
        if calls["count"] == 2:
            raise OSError("simulated disk failure")

    monkeypatch.setattr(pp, "_atomic_write_bytes", flaky)
    with pytest.raises(pp.PatchApplyError, match="dibatalkan"):
        pp.commit_plan(plan)
    assert (tmp_path / "a.txt").read_bytes() == b"a1\na2\n"
    assert (tmp_path / "b.txt").read_bytes() == b"b1\nb2\n"


def test_undo_failure_rolls_back_to_post_patch_state(tmp_path, monkeypatch) -> None:
    (tmp_path / "a.txt").write_bytes(b"a-before\n")
    (tmp_path / "b.txt").write_bytes(b"b-before\n")
    plan = make_plan(
        tmp_path,
        "--- a.txt\n+++ a.txt\n1- a-before\n1+ a-after\n"
        "--- b.txt\n+++ b.txt\n1- b-before\n1+ b-after\n",
    )
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)

    original = pp._atomic_write_bytes
    calls = {"count": 0}

    def flaky(path, data, mode=None):
        calls["count"] += 1
        original(path, data, mode)
        if calls["count"] == 2:
            raise OSError("simulated restore failure")

    monkeypatch.setattr(pp, "_atomic_write_bytes", flaky)
    with pytest.raises(pp.BackupError, match="dibatalkan"):
        pp.undo_backup(backup)
    assert (tmp_path / "a.txt").read_bytes() == b"a-after\n"
    assert (tmp_path / "b.txt").read_bytes() == b"b-after\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_backup_creation_failure_cleans_temp_dir(tmp_path, monkeypatch) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    fake_backup = tmp_path / "fake_backup"
    fake_backup.mkdir()
    monkeypatch.setattr(pp.tempfile, "mkdtemp", lambda **_kwargs: str(fake_backup))

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pp, "_atomic_write_bytes", boom)
    with pytest.raises(OSError):
        pp.create_backup(plan)
    assert not fake_backup.exists()


def test_backup_directories_are_unique(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    first = pp.create_backup(plan)
    second = pp.create_backup(plan)
    try:
        assert first != second
    finally:
        shutil.rmtree(first, ignore_errors=True)
        shutil.rmtree(second, ignore_errors=True)


def test_undo_recreates_missing_target_directory(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    plan = make_plan(root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    shutil.rmtree(root)
    assert pp.undo_backup(backup) == 0
    assert (root / "a.txt").read_bytes() == b"before\n"
    shutil.rmtree(backup, ignore_errors=True)


def test_backup_blocks_compatibility_api(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    patch = pp.parse(patch_text("--- a.txt\n+++ a.txt\n1- before\n1+ after\n"))
    backup = pp.backup_blocks(patch, tmp_path)
    try:
        assert (backup / pp.BACKUP_MARKER).exists()
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_symlink_rejected(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"before\n")
    plan = make_plan(tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n")
    backup = pp.create_backup(plan)
    marker = backup / pp.BACKUP_MARKER
    target = tmp_path / "manifest_copy.json"
    shutil.copy2(marker, target)
    marker.unlink()
    try:
        os.symlink(target, marker)
    except (OSError, NotImplementedError):
        shutil.rmtree(backup, ignore_errors=True)
        pytest.skip("OS tidak mengizinkan pembuatan symlink")
    with pytest.raises(pp.BackupError, match="symlink"):
        pp.undo_backup(backup)
    shutil.rmtree(backup, ignore_errors=True)
