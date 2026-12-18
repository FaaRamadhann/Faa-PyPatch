from __future__ import annotations

import io
import os
import stat
import zipfile
from pathlib import Path

import pytest
from conftest import patch_text

import pypatch as pp


def make_plan(root: Path, body: str) -> pp.Plan:
    plan = pp.build_plan(pp.parse(patch_text(body)), root)
    if plan.errors:
        raise pp.PlanError(plan.errors)
    return plan


def fail_mode_ops(monkeypatch, exc_type: type[BaseException] = PermissionError) -> None:
    def fail(*_args, **_kwargs):
        raise exc_type("operasi mode ditolak")

    monkeypatch.setattr(pp.os, "fchmod", fail, raising=False)
    monkeypatch.setattr(pp.os, "chmod", fail)


def forbid_hardlink(monkeypatch) -> None:
    def fail_link(*_args, **_kwargs):
        raise OSError("hardlink tidak didukung")

    monkeypatch.setattr(pp.os, "link", fail_link)


# ---------------------------------------------------------------------------
# A. Atomic create: kegagalan mode eksplisit tidak boleh mempublikasikan file
# ---------------------------------------------------------------------------


def test_atomic_create_explicit_mode_failure_aborts_without_publish(
    tmp_path, monkeypatch
) -> None:
    other = tmp_path / "other.txt"
    other.write_bytes(b"other\n")
    if os.name != "nt":
        os.chmod(other, 0o640)
    other_state = (other.read_bytes(), stat.S_IMODE(other.stat().st_mode))
    target = tmp_path / "created.txt"
    fail_mode_ops(monkeypatch)

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(target, b"new\n", 0o644)

    assert not target.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["other.txt"]
    assert (other.read_bytes(), stat.S_IMODE(other.stat().st_mode)) == other_state


@pytest.mark.parametrize("exc_type", [OSError, NotImplementedError, TypeError])
def test_explicit_mode_errors_are_never_ignored(
    tmp_path, monkeypatch, exc_type
) -> None:
    target = tmp_path / "created.txt"
    fail_mode_ops(monkeypatch, exc_type)

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(target, b"new\n", 0o644)

    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_explicit_mode_applied_before_publication(tmp_path, monkeypatch) -> None:
    target = tmp_path / "created.txt"
    existing = tmp_path / "existing.txt"
    existing.write_bytes(b"old\n")
    original_fchmod = getattr(pp.os, "fchmod", None)
    if original_fchmod is None:
        pytest.skip("fchmod tidak tersedia")

    seen: list[tuple[bool, bool, bytes]] = []

    def spy(fd: int, mode: int) -> None:
        seen.append(
            (
                target.exists(),
                existing.read_bytes() == b"old\n",
                b"",
            )
        )
        original_fchmod(fd, mode)

    monkeypatch.setattr(pp.os, "fchmod", spy)
    pp._atomic_create_bytes(target, b"new\n", 0o644)
    pp._atomic_write_bytes(existing, b"new\n", 0o644)

    assert seen == [(False, True, b""), (True, True, b"")]
    assert target.read_bytes() == b"new\n"
    assert existing.read_bytes() == b"new\n"


def test_default_create_mode_does_not_call_chmod(tmp_path, monkeypatch) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError("chmod/fchmod tidak boleh dipanggil untuk mode default")

    monkeypatch.setattr(pp.os, "fchmod", forbidden, raising=False)
    monkeypatch.setattr(pp.os, "chmod", forbidden)
    target = tmp_path / "default.txt"
    pp._atomic_create_bytes(target, b"default\n")
    assert target.read_bytes() == b"default\n"


# ---------------------------------------------------------------------------
# B. Atomic write: kegagalan mode eksplisit mempertahankan file asli
# ---------------------------------------------------------------------------


def test_atomic_write_explicit_mode_failure_preserves_original(
    tmp_path, monkeypatch
) -> None:
    target = tmp_path / "existing.txt"
    target.write_bytes(b"old\n")
    if os.name != "nt":
        os.chmod(target, 0o644)
    before_mode = stat.S_IMODE(target.stat().st_mode)
    fail_mode_ops(monkeypatch)

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_write_bytes(target, b"new\n", 0o644)

    assert target.read_bytes() == b"old\n"
    assert stat.S_IMODE(target.stat().st_mode) == before_mode
    assert sorted(path.name for path in tmp_path.iterdir()) == ["existing.txt"]


