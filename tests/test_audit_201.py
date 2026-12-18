from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import zipfile
from pathlib import Path

import pytest
from conftest import patch_text, run_cli, write_patch

import pypatch as pp


def make_plan(root: Path, body: str, *, version: int = 1) -> pp.Plan:
    text = patch_text(body) if version == 1 else pp.VERSION_HEADER_V2 + "\n" + body
    plan = pp.build_plan(pp.parse(text), root)
    if plan.errors:
        raise pp.PlanError(plan.errors)
    return plan


def make_symlink(src: Path, dst: Path, *, directory: bool = False) -> None:
    try:
        os.symlink(src, dst, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")


def _manifest_bytes(root: Path, files: list[dict[str, object]]) -> bytes:
    payload = {
        "format": pp.BACKUP_FORMAT,
        "version": pp.BACKUP_VERSION,
        "layout": "project",
        "id": "x",
        "created": "2026-01-01T00:00:00+00:00",
        "tool_version": pp.__version__,
        "patch_file": "p.pypatch",
        "patch_version": 2,
        "target": str(root),
        "original_dir": "original_files",
        "dirs": [],
        "undo": {"target": str(root), "dirs": []},
        "files": files,
    }
    return json.dumps(payload, indent=2).encode("utf-8")


def _write_zip(path: Path, entries: list[tuple[str, bytes, int]]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            archive.writestr(info, data)


# ---------------------------------------------------------------------------
# Rollback transaksi
# ---------------------------------------------------------------------------


def test_rollback_restores_deleted_file_with_mode_on_failure(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    deleted = root / "old.txt"
    deleted.write_bytes(b"old\n")
    if os.name != "nt":
        os.chmod(deleted, 0o640)
    kept = root / "keep.txt"
    kept.write_bytes(b"before\n")
    plan = make_plan(
        root,
        "--- old.txt\n+++ old.txt\ndelete file\n1- old\n"
        "--- keep.txt\n+++ keep.txt\n1- before\n1+ after\n",
    )

    def fail_write(_path, _data, _mode=None):
        raise OSError("disk penuh")

    monkeypatch.setattr(pp, "_atomic_write_bytes", fail_write)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)
    message = str(excinfo.value)
    assert "dibatalkan" in message
    assert "TIDAK lengkap" not in message
    assert deleted.read_bytes() == b"old\n"
    if os.name != "nt":
        assert stat.S_IMODE(deleted.stat().st_mode) == 0o640
    assert kept.read_bytes() == b"before\n"


def test_rollback_does_not_overwrite_externally_appeared_target(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    deleted = root / "old.txt"
    deleted.write_bytes(b"old\n")
    kept = root / "keep.txt"
    kept.write_bytes(b"before\n")
    backup_dir = tmp_path / "backup_001"
    backup_dir.mkdir()
    plan = make_plan(
        root,
        "--- old.txt\n+++ old.txt\ndelete file\n1- old\n"
        "--- keep.txt\n+++ keep.txt\n1- before\n1+ after\n",
    )

    def fail_and_appear(_path, _data, _mode=None):
        deleted.write_bytes(b"external\n")
        raise OSError("disk penuh")

    monkeypatch.setattr(pp, "_atomic_write_bytes", fail_and_appear)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan, backup_dir=backup_dir)
    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "old.txt" in message
    assert "semua perubahan berhasil dibatalkan" not in message
    assert deleted.read_bytes() == b"external\n"
    assert kept.read_bytes() == b"before\n"
    assert backup_dir.exists()


def test_rollback_refuses_to_overwrite_external_change_to_modified_file(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    first = root / "a.txt"
    second = root / "b.txt"
    first.write_bytes(b"before-a\n")
    second.write_bytes(b"before-b\n")
    plan = make_plan(
        root,
        "--- a.txt\n+++ a.txt\n1- before-a\n1+ after-a\n"
        "--- b.txt\n+++ b.txt\n1- before-b\n1+ after-b\n",
    )
    original = pp._atomic_write_bytes

    def flaky(path, data, mode=None):
        if Path(path).name == "b.txt":
            first.write_bytes(b"external-a\n")
            raise OSError("disk penuh")
        original(path, data, mode)

    monkeypatch.setattr(pp, "_atomic_write_bytes", flaky)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)
    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "a.txt" in message
    assert "tidak ditimpa" in message
    assert first.read_bytes() == b"external-a\n"
    assert second.read_bytes() == b"before-b\n"


def test_rollback_after_failed_delete_is_complete_and_keeps_file(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    target = root / "old.txt"
    target.write_bytes(b"old\n")
    backup_dir = tmp_path / "backup_001"
    backup_dir.mkdir()
    plan = make_plan(root, "--- old.txt\n+++ old.txt\ndelete file\n1- old\n")
    monkeypatch.setattr(
        pp,
        "_unlink_path",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("ditolak")),
    )
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan, backup_dir=backup_dir)
    message = str(excinfo.value)
    assert "semua perubahan berhasil dibatalkan" in message
    assert "TIDAK lengkap" not in message
    assert target.read_bytes() == b"old\n"
    assert not backup_dir.exists()


def test_rollback_keeps_externally_changed_created_file(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "z.txt").write_bytes(b"before\n")
    plan = make_plan(
        root,
        "--- a_created.txt\n+++ a_created.txt\nnew file\n1+ ours\n"
        "--- z.txt\n+++ z.txt\n1- before\n1+ after\n",
    )

    def fail_and_edit_created(path, _data, _mode=None):
        if Path(path).name == "z.txt":
            (root / "a_created.txt").write_bytes(b"external\n")
            raise OSError("disk penuh")
        raise AssertionError(f"tidak terduga: {path}")

    monkeypatch.setattr(pp, "_atomic_write_bytes", fail_and_edit_created)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)
    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "a_created.txt" in message
    assert "tidak menghapus" in message
    assert (root / "a_created.txt").read_bytes() == b"external\n"
    assert (root / "z.txt").read_bytes() == b"before\n"


