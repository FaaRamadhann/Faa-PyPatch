from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import patch_text, run_cli

import pypatch as pp


def test_tab_payload_is_parsed_and_matches_exactly(tmp_path: Path) -> None:
    target = tmp_path / "source.c"
    target.write_bytes(b"\tIMG_BOOL x = IMG_FALSE;\n")
    patch = pp.parse(
        patch_text(
            "--- source.c\n+++ source.c\n"
            "1-\tIMG_BOOL x = IMG_FALSE;\n"
            "1+\tIMG_BOOL x __maybe_unused = IMG_FALSE;\n"
        )
    )
    plan = pp.build_plan(patch, tmp_path)
    assert not plan.errors
    pp.commit_plan(plan)
    assert target.read_bytes() == b"\tIMG_BOOL x __maybe_unused = IMG_FALSE;\n"


@pytest.mark.parametrize("indent", ["  ", "\t", "\t  "])
def test_exact_whitespace_payloads(tmp_path: Path, indent: str) -> None:
    target = tmp_path / "x.c"
    target.write_bytes((indent + "value  \n").encode())
    encoded_indent = "\\e" + indent.replace("\\", "\\\\").replace(" ", "\\s") if indent.startswith(" ") else indent
    patch = pp.parse(
        patch_text(
            f"--- x.c\n+++ x.c\n1-{encoded_indent}value  \n"
            f"1+{encoded_indent}changed  \n"
        )
    )
    plan = pp.build_plan(patch, tmp_path)
    assert not plan.errors
    pp.commit_plan(plan)
    assert target.read_bytes() == (indent + "changed  \n").encode()


def test_escaped_backslash_payload_is_exact(tmp_path: Path) -> None:
    target = tmp_path / "x.txt"
    target.write_bytes(b"\\path  \n")
    patch = pp.parse(
        patch_text("--- x.txt\n+++ x.txt\n1-\\e\\\\path  \n1+\\e\\\\new  \n")
    )
    plan = pp.build_plan(patch, tmp_path)
    assert not plan.errors
    pp.commit_plan(plan)
    assert target.read_bytes() == b"\\new  \n"


def test_generator_preserves_template_and_check_apply_undo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "source.c"
    target.write_bytes(b"\tfirst\r\n  second  \r\n\t  mixed\r\n\r\nlast")
    output = tmp_path / "generated.pypatch"
    pp.generate_custom_patch(target, 1, 4, output, context=1)
    generated = output.read_bytes()
    assert b"1-\tfirst" in generated
    assert b"2-\\e\\s\\ssecond\\s\\s" in generated
    assert b"3-\t  mixed" in generated
    assert b"4--" in generated
    assert target.read_bytes() == b"\tfirst\r\n  second  \r\n\t  mixed\r\n\r\nlast"
    checked = run_cli("check", str(output), "-d", str(tmp_path), cwd=tmp_path)
    assert checked.returncode == 0, checked.stderr
    applied = run_cli("apply", str(output), "-d", str(tmp_path), cwd=tmp_path)
    assert applied.returncode == 0, applied.stderr
    assert "Backup:" in applied.stdout
    backup = next(
        Path(line.split("Backup:", 1)[1].strip())
        for line in applied.stdout.splitlines()
        if "Backup:" in line
    )
    undone = run_cli("undo", str(backup), cwd=tmp_path)
    assert undone.returncode == 0, undone.stderr
    assert target.read_bytes() == b"\tfirst\r\n  second  \r\n\t  mixed\r\n\r\nlast"


