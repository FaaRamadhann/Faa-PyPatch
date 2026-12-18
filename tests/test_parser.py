from __future__ import annotations

import pytest
from conftest import patch_text

import pypatch as pp


def test_parse_valid_modify_patch() -> None:
    patch = pp.parse(patch_text("--- a.txt\n+++ a.txt\n2- old\n2+ new\n3+ extra\n"))
    assert len(patch.blocks) == 1
    block = patch.blocks[0]
    assert block.old_path == "a.txt"
    assert block.new_path == "a.txt"
    assert block.mode == "modify"
    assert block.adds == 2
    assert block.dels == 1
    assert [(op.line_no, op.kind, op.text) for op in block.ops] == [
        (2, "del", "old"),
        (2, "add", "new"),
        (3, "add", "extra"),
    ]


def test_parse_new_and_delete_modes() -> None:
    patch = pp.parse(
        patch_text(
            "--- new.txt\n+++ new.txt\nnew file\n1+ one\n\n"
            "--- gone.txt\n+++ gone.txt\ndelete file\n1- bye\n"
        )
    )
    assert [block.mode for block in patch.blocks] == ["new", "delete"]
    assert patch.blocks[0].adds == 1
    assert patch.blocks[1].dels == 1


def test_parse_header_only_is_valid_noop() -> None:
    patch = pp.parse("# pypatch v1\n")
    assert patch.blocks == []


def test_parse_empty_text_rejected() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("")


def test_parse_invalid_header_rejected() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="tidak didukung"):
        pp.parse("# pypatch v3\n--- a\n+++ a\n")
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v2 extra\n--- a\n+++ a\n")


def test_parse_bom_header_accepted() -> None:
    patch = pp.parse("\ufeff# pypatch v1\n--- a\n+++ a\n1+ x\n")
    assert len(patch.blocks) == 1


def test_parse_crlf_patch_and_trailing_spaces() -> None:
    raw = "# pypatch v1\r\n--- a.txt\r\n+++ a.txt\r\n1- old   \r\n1+ new   \r\n"
    patch = pp.parse(raw)
    ops = patch.blocks[0].ops
    assert ops[0].text == "old   "
    assert ops[1].text == "new   "


def test_parser_preserves_leading_trailing_whitespace_and_tabs() -> None:
    patch = pp.parse(
        patch_text("--- a\n+++ a\n1-   indented\t \n1+ \t value \t\n")
    )
    ops = patch.blocks[0].ops
    assert ops[0].text == "  indented\t "
    assert ops[1].text == "\t value \t"


def test_parser_preserves_unicode() -> None:
    patch = pp.parse(patch_text("--- café.txt\n+++ café.txt\n1- héllo 世界\n1+ naïve 🚀\n"))
    assert patch.blocks[0].path == "café.txt"
    assert patch.blocks[0].ops[0].text == "héllo 世界"
    assert patch.blocks[0].ops[1].text == "naïve 🚀"


def test_parser_ignores_comments_and_blank_lines() -> None:
    patch = pp.parse(
        patch_text(
            "\n  # komentar\n--- a\n+++ a\n\n# komentar lagi\n1+ x\n\n"
        )
    )
    assert patch.blocks[0].adds == 1


def test_parser_blank_variants() -> None:
    patch = pp.parse(patch_text("--- a\n+++ a\n1--\n1+\n1+ \n1+  \n"))
    kinds = [(op.kind, op.text) for op in patch.blocks[0].ops]
    assert kinds[0] == ("del_blank", "")
    assert kinds[1][0] == "add_blank"
    assert kinds[2] == ("add", "")
    assert kinds[3] == ("add", " ")


def test_parser_whitespace_only_line_delete() -> None:
    patch = pp.parse(patch_text("--- a\n+++ a\n1-   \n1+ \t\n"))
    assert patch.blocks[0].ops[0].text == "  "
    assert patch.blocks[0].ops[1].text == "\t"


def test_parser_rejects_operation_outside_block() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v1\n1+ x\n")


def test_parser_rejects_new_without_old() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v1\n+++ a\n1+ x\n")


def test_parser_rejects_old_without_new() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v1\n--- a\n")


def test_parser_rejects_duplicate_old_header() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v1\n--- a\n--- b\n+++ b\n")


def test_parser_rejects_ops_between_old_and_new_header() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse("# pypatch v1\n--- a\n1+ x\n+++ a\n")


def test_parser_rejects_duplicate_file_blocks() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="ganda"):
        pp.parse(
            patch_text("--- a\n+++ a\n1+ x\n--- a\n+++ a\n1+ y\n")
        )


def test_parser_rejects_duplicate_delete() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="dihapus lebih dari sekali"):
        pp.parse(patch_text("--- a\n+++ a\n1- x\n1- x\n"))


def test_parser_rejects_new_mode_with_delete_op() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\nnew file\n1- x\n"))


def test_parser_rejects_delete_mode_with_add_op() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\ndelete file\n1+ x\n"))


def test_parser_rejects_mode_marker_after_ops() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\n1+ x\nnew file\n"))


def test_parser_rejects_duplicate_mode_marker() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\nnew file\nnew file\n"))


def test_parser_rejects_rename_for_modify() -> None:
    with pytest.raises(pp.PatchSyntaxError, match="rename"):
        pp.parse(patch_text("--- old.txt\n+++ new.txt\n1+ x\n"))


def test_parser_rejects_unknown_syntax() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\nbogus line\n"))


def test_parser_rejects_huge_line_number_cleanly() -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text("--- a\n+++ a\n" + "9" * 5000 + "+ x\n"))


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "a/../../x",
        "/etc/passwd",
        "C:/Windows/x",
        "C:\\Windows\\x",
        "//server/share/x",
        "\\\\server\\share\\x",
        "file:stream",
        "CON",
        "aux.txt",
        "a/b.",
        "a/b ",
        " a/b",
        "a/b\x00c",
        "a/\tb",
        "",
        ".",
        "..",
    ],
)
def test_parser_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(pp.PatchSyntaxError):
        pp.parse(patch_text(f"--- {path}\n+++ {path}\n1+ x\n"))


def test_parser_normalizes_relative_paths() -> None:
    patch = pp.parse(patch_text("--- ./a//b\\c.txt\n+++ ./a//b\\c.txt\n1+ x\n"))
    assert patch.blocks[0].path == "a/b/c.txt"


def test_parser_accepts_zero_add() -> None:
    patch = pp.parse(patch_text("--- a\n+++ a\n0+ first\n"))
    assert patch.blocks[0].ops[0].line_no == 0
