from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from conftest import PROJECT_ROOT, run_cli

import pypatch as pp

# ---------------------------------------------------------------------------
# Helper lokal
# ---------------------------------------------------------------------------

def make_text_patch(version: int, body: str) -> str:
    header = "# pypatch v2" if version == 2 else "# pypatch v1"
    return header + "\n" + body


def apply_patch_bytes(
    tmp_path: Path,
    name: str,
    version: int,
    body: str,
    files: dict[str, bytes],
) -> tuple[dict[str, bytes], Path]:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        destination = root / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    patch = pp.parse(make_text_patch(version, body))
    plan = pp.build_plan(patch, root)
    assert not plan.errors, plan.errors
    pp.commit_plan(plan)
    result = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    return result, root


def plan_for(
    root: Path, version: int, body: str
) -> pp.Plan:
    return pp.build_plan(pp.parse(make_text_patch(version, body)), root)


def apply_cli_patch(
    root: Path,
    name: str,
    version: int,
    body: str,
    *,
    extra: tuple[str, ...] = (),
    input_text: str | None = None,
):
    patch = root / name
    patch.write_bytes(make_text_patch(version, body).encode("utf-8"))
    return run_cli(
        "apply", str(patch), "-d", str(root), *extra,
        cwd=root, input_text=input_text,
    )


def read_manifest(path: Path) -> dict:
    return json.loads((path / pp.BACKUP_MARKER).read_text(encoding="utf-8"))


def backup_dir_from_stdout(stdout: str) -> Path:
    for line in stdout.splitlines():
        if "Backup:" in line:
            return Path(line.split("Backup:", 1)[1].strip())
    raise AssertionError(f"Backup: tidak ada di stdout: {stdout!r}")


