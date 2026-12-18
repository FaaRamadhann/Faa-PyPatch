from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from conftest import patch_text

import pypatch as pp


def apply_body(root: Path, body: str) -> None:
    plan = pp.build_plan(pp.parse(patch_text(body)), root)
    if plan.errors:
        raise pp.PlanError(plan.errors)
    pp.commit_plan(plan)


def test_new_file_and_parent_directories(tmp_path) -> None:
    apply_body(tmp_path, "--- a/b/c.txt\n+++ a/b/c.txt\nnew file\n1+ hello\n2+ world\n")
    assert (tmp_path / "a/b/c.txt").read_bytes() == b"hello\nworld\n"


def test_new_empty_file(tmp_path) -> None:
    apply_body(tmp_path, "--- empty.txt\n+++ empty.txt\nnew file\n")
    assert (tmp_path / "empty.txt").read_bytes() == b""


def test_new_file_collision_never_overwrites(tmp_path) -> None:
    target = tmp_path / "keep.txt"
    target.write_bytes(b"KEEP\n")
    plan = pp.build_plan(
        pp.parse(patch_text("--- keep.txt\n+++ keep.txt\nnew file\n1+ NEW\n")),
        tmp_path,
    )
    assert plan.errors
    with pytest.raises(pp.PlanError):
        pp.commit_plan(plan)
    assert target.read_bytes() == b"KEEP\n"


def test_modify_and_delete(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    (tmp_path / "d.txt").write_bytes(b"bye\n")
    apply_body(
        tmp_path,
        "--- a.txt\n+++ a.txt\n2- two\n2+ TWO\n"
        "--- d.txt\n+++ d.txt\ndelete file\n1- bye\n",
    )
    assert (tmp_path / "a.txt").read_bytes() == b"one\nTWO\nthree\n"
    assert not (tmp_path / "d.txt").exists()


def test_delete_file_without_ops_deletes_whole_file(tmp_path) -> None:
    (tmp_path / "d.txt").write_bytes(b"anything\n")
    apply_body(tmp_path, "--- d.txt\n+++ d.txt\ndelete file\n")
    assert not (tmp_path / "d.txt").exists()


def test_path_traversal_cannot_escape_target(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret\n")
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- ../outside.txt\n+++ ../outside.txt\n1- secret\n1+ pwn\n"))
    assert outside.read_bytes() == b"secret\n"


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "C:/Windows/win.ini", "//server/share/x", "file:stream", "CON"],
)
def test_absolute_and_special_paths_rejected(path: str) -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text(f"--- {path}\n+++ {path}\n1+ x\n"))


def test_symlink_target_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"secret\n")
    link = root / "link.txt"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")

    plan = pp.build_plan(
        pp.parse(patch_text("--- link.txt\n+++ link.txt\n1- secret\n1+ pwn\n")),
        root,
    )
    assert plan.errors
    assert "symlink" in plan.errors[0][1]
    assert outside.read_bytes() == b"secret\n"