def test_atomic_write_preserve_existing_mode_failure_aborts(
    tmp_path, monkeypatch
) -> None:
    target = tmp_path / "existing.txt"
    target.write_bytes(b"old\n")
    if os.name != "nt":
        os.chmod(target, 0o640)
    before_mode = stat.S_IMODE(target.stat().st_mode)
    fail_mode_ops(monkeypatch)

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_write_bytes(target, b"new\n")

    assert target.read_bytes() == b"old\n"
    assert stat.S_IMODE(target.stat().st_mode) == before_mode
    assert sorted(path.name for path in tmp_path.iterdir()) == ["existing.txt"]


def test_chmod_fallback_failure_is_not_ignored(tmp_path, monkeypatch) -> None:
    target = tmp_path / "created.txt"
    monkeypatch.delattr(pp.os, "fchmod", raising=False)

    def fail_chmod(*_args, **_kwargs):
        raise PermissionError("chmod ditolak")

    monkeypatch.setattr(pp.os, "chmod", fail_chmod)
    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(target, b"new\n", 0o644)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_fchmod_notimplemented_falls_back_to_chmod(tmp_path, monkeypatch) -> None:
    target = tmp_path / "created.txt"
    original_chmod = pp.os.chmod
    calls: list[int] = []

    def unsupported_fchmod(_fd: int, _mode: int) -> None:
        raise NotImplementedError("fchmod tidak didukung")

    def spy_chmod(path, mode: int, **kwargs) -> None:
        calls.append(mode)
        original_chmod(path, mode, **kwargs)

    monkeypatch.setattr(pp.os, "fchmod", unsupported_fchmod)
    monkeypatch.setattr(pp.os, "chmod", spy_chmod)
    pp._atomic_create_bytes(target, b"new\n", 0o640)

    assert target.read_bytes() == b"new\n"
    assert calls == [0o640]
    if os.name != "nt":
        assert stat.S_IMODE(target.stat().st_mode) == 0o640


@pytest.mark.skipif(os.name == "nt", reason="mode bit POSIX tidak representatif")
def test_chmod_fallback_success_explicit_mode(tmp_path, monkeypatch) -> None:
    target = tmp_path / "created.txt"
    monkeypatch.delattr(pp.os, "fchmod", raising=False)
    pp._atomic_create_bytes(target, b"new\n", 0o640)
    assert target.read_bytes() == b"new\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


# ---------------------------------------------------------------------------
# C. Rollback: kegagalan pemulihan mode dilaporkan TIDAK lengkap
# ---------------------------------------------------------------------------


def test_rollback_reports_permission_restore_failure_incomplete(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    first = root / "a.txt"
    second = root / "b.txt"
    first.write_bytes(b"before-a\n")
    second.write_bytes(b"before-b\n")
    if os.name != "nt":
        os.chmod(first, 0o640)
        os.chmod(second, 0o640)
    plan = make_plan(
        root,
        "--- a.txt\n+++ a.txt\n1- before-a\n1+ after-a\n"
        "--- b.txt\n+++ b.txt\n1- before-b\n1+ after-b\n",
    )
    original_write = pp._atomic_write_bytes
    original_fchmod = getattr(pp.os, "fchmod", None)
    original_chmod = pp.os.chmod
    state = {"fail_mode": False}

    def fail_permission_op(*_args, **_kwargs):
        raise PermissionError("operasi mode ditolak saat rollback")

    def controlled_fchmod(fd: int, mode: int) -> None:
        if state["fail_mode"]:
            fail_permission_op()
        if original_fchmod is None:
            raise PermissionError("fchmod tidak tersedia")
        original_fchmod(fd, mode)

    def controlled_chmod(path, mode: int, **kwargs) -> None:
        if state["fail_mode"]:
            fail_permission_op()
        original_chmod(path, mode, **kwargs)

    def flaky_write(path, data, mode=None):
        if Path(path).name == "b.txt" and data == b"after-b\n":
            state["fail_mode"] = True
            raise OSError("disk penuh")
        return original_write(path, data, mode)

    if original_fchmod is None:
        monkeypatch.delattr(pp.os, "fchmod", raising=False)
        monkeypatch.setattr(pp.os, "chmod", controlled_chmod)
    else:
        monkeypatch.setattr(pp.os, "fchmod", controlled_fchmod)
    monkeypatch.setattr(pp, "_atomic_write_bytes", flaky_write)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)

    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "a.txt" in message
    assert "mode" in message
    assert "semua perubahan berhasil dibatalkan" not in message
    assert first.read_bytes() == b"after-a\n"
    assert sorted(path.name for path in root.iterdir()) == ["a.txt", "b.txt"]


