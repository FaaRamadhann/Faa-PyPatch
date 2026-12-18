from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import patch_text

import pypatch as pp

GIT = shutil.which("git")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    assert GIT is not None
    return subprocess.run(
        [GIT, "-C", str(repo), "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


def init_repo(path: Path, files: dict[str, bytes]) -> Path:
    path.mkdir()
    for name, data in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    result = subprocess.run(
        [GIT, "init", "-q", str(path)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    return path


def collect_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }


def expected_files(base: Path, files: dict[str, bytes], body: str) -> dict[str, bytes]:
    root = base / "expected"
    root.mkdir()
    for name, data in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    plan = pp.build_plan(pp.parse(patch_text(body)), root)
    if plan.errors:
        raise AssertionError(plan.errors)
    pp.commit_plan(plan)
    return collect_files(root)


GIT_CASES = [
    ({"f.txt": b"a\nb\nc\n"}, "--- f.txt\n+++ f.txt\n1+ x\n"),
    ({"f.txt": b"a\nb\n"}, "--- f.txt\n+++ f.txt\n0+ z\n"),
    ({"f.txt": b"a\nb\n"}, "--- f.txt\n+++ f.txt\n2+ z\n"),
    (
        {"f.txt": b"a\nb\nc\nd\ne\n"},
        "--- f.txt\n+++ f.txt\n0+ top\n2+ after2\n4+ after4\n",
    ),
    ({"f.txt": b"a\nb\nc\n"}, "--- f.txt\n+++ f.txt\n2- b\n2+ B\n"),
    ({"f.txt": b"a\nb\n"}, "--- f.txt\n+++ f.txt\n1+ x\n1+ y\n"),
    ({"f.txt": b"a\nb\nc\n"}, "--- f.txt\n+++ f.txt\n2- b\n"),
    ({"f.txt": b"a\nb\nc\nd\n"}, "--- f.txt\n+++ f.txt\n2- b\n3- c\n"),
    ({"f.txt": b"a\nb"}, "--- f.txt\n+++ f.txt\n2+ z\n"),
    ({"f.txt": b"a\nb"}, "--- f.txt\n+++ f.txt\n2- b\n2+ Z\n"),
    ({}, "--- n.txt\n+++ n.txt\nnew file\n1+ one\n2+ two\n"),
    ({}, "--- n.txt\n+++ n.txt\nnew file\n"),
    ({"d.txt": b"one\ntwo\n"}, "--- d.txt\n+++ d.txt\ndelete file\n1- one\n2- two\n"),
    ({"d.txt": b""}, "--- d.txt\n+++ d.txt\ndelete file\n"),
    (
        {"f.txt": b"a\n" + b"b\n" * 30 + b"z\n"},
        "--- f.txt\n+++ f.txt\n2- b\n2+ B\n30+ after\n",
    ),
    (
        {"folder ruang/café.txt": b"a\nb\n"},
        "--- folder ruang/café.txt\n+++ folder ruang/café.txt\n2- b\n2+ B\n",
    ),
]

# Zero-context diff tidak dapat mengetahui apakah file berakhir newline atau
# berapa baris file yang dihapus tanpa --dir. Kasus tersebut diuji lewat mode
# context (yang membaca file asli) dan bukan diklaim aman di mode zero.
ZERO_UNSAFE_BODIES = {
    "--- f.txt\n+++ f.txt\n2+ z\n",       # file sumber tanpa trailing newline
    "--- f.txt\n+++ f.txt\n2- b\n2+ Z\n",  # file sumber tanpa trailing newline
    "--- d.txt\n+++ d.txt\ndelete file\n",  # jumlah baris tidak diketahui
}
ZERO_CASES = [case for case in GIT_CASES if case[1] not in ZERO_UNSAFE_BODIES]


def assert_git_applies(
    tmp_path: Path, files: dict[str, bytes], body: str, mode: str
) -> None:
    parsed = pp.parse(patch_text(body))
    expected = expected_files(tmp_path, files, body)
    repo = init_repo(tmp_path / "repo", files)
    diff = pp.to_unified_diff(parsed, repo if mode == "context" else None)
    patch_path = tmp_path / f"{mode}.patch"
    patch_path.write_bytes(diff.encode("utf-8"))
    flags = [] if mode == "context" else ["--unidiff-zero"]
    check = git(repo, "apply", "--check", *flags, str(patch_path))
    assert check.returncode == 0, check.stderr + "\n" + diff
    apply_result = git(repo, "apply", *flags, str(patch_path))
    assert apply_result.returncode == 0, apply_result.stderr + "\n" + diff
    assert collect_files(repo) == expected


@pytest.mark.skipif(GIT is None, reason="git tidak tersedia")
@pytest.mark.parametrize("files,body", GIT_CASES)
def test_context_diff_is_applied_by_git(
    tmp_path: Path, files: dict[str, bytes], body: str
) -> None:
    assert_git_applies(tmp_path, files, body, "context")


@pytest.mark.skipif(GIT is None, reason="git tidak tersedia")
@pytest.mark.parametrize("files,body", ZERO_CASES)
def test_zero_diff_is_applied_by_git(
    tmp_path: Path, files: dict[str, bytes], body: str
) -> None:
    assert_git_applies(tmp_path, files, body, "zero")


@pytest.mark.skipif(GIT is None, reason="git tidak tersedia")
def test_context_diff_with_crlf_file(tmp_path) -> None:
    files = {"f.txt": b"a\r\nb\r\nc\r\n"}
    body = "--- f.txt\n+++ f.txt\n2- b\n2+ B\n"
    expected = expected_files(tmp_path, files, body)
    repo = init_repo(tmp_path / "repo", files)
    diff = pp.to_unified_diff(pp.parse(patch_text(body)), repo)
    patch_path = tmp_path / "crlf.patch"
    patch_path.write_bytes(diff.encode("utf-8"))
    result = git(repo, "apply", str(patch_path))
    assert result.returncode == 0, result.stderr + "\n" + diff
    assert collect_files(repo) == expected


def test_zero_context_diff_has_correct_header_numbers() -> None:
    patch = pp.parse(patch_text("--- f\n+++ f\n2- b\n2+ B\n4+ after\n"))
    diff = pp.to_unified_diff(patch)
    assert "@@ -2,1 +2,1 @@" in diff
    assert "@@ -4,0 +5,1 @@" in diff


def test_zero_context_new_file_diff() -> None:
    diff = pp.to_unified_diff(
        pp.parse(patch_text("--- n.txt\n+++ n.txt\nnew file\n1+ one\n2+ two\n"))
    )
    assert "new file mode 100644" in diff
    assert "@@ -0,0 +1,2 @@" in diff


def test_zero_context_delete_requires_complete_ops() -> None:
    patch = pp.parse(
        patch_text("--- d.txt\n+++ d.txt\ndelete file\n1- one\n2- two\n")
    )
    assert "@@ -1,2 +0,0 @@" in pp.to_unified_diff(patch)

    partial = pp.parse(patch_text("--- d.txt\n+++ d.txt\ndelete file\n1- one\n3- three\n"))
    with pytest.raises(pp.ConversionError):
        pp.to_unified_diff(partial)


def test_zero_context_delete_without_ops_needs_dir() -> None:
    patch = pp.parse(patch_text("--- d.txt\n+++ d.txt\ndelete file\n"))
    with pytest.raises(pp.ConversionError, match="--dir"):
        pp.to_unified_diff(patch)


def test_context_diff_requires_existing_target(tmp_path) -> None:
    patch = pp.parse(patch_text("--- missing.txt\n+++ missing.txt\n1+ x\n"))
    with pytest.raises(pp.PatchApplyError):
        pp.to_unified_diff(patch, tmp_path)


def test_context_delete_partial_coverage_rejected(tmp_path) -> None:
    (tmp_path / "d.txt").write_bytes(b"one\ntwo\n")
    patch = pp.parse(patch_text("--- d.txt\n+++ d.txt\ndelete file\n1- one\n"))
    with pytest.raises(pp.PatchApplyError, match="mencakup semua baris"):
        pp.to_unified_diff(patch, tmp_path)


def test_convert_target_must_be_directory(tmp_path) -> None:
    file_target = tmp_path / "file"
    file_target.write_bytes(b"x")
    patch = pp.parse(patch_text("--- f\n+++ f\n1+ x\n"))
    with pytest.raises(pp.ConversionError):
        pp.to_unified_diff(patch, file_target)


def test_convert_modify_no_ops_is_empty(tmp_path) -> None:
    (tmp_path / "f.txt").write_bytes(b"a\n")
    patch = pp.parse(patch_text("--- f.txt\n+++ f.txt\n"))
    assert pp.to_unified_diff(patch, tmp_path) == ""