def test_rollback_does_not_follow_symlink_target(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret\n")
    (root / "z.txt").write_bytes(b"before\n")
    plan = make_plan(
        root,
        "--- a_created.txt\n+++ a_created.txt\nnew file\n1+ ours\n"
        "--- z.txt\n+++ z.txt\n1- before\n1+ after\n",
    )

    def fail_and_swap(_path, _data, _mode=None):
        created = root / "a_created.txt"
        created.unlink()
        make_symlink(outside, created)
        raise OSError("disk penuh")

    monkeypatch.setattr(pp, "_atomic_write_bytes", fail_and_swap)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)
    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "a_created.txt" in message
    assert outside.read_bytes() == b"secret\n"
    assert (root / "a_created.txt").is_symlink()
    assert (root / "z.txt").read_bytes() == b"before\n"


# ---------------------------------------------------------------------------
# Umask dan mode file
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="umask POSIX tidak tersedia di Windows")
def test_umask_applies_to_new_files_without_os_umask_call(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    existing = root / "existing.txt"
    existing.write_bytes(b"before\n")
    os.chmod(existing, 0o600)
    plan = make_plan(
        root,
        "--- created.txt\n+++ created.txt\nnew file\n1+ new\n"
        "--- existing.txt\n+++ existing.txt\n1- before\n1+ after\n",
    )
    old_umask = os.umask(0o027)
    try:
        with monkeypatch.context() as patch_ctx:

            def forbidden_umask(*_args, **_kwargs):
                raise AssertionError("os.umask() tidak boleh dipanggil")

            patch_ctx.setattr(pp.os, "umask", forbidden_umask)
            pp.commit_plan(plan)
    finally:
        os.umask(old_umask)
    created = root / "created.txt"
    assert created.read_bytes() == b"new\n"
    assert stat.S_IMODE(created.stat().st_mode) == 0o640
    assert existing.read_bytes() == b"after\n"
    assert stat.S_IMODE(existing.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="umask dan mode POSIX")
def test_umask_non_dirfd_fallback_creates_normal_mode(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    existing = root / "existing.txt"
    existing.write_bytes(b"before\n")
    os.chmod(existing, 0o644)
    plan = make_plan(
        root,
        "--- created.txt\n+++ created.txt\nnew file\n1+ new\n"
        "--- existing.txt\n+++ existing.txt\n1- before\n1+ after\n",
    )
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    old_umask = os.umask(0o077)
    try:
        pp.commit_plan(plan)
    finally:
        os.umask(old_umask)
    created = root / "created.txt"
    assert created.read_bytes() == b"new\n"
    assert stat.S_IMODE(created.stat().st_mode) == 0o600
    assert existing.read_bytes() == b"after\n"
    assert stat.S_IMODE(existing.stat().st_mode) == 0o644


@pytest.mark.skipif(os.name == "nt", reason="mode bit POSIX")
def test_atomic_create_bytes_umask_explicit_mode_and_no_clobber(tmp_path) -> None:
    old_umask = os.umask(0o027)
    try:
        pp._atomic_create_bytes(tmp_path / "default.txt", b"default\n")
        pp._atomic_create_bytes(tmp_path / "explicit.txt", b"explicit\n", 0o664)
        keep = tmp_path / "keep.txt"
        keep.write_bytes(b"keep\n")
        os.chmod(keep, 0o640)
        with pytest.raises(pp.PatchApplyError, match="sudah ada"):
            pp._atomic_create_bytes(keep, b"overwrite\n")
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE((tmp_path / "default.txt").stat().st_mode) == 0o640
    assert stat.S_IMODE((tmp_path / "explicit.txt").stat().st_mode) == 0o664
    assert keep.read_bytes() == b"keep\n"
    assert stat.S_IMODE(keep.stat().st_mode) == 0o640


def test_atomic_create_bytes_default_mode_and_no_clobber_any_platform(tmp_path) -> None:
    target = tmp_path / "created.txt"
    pp._atomic_create_bytes(target, b"one\n")
    assert target.read_bytes() == b"one\n"
    with pytest.raises(pp.PatchApplyError, match="sudah ada"):
        pp._atomic_create_bytes(target, b"two\n")
    assert target.read_bytes() == b"one\n"


def test_atomic_create_bytes_link_cleanup_failure_does_not_fail_target(
    tmp_path, monkeypatch
) -> None:
    target = tmp_path / "created.txt"
    original_unlink = os.unlink

    def flaky_unlink(path, *args, **kwargs):
        if ".pypatch_tmp_" in str(path):
            raise OSError("unlink sementara ditolak")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", flaky_unlink)
    pp._atomic_create_bytes(target, b"linked\n")
    assert target.read_bytes() == b"linked\n"
    with pytest.raises(pp.PatchApplyError, match="sudah ada"):
        pp._atomic_create_bytes(target, b"other\n")
    assert target.read_bytes() == b"linked\n"


def test_non_dirfd_fallback_commit_works_cross_platform(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "existing.txt").write_bytes(b"before\n")
    plan = make_plan(
        root,
        "--- created.txt\n+++ created.txt\nnew file\n1+ new\n"
        "--- existing.txt\n+++ existing.txt\n1- before\n1+ after\n",
    )
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    pp.commit_plan(plan)
    assert (root / "created.txt").read_bytes() == b"new\n"
    assert (root / "existing.txt").read_bytes() == b"after\n"


@pytest.mark.skipif(os.name == "nt", reason="mode bit POSIX")
def test_undo_restores_explicit_original_mode_under_restrictive_umask(tmp_path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    a = root / "a.txt"
    b = root / "b.txt"
    a.write_bytes(b"before-a\n")
    b.write_bytes(b"before-b\n")
    os.chmod(a, 0o644)
    os.chmod(b, 0o600)
    plan = make_plan(
        root,
        "--- a.txt\n+++ a.txt\n1- before-a\n1+ after-a\n"
        "--- b.txt\n+++ b.txt\n1- before-b\n1+ after-b\n",
    )
    backup = pp.create_backup(plan)
    try:
        pp.commit_plan(plan)
        old_umask = os.umask(0o077)
        try:
            assert pp.undo_backup(backup) == 0
        finally:
            os.umask(old_umask)
        assert a.read_bytes() == b"before-a\n"
        assert b.read_bytes() == b"before-b\n"
        assert stat.S_IMODE(a.stat().st_mode) == 0o644
        assert stat.S_IMODE(b.stat().st_mode) == 0o600
    finally:
        shutil.rmtree(backup, ignore_errors=True)


# ---------------------------------------------------------------------------
# Batas escape TAB
# ---------------------------------------------------------------------------


def _v1_payload_patch(payload: str) -> str:
    return patch_text(f"--- f.txt\n+++ f.txt\n1- {payload}\n1+ x\n")


def _v2_payload_patch(payload: str) -> str:
    return (
        pp.VERSION_HEADER_V2
        + f"\n--- f.txt\n+++ f.txt\n[delete 1]\n- {payload}\n"
    )


@pytest.mark.parametrize(
    "payload",
    [
        "\\T{257}",
        "\\T257",
        "\\T999999999999999999999999999999",
        "\\T{" + "9" * 5000 + "}",
        "\\T200\\T100",
        "\\T200\\T{57}",
        "\\e" + "\\t" * 257,
    ],
)
@pytest.mark.parametrize("builder", [_v1_payload_patch, _v2_payload_patch])
def test_tab_escape_over_limit_rejected(builder, payload) -> None:
    with pytest.raises(pp.PatchSyntaxError) as excinfo:
        pp.parse(builder(payload))
    assert "TAB" in str(excinfo.value)


@pytest.mark.parametrize(
    "payload",
    [
        "\\T{-1}",
        "\\T-1",
        "\\T{}",
        "\\T{abc}",
        "\\T+3",
        "\\T{3",
        "\\T{ 3 }",
        "\\T{٣}",
    ],
)
@pytest.mark.parametrize("builder", [_v1_payload_patch, _v2_payload_patch])
def test_tab_escape_malformed_or_negative_rejected(builder, payload) -> None:
    with pytest.raises(pp.PatchSyntaxError) as excinfo:
        pp.parse(builder(payload))
    assert "TAB" in str(excinfo.value) or "escape" in str(excinfo.value)


def test_tab_escape_exact_limit_accepted() -> None:
    patch = pp.parse(_v1_payload_patch("\\T256old"))
    assert patch.blocks[0].ops[0].text == "\t" * 256 + "old"
    patch = pp.parse(_v1_payload_patch("\\e" + "\\t" * 256 + "old"))
    assert patch.blocks[0].ops[0].text == "\t" * 256 + "old"
    patch = pp.parse(_v2_payload_patch("\\T256old"))
    assert patch.blocks[0].ops[0].text == "\t" * 256 + "old"


def test_tab_escape_over_limit_cli_exit_two(tmp_path) -> None:
    write_patch(
        tmp_path,
        "--- f.txt\n+++ f.txt\n1- \\T{257}\n1+ x\n",
        name="bad.pypatch",
    )
    result = run_cli("check", "bad.pypatch", "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 2
    assert "TAB" in result.stderr


# ---------------------------------------------------------------------------
# Batas impor ZIP
# ---------------------------------------------------------------------------


def test_import_rejects_too_many_entries_before_extraction(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "many.zip"
    _write_zip(
        archive,
        [
            ("manifest.json", b"{}", 0o600),
            ("original_files/a.txt", b"a", 0o600),
            ("original_files/b.txt", b"b", 0o600),
        ],
    )
    monkeypatch.setattr(pp, "MAX_BACKUP_IMPORT_ENTRIES", 2)

    def fail_extract(*_args, **_kwargs):
        raise AssertionError("ekstraksi tidak boleh dimulai")

    monkeypatch.setattr(pp, "_extract_zip_entry", fail_extract)
    with pytest.raises(pp.BackupError, match="terlalu banyak entri"):
        pp.import_backup(archive, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []


def test_import_rejects_manifest_size_before_extraction(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "manifest_big.zip"
    _write_zip(archive, [("manifest.json", b"{" + b" " * 40 + b"}", 0o600)])
    monkeypatch.setattr(pp, "MAX_BACKUP_IMPORT_MANIFEST_BYTES", 16)

    def fail_extract(*_args, **_kwargs):
        raise AssertionError("ekstraksi tidak boleh dimulai")

    monkeypatch.setattr(pp, "_extract_zip_entry", fail_extract)
    with pytest.raises(pp.BackupError, match="terlalu besar"):
        pp.import_backup(archive, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []


def test_import_rejects_file_size_before_extraction(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "file_big.zip"
    _write_zip(
        archive,
        [
            ("manifest.json", b"{}", 0o600),
            ("original_files/big.bin", b"x" * 17, 0o600),
        ],
    )
    monkeypatch.setattr(pp, "MAX_BACKUP_IMPORT_FILE_BYTES", 16)

    def fail_extract(*_args, **_kwargs):
        raise AssertionError("ekstraksi tidak boleh dimulai")

    monkeypatch.setattr(pp, "_extract_zip_entry", fail_extract)
    with pytest.raises(pp.BackupError, match="terlalu besar"):
        pp.import_backup(archive, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []


def test_import_rejects_total_size_before_extraction(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "total_big.zip"
    _write_zip(
        archive,
        [
            ("manifest.json", b"{}", 0o600),
            ("original_files/a.bin", b"a" * 10, 0o600),
            ("original_files/b.bin", b"b" * 10, 0o600),
        ],
    )
    monkeypatch.setattr(pp, "MAX_BACKUP_IMPORT_TOTAL_BYTES", 20)

    def fail_extract(*_args, **_kwargs):
        raise AssertionError("ekstraksi tidak boleh dimulai")

    monkeypatch.setattr(pp, "_extract_zip_entry", fail_extract)
    with pytest.raises(pp.BackupError, match="Total ukuran arsip"):
        pp.import_backup(archive, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []


def test_import_rejects_archive_size_before_open(tmp_path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "archive_big.zip"
    _write_zip(archive, [("manifest.json", b"{}" * 100, 0o600)])
    monkeypatch.setattr(pp, "MAX_BACKUP_IMPORT_ARCHIVE_BYTES", 16)
    with pytest.raises(pp.BackupError, match="terlalu besar"):
        pp.import_backup(archive, backup_root=backup_root)
    assert not backup_root.exists()


def test_extract_zip_entry_enforces_actual_streamed_bytes_and_cleans_temp(
    tmp_path,
) -> None:
    class FakeArchive:
        def __init__(self, data: bytes) -> None:
            self.data = data

        def open(self, info, mode="r"):
            assert mode == "r"
            assert info.filename == "big.bin"
            return io.BytesIO(self.data)

    destination = tmp_path / "out" / "big.bin"
    info = zipfile.ZipInfo("big.bin")
    with pytest.raises(pp.BackupError, match="terlalu besar"):
        pp._extract_zip_entry(
            FakeArchive(b"x" * 100),
            info,
            destination,
            max_bytes=10,
            streamed_total=[0],
            total_limit=1000,
        )
    assert not destination.exists()
    assert list(destination.parent.iterdir()) == []


def test_extract_zip_entry_enforces_actual_total_and_cleans_temp(tmp_path) -> None:
    class FakeArchive:
        def __init__(self, name: str, data: bytes) -> None:
            self.name = name
            self.data = data

        def open(self, info, mode="r"):
            assert mode == "r"
            assert info.filename == self.name
            return io.BytesIO(self.data)

    streamed = [0]
    out_dir = tmp_path / "out"
    first = out_dir / "first.bin"
    second = out_dir / "second.bin"
    written = pp._extract_zip_entry(
        FakeArchive("first.bin", b"a" * 6),
        zipfile.ZipInfo("first.bin"),
        first,
        max_bytes=100,
        streamed_total=streamed,
        total_limit=10,
    )
    assert written == 6
    assert first.read_bytes() == b"a" * 6
    with pytest.raises(pp.BackupError, match="Total ukuran arsip"):
        pp._extract_zip_entry(
            FakeArchive("second.bin", b"b" * 6),
            zipfile.ZipInfo("second.bin"),
            second,
            max_bytes=100,
            streamed_total=streamed,
            total_limit=10,
        )
    assert streamed[0] == 12
    assert not second.exists()
    assert sorted(path.name for path in out_dir.iterdir()) == ["first.bin"]


def test_import_cleans_temporary_directory_on_validation_failure(
    tmp_path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    archive = tmp_path / "invalid_manifest.zip"
    _write_zip(
        archive,
        [
            ("manifest.json", b"{}", 0o600),
            ("original_files/a.txt", b"data\n", 0o600),
        ],
    )
    with pytest.raises(pp.BackupError):
        pp.import_backup(archive, backup_root=backup_root)
    assert backup_root.exists()
    assert list(backup_root.iterdir()) == []
    assert not any(
        path.name.startswith(".import_") for path in root.iterdir()
    )


def test_import_streamed_real_roundtrip_still_works(tmp_path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    manifest = _manifest_bytes(
        root,
        [
            {
                "path": "a.txt",
                "existed": True,
                "sha256": hashlib.sha256(b"one\n").hexdigest(),
                "size": 4,
                "mode": 0o640,
                "original": "original_files/a.txt",
                "after_exists": True,
                "after_sha256": hashlib.sha256(b"ONE\n").hexdigest(),
                "after_size": 4,
            }
        ],
    )
    archive = tmp_path / "valid.zip"
    _write_zip(
        archive,
        [
            ("manifest.json", manifest, 0o600),
            ("original_files/a.txt", b"one\n", 0o600),
        ],
    )
    imported = pp.import_backup(archive, backup_root=backup_root)
    assert imported.name == "backup_001"
    assert (imported / "original_files" / "a.txt").read_bytes() == b"one\n"
    loaded = pp.load_backup(imported)
    assert loaded.entries[0].rel_path == "a.txt"
    assert loaded.entries[0].mode == 0o640


# ---------------------------------------------------------------------------
# TOCTOU POSIX: walk descriptor-relative dari root tepercaya
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not pp._DIRFD_SUPPORTED, reason="dir_fd/O_NOFOLLOW tidak tersedia")
def test_dirfd_walk_rejects_ancestor_symlink(tmp_path) -> None:
    root = tmp_path / "root"
    (root / "a" / "b").mkdir(parents=True)
    outside = tmp_path / "outside"
    (outside / "b").mkdir(parents=True)
    keep = outside / "b" / "keep.txt"
    keep.write_bytes(b"outside\n")
    (root / "a" / "b" / "keep.txt").write_bytes(b"inside\n")
    shutil.rmtree(root / "a")
    make_symlink(outside, root / "a", directory=True)

    target = root / "a" / "b" / "keep.txt"
    with pytest.raises(OSError):
        pp._open_parent_dirfd(target, root)
    with pytest.raises(OSError):
        pp._read_bytes_no_follow(target, root=root)
    with pp._trusted_root_scope(root):
        with pytest.raises(pp.PatchApplyError):
            pp._atomic_write_bytes(target, b"PWNED\n", 0o600)
        with pytest.raises(pp.PatchApplyError):
            pp._atomic_create_bytes(
                root / "a" / "b" / "new.txt", b"PWNED\n"
            )
    assert keep.read_bytes() == b"outside\n"
    assert not (outside / "b" / "new.txt").exists()


@pytest.mark.skipif(not pp._DIRFD_SUPPORTED, reason="dir_fd/O_NOFOLLOW tidak tersedia")
def test_dirfd_walk_rejects_path_outside_trusted_root(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"x\n")
    with pytest.raises(pp.PatchApplyError, match="di luar root"):
        pp._open_parent_dirfd(outside, root)


@pytest.mark.skipif(not pp._DIRFD_SUPPORTED, reason="dir_fd/O_NOFOLLOW tidak tersedia")
def test_dirfd_walk_creates_nested_dirs_and_rejects_final_symlink(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    target = root / "x" / "y" / "f.txt"
    with pp._trusted_root_scope(root):
        pp._atomic_create_bytes(target, b"data\n")
    assert target.read_bytes() == b"data\n"
    assert pp._read_bytes_no_follow(target, root=root) == b"data\n"

    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret\n")
    link = root / "link.txt"
    make_symlink(outside, link)
    with pytest.raises(OSError):
        pp._read_bytes_no_follow(link, root=root)
    with pp._trusted_root_scope(root):
        pp._atomic_write_bytes(link, b"replaced\n", 0o600)
    assert outside.read_bytes() == b"secret\n"
    assert not link.is_symlink()
    assert link.read_bytes() == b"replaced\n"
