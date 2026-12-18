from __future__ import annotations

import pytest

import pypatch as pp


def apply_bytes(data: bytes, ops: list[pp.Op], label: str = "f.txt") -> bytes:
    doc = pp.decode_text_document(data, label)
    lines, endings = pp._apply_ops_document(doc, ops, label)
    return pp._encode_document(doc, lines, endings)


def test_static_line_numbers_multiple_deletes() -> None:
    assert pp.apply_ops_to_lines(
        ["a", "b", "c", "d"],
        [pp.Op(2, "del", "b"), pp.Op(4, "del", "d")],
        "f",
    ) == ["a", "c"]


def test_multiple_insertions_same_line_preserve_order() -> None:
    result = pp.apply_ops_to_lines(
        ["a", "b"],
        [pp.Op(1, "add", "x"), pp.Op(1, "add", "y"), pp.Op(1, "add_blank")],
        "f",
    )
    assert result == ["a", "x", "y", "", "b"]


def test_insert_start_middle_end() -> None:
    result = pp.apply_ops_to_lines(
        ["a", "b", "c"],
        [pp.Op(0, "add", "start"), pp.Op(2, "add", "mid"), pp.Op(3, "add", "end")],
        "f",
    )
    assert result == ["start", "a", "b", "mid", "c", "end"]


def test_delete_and_insert_same_line_is_replacement() -> None:
    result = pp.apply_ops_to_lines(
        ["a", "b", "c"],
        [pp.Op(2, "del", "b"), pp.Op(2, "add", "B"), pp.Op(2, "add", "BB")],
        "f",
    )
    assert result == ["a", "B", "BB", "c"]


def test_multiple_deletions_static() -> None:
    result = pp.apply_ops_to_lines(
        ["a", "b", "c", "d"],
        [pp.Op(1, "del", "a"), pp.Op(3, "del", "c")],
        "f",
    )
    assert result == ["b", "d"]


def test_duplicate_deletion_rejected() -> None:
    with pytest.raises(pp.PatchApplyError):
        pp.apply_ops_to_lines(
            ["a"], [pp.Op(1, "del", "a"), pp.Op(1, "del", "a")], "f"
        )


@pytest.mark.parametrize(
    "ops",
    [
        [pp.Op(0, "del", "a")],
        [pp.Op(3, "del", "c")],
        [pp.Op(99, "add", "x")],
        [pp.Op(-1, "add", "x")],
    ],
)
def test_out_of_range_operations_rejected(ops: list[pp.Op]) -> None:
    with pytest.raises(pp.PatchApplyError):
        pp.apply_ops_to_lines(["a", "b"], ops, "f")


def test_empty_file_can_be_filled_with_zero_or_one() -> None:
    assert apply_bytes(b"", [pp.Op(0, "add", "a"), pp.Op(0, "add", "b")]) == b"a\nb\n"
    assert apply_bytes(b"", [pp.Op(1, "add", "a")]) == b"a\n"


def test_no_trailing_newline_is_preserved_on_modify() -> None:
    assert apply_bytes(b"a\nb", [pp.Op(1, "add", "x")]) == b"a\nx\nb"
    assert apply_bytes(b"a\nb", [pp.Op(2, "add", "x")]) == b"a\nb\nx"
    assert apply_bytes(b"a\nb", [pp.Op(0, "add", "x")]) == b"x\na\nb"
    assert apply_bytes(b"a\nb", [pp.Op(2, "del", "b")]) == b"a\n"


def test_crlf_is_preserved() -> None:
    assert apply_bytes(b"a\r\nb\r\n", [pp.Op(1, "add", "x")]) == b"a\r\nx\r\nb\r\n"
    assert apply_bytes(b"a\r\nb", [pp.Op(2, "add", "x")]) == b"a\r\nb\r\nx"
    assert apply_bytes(b"a\r\nb\r\n", [pp.Op(1, "del", "a")]) == b"b\r\n"


def test_mixed_line_endings_preserved_for_existing_lines() -> None:
    assert apply_bytes(b"a\r\nb\nc", [pp.Op(1, "add", "x")]) == b"a\r\nx\nb\nc"


