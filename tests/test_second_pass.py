from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from conftest import patch_text, run_cli, write_patch

import pypatch as pp


def make_plan(root: Path, body: str) -> pp.Plan:
    plan = pp.build_plan(pp.parse(patch_text(body)), root)
    if plan.errors:
        raise pp.PlanError(plan.errors)
    return plan


def make_symlink(src: Path, dst: Path, *, directory: bool = False) -> None:
    try:
        os.symlink(src, dst, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")


def read_manifest(backup_dir: Path) -> dict:
    return json.loads((backup_dir / pp.BACKUP_MARKER).read_text(encoding="utf-8"))


def write_manifest(backup_dir: Path, payload: dict) -> None:
    (backup_dir / pp.BACKUP_MARKER).write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


def backup_path(stdout: str) -> Path:
    for line in stdout.splitlines():
        marker = "Backup:"
        if marker in line:
            return Path(line.split(marker, 1)[1].strip())
    raise AssertionError(f"path backup tidak ditemukan pada output: {stdout!r}")


def prepared_backup(
    root: Path, body: str
) -> tuple[Path, pp.Plan]:
    plan = make_plan(root, body)
    backup = pp.create_backup(plan)
    pp.commit_plan(plan)
    return backup, plan


# ---------------------------------------------------------------------------
# 1. Sintaks kanonik: angka tanpa kurung kurawal
# ---------------------------------------------------------------------------

def test_canonical_operation_syntax_has_no_braces() -> None:
    patch = pp.parse(
        patch_text(
            "--- a.txt\n+++ a.txt\n"
            "2- old\n2+ new\n"
            "0+ top\n"
            "3--\n3+\n"
        )
    )
    ops = patch.blocks[0].ops
    assert [(op.line_no, op.kind, op.text) for op in ops] == [
        (2, "del", "old"),
        (2, "add", "new"),
        (0, "add", "top"),
        (3, "del_blank", ""),
        (3, "add_blank", ""),
    ]


def test_brace_notation_is_rejected() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="tidak dikenali"):
        pp.parse(patch_text("--- a.txt\n+++ a.txt\n{2}- old\n"))


def test_documentation_uses_canonical_syntax() -> None:
    doc = pp.__doc__ or ""
    assert "{n}-" not in doc
    assert "{n}+" not in doc
    assert "n- teks" in doc
    assert "n+ teks" in doc


# ---------------------------------------------------------------------------
# 2. Validasi posisi blok new file
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "body, expected",
    [
        ("1+ one\n2+ two\n", b"one\ntwo\n"),
        ("0+ one\n2+ two\n", b"one\ntwo\n"),
        ("0+ only\n", b"only\n"),
        ("1+ one\n2+\n3+ three\n", b"one\n\nthree\n"),
    ],
)
def test_new_file_accepts_sequential_positions(
    tmp_path, body: str, expected: bytes
) -> None:
    plan = make_plan(tmp_path, f"--- n.txt\n+++ n.txt\nnew file\n{body}")
    pp.commit_plan(plan)
    assert (tmp_path / "n.txt").read_bytes() == expected


@pytest.mark.parametrize(
    "body",
    [
        "999+ x\n",
        "2+ first\n",
        "1+ one\n3+ three\n",
        "1+ one\n1+ two\n",
        "10+\n",
    ],
)
def test_new_file_rejects_arbitrary_positions(tmp_path, body: str) -> None:
    plan = pp.build_plan(
        pp.parse(patch_text(f"--- n.txt\n+++ n.txt\nnew file\n{body}")),
        tmp_path,
    )
    assert plan.errors
    assert not (tmp_path / "n.txt").exists()
    assert any("file baru" in message for _rel, message in plan.errors)