def test_generator_rejects_existing_output_without_force(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "x.txt"
    target.write_bytes(b"one\n")
    output = tmp_path / "out.pypatch"
    output.write_bytes(b"keep")
    with pytest.raises(pp.PatchFileError, match="--force"):
        pp.generate_custom_patch(target, 1, 1, output)
    assert output.read_bytes() == b"keep"
    pp.generate_custom_patch(target, 1, 1, output, force=True)


def test_generator_validates_range_and_stdout(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "x.txt"
    target.write_bytes(b"one\n")
    with pytest.raises(pp.PatchSyntaxError):
        pp.generate_custom_patch(target, 0, 1, tmp_path / "out.pypatch")
    with pytest.raises(pp.PatchSyntaxError):
        pp.generate_custom_patch(target, 1, 2, tmp_path / "out.pypatch")
    pp.generate_custom_patch(target, 1, 1, tmp_path / "unused.pypatch", stdout=True)
    assert "# pypatch v1" in capsys.readouterr().out
    assert not (tmp_path / "unused.pypatch").exists()


def test_generator_cli_alias_and_path_with_spaces(tmp_path: Path) -> None:
    target = tmp_path / "dir with spaces" / "source.c"
    target.parent.mkdir()
    target.write_bytes(b"\tline\n")
    output = tmp_path / "out.pypatch"
    result = run_cli(
        "-cp", str(target), "1", "1", str(output), cwd=tmp_path
    )
    assert result.returncode == 0, result.stderr
    assert output.exists()
    assert run_cli("preview", str(output), cwd=tmp_path).returncode == 0


def test_generator_source_and_output_separate_nested_directories(tmp_path: Path) -> None:
    source = tmp_path / "drivers" / "example.c"
    output = tmp_path / "patches" / "gpu" / "example.pypatch"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"one\n\ttwo\nthree\n")
    original = source.read_bytes()

    result = run_cli(
        "--custpatch", str(source), "1", "3", str(output), cwd=tmp_path
    )
    assert result.returncode == 0, result.stderr
    assert output.exists()
    assert source.read_bytes() == original
    generated = output.read_text(encoding="utf-8")
    assert "--- drivers/example.c\n" in generated
    assert "+++ drivers/example.c\n" in generated
    parsed = pp.read_patch_file(output)
    assert [block.path for block in parsed.blocks] == ["drivers/example.c"]


def test_generator_same_directory_output(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "example.c"
    output = tmp_path / "example.pypatch"
    source.write_bytes(b"one\ntwo\n")
    pp.generate_custom_patch(source, 1, 1, output)
    assert "--- example.c\n" in output.read_text(encoding="utf-8")


def test_generator_rejects_source_outside_current_directory(tmp_path: Path) -> None:
    source = tmp_path / "outside.c"
    output = Path.cwd() / "outside-generator-test.pypatch"
    source.write_bytes(b"outside\n")
    try:
        with pytest.raises(pp.PatchSyntaxError, match="direktori kerja"):
            pp.generate_custom_patch(source, 1, 1, output)
        assert not output.exists()
    finally:
        output.unlink(missing_ok=True)


def test_generator_rejects_traversal_target_path(tmp_path: Path) -> None:
    source = tmp_path / "source.c"
    source.write_bytes(b"one\n")
    output = tmp_path / "patches" / "out.pypatch"
    output.parent.mkdir()
    with pytest.raises(pp.PatchSyntaxError, match="direktori kerja"):
        pp.generate_custom_patch(source, 1, 1, output)
    assert not output.exists()


def test_generator_rejects_source_output_collision(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "same.c"
    source.write_bytes(b"one\n")
    with pytest.raises(pp.PatchSyntaxError, match="Source dan output"):
        pp.generate_custom_patch(source, 1, 1, source)
    assert source.read_bytes() == b"one\n"


def test_generator_rejects_symlink_source_output_alias(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.c"
    alias = tmp_path / "alias.c"
    source.write_bytes(b"one\n")
    try:
        os.symlink(source, alias)
    except (OSError, NotImplementedError):
        pytest.skip("OS tidak mengizinkan pembuatan symlink")
    with pytest.raises(pp.PatchSyntaxError, match="Source dan output"):
        pp.generate_custom_patch(source, 1, 1, alias, force=True)
    assert source.read_bytes() == b"one\n"


def test_generated_output_no_clobber_race(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.c"
    output = tmp_path / "output.pypatch"
    source.write_bytes(b"one\n")
    original_link = pp.os.link

    def race_link(temporary: str, destination: Path) -> None:
        output.write_bytes(b"created by another process")
        raise FileExistsError(destination)

    monkeypatch.setattr(pp.os, "link", race_link)
    with pytest.raises(pp.PatchFileError, match="Output sudah ada"):
        pp.generate_custom_patch(source, 1, 1, output)
    assert output.read_bytes() == b"created by another process"
    monkeypatch.setattr(pp.os, "link", original_link)
    assert not list(tmp_path.glob(".output.pypatch.*"))


def test_generated_output_force_replaces_atomically(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.c"
    output = tmp_path / "output.pypatch"
    source.write_bytes(b"one\n")
    output.write_bytes(b"old")
    original = source.read_bytes()
    pp.generate_custom_patch(source, 1, 1, output, force=True)
    assert output.read_bytes().startswith(b"# pypatch v1\n")
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".output.pypatch.*"))


def test_generated_output_temp_cleanup_on_write_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.c"
    output = tmp_path / "output.pypatch"
    source.write_bytes(b"one\n")
    original_fsync = pp.os.fsync

    def fail_fsync(fd: int) -> None:
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(pp.os, "fsync", fail_fsync)
    with pytest.raises(pp.PatchFileError, match="fsync failure"):
        pp.generate_custom_patch(source, 1, 1, output)
    monkeypatch.setattr(pp.os, "fsync", original_fsync)
    assert not output.exists()
    assert not list(tmp_path.glob(".output.pypatch.*"))

def test_custpatch_errors_are_reported_without_traceback(tmp_path: Path) -> None:
    source = tmp_path / "source.c"
    source.write_bytes(b"one\ntwo\n")

    missing = run_cli(
        "--custpatch", str(tmp_path / "missing.c"), "1", "1",
        str(tmp_path / "missing.pypatch"), cwd=tmp_path,
    )
    assert missing.returncode == 1
    assert "tidak bisa membaca target" in missing.stderr.lower()
    assert "Traceback" not in missing.stderr

    invalid_range = run_cli(
        "--custpatch", str(source), "0", "1",
        str(tmp_path / "range.pypatch"), cwd=tmp_path,
    )
    assert invalid_range.returncode == 2
    assert "Rentang baris" in invalid_range.stderr
    assert "Traceback" not in invalid_range.stderr

    existing = tmp_path / "existing.pypatch"
    existing.write_bytes(b"keep")
    collision = run_cli(
        "--custpatch", str(source), "1", "1", str(existing), cwd=tmp_path,
    )
    assert collision.returncode == 1
    assert "Output sudah ada" in collision.stderr
    assert "Traceback" not in collision.stderr
    assert existing.read_bytes() == b"keep"

    same = run_cli(
        "--custpatch", str(source), "1", "1", str(source), cwd=tmp_path,
    )
    assert same.returncode == 2
    assert "Source dan output" in same.stderr
    assert "Traceback" not in same.stderr
    assert source.read_bytes() == b"one\ntwo\n"


def test_main_debug_preserves_generic_exception_traceback(tmp_path: Path, monkeypatch, capsys) -> None:
    target = tmp_path / "source.c"
    target.write_bytes(b"one\n")
    output = tmp_path / "output.pypatch"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYPATCH_DEBUG", "1")
    monkeypatch.setattr(pp, "_emit_text", lambda _text: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        pp.main(["--custpatch", str(target), "1", "1", str(output), "--stdout"])