def make_symlink(src: Path, dst: Path, *, directory: bool = False) -> None:
    try:
        os.symlink(src, dst, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")


# ---------------------------------------------------------------------------
# Format v2: parser, apply, konflik, semua direktif
# ---------------------------------------------------------------------------

def test_v2_replace_insert_delete_apply_exact(tmp_path: Path) -> None:
    original = b"alpha\r\nbeta\r\ngamma\r\ndelta\r\nepsilon\r\n"
    expected = (
        b"top\r\nalpha\r\n"
        b"BETA-1\r\nBETA-2\r\n"
        b"gamma\r\n"
        b"epsilon\r\n"
        b"tail\r\n"
    )
    body = (
        "--- f.c\n+++ f.c\n"
        "[insert-before 1]\n"
        "+ top\n"
        "[replace 2]\n"
        "- beta\n"
        "+ BETA-1\n"
        "+ BETA-2\n"
        "[delete 4]\n"
        "- delta\n"
        "[insert-after 5]\n"
        "+ tail\n"
    )
    result, _root = apply_patch_bytes(
        tmp_path, "a", 2, body, {"f.c": original}
    )
    assert result["f.c"] == expected


def test_v2_all_or_nothing_on_conflict(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\ntwo\n")
    (root / "b.txt").write_bytes(b"other\n")
    patch = root / "p.pypatch"
    patch.write_bytes(
        make_text_patch(
            2,
            "--- a.txt\n+++ a.txt\n[replace 1]\n- one\n+ ONE\n"
            "--- b.txt\n+++ b.txt\n[replace 1]\n- tidak-ada\n+ NEW\n",
        ).encode("utf-8")
    )
    result = run_cli(
        "apply", str(patch), "-d", str(root), cwd=root
    )
    assert result.returncode == 1
    assert "verifikasi gagal" in result.stderr
    assert (root / "a.txt").read_bytes() == b"one\ntwo\n"
    assert (root / "b.txt").read_bytes() == b"other\n"
    assert not (root / pp.BACKUP_DIR_NAME).exists()


def test_v2_new_file_and_delete_file_modes(tmp_path: Path) -> None:
    body = (
        "--- created.txt\n+++ created.txt\nnew file\n"
        "+   first\n+\n+\tsecond\n"
        "--- gone.txt\n+++ gone.txt\ndelete file\n"
        "- old-a\n-\n- old-b\n"
        "--- empty_delete.txt\n+++ empty_delete.txt\ndelete file\n"
    )
    result, _root = apply_patch_bytes(
        tmp_path,
        "modes",
        2,
        body,
        {"gone.txt": b"old-a\n\nold-b\n", "empty_delete.txt": b"anything\n"},
    )
    assert result == {"created.txt": b"  first\n\n\tsecond\n"}


def test_v2_no_final_newline_states_preserved(tmp_path: Path) -> None:
    cases = [
        (
            "[replace 2]\n- old\n+ new\n",
            b"keep\nold",
            b"keep\nnew",
        ),
        (
            "[insert-after 2]\n+ added\n",
            b"keep\nold",
            b"keep\nold\nadded",
        ),
        (
            "[delete 2]\n- old\n",
            b"keep\nold",
            b"keep\n",
        ),
        (
            "[replace 2]\n- old1\n- old2\n+ new1\n+ new2\n",
            b"keep\nold1\nold2",
            b"keep\nnew1\nnew2",
        ),
    ]
    for idx, (body, original, expected) in enumerate(cases):
        result, _root = apply_patch_bytes(
            tmp_path,
            f"eol_{idx}",
            2,
            "--- f\n+++ f\n" + body,
            {"f": original},
        )
        assert result["f"] == expected, (idx, result["f"], expected)


@pytest.mark.parametrize(
    "body, message",
    [
        ("--- f\n+++ f\n[replace 1]\n+ only-new\n", "[replace] membutuhkan"),
        ("--- f\n+++ f\n[insert-after 1]\n", "[insert-after] membutuhkan"),
        ("--- f\n+++ f\n[insert-before 1]\n", "[insert-before] membutuhkan"),
        ("--- f\n+++ f\n[delete 1]\n", "[delete] membutuhkan"),
        ("--- f\n+++ f\n[delete 1]\n- a\n- b\n", "tepat satu baris"),
        ("--- f\n+++ f\n[replace 0]\n- a\n+ b\n", "minimal 1"),
        ("--- f\n+++ f\n[delete 0]\n- a\n", "minimal 1"),
        ("--- f\n+++ f\n[unknown 1]\n", "tidak dikenali"),
        ("--- f\n+++ f\n[replace 1]\n+ a\n- b\n", "tidak boleh setelah"),
        ("--- f\n+++ f\n- outside\n", "harus berada di dalam direktif"),
    ],
)
def test_v2_directive_syntax_errors(body: str, message: str) -> None:
    with pytest.raises(pp.PatchSyntaxError, match=re.escape(message)):
        pp.parse(make_text_patch(2, body))


def test_version_detection_and_unsupported_headers() -> None:
    patch = pp.parse(make_text_patch(2, "--- f\n+++ f\n[delete 1]\n- a\n"))
    assert patch.version == 2
    with pytest.raises(pp.PatchSyntaxError, match="v3 tidak didukung"):
        pp.parse("# pypatch v3\n--- f\n+++ f\n")
    with pytest.raises(pp.PatchSyntaxError, match="Header"):
        pp.parse("# pypatch v2 extra\n--- f\n+++ f\n")


# ---------------------------------------------------------------------------
# Sintaks TAB dan whitespace byte-level
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("version", [1, 2])
def test_tab_syntax_variants_yield_identical_bytes(
    tmp_path: Path, version: int
) -> None:
    if version == 1:
        old_prefix, new_prefix = "1-", "1+"
    else:
        old_prefix, new_prefix = "-", "+"

    one_tab = [
        old_prefix + "\t  old  ",
        old_prefix + " \t  old  ",
        old_prefix + "\\T  old  ",
        old_prefix + "\\T1  old  ",
        old_prefix + "\\T{1}  old  ",
        old_prefix + "\\e\\t  old  ",
    ]
    two_tabs = [
        old_prefix + "\t\t  old  ",
        old_prefix + " \t\t  old  ",
        old_prefix + "\\T2  old  ",
        old_prefix + "\\T{2}  old  ",
        old_prefix + "\\e\\t\\t  old  ",
    ]
    three_tabs = [
        old_prefix + "\t\t\tXold",
        old_prefix + "\\T3Xold",
        old_prefix + "\\T{3}Xold",
        old_prefix + "\\e\\t\\t\\tXold",
    ]
    groups = [
        (one_tab, new_prefix + "\t  NEW  ", "\t  old  ", "\t  NEW  "),
        (two_tabs, new_prefix + "\\T2  NEW  ", "\t\t  old  ", "\t\t  NEW  "),
        (three_tabs, new_prefix + "\\T{3}NEW", "\t\t\tXold", "\t\t\tNEW"),
    ]
    for group_idx, (variants, new_line, old_value, expected_value) in enumerate(groups):
        outputs: set[bytes] = set()
        for idx, old_line in enumerate(variants):
            if version == 1:
                body = f"--- f.c\n+++ f.c\n{old_line}\n{new_line}\n"
            else:
                body = f"--- f.c\n+++ f.c\n[replace 1]\n{old_line}\n{new_line}\n"
            result, _root = apply_patch_bytes(
                tmp_path,
                f"v{version}_{group_idx}_{idx}",
                version,
                body,
                {"f.c": (old_value + "\r\n").encode()},
            )
            outputs.add(result["f.c"])
        assert len(outputs) == 1, outputs
        assert next(iter(outputs)) == (expected_value + "\r\n").encode()


@pytest.mark.parametrize("version", [1, 2])
def test_tab_plus_spaces_preserved_exactly(tmp_path: Path, version: int) -> None:
    if version == 1:
        body = (
            "--- f.c\n+++ f.c\n"
            "2-\t  old\t \n2+\t  new\t \n"
            "3-\\e   keep  \n3+\\e   KEEP  \n"
        )
    else:
        body = (
            "--- f.c\n+++ f.c\n"
            "[replace 2]\n-\t  old\t \n+\t  new\t \n"
            "[replace 3]\n-\\e   keep  \n+\\e   KEEP  \n"
        )
    result, _root = apply_patch_bytes(
        tmp_path,
        f"ws{version}",
        version,
        body,
        {"f.c": b"first\n\t  old\t \n   keep  \n"},
    )
    assert result["f.c"] == b"first\n\t  new\t \n   KEEP  \n"


def test_generated_template_preserves_literal_backslash_text(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.c"
    original = (
        b"\\Tliteral at start\n"
        b"printf(\"a\\tb\\n\");\n"
        b"  leading space\n"
        b"\t  tab then spaces  \n"
        b"\\e\\s literal escape text\n"
        b"last without newline"
    )
    source.write_bytes(original)
    for version in (1, 2):
        output = tmp_path / f"generated_v{version}.pypatch"
        result = run_cli(
            "--custpatch", str(source), "1", "6", str(output),
            "--version", str(version), cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        generated = output.read_bytes()
        assert generated.startswith(
            b"# pypatch v2\n" if version == 2 else b"# pypatch v1\n"
        )
        parsed = pp.read_patch_file(output)
        texts = [op.text for op in parsed.blocks[0].ops]
        for line in original.split(b"\n"):
            text = line.decode("utf-8")
            assert texts.count(text) == 2, (version, text, texts)
        # Template belum diubah: apply tidak mengubah satu byte pun.
        apply_result = run_cli("apply", str(output), "-d", str(tmp_path), cwd=tmp_path)
        assert apply_result.returncode == 0, apply_result.stderr
        assert source.read_bytes() == original
        assert len(list((tmp_path / pp.BACKUP_DIR_NAME).glob("backup_*"))) == version


def test_generator_v1_v2_cli_versions_and_invalid_arg(tmp_path: Path) -> None:
    source = tmp_path / "kernel.c"
    source.write_bytes(
        b"#include <x.h>\r\n\tint a;\r\n  int b;  \r\n\r\nlast"
    )
    for version in (1, 2):
        output = tmp_path / f"out_v{version}.pypatch"
        result = run_cli(
            "-cp", str(source), "1", "5", str(output),
            "--version", str(version), cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        assert output.read_bytes().startswith(
            b"# pypatch v2\n" if version == 2 else b"# pypatch v1\n"
        )
        preview = run_cli("preview", str(output), cwd=tmp_path)
        assert preview.returncode == 0, preview.stderr
        check = run_cli("check", str(output), "-d", str(tmp_path), cwd=tmp_path)
        assert check.returncode == 0, check.stderr
        dry = run_cli(
            "apply", str(output), "-d", str(tmp_path), "--dry-run", cwd=tmp_path
        )
        assert dry.returncode == 0, dry.stderr
        assert "Dry-run" in dry.stdout
        assert source.read_bytes() == (
            b"#include <x.h>\r\n\tint a;\r\n  int b;  \r\n\r\nlast"
        )
    default_output = tmp_path / "default.pypatch"
    result = run_cli(
        "--custpatch", str(source), "2", "2", str(default_output), cwd=tmp_path
    )
    assert result.returncode == 0, result.stderr
    assert default_output.read_text(encoding="utf-8").startswith("# pypatch v1\n")
    invalid = run_cli(
        "--custpatch", str(source), "1", "1", str(tmp_path / "bad.pypatch"),
        "--version", "3", cwd=tmp_path,
    )
    assert invalid.returncode == 2
    assert not (tmp_path / "bad.pypatch").exists()
    version_out = run_cli("--version", cwd=tmp_path)
    assert version_out.returncode == 0
    assert "2.0.2" in version_out.stdout


def test_generator_edited_v2_template_applies_and_undoes(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.c"
    source.write_bytes(b"\told value\n")
    output = tmp_path / "edit.pypatch"
    pp.generate_custom_patch(source, 1, 1, output, version=2)
    text = output.read_text(encoding="utf-8")
    assert "[replace 1]" in text
    assert "-\told value" in text
    edited = text.replace("+\told value", "+\tnew value")
    assert edited != text
    output.write_text(edited, encoding="utf-8")
    result = run_cli("apply", str(output), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert source.read_bytes() == b"\tnew value\n"
    backup = backup_dir_from_stdout(result.stdout)
    undo = run_cli("undo", backup.name, cwd=tmp_path)
    assert undo.returncode == 0, undo.stderr
    assert source.read_bytes() == b"\told value\n"


def test_kernel_fixture_mixed_whitespace_apply_check_preview_dry_run_undo(
    tmp_path: Path,
) -> None:
    fixture = PROJECT_ROOT / "tests" / "fixtures" / "kernel_sample.c"
    target = tmp_path / "kernel_sample.c"
    original = fixture.read_bytes()
    target.write_bytes(original)
    assert b"\t" in original
    assert b"  " in original
    assert b"\t  " in original
    assert b"IMG_BOOL img_other = IMG_TRUE;" in original
    assert b"uint32_t mask = 0x1u;" in original
    assert b"\r\n" not in original
    # Ganti dua baris kernel dengan indentasi campuran, lewat varian escape TAB.
    expected = original.replace(
        b"\t  IMG_BOOL img_other = IMG_TRUE;  ",
        b"\t  IMG_BOOL img_other = IMG_FALSE;  ",
    ).replace(
        b"\tuint32_t mask = 0x1u;",
        b"\tuint32_t mask = 0x3u;",
    )
    body = (
        "--- kernel_sample.c\n+++ kernel_sample.c\n"
        "[replace 4]\n"
        "-\t  IMG_BOOL img_other = IMG_TRUE;  \n"
        "+\t  IMG_BOOL img_other = IMG_FALSE;  \n"
        "[replace 6]\n"
        "-\\Tuint32_t mask = 0x1u;\n"
        "+\\Tuint32_t mask = 0x3u;\n"
    )
    patch = tmp_path / "kernel_fix.pypatch"
    patch.write_bytes(make_text_patch(2, body).encode("utf-8"))
    for args in (
        ("preview", str(patch)),
        ("check", str(patch), "-d", str(tmp_path)),
        ("apply", str(patch), "-d", str(tmp_path), "--dry-run"),
    ):
        result = run_cli(*args, cwd=tmp_path)
        assert result.returncode == 0, result.stderr
    assert target.read_bytes() == original
    result = run_cli("apply", str(patch), "-d", str(tmp_path), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == expected
    backup = backup_dir_from_stdout(result.stdout)
    assert backup.name == "backup_001"
    assert (backup / pp.BACKUP_ORIGINALS_DIR / "kernel_sample.c").read_bytes() == original
    assert read_manifest(backup)["patch_version"] == 2
    undo = run_cli("undo", "backup_001", cwd=tmp_path)
    assert undo.returncode == 0, undo.stderr
    assert target.read_bytes() == original
    assert backup.exists()


# ---------------------------------------------------------------------------
# Backup portabel, list/info/verify/remove, undo dan dry-run
# ---------------------------------------------------------------------------

def test_project_backup_layout_manifest_info_verify_and_undo(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    (root / "b.txt").write_bytes(b"bee\n")
    result = apply_cli_patch(
        root,
        "p1.pypatch",
        2,
        "--- a.txt\n+++ a.txt\n[replace 1]\n- one\n+ ONE\n"
        "--- b.txt\n+++ b.txt\n[replace 1]\n- bee\n+ BEE\n",
    )
    assert result.returncode == 0, result.stderr
    backup = root / pp.BACKUP_DIR_NAME / "backup_001"
    assert backup_dir_from_stdout(result.stdout) == backup
    assert "ID: backup_001" in result.stdout
    assert "Undo:" in result.stdout
    assert (backup / "manifest.json").is_file()
    assert (backup / "original_files" / "a.txt").read_bytes() == b"one\n"
    assert (backup / "original_files" / "b.txt").read_bytes() == b"bee\n"
    manifest = read_manifest(backup)
    assert manifest["format"] == pp.BACKUP_FORMAT
    assert manifest["version"] == pp.BACKUP_VERSION
    assert manifest["layout"] == "project"
    assert manifest["id"] == "backup_001"
    assert manifest["patch_file"].endswith("p1.pypatch")
    assert manifest["patch_version"] == 2
    assert manifest["original_dir"] == "original_files"
    assert manifest["target"] == str(root.resolve())
    assert manifest["created"]
    assert manifest["undo"]["target"] == manifest["target"]
    assert {item["path"] for item in manifest["files"]} == {"a.txt", "b.txt"}
    for item in manifest["files"]:
        assert item["original"] == f"original_files/{item['path']}"
        assert len(item["sha256"]) == 64
        assert item["size"] == len((root / item["path"]).read_bytes())

    # Apply kedua membuat ID unik baru dan tidak menimpa backup lama.
    result2 = apply_cli_patch(
        root,
        "p2.pypatch",
        1,
        "--- a.txt\n+++ a.txt\n1- ONE\n1+ TWO\n",
    )
    assert result2.returncode == 0, result2.stderr
    assert (root / pp.BACKUP_DIR_NAME / "backup_002").is_dir()
    assert (backup / "original_files" / "a.txt").read_bytes() == b"one\n"

    listed = run_cli("backup", "list", cwd=root)
    assert listed.returncode == 0, listed.stderr
    assert "backup_001" in listed.stdout
    assert "backup_002" in listed.stdout
    assert "Total backup: 2" in listed.stdout

    info = run_cli("backup", "info", "backup_001", "--json", cwd=root)
    assert info.returncode == 0, info.stderr
    payload = json.loads(info.stdout)
    assert payload["id"] == "backup_001"
    assert payload["layout"] == "project"
    assert payload["patch_version"] == 2
    assert payload["dirs"] == []
    assert {entry["path"] for entry in payload["files"]} == {"a.txt", "b.txt"}

    info_text = run_cli("backup", "info", "backup_001", cwd=root)
    assert info_text.returncode == 0, info_text.stderr
    assert "ID          : backup_001" in info_text.stdout
    assert "Layout      : project" in info_text.stdout

    verified = run_cli("backup", "verify", "backup_002", cwd=root)
    assert verified.returncode == 0, verified.stderr
    assert "checksum & ukuran cocok" in verified.stdout
    assert (root / "a.txt").read_bytes() == b"TWO\n"

    # Korupsi data asli: verify/info menolak, target tidak termutasi.
    original = root / pp.BACKUP_DIR_NAME / "backup_002" / "original_files" / "a.txt"
    original.write_bytes(b"tampered")
    with pytest.raises(pp.BackupError, match="checksum tidak cocok"):
        pp.verify_backup(root / pp.BACKUP_DIR_NAME / "backup_002")
    bad_verify = run_cli("backup", "verify", "backup_002", cwd=root)
    assert bad_verify.returncode == 1
    assert "checksum tidak cocok" in bad_verify.stderr
    assert (root / "a.txt").read_bytes() == b"TWO\n"


def test_backup_custom_directory_via_cli_and_env(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    patch = root / "p.pypatch"
    patch.write_bytes(
        make_text_patch(1, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n").encode()
    )
    custom = tmp_path / "custom-backups"
    applied = run_cli(
        "apply", str(patch), "-d", str(root), "--backup-dir", str(custom),
        cwd=root,
    )
    assert applied.returncode == 0, applied.stderr
    backup = custom / "backup_001"
    assert backup.is_dir()
    assert (backup / "manifest.json").is_file()
    assert not (root / pp.BACKUP_DIR_NAME).exists()

    listed = run_cli(
        "backup", "list", "--backup-dir", str(custom), cwd=root
    )
    assert listed.returncode == 0, listed.stderr
    assert "backup_001" in listed.stdout
    dry = run_cli(
        "undo", "backup_001", "--dry-run", "--backup-dir", str(custom), cwd=root
    )
    assert dry.returncode == 0, dry.stderr
    assert "Dry-run" in dry.stdout
    assert (root / "a.txt").read_bytes() == b"ONE\n"
    undone = run_cli(
        "undo", "backup_001", "--backup-dir", str(custom), cwd=root
    )
    assert undone.returncode == 0, undone.stderr
    assert (root / "a.txt").read_bytes() == b"one\n"
    assert backup.exists()

    # PYPATCH_BACKUP_DIR dipakai bila --backup-dir tidak diberikan.
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYPATCH_BACKUP_DIR"] = str(custom)
    applied_env = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "pypatch.py"), "apply", str(patch), "-d", str(root)],
        cwd=root, capture_output=True, text=True, encoding="utf-8",
        env=env, timeout=60, check=False,
    )
    assert applied_env.returncode == 0, applied_env.stderr
    assert (custom / "backup_002").is_dir()


def test_undo_dry_run_conflict_force_unrestorable_and_latest(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    applied = apply_cli_patch(
        root,
        "p1.pypatch",
        1,
        "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n",
    )
    assert applied.returncode == 0, applied.stderr
    backup = root / pp.BACKUP_DIR_NAME / "backup_001"

    # Dry-run: laporan lengkap, tidak mengubah file.
    dry = run_cli("undo", "backup_001", "--dry-run", cwd=root)
    assert dry.returncode == 0, dry.stderr
    assert "pulihkan" in dry.stdout
    assert "sekarang 4 byte -> backup 4 byte" in dry.stdout
    assert "Ringkasan: 1 dipulihkan, 0 dihapus, 0 konflik, 0 tak dapat dipulihkan." in dry.stdout
    assert (root / "a.txt").read_bytes() == b"ONE\n"

    # Ubah file setelah apply: dry-run melaporkan konflik, real undo memblokir.
    (root / "a.txt").write_bytes(b"user edit\n")
    dry_conflict = run_cli("undo", "latest", "--dry-run", cwd=root)
    assert dry_conflict.returncode == 0, dry_conflict.stderr
    assert "Konflik: a.txt" in dry_conflict.stdout
    assert "1 konflik" in dry_conflict.stdout
    assert (root / "a.txt").read_bytes() == b"user edit\n"
    blocked = run_cli("undo", "latest", cwd=root)
    assert blocked.returncode == 1
    assert "Konflik undo" in blocked.stderr
    assert (root / "a.txt").read_bytes() == b"user edit\n"
    forced = run_cli("undo", "latest", "--force", cwd=root)
    assert forced.returncode == 0, forced.stderr
    assert (root / "a.txt").read_bytes() == b"one\n"
    assert backup.exists()

    # Data asli hilang: dry-run menandai tak dapat dipulihkan, real undo gagal.
    (root / "a.txt").write_bytes(b"ONE\n")
    original = backup / "original_files" / "a.txt"
    original.unlink()
    dry_missing = run_cli("undo", "backup_001", "--dry-run", cwd=root)
    assert dry_missing.returncode == 0, dry_missing.stderr
    assert "TIDAK DAPAT DIPULIHKAN" in dry_missing.stdout
    assert "1 tak dapat dipulihkan" in dry_missing.stdout
    assert "Tidak dapat dipulihkan (data backup hilang): a.txt" in dry_missing.stdout
    assert (root / "a.txt").read_bytes() == b"ONE\n"
    failed = run_cli("undo", "backup_001", cwd=root)
    assert failed.returncode == 1
    assert "data backup hilang/rusak" in failed.stderr or "tidak valid" in failed.stderr
    assert (root / "a.txt").read_bytes() == b"ONE\n"

    # Default undo tanpa argumen memakai latest (backup_001).
    original.write_bytes(b"one\n")
    default_undo = run_cli("undo", cwd=root)
    assert default_undo.returncode == 0, default_undo.stderr
    assert (root / "a.txt").read_bytes() == b"one\n"
    assert backup.exists()


def test_undo_dry_run_corrupt_original_is_unrestorable(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    applied = apply_cli_patch(
        root, "p.pypatch", 1, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n"
    )
    assert applied.returncode == 0, applied.stderr
    original = root / pp.BACKUP_DIR_NAME / "backup_001" / "original_files" / "a.txt"
    original.write_bytes(b"corrupt!")
    dry = run_cli("undo", "backup_001", "--dry-run", cwd=root)
    assert dry.returncode == 0, dry.stderr
    assert "TIDAK DAPAT DIPULIHKAN" in dry.stdout
    assert "Ringkasan: 0 dipulihkan, 0 dihapus, 0 konflik, 1 tak dapat dipulihkan." in dry.stdout
    assert (root / "a.txt").read_bytes() == b"ONE\n"


def test_backup_remove_confirmation_all_remaining_and_safety(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"v0\n")
    for idx in range(3):
        result = apply_cli_patch(
            root,
            f"q{idx}.pypatch",
            1,
            f"--- a.txt\n+++ a.txt\n1- v{idx}\n1+ v{idx + 1}\n",
        )
        assert result.returncode == 0, result.stderr
    assert sorted(
        item.name for item in (root / pp.BACKUP_DIR_NAME).iterdir()
    ) == ["backup_001", "backup_002", "backup_003"]

    # Konfirmasi tidak: batal, backup dan file proyek tetap.
    cancelled = run_cli(
        "backup", "remove", "backup_002", cwd=root, input_text="n\n"
    )
    assert cancelled.returncode == 0, cancelled.stderr
    assert "Dibatalkan" in cancelled.stdout
    assert (root / pp.BACKUP_DIR_NAME / "backup_002").is_dir()
    assert (root / "a.txt").read_bytes() == b"v3\n"

    # Konfirmasi ya: hapus, laporkan sisa, file proyek tidak tersentuh.
    removed = run_cli(
        "backup", "remove", "backup_002", cwd=root, input_text="y\n"
    )
    assert removed.returncode == 0, removed.stderr
    assert not (root / pp.BACKUP_DIR_NAME / "backup_002").exists()
    assert "Backup dihapus: 1; sisa backup: 2" in removed.stdout
    assert (root / "a.txt").read_bytes() == b"v3\n"
    assert (root / "backup_002").exists() is False

    # Backup terhapus tidak bisa di-undo.
    gone = run_cli("undo", "backup_002", cwd=root)
    assert gone.returncode == 1
    assert "tidak ditemukan" in gone.stderr

    # ID hilang, traversal, dan path di luar root ditolak dengan pesan jelas.
    missing = run_cli("backup", "remove", "backup_999", "--yes", cwd=root)
    assert missing.returncode == 1
    assert "tidak ditemukan" in missing.stderr
    traversal = run_cli(
        "backup", "remove", "../project", "--yes", cwd=root
    )
    assert traversal.returncode == 1
    assert "tidak ditemukan" in traversal.stderr or "di luar" in traversal.stderr
    outside = tmp_path / "outside_backup"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"keep")
    outside_result = run_cli(
        "backup", "remove", str(outside), "--yes", cwd=root
    )
    assert outside_result.returncode == 1
    assert outside.exists()
    assert (outside / "keep.txt").read_bytes() == b"keep"

    # Symlink di dalam backup: penghapusan ditolak (jika OS mendukung symlink).
    symlink_backup = root / pp.BACKUP_DIR_NAME / "backup_003"
    link = symlink_backup / "escape_link"
    target = tmp_path / "precious.txt"
    target.write_bytes(b"precious")
    make_symlink(target, link)
    unsafe = run_cli(
        "backup", "remove", "backup_003", "--yes", cwd=root
    )
    assert unsafe.returncode == 1
    assert "symlink" in unsafe.stderr
    assert symlink_backup.is_dir()
    assert target.read_bytes() == b"precious"
    link.unlink()

    # --all tanpa --yes: tampilkan jumlah lalu batal.
    all_cancel = run_cli(
        "backup", "remove", "--all", cwd=root, input_text="n\n"
    )
    assert all_cancel.returncode == 0, all_cancel.stderr
    assert "Menghapus 2 backup." in all_cancel.stdout
    assert len(list((root / pp.BACKUP_DIR_NAME).glob("backup_*"))) == 2
    assert (root / "a.txt").read_bytes() == b"v3\n"

    # --all --yes menghapus semua backup, bukan file proyek.
    all_yes = run_cli("backup", "remove", "--all", "--yes", cwd=root)
    assert all_yes.returncode == 0, all_yes.stderr
    assert "Menghapus 2 backup." in all_yes.stdout
    assert "Backup dihapus: 2; sisa backup: 0" in all_yes.stdout
    assert list((root / pp.BACKUP_DIR_NAME).glob("backup_*")) == []
    assert (root / "a.txt").read_bytes() == b"v3\n"
    assert outside.exists() and (outside / "keep.txt").read_bytes() == b"keep"


def test_backup_remove_all_without_yes_eof_cancels(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    applied = apply_cli_patch(
        root, "p.pypatch", 1, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n"
    )
    assert applied.returncode == 0, applied.stderr
    result = run_cli(
        "backup", "remove", "--all", cwd=root, input_text=""
    )
    assert result.returncode == 0, result.stderr
    assert "Dibatalkan" in result.stdout
    assert (root / pp.BACKUP_DIR_NAME / "backup_001").is_dir()
    assert (root / "a.txt").read_bytes() == b"ONE\n"


def test_export_import_portable_roundtrip_and_undo(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "a.txt").write_bytes(b"alpha\r\nbeta\r\n")
    applied = apply_cli_patch(
        root,
        "p.pypatch",
        2,
        "--- src/a.txt\n+++ src/a.txt\n[replace 2]\n- beta\n+ BETA\n"
        "--- created.txt\n+++ created.txt\nnew file\n+   new  \n",
        extra=("--backup-dir", str(root / ".pypatch-backup")),
    )
    assert applied.returncode == 0, applied.stderr
    source_backup = root / ".pypatch-backup" / "backup_001"
    archive = tmp_path / "portable.zip"
    exported = run_cli(
        "backup", "export", "backup_001", str(archive), cwd=root
    )
    assert exported.returncode == 0, exported.stderr
    assert archive.is_file()
    archive_bytes = archive.read_bytes()
    source_snapshot = {
        path.relative_to(source_backup).as_posix(): path.read_bytes()
        for path in source_backup.rglob("*")
        if path.is_file()
    }
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "original_files/src/a.txt" in names
        assert not any(name.startswith("/") or ".." in name for name in names)
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["layout"] == "project"
        assert manifest["id"] == "backup_001"
        assert manifest["format"] == pp.BACKUP_FORMAT
        assert zf.read("original_files/src/a.txt") == b"alpha\r\nbeta\r\n"

    # Export menolak output sudah ada tanpa --force dan menolak di dalam backup.
    again = run_cli(
        "backup", "export", "backup_001", str(archive), cwd=root
    )
    assert again.returncode == 1
    assert "sudah ada" in again.stderr
    overwrite = run_cli(
        "backup", "export", "backup_001", str(archive), "--force", cwd=root
    )
    assert overwrite.returncode == 0, overwrite.stderr
    archive_bytes = archive.read_bytes()
    inside = source_backup / "inside.zip"
    rejected_inside = run_cli(
        "backup", "export", "backup_001", str(inside), cwd=root
    )
    assert rejected_inside.returncode == 1
    assert "di dalam direktori backup" in rejected_inside.stderr
    assert not inside.exists()

    imported = run_cli("backup", "import", str(archive), cwd=root)
    assert imported.returncode == 0, imported.stderr
    assert "backup_002" in imported.stdout
    imported_backup = root / ".pypatch-backup" / "backup_002"
    assert imported_backup.is_dir()
    imported_manifest = read_manifest(imported_backup)
    assert imported_manifest["id"] == "backup_002"
    assert imported_manifest["layout"] == "project"
    assert imported_manifest["patch_version"] == 2
    assert (imported_backup / "original_files" / "src" / "a.txt").read_bytes() == (
        b"alpha\r\nbeta\r\n"
    )
    assert read_manifest(source_backup) == json.loads(
        (source_backup / pp.BACKUP_MARKER).read_text(encoding="utf-8")
    )
    assert archive.read_bytes() == archive_bytes
    assert {
        path.relative_to(source_backup).as_posix(): path.read_bytes()
        for path in source_backup.rglob("*")
        if path.is_file()
    } == source_snapshot
    # Impor kedua selalu ID baru, tidak menimpa backup_001/002.
    imported2 = run_cli("backup", "import", str(archive), cwd=root)
    assert imported2.returncode == 0, imported2.stderr
    assert (root / ".pypatch-backup" / "backup_003").is_dir()

    verify = run_cli("backup", "verify", "backup_002", cwd=root)
    assert verify.returncode == 0, verify.stderr
    dry = run_cli("undo", "backup_002", "--dry-run", cwd=root)
    assert dry.returncode == 0, dry.stderr
    assert "pulihkan" in dry.stdout
    assert "hapus (file baru)" in dry.stdout
    assert "src/a.txt" in dry.stdout
    assert "created.txt" in dry.stdout
    assert (root / "src" / "a.txt").read_bytes() == b"alpha\r\nBETA\r\n"
    undone = run_cli("undo", "backup_002", cwd=root)
    assert undone.returncode == 0, undone.stderr
    assert (root / "src" / "a.txt").read_bytes() == b"alpha\r\nbeta\r\n"
    assert not (root / "created.txt").exists()
    assert imported_backup.exists()
    assert source_backup.exists()
    assert archive.read_bytes() == archive_bytes


def _scan_zip(path: Path, entries: list[tuple[str, bytes, int]]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            archive.writestr(info, data)


def test_import_rejects_unsafe_archives_without_mutation(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    backup_root = root / ".pypatch-backup"
    valid_manifest = json.dumps(
        {
            "format": pp.BACKUP_FORMAT,
            "version": pp.BACKUP_VERSION,
            "layout": "project",
            "id": "x",
            "created": "2026-01-01T00:00:00+00:00",
            "tool_version": "2.0.2",
            "patch_file": "p.pypatch",
            "patch_version": 2,
            "target": str(root),
            "original_dir": "original_files",
            "dirs": [],
            "undo": {"target": str(root), "dirs": []},
            "files": [
                {
                    "path": "a.txt",
                    "existed": True,
                    "sha256": hashlib.sha256(b"one\n").hexdigest(),
                    "size": 4,
                    "mode": 0o644,
                    "original": "original_files/a.txt",
                    "after_exists": True,
                    "after_sha256": hashlib.sha256(b"ONE\n").hexdigest(),
                    "after_size": 4,
                }
            ],
        },
        indent=2,
    ).encode()

    cases: list[tuple[str, list[tuple[str, bytes, int]], int]] = [
        (
            "traversal",
            [("../evil.txt", b"x", 0o600), ("manifest.json", valid_manifest, 0o600)],
            0o600,
        ),
        (
            "absolute",
            [("/abs.txt", b"x", 0o600), ("manifest.json", valid_manifest, 0o600)],
            0o600,
        ),
        (
            "backslash",
            [("a\\b.txt", b"x", 0o600), ("manifest.json", valid_manifest, 0o600)],
            0o600,
        ),
        (
            "drive",
            [("C:/evil.txt", b"x", 0o600), ("manifest.json", valid_manifest, 0o600)],
            0o600,
        ),
        (
            "missing_manifest",
            [("original_files/a.txt", b"one\n", 0o600)],
            0,
        ),
        (
            "duplicate_manifest",
            [
                ("manifest.json", valid_manifest, 0o600),
                ("manifest.json", valid_manifest, 0o600),
            ],
            0,
        ),
    ]
    for name, entries, _ in cases:
        archive = tmp_path / f"{name}.zip"
        _scan_zip(archive, entries)
        with pytest.raises(pp.BackupError):
            pp.import_backup(archive, backup_root=backup_root)
        assert not (tmp_path / "evil.txt").exists()
        assert not (root / "evil.txt").exists()
        assert not backup_root.exists() or list(backup_root.iterdir()) == []

    # Symlink di dalam ZIP ditolak berdasarkan mode Unix.
    symlink_zip = tmp_path / "symlink.zip"
    info = zipfile.ZipInfo("original_files/link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(symlink_zip, "w") as archive:
        archive.writestr(info, "/etc/passwd")
        archive.writestr("manifest.json", valid_manifest)
    with pytest.raises(pp.BackupError, match="symlink"):
        pp.import_backup(symlink_zip, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []

    # Checksum data asli yang dimodifikasi di dalam ZIP ditolak.
    bad = tmp_path / "bad_checksum.zip"
    _scan_zip(
        bad,
        [
            ("manifest.json", valid_manifest, 0o600),
            ("original_files/a.txt", b"tampered", 0o600),
        ],
    )
    with pytest.raises(pp.BackupError, match="checksum tidak cocok"):
        pp.import_backup(bad, backup_root=backup_root)
    assert not backup_root.exists() or list(backup_root.iterdir()) == []


# ---------------------------------------------------------------------------
# Reverse dan info
# ---------------------------------------------------------------------------

def test_reverse_v1_and_v2_roundtrip(tmp_path: Path) -> None:
    cases: list[tuple[int, dict[str, bytes], str, dict[str, bytes]]] = [
        (
            1,
            {"f.txt": b"a\nold\nc\n"},
            "--- f.txt\n+++ f.txt\n2- old\n2+ new\n3+ tail\n",
            {"f.txt": b"a\nnew\nc\ntail\n"},
        ),
        (
            1,
            {},
            "--- new.txt\n+++ new.txt\nnew file\n1+ one\n2+ two\n",
            {"new.txt": b"one\ntwo\n"},
        ),
        (
            1,
            {"gone.txt": b"old\n"},
            "--- gone.txt\n+++ gone.txt\ndelete file\n1- old\n",
            {},
        ),
        (
            2,
            {"f.txt": b"a\nold1\nold2\nold3\nd\n"},
            (
                "--- f.txt\n+++ f.txt\n[replace 2]\n- old1\n- old2\n+ new1\n+ new2\n"
                "[insert-before 1]\n+ top\n[insert-after 5]\n+ tail\n[delete 4]\n- old3\n"
            ),
            {"f.txt": b"top\na\nnew1\nnew2\nd\ntail\n"},
        ),
        (
            2,
            {},
            "--- new.txt\n+++ new.txt\nnew file\n+ one\n+ two\n",
            {"new.txt": b"one\ntwo\n"},
        ),
        (
            2,
            {"gone.txt": b"old\n"},
            "--- gone.txt\n+++ gone.txt\ndelete file\n- old\n",
            {},
        ),
    ]
    for idx, (version, initial, body, expected_after) in enumerate(cases):
        patch = pp.parse(make_text_patch(version, body))
        reversed_patch = pp.reverse_patch(patch)
        rendered = pp.render_patch(reversed_patch)
        assert rendered.startswith(
            "# pypatch v2\n" if version == 2 else "# pypatch v1\n"
        )
        reparsed = pp.parse(rendered)
        assert reparsed.version == version
        scratch = tmp_path / f"case_{idx}"
        scratch.mkdir()
        try:
            for rel, data in initial.items():
                path = scratch / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            plan = pp.build_plan(patch, scratch)
            assert not plan.errors, plan.errors
            pp.commit_plan(plan)
            after = {
                path.relative_to(scratch).as_posix(): path.read_bytes()
                for path in scratch.rglob("*")
                if path.is_file()
            }
            assert after == expected_after, (idx, after, expected_after)
            reverse_plan = pp.build_plan(reparsed, scratch)
            assert not reverse_plan.errors, reverse_plan.errors
            pp.commit_plan(reverse_plan)
            restored = {
                path.relative_to(scratch).as_posix(): path.read_bytes()
                for path in scratch.rglob("*")
                if path.is_file()
            }
            assert restored == initial, (idx, restored, initial)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


def test_reverse_unsupported_delete_without_content_rejected() -> None:
    patch = pp.parse(make_text_patch(1, "--- gone\n+++ gone\ndelete file\n"))
    with pytest.raises(pp.ConversionError, match="tidak memiliki isi asli"):
        pp.reverse_patch(patch)
    patch2 = pp.parse(make_text_patch(2, "--- gone\n+++ gone\ndelete file\n"))
    with pytest.raises(pp.ConversionError, match="tidak memiliki isi asli"):
        pp.reverse_patch(patch2)


def test_reverse_cli_writes_output_and_validates(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "f.txt").write_bytes(b"one\ntwo\n")
    patch = root / "p.pypatch"
    patch.write_bytes(
        make_text_patch(
            2,
            "--- f.txt\n+++ f.txt\n[replace 2]\n- two\n+ TWO\n",
        ).encode()
    )
    applied = run_cli("apply", str(patch), "-d", str(root), cwd=root)
    assert applied.returncode == 0, applied.stderr
    reversed_file = root / "back.pypatch"
    result = run_cli(
        "reverse", str(patch), str(reversed_file), cwd=root
    )
    assert result.returncode == 0, result.stderr
    reversed_text = reversed_file.read_text(encoding="utf-8")
    assert reversed_text.startswith("# pypatch v2\n")
    assert "[replace 2]" in reversed_text
    assert "- TWO" in reversed_text
    assert "+ two" in reversed_text
    # Output reverse lolos preview, check, apply --dry-run dan apply nyata.
    for args in (
        ("preview", str(reversed_file)),
        ("check", str(reversed_file), "-d", str(root)),
        ("apply", str(reversed_file), "-d", str(root), "--dry-run"),
    ):
        checked = run_cli(*args, cwd=root)
        assert checked.returncode == 0, checked.stderr
    applied_back = run_cli(
        "apply", str(reversed_file), "-d", str(root), cwd=root
    )
    assert applied_back.returncode == 0, applied_back.stderr
    assert (root / "f.txt").read_bytes() == b"one\ntwo\n"
    # Output sudah ada ditolak tanpa --force.
    overwrite = run_cli(
        "reverse", str(patch), str(reversed_file), cwd=root
    )
    assert overwrite.returncode == 1
    assert "sudah ada" in overwrite.stderr
    forced = run_cli(
        "reverse", str(patch), str(reversed_file), "--force", cwd=root
    )
    assert forced.returncode == 0, forced.stderr


def test_info_text_and_json_report_counts(tmp_path: Path) -> None:
    patch_file = tmp_path / "info.pypatch"
    body = (
        "--- mod.txt\n+++ mod.txt\n"
        "[replace 1]\n-\\Told\n+\\Tnew\n"
        "[insert-after 1]\n+\\e\\sadded  \n"
        "--- del.txt\n+++ del.txt\ndelete file\n-\\e\\\\gone\n"
        "--- new.txt\n+++ new.txt\nnew file\n+\tcreated\n"
    )
    patch_file.write_bytes(make_text_patch(2, body).encode("utf-8"))
    first = run_cli("info", str(patch_file), "--json", cwd=tmp_path)
    second = run_cli("info", str(patch_file), "--json", cwd=tmp_path)
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    data = json.loads(first.stdout)
    assert data["tool_version"] == "2.0.2"
    assert data["format"] == "pypatch"
    assert data["format_version"] == 2
    assert data["syntax"] == "ok"
    assert data["files"] == 3
    assert data["targets"] == ["mod.txt", "del.txt", "new.txt"]
    assert data["operations"]["insertions"] == 3
    assert data["operations"]["deletions"] == 2
    assert data["operations"]["replacements"] == 1
    assert data["operations"]["total"] == 5
    assert data["files_modify"] == 1
    assert data["files_delete"] == 1
    assert data["files_create"] == 1
    assert data["tab_usage"]["escape_T"] == 2
    assert data["tab_usage"]["escape_e"] == 2
    assert data["tab_usage"]["raw_tab"] == 1
    assert data["tab_usage"]["total"] == 5
    assert data["whitespace"]["leading_tabs"] == 3
    assert data["whitespace"]["trailing_spaces"] == 1
    assert data["whitespace"]["empty_lines"] == 0
    assert data["whitespace"]["crlf"] is False
    assert data["whitespace"]["final_newline"] is True

    text = run_cli("info", str(patch_file), cwd=tmp_path)
    assert text.returncode == 0, text.stderr
    for needle in (
        ".pypatch v2",
        "Status       : ok",
        "Target       : mod.txt, del.txt, new.txt",
        "File baru    : 1",
        "File hapus   : 1",
        "TAB          :",
        "Whitespace   :",
    ):
        assert needle in text.stdout, text.stdout


def test_backup_menu_requires_tty_and_prints_guidance(tmp_path: Path) -> None:
    result = run_cli("backup", cwd=tmp_path, input_text="")
    assert result.returncode == 0, result.stderr
    assert "membutuhkan TTY" in result.stdout
    for needle in (
        "backup list",
        "backup info <id>",
        "backup verify <id>",
        "backup export <id> <output.zip>",
        "backup import <arsip.zip>",
        "backup remove <id|latest|--all> [--yes]",
        "undo <id|latest> [--dry-run]",
    ):
        assert needle in result.stdout


def test_backup_does_not_reuse_or_overwrite_existing_id(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    backup_root = root / pp.BACKUP_DIR_NAME
    existing = backup_root / "backup_001"
    existing.mkdir(parents=True)
    (existing / "sentinel.txt").write_bytes(b"precious")
    applied = apply_cli_patch(
        root, "p.pypatch", 1, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n"
    )
    assert applied.returncode == 0, applied.stderr
    assert backup_dir_from_stdout(applied.stdout) == backup_root / "backup_002"
    assert (existing / "sentinel.txt").read_bytes() == b"precious"
    assert (backup_root / "backup_002" / pp.BACKUP_MARKER).is_file()
    assert "backup_002" in run_cli("backup", "list", cwd=root).stdout


def test_generator_context_comments_and_real_line_numbers(tmp_path: Path) -> None:
    source = tmp_path / "s.c"
    source.write_bytes(b"l1\nl2\nl3  \n\tl4\nl5\nl6\n")
    output = tmp_path / "ctx.pypatch"
    result = run_cli(
        "--custpatch", str(source), "2", "4", str(output),
        "--version", "2", "--context", "1", cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    text = output.read_text(encoding="utf-8")
    assert "# Context: lines 1-5; target remains 2-4" in text
    assert "# KEEP CONTEXT 1: l1" in text
    assert "# KEEP CONTEXT 5: l5" in text
    parsed = pp.read_patch_file(output)
    assert parsed.version == 2
    assert [op.line_no for op in parsed.blocks[0].v2_ops] == [2, 3, 4]
    for args in (
        ("preview", str(output)),
        ("check", str(output), "-d", str(tmp_path)),
        ("apply", str(output), "-d", str(tmp_path), "--dry-run"),
    ):
        checked = run_cli(*args, cwd=tmp_path)
        assert checked.returncode == 0, checked.stderr
    assert source.read_bytes() == b"l1\nl2\nl3  \n\tl4\nl5\nl6\n"


def test_remove_latest_and_verify_missing_original(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"v0\n")
    for idx in range(2):
        applied = apply_cli_patch(
            root,
            f"p{idx}.pypatch",
            1,
            f"--- a.txt\n+++ a.txt\n1- v{idx}\n1+ v{idx + 1}\n",
        )
        assert applied.returncode == 0, applied.stderr
    assert (root / pp.BACKUP_DIR_NAME / "backup_002").is_dir()

    # ID tidak ada: info/verify/remove memberi pesan jelas dan tidak mutasi.
    for sub in ("info", "verify", "remove"):
        args = ("backup", sub, "backup_404")
        if sub == "remove":
            args += ("--yes",)
        missing = run_cli(*args, cwd=root)
        assert missing.returncode == 1, (sub, missing.stdout, missing.stderr)
        assert "tidak ditemukan" in missing.stderr.lower()

    # latest menghapus backup terbaru (backup_002), bukan backup_001.
    removed = run_cli("backup", "remove", "latest", "--yes", cwd=root)
    assert removed.returncode == 0, removed.stderr
    assert not (root / pp.BACKUP_DIR_NAME / "backup_002").exists()
    assert (root / pp.BACKUP_DIR_NAME / "backup_001").is_dir()
    assert "Backup dihapus: 1; sisa backup: 1" in removed.stdout
    assert (root / "a.txt").read_bytes() == b"v2\n"

    # Original hilang: verify/info menolak, target tidak berubah.
    original = root / pp.BACKUP_DIR_NAME / "backup_001" / "original_files" / "a.txt"
    original.unlink()
    for sub in ("verify", "info"):
        checked = run_cli("backup", sub, "backup_001", cwd=root)
        assert checked.returncode == 1, (sub, checked.stdout, checked.stderr)
        assert "hilang" in checked.stderr.lower() or "tidak ditemukan" in checked.stderr.lower()
        assert (root / "a.txt").read_bytes() == b"v2\n"
    dry = run_cli("undo", "backup_001", "--dry-run", cwd=root)
    assert dry.returncode == 0, dry.stderr
    assert "TIDAK DAPAT DIPULIHKAN" in dry.stdout
    assert (root / "a.txt").read_bytes() == b"v2\n"


def test_backup_menu_interactive_covers_all_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    applied = apply_cli_patch(
        root, "p.pypatch", 1, "--- a.txt\n+++ a.txt\n1- one\n1+ ONE\n"
    )
    assert applied.returncode == 0, applied.stderr
    backup_root = root / pp.BACKUP_DIR_NAME
    archive = tmp_path / "menu.zip"
    answers = iter(
        [
            "1",                       # list
            "2", "backup_001",         # inspect/info
            "3", "backup_001",         # verify
            "5", "backup_001", str(archive),  # export
            "6", str(archive),         # import -> backup_002
            "7", "backup_002", "y",    # remove one
            "4", "",                   # undo latest -> backup_001
            "8", "y",                  # remove all
            "0",                       # exit
        ]
    )
    prompts: list[str] = []

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        try:
            return next(answers)
        except StopIteration as exc:  # pragma: no cover - membantu debug
            raise AssertionError(f"Menu meminta input berlebih: {prompt!r}") from exc

    class FakeTTY:
        def isatty(self) -> bool:
            return True

        def readline(self) -> str:
            return ""

    monkeypatch.setattr(sys, "stdin", FakeTTY())
    monkeypatch.setattr("builtins.input", fake_input)
    args = argparse.Namespace(backup_dir=str(backup_root))
    rc = pp.cmd_backup_menu(args)
    assert rc == 0
    out = capsys.readouterr().out
    for label in (
        "=== pypatch backup manager ===",
        "1. list backup",
        "2. inspect (info) backup",
        "3. verify backup",
        "4. undo backup",
        "5. export backup ke ZIP",
        "6. import backup dari ZIP",
        "7. remove satu backup",
        "8. remove semua backup",
        "0. keluar",
        "backup_001",
        "Diekspor ke",
        "Diimpor sebagai backup_002",
        "Backup dihapus",
        "Keluar dari backup manager.",
    ):
        assert label in out, (label, out)
    assert archive.is_file()
    assert (root / "a.txt").read_bytes() == b"one\n"
    assert not backup_root.exists() or list(backup_root.iterdir()) == []
    assert any("Path output ZIP" in prompt for prompt in prompts)