def test_check_rejects_invalid_new_file_position_without_creating(tmp_path) -> None:
    patch_file = write_patch(
        tmp_path, "--- n.txt\n+++ n.txt\nnew file\n999+ x\n"
    )
    result = run_cli("check", str(patch_file), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 1
    assert not (tmp_path / "n.txt").exists()


def test_convert_rejects_invalid_new_file_position(tmp_path) -> None:
    patch_file = write_patch(
        tmp_path, "--- n.txt\n+++ n.txt\nnew file\n999+ x\n"
    )
    result = run_cli(
        "convert", str(patch_file), "-d", str(tmp_path), cwd=tmp_path
    )
    assert result.returncode == 1
    assert "file baru" in result.stderr


# ---------------------------------------------------------------------------
# 3. Batas kepercayaan backup dan validasi path
# ---------------------------------------------------------------------------

def test_undo_requires_matching_trusted_target(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        with pytest.raises(pp.BackupError, match="tidak cocok"):
            pp.undo_backup(backup, trusted_target=tmp_path / "elsewhere")
        assert (root / "a.txt").read_bytes() == b"after\n"
        assert pp.undo_backup(backup, trusted_target=root) == 0
        assert (root / "a.txt").read_bytes() == b"before\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_target_must_be_directory(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_bytes(b"x")
        manifest = read_manifest(backup)
        manifest["target"] = str(not_a_dir)
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError, match="direktori"):
            pp.undo_backup(backup)
        assert (root / "a.txt").read_bytes() == b"after\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_dirs_symlink_escape_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    outside = tmp_path / "outside"
    (outside / "empty").mkdir(parents=True)
    link = root / "link"
    make_symlink(outside, link, directory=True)
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        manifest["dirs"] = ["link/empty"]
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError, match="symlink"):
            pp.undo_backup(backup)
        assert outside.joinpath("empty").is_dir()
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_backup_source_intermediate_symlink_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "f.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- sub/f.txt\n+++ sub/f.txt\n1- before\n1+ after\n"
    )
    try:
        moved = tmp_path / "moved-sub"
        shutil.move(str(backup / "sub"), str(moved))
        make_symlink(moved, backup / "sub", directory=True)
        with pytest.raises(pp.BackupError, match="symlink"):
            pp.undo_backup(backup)
        assert (root / "sub" / "f.txt").read_bytes() == b"after\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_backup_directory_symlink_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    link = tmp_path / "backup-link"
    make_symlink(backup, link, directory=True)
    try:
        with pytest.raises(pp.BackupError, match="symlink"):
            pp.undo_backup(link)
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_cli_undo_requires_target_when_cwd_differs(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    patch_file = write_patch(
        tmp_path, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    applied = run_cli(
        "apply", str(patch_file), "-d", str(root), cwd=root
    )
    assert applied.returncode == 0, applied.stderr
    backup = backup_path(applied.stdout)

    refused = run_cli("undo", str(backup), cwd=tmp_path)
    assert refused.returncode == 1
    assert "tidak cocok" in refused.stderr
    assert (root / "a.txt").read_bytes() == b"after\n"

    undone = run_cli(
        "undo", str(backup), "--target", str(root), cwd=tmp_path
    )
    assert undone.returncode == 0, undone.stderr
    assert (root / "a.txt").read_bytes() == b"before\n"


# ---------------------------------------------------------------------------
# 4. Deteksi konflik undo terhadap state pasca-apply
# ---------------------------------------------------------------------------

def test_manifest_v3_contains_post_apply_state(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        assert manifest["version"] == 3
        entry = manifest["files"][0]
        assert entry["after_exists"] is True
        assert entry["after_sha256"]
        assert entry["after_size"] == len(b"after\n")
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_undo_conflict_modified_file_is_not_overwritten(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    target = root / "a.txt"
    target.write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        target.write_bytes(b"user edit\n")
        with pytest.raises(pp.BackupError, match="Konflik undo"):
            pp.undo_backup(backup)
        assert target.read_bytes() == b"user edit\n"
        assert backup.exists()
        assert pp.undo_backup(backup, force=True) == 0
        assert target.read_bytes() == b"before\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_undo_conflict_recreated_deleted_file(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    target = root / "gone.txt"
    target.write_bytes(b"gone\n")
    backup, _plan = prepared_backup(
        root, "--- gone.txt\n+++ gone.txt\ndelete file\n1- gone\n"
    )
    try:
        target.write_bytes(b"recreated by user\n")
        with pytest.raises(pp.BackupError, match="Konflik undo"):
            pp.undo_backup(backup)
        assert target.read_bytes() == b"recreated by user\n"
        assert pp.undo_backup(backup, force=True) == 0
        assert target.read_bytes() == b"gone\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_undo_conflict_modified_new_file(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    backup, _plan = prepared_backup(
        root, "--- new.txt\n+++ new.txt\nnew file\n1+ created\n"
    )
    target = root / "new.txt"
    try:
        target.write_bytes(b"user changed\n")
        with pytest.raises(pp.BackupError, match="Konflik undo"):
            pp.undo_backup(backup)
        assert target.read_bytes() == b"user changed\n"
        assert pp.undo_backup(backup, force=True) == 0
        assert not target.exists()
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_v3_missing_after_state_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        manifest["files"][0].pop("after_exists")
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError, match="state pasca-apply"):
            pp.undo_backup(backup)
        assert (root / "a.txt").read_bytes() == b"after\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


@pytest.mark.parametrize(
    "field, value",
    [
        ("after_sha256", "z" * 64),
        ("after_size", -1),
        ("after_exists", "yes"),
    ],
)
def test_manifest_invalid_after_metadata_rejected(tmp_path, field, value) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        manifest["files"][0][field] = value
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError):
            pp.undo_backup(backup)
        assert (root / "a.txt").read_bytes() == b"after\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_inconsistent_after_metadata_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        manifest["files"][0]["after_exists"] = False
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError, match="tidak konsisten"):
            pp.undo_backup(backup)
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_manifest_pre_apply_size_mismatch_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        manifest["files"][0]["size"] += 1
        write_manifest(backup, manifest)
        with pytest.raises(pp.BackupError, match="ukuran tidak cocok"):
            pp.undo_backup(backup)
        assert (root / "a.txt").read_bytes() == b"after\n"
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def test_legacy_manifest_without_after_state_still_supported(
    tmp_path, capsys
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"before\n")
    backup, _plan = prepared_backup(
        root, "--- a.txt\n+++ a.txt\n1- before\n1+ after\n"
    )
    try:
        manifest = read_manifest(backup)
        for entry in manifest["files"]:
            entry.pop("after_exists", None)
            entry.pop("after_sha256", None)
            entry.pop("after_size", None)
        manifest["version"] = 2
        write_manifest(backup, manifest)
        assert pp.undo_backup(backup) == 0
        assert (root / "a.txt").read_bytes() == b"before\n"
        assert "state pasca-apply" in capsys.readouterr().err
    finally:
        shutil.rmtree(backup, ignore_errors=True)


# ---------------------------------------------------------------------------
# 6. Preservasi newline/empty file pada operasi baru
# ---------------------------------------------------------------------------

def test_empty_file_prepend_and_append(tmp_path) -> None:
    (tmp_path / "empty.txt").write_bytes(b"")
    plan = make_plan(tmp_path, "--- empty.txt\n+++ empty.txt\n1+ one\n")
    pp.commit_plan(plan)
    assert (tmp_path / "empty.txt").read_bytes() == b"one\n"


def test_crlf_file_preserved_when_adding(tmp_path) -> None:
    (tmp_path / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    plan = make_plan(tmp_path, "--- crlf.txt\n+++ crlf.txt\n0+ x\n")
    pp.commit_plan(plan)
    assert (tmp_path / "crlf.txt").read_bytes() == b"x\r\na\r\nb\r\n"


def test_no_final_newline_preserved_when_appending(tmp_path) -> None:
    (tmp_path / "eof.txt").write_bytes(b"a\nb")
    plan = make_plan(tmp_path, "--- eof.txt\n+++ eof.txt\n2+ c\n")
    pp.commit_plan(plan)
    assert (tmp_path / "eof.txt").read_bytes() == b"a\nb\nc"