@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\u2028", "\u0085"])
def test_unicode_line_separators_are_not_split(separator: str) -> None:
    data = f"a{separator}b\nc\n".encode()
    result = apply_bytes(data, [pp.Op(1, "add", "x")])
    assert result == f"a{separator}b\nx\nc\n".encode()


def test_trailing_spaces_and_tabs_are_preserved() -> None:
    data = b"a  \n\tb\t\n"
    assert apply_bytes(data, [pp.Op(1, "add", "x  \t")]) == b"a  \nx  \t\n\tb\t\n"
    assert apply_bytes(data, [pp.Op(2, "del", "\tb\t")]) == b"a  \n"


def test_hash_plus_and_minus_content_are_plain_text() -> None:
    data = b"# comment\n+plus\n-minus\n"
    assert apply_bytes(data, [pp.Op(1, "add", "# not a patch comment")]) == (
        b"# comment\n# not a patch comment\n+plus\n-minus\n"
    )


def test_empty_line_and_blank_operations() -> None:
    data = b"a\n\nb\n"
    assert apply_bytes(
        data, [pp.Op(2, "del_blank"), pp.Op(1, "add_blank")]
    ) == b"a\n\nb\n"
    assert apply_bytes(b"a\n\nb\n", [pp.Op(2, "del_blank")]) == b"a\nb\n"


def test_nul_byte_file_rejected_as_binary() -> None:
    with pytest.raises(pp.PatchFileError):
        pp.decode_text_document(b"a\x00b", "f")


def test_invalid_utf8_file_rejected() -> None:
    with pytest.raises(pp.PatchFileError):
        pp.decode_text_document(b"\xff\xff\xff", "f")


def test_utf8_bom_is_preserved() -> None:
    data = b"\xef\xbb\xbfa\nb\n"
    result = apply_bytes(data, [pp.Op(1, "add", "x")])
    assert result == b"\xef\xbb\xbfa\nx\nb\n"


def test_utf16_le_bom_is_preserved() -> None:
    text = "a\nb\n"
    data = b"\xff\xfe" + text.encode("utf-16-le")
    result = apply_bytes(data, [pp.Op(1, "add", "x")])
    assert result.startswith(b"\xff\xfe")
    assert result[2:].decode("utf-16-le") == "a\nx\nb\n"


def test_noop_modify_returns_exact_bytes() -> None:
    data = b"a\r\nb\nc"
    assert apply_bytes(data, []) == data


def test_operations_are_order_independent_across_positions() -> None:
    ops_a = [
        pp.Op(1, "del", "a"),
        pp.Op(3, "del", "c"),
        pp.Op(0, "add", "start"),
        pp.Op(2, "add", "mid"),
    ]
    ops_b = [
        pp.Op(2, "add", "mid"),
        pp.Op(0, "add", "start"),
        pp.Op(3, "del", "c"),
        pp.Op(1, "del", "a"),
    ]
    data = b"a\nb\nc\nd\n"
    assert apply_bytes(data, ops_a) == apply_bytes(data, ops_b)


def test_new_file_content_uses_patch_order_and_trailing_newline() -> None:
    ops = [pp.Op(1, "add", "one"), pp.Op(2, "add", "two")]
    assert pp._build_new_file(ops, "n") == ["one", "two"]
    assert pp._build_new_file([], "n") == []


def test_large_file_modification() -> None:
    lines = [f"line {index}" for index in range(1, 30001)]
    data = ("\n".join(lines) + "\n").encode()
    result = apply_bytes(data, [pp.Op(15000, "del", "line 15000"), pp.Op(15000, "add", "changed")])
    result_lines = result.decode().split("\n")
    assert result_lines[14999] == "changed"
    assert result_lines[0] == "line 1"
    assert result_lines[-2] == "line 30000"


def test_delete_file_requires_full_coverage(tmp_path) -> None:
    target = tmp_path / "f.txt"
    target.write_bytes(b"a\nb\n")
    patch = pp.parse("# pypatch v1\n--- f.txt\n+++ f.txt\ndelete file\n1- a\n")
    plan = pp.build_plan(patch, tmp_path)
    assert plan.errors
    assert "mencakup semua baris" in plan.errors[0][1]
    assert target.read_bytes() == b"a\nb\n"