def test_symlink_parent_rejected(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.txt").write_bytes(b"x\n")
    try:
        os.symlink(outside, root / "sub")
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")

    plan = pp.build_plan(
        pp.parse(patch_text("--- sub/f.txt\n+++ sub/f.txt\n1- x\n1+ y\n")),
        root,
    )
    assert plan.errors
    assert (outside / "f.txt").read_bytes() == b"x\n"


def test_duplicate_blocks_rejected_by_parser() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(
            patch_text("--- a.txt\n+++ a.txt\n1+ x\n--- a.txt\n+++ a.txt\n1+ y\n")
        )


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive collision hanya di Windows")
def test_case_insensitive_duplicate_target_rejected(tmp_path) -> None:
    (tmp_path / "A.txt").write_bytes(b"x\n")
    patch = pp.parse(
        patch_text(
            "--- A.txt\n+++ A.txt\n1+ a\n"
            "--- a.txt\n+++ a.txt\n1+ b\n"
        )
    )
    plan = pp.build_plan(patch, tmp_path)
    assert plan.errors


def test_invalid_target_directory(tmp_path) -> None:
    with pytest.raises(pp.PatchApplyError):
        pp.build_plan(pp.parse(patch_text("")), tmp_path / "missing")
    file_target = tmp_path / "file"
    file_target.write_bytes(b"x")
    with pytest.raises(pp.PatchApplyError):
        pp.build_plan(pp.parse(patch_text("")), file_target)


def test_target_that_is_directory_rejected(tmp_path) -> None:
    (tmp_path / "dir").mkdir()
    plan = pp.build_plan(
        pp.parse(patch_text("--- dir\n+++ dir\n1+ x\n")), tmp_path
    )
    assert plan.errors
    assert "direktori" in plan.errors[0][1]


def test_parent_child_path_conflict_rejected(tmp_path) -> None:
    patch = pp.parse(
        patch_text(
            "--- a\n+++ a\nnew file\n1+ x\n"
            "--- a/b\n+++ a/b\nnew file\n1+ y\n"
        )
    )
    plan = pp.build_plan(patch, tmp_path)
    assert plan.errors
    assert any("konflik" in message for _rel, message in plan.errors)


def test_existing_file_as_parent_rejected(tmp_path) -> None:
    (tmp_path / "a").write_bytes(b"file\n")
    plan = pp.build_plan(
        pp.parse(patch_text("--- a/b\n+++ a/b\nnew file\n1+ y\n")), tmp_path
    )
    assert plan.errors
    assert "parent" in plan.errors[0][1] or "direktori" in plan.errors[0][1]


def test_no_temporary_files_left_after_atomic_write(tmp_path) -> None:
    (tmp_path / "a.txt").write_bytes(b"one\n")
    apply_body(tmp_path, "--- a.txt\n+++ a.txt\n1+ two\n")
    leftovers = [p for p in tmp_path.rglob(".pypatch_tmp_*")]
    assert leftovers == []


@pytest.mark.skipif(os.name == "nt", reason="mode bit POSIX tidak representatif di Windows")
def test_file_mode_preserved_on_modify(tmp_path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\n")
    os.chmod(target, 0o640)
    apply_body(tmp_path, "--- a.txt\n+++ a.txt\n1+ two\n")
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_unicode_and_space_in_path(tmp_path) -> None:
    apply_body(
        tmp_path,
        "--- folder ruang/café.txt\n+++ folder ruang/café.txt\nnew file\n1+ isi\n",
    )
    assert (tmp_path / "folder ruang" / "café.txt").read_bytes() == b"isi\n"


def test_commit_aborts_if_file_changed_after_plan(tmp_path) -> None:
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_bytes(b"a1\n")
    b.write_bytes(b"b1\n")
    plan = pp.build_plan(
        pp.parse(
            patch_text(
                "--- a.txt\n+++ a.txt\n1- a1\n1+ A1\n"
                "--- b.txt\n+++ b.txt\n1- b1\n1+ B1\n"
            )
        ),
        tmp_path,
    )
    a.write_bytes(b"changed externally\n")
    with pytest.raises(pp.PatchApplyError, match="berubah sejak validasi"):
        pp.commit_plan(plan)
    assert a.read_bytes() == b"changed externally\n"
    assert b.read_bytes() == b"b1\n"


def test_create_race_does_not_overwrite_existing_file(tmp_path) -> None:
    plan = pp.build_plan(
        pp.parse(patch_text("--- race.txt\n+++ race.txt\nnew file\n1+ ours\n")),
        tmp_path,
    )
    (tmp_path / "race.txt").write_bytes(b"theirs\n")
    with pytest.raises(pp.PatchApplyError):
        pp.commit_plan(plan)
    assert (tmp_path / "race.txt").read_bytes() == b"theirs\n"