def test_rollback_deleted_file_reports_mode_restore_failure(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    deleted = root / "old.txt"
    kept = root / "z.txt"
    deleted.write_bytes(b"old\n")
    kept.write_bytes(b"before\n")
    if os.name != "nt":
        os.chmod(deleted, 0o640)
    plan = make_plan(
        root,
        "--- old.txt\n+++ old.txt\ndelete file\n1- old\n"
        "--- z.txt\n+++ z.txt\n1- before\n1+ after\n",
    )
    original_write = pp._atomic_write_bytes
    original_fchmod = getattr(pp.os, "fchmod", None)
    original_chmod = pp.os.chmod
    state = {"fail_mode": False}

    def fail_permission_op(*_args, **_kwargs):
        raise PermissionError("operasi mode ditolak saat rollback")

    def controlled_fchmod(fd: int, mode: int) -> None:
        if state["fail_mode"]:
            fail_permission_op()
        if original_fchmod is None:
            raise PermissionError("fchmod tidak tersedia")
        original_fchmod(fd, mode)

    def controlled_chmod(path, mode: int, **kwargs) -> None:
        if state["fail_mode"]:
            fail_permission_op()
        original_chmod(path, mode, **kwargs)

    def flaky_write(path, data, mode=None):
        if Path(path).name == "z.txt" and data == b"after\n":
            state["fail_mode"] = True
            raise OSError("disk penuh")
        return original_write(path, data, mode)

    if original_fchmod is None:
        monkeypatch.delattr(pp.os, "fchmod", raising=False)
        monkeypatch.setattr(pp.os, "chmod", controlled_chmod)
    else:
        monkeypatch.setattr(pp.os, "fchmod", controlled_fchmod)
    monkeypatch.setattr(pp, "_atomic_write_bytes", flaky_write)
    with pytest.raises(pp.PatchApplyError) as excinfo:
        pp.commit_plan(plan)

    message = str(excinfo.value)
    assert "rollback TIDAK lengkap" in message
    assert "old.txt" in message
    assert "mode" in message
    assert "semua perubahan berhasil dibatalkan" not in message
    assert not deleted.exists()
    assert sorted(path.name for path in root.iterdir()) == ["z.txt"]


# ---------------------------------------------------------------------------
# D. Fallback non-dirfd, O_EXCL, dan descriptor-relative POSIX
# ---------------------------------------------------------------------------


def test_non_dirfd_fallback_mode_failure_aborts_write_and_create(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    existing = tmp_path / "existing.txt"
    existing.write_bytes(b"old\n")
    if os.name != "nt":
        os.chmod(existing, 0o644)
    before_mode = stat.S_IMODE(existing.stat().st_mode)
    fail_mode_ops(monkeypatch)

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_write_bytes(existing, b"new\n", 0o644)
    assert existing.read_bytes() == b"old\n"
    assert stat.S_IMODE(existing.stat().st_mode) == before_mode

    created = tmp_path / "created.txt"
    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(created, b"new\n", 0o644)
    assert not created.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["existing.txt"]


def test_oexcl_fallback_mode_failure_cleans_created_target(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    forbid_hardlink(monkeypatch)
    fail_mode_ops(monkeypatch)
    target = tmp_path / "created.txt"

    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(target, b"new\n", 0o644)

    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_oexcl_fallback_success_with_explicit_mode(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    forbid_hardlink(monkeypatch)
    target = tmp_path / "created.txt"
    pp._atomic_create_bytes(target, b"new\n", 0o640)
    assert target.read_bytes() == b"new\n"
    if os.name != "nt":
        assert stat.S_IMODE(target.stat().st_mode) == 0o640
    with pytest.raises(pp.PatchApplyError, match="sudah ada"):
        pp._atomic_create_bytes(target, b"other\n", 0o640)
    assert target.read_bytes() == b"new\n"


@pytest.mark.skipif(os.name == "nt", reason="Windows mengunci file O_EXCL terbuka")
def test_oexcl_fallback_does_not_delete_external_replacement(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", False)
    forbid_hardlink(monkeypatch)
    target = tmp_path / "created.txt"
    original_fchmod = os.fchmod
    fchmod_calls = 0

    def fail_and_replace(fd: int, mode: int) -> None:
        nonlocal fchmod_calls
        fchmod_calls += 1
        # Panggilan pertama: mode untuk file temporary sebelum fallback O_EXCL.
        if fchmod_calls == 1:
            original_fchmod(fd, mode)
            return
        # Panggilan kedua: mode untuk target O_EXCL yang sudah dibuat.
        assert target.exists()
        os.unlink(target)
        target.write_bytes(b"external\n")
        raise PermissionError("mode ditolak")

    monkeypatch.setattr(pp.os, "fchmod", fail_and_replace)
    with pytest.raises(pp.PatchApplyError, match="mode"):
        pp._atomic_create_bytes(target, b"ours\n", 0o644)

    assert fchmod_calls == 2
    assert target.exists()
    assert target.read_bytes() == b"external\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["created.txt"]


def test_cleanup_created_target_skips_different_file(tmp_path) -> None:
    ours = tmp_path / "ours.txt"
    external = tmp_path / "external.txt"
    fd = os.open(str(ours), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        external.write_bytes(b"external\n")
        pp._cleanup_created_target(fd, str(external), path=external)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    assert external.read_bytes() == b"external\n"
    assert ours.exists()


@pytest.mark.skipif(not pp._DIRFD_SUPPORTED, reason="dir_fd/O_NOFOLLOW tidak tersedia")
def test_dirfd_atomic_mode_failure_preserves_destination(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    existing = root / "existing.txt"
    existing.write_bytes(b"old\n")
    os.chmod(existing, 0o644)
    fail_mode_ops(monkeypatch)

    with pp._trusted_root_scope(root):
        with pytest.raises(pp.PatchApplyError, match="mode"):
            pp._atomic_write_bytes(existing, b"new\n", 0o644)
        with pytest.raises(pp.PatchApplyError, match="mode"):
            pp._atomic_create_bytes(root / "new.txt", b"new\n", 0o644)

    assert existing.read_bytes() == b"old\n"
    assert stat.S_IMODE(existing.stat().st_mode) == 0o644
    assert sorted(path.name for path in root.iterdir()) == ["existing.txt"]


@pytest.mark.skipif(not pp._DIRFD_SUPPORTED, reason="dir_fd/O_NOFOLLOW tidak tersedia")
def test_dirfd_oexcl_fallback_mode_failure_cleans_target(
    tmp_path, monkeypatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    forbid_hardlink(monkeypatch)
    fail_mode_ops(monkeypatch)
    target = root / "created.txt"

    with (
        pp._trusted_root_scope(root),
        pytest.raises(pp.PatchApplyError, match="mode"),
    ):
        pp._atomic_create_bytes(target, b"new\n", 0o644)

    assert not target.exists()
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="mode bit POSIX tidak tersedia")
@pytest.mark.parametrize("dirfd", [False, True])
def test_explicit_mode_restored_posix_all_paths(
    tmp_path, monkeypatch, dirfd: bool
) -> None:
    if dirfd and not pp._DIRFD_SUPPORTED:
        pytest.skip("dir_fd/O_NOFOLLOW tidak tersedia")
    monkeypatch.setattr(pp, "_DIRFD_SUPPORTED", dirfd)
    root = tmp_path / "root"
    root.mkdir()
    old_umask = os.umask(0o077)
    try:
        with pp._trusted_root_scope(root):
            existing = root / "existing.txt"
            existing.write_bytes(b"old\n")
            os.chmod(existing, 0o640)
            pp._atomic_write_bytes(existing, b"new\n", 0o644)
            created = root / "created.txt"
            pp._atomic_create_bytes(created, b"data\n", 0o640)
    finally:
        os.umask(old_umask)
    assert existing.read_bytes() == b"new\n"
    assert stat.S_IMODE(existing.stat().st_mode) == 0o644
    assert created.read_bytes() == b"data\n"
    assert stat.S_IMODE(created.stat().st_mode) == 0o640


# ---------------------------------------------------------------------------
# Ekstraksi ZIP: tidak ada chmod tambahan yang rapuh
# ---------------------------------------------------------------------------


def test_extract_zip_entry_does_not_call_chmod(tmp_path, monkeypatch) -> None:
    class FakeArchive:
        def open(self, info, mode="r"):
            assert mode == "r"
            return io.BytesIO(b"payload\n")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("chmod/fchmod tidak boleh dipanggil saat ekstraksi")

    monkeypatch.setattr(pp.os, "fchmod", forbidden, raising=False)
    monkeypatch.setattr(pp.os, "chmod", forbidden)
    destination = tmp_path / "out" / "entry.bin"
    written = pp._extract_zip_entry(
        FakeArchive(),
        zipfile.ZipInfo("entry.bin"),
        destination,
        max_bytes=100,
        streamed_total=[0],
        total_limit=1000,
    )
    assert written == len(b"payload\n")
    assert destination.read_bytes() == b"payload\n"
    assert sorted(path.name for path in destination.parent.iterdir()) == ["entry.bin"]
