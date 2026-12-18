from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DOCS = PROJECT_ROOT / "docs"
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.ids: list[str] = []
        self.anchors: list[tuple[dict[str, str], str]] = []
        self.scripts: list[dict[str, str]] = []
        self.stylesheets: list[dict[str, str]] = []
        self.active_anchor: dict[str, str] | None = None
        self.active_text: list[str] = []
        self.all_text: list[str] = []
        self.html_attrs: dict[str, str] = {}
        self.headings: list[tuple[str, str]] = []
        self.active_heading: str | None = None
        self.active_heading_text: list[str] = []
        self.unclosed: list[str] = []
        self.stack: list[str] = []
        self.in_header_nav = False
        self.active_anchor_in_header = False
        self.header_anchors: list[tuple[dict[str, str], str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: value or "" for key, value in attrs}
        self.tags.append((tag, attr_map))
        if tag == "html":
            self.html_attrs = attr_map
        if tag == "nav" and attr_map.get("class") == "header-nav":
            self.in_header_nav = True
        if "id" in attr_map:
            self.ids.append(attr_map["id"])
        if tag == "a":
            self.active_anchor = attr_map
            self.active_text = []
            self.active_anchor_in_header = self.in_header_nav
            self.anchors.append((attr_map, ""))
        if tag == "script":
            self.scripts.append(attr_map)
        if tag == "link" and attr_map.get("rel") == "stylesheet":
            self.stylesheets.append(attr_map)
        if tag in {"h1", "h2", "h3"}:
            self.active_heading = tag
            self.active_heading_text = []
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if not self.stack or self.stack[-1] != tag:
            self.unclosed.append(tag)
        else:
            self.stack.pop()
        if tag == "a" and self.active_anchor is not None:
            attrs, _ = self.anchors[-1]
            text = "".join(self.active_text).strip()
            self.anchors[-1] = (attrs, text)
            if self.active_anchor_in_header:
                self.header_anchors.append((attrs, text))
            self.active_anchor = None
        if tag == "nav":
            self.in_header_nav = False
        if tag == self.active_heading:
            self.headings.append((tag, "".join(self.active_heading_text).strip()))
            self.active_heading = None

    def handle_data(self, data: str) -> None:
        self.all_text.append(data)
        if self.active_anchor is not None:
            self.active_text.append(data)
        if self.active_heading is not None:
            self.active_heading_text.append(data)

    @property
    def text(self) -> str:
        return "".join(self.all_text)


def parse_page(path: Path) -> PageParser:
    parser = PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def check_internal_links(page_path: Path, parser: PageParser) -> None:
    ids = set(parser.ids)
    assert len(parser.ids) == len(ids), f"ID ganda di {page_path}"
    for tag, _ in parser.tags:
        assert tag not in {"iframe", "object", "embed"}, f"tag tidak diharapkan di {page_path}: {tag}"
    for attrs, _text in parser.anchors:
        href = attrs.get("href", "")
        assert href, f"anchor tanpa href di {page_path}"
        if href.startswith(("http://", "https://", "mailto:", "data:")):
            continue
        if href.startswith("#"):
            assert href[1:] in ids, f"anchor {href} hilang di {page_path}"
            continue
        target_part, _, fragment = href.partition("#")
        target = (page_path.parent / target_part).resolve()
        assert target.exists(), f"link lokal {href} rusak di {page_path}"
        assert target.is_relative_to(DOCS.resolve()), f"link keluar docs: {href}"
        if fragment and target.suffix == ".html":
            target_parser = parse_page(target)
            assert fragment in set(target_parser.ids), f"fragment {fragment} hilang di {target}"
    for stylesheet in parser.stylesheets:
        href = stylesheet.get("href", "")
        assert href and not href.startswith(("http://", "https://", "//"))
        assert (page_path.parent / href).resolve().is_file(), href
    for script in parser.scripts:
        src = script.get("src", "")
        assert src, "inline script tidak dipakai"
        assert not src.startswith(("http://", "https://", "//"))
        assert (page_path.parent / src).resolve().is_file(), src


def test_docs_files_are_lightweight_and_self_contained() -> None:
    expected = {
        "index.html",
        "en/index.html",
        "styles.css",
        "script.js",
        ".nojekyll",
    }
    actual = {
        path.relative_to(DOCS).as_posix()
        for path in DOCS.rglob("*")
        if path.is_file()
    }
    assert actual == expected
    assert (DOCS / ".nojekyll").read_bytes() == b""
    files = [DOCS / rel for rel in expected]
    total_size = sum(path.stat().st_size for path in files)
    assert total_size < 150 * 1024
    for path in (DOCS / "index.html", DOCS / "en/index.html", DOCS / "styles.css", DOCS / "script.js"):
        data = path.read_bytes()
        assert b"\r" not in data, path
        assert data, path

    css = (DOCS / "styles.css").read_text(encoding="utf-8")
    assert "http://" not in css and "https://" not in css
    assert "@media (max-width: 960px)" in css
    assert ".sidebar-open .sidebar" in css
    assert ".toc-link.is-active" in css
    assert "prefers-reduced-motion" in css
    assert "#060b1a" in css and "#081126" in css
    assert "url(" not in css

    js = (DOCS / "script.js").read_text(encoding="utf-8")
    assert "sidebar-open" in js
    assert "aria-expanded" in js
    assert "aria-hidden" in js
    assert "DOMContentLoaded" in js
    assert "scroll" in js
    assert "is-active" in js
    assert "http://" not in js and "https://" not in js


def test_docs_id_and_en_pages_have_full_parity() -> None:
    id_path = DOCS / "index.html"
    en_path = DOCS / "en" / "index.html"
    id_page = parse_page(id_path)
    en_page = parse_page(en_path)

    assert id_page.html_attrs.get("lang") == "id"
    assert en_page.html_attrs.get("lang") == "en"
    assert not id_page.unclosed and not en_page.unclosed
    assert not id_page.stack and not en_page.stack
    check_internal_links(id_path, id_page)
    check_internal_links(en_path, en_page)

    id_sections = [attrs["id"] for tag, attrs in id_page.tags if tag == "section" and "id" in attrs]
    en_sections = [attrs["id"] for tag, attrs in en_page.tags if tag == "section" and "id" in attrs]
    assert len(id_sections) >= 15
    assert len(id_sections) == len(en_sections)
    assert len(set(id_sections)) == len(id_sections)
    assert len(set(en_sections)) == len(en_sections)
    id_headings = [tag for tag, _ in id_page.tags if tag in {"h1", "h2", "h3"}]
    en_headings = [tag for tag, _ in en_page.tags if tag in {"h1", "h2", "h3"}]
    assert id_headings == en_headings

    for page, sections, lang in ((id_page, id_sections, "id"), (en_page, en_sections, "en")):
        toc_links = [
            attrs["href"]
            for tag, attrs in page.tags
            if tag == "a" and "toc-link" in attrs.get("class", "").split()
        ]
        assert toc_links == [f"#{section_id}" for section_id in sections]
        active_toc = [
            attrs["href"]
            for tag, attrs in page.tags
            if tag == "a"
            and "toc-link" in attrs.get("class", "").split()
            and "is-active" in attrs.get("class", "").split()
        ]
        assert active_toc == [f"#{sections[0]}"]
        active_lang = [
            attrs
            for attrs, _ in page.anchors
            if "lang-link" in attrs.get("class", "").split()
            and "is-active" in attrs.get("class", "").split()
        ]
        assert len(active_lang) == 1
        assert active_lang[0].get("hreflang") == lang
        assert lang in page.text
        assert "EN" in page.text
        assert "Faa PyPatch" in page.text
        assert "Github" in page.text or "GitHub" in page.text
        assert any(
            tag == "button" and attrs.get("id") == "menu-toggle"
            for tag, attrs in page.tags
        )
        assert any(
            tag == "aside" and attrs.get("id") == "sidebar"
            for tag, attrs in page.tags
        )
        assert any(
            attrs.get("class") == "toc-nav" for tag, attrs in page.tags if tag == "nav"
        )
        assert "standalone_file/pypatch.py" in page.text
        assert "faa-pypatch_1.0.0_built-in.zip" in page.text
        assert "faa-pypatch_1.0.0_single.zip" in page.text
        assert "PyPatch CLI 2.0.2" in page.text
        assert "MIT" in page.text
        assert "minima theme" not in page.text.lower()
        assert "theme name" not in page.text.lower()

    id_anchors = {attrs.get("href") for attrs, _ in id_page.anchors}
    en_anchors = {attrs.get("href") for attrs, _ in en_page.anchors}
    assert "en/index.html" in id_anchors
    assert "index.html" in id_anchors
    assert "../index.html" in en_anchors
    assert "index.html" in en_anchors

    id_lang_links = [
        attrs for attrs, _ in id_page.anchors if "lang-link" in attrs.get("class", "").split()
    ]
    en_lang_links = [
        attrs for attrs, _ in en_page.anchors if "lang-link" in attrs.get("class", "").split()
    ]
    assert {attrs.get("hreflang"): attrs.get("href") for attrs in id_lang_links} == {
        "id": "index.html",
        "en": "en/index.html",
    }
    assert {attrs.get("hreflang"): attrs.get("href") for attrs in en_lang_links} == {
        "id": "../index.html",
        "en": "index.html",
    }


def test_docs_header_and_download_targets() -> None:
    id_page = parse_page(DOCS / "index.html")
    en_page = parse_page(DOCS / "en" / "index.html")

    for page, download_label in ((id_page, "Unduh"), (en_page, "Download")):
        header_nav = None
        for tag, attrs in page.tags:
            if tag == "nav" and attrs.get("class") == "header-nav":
                header_nav = attrs
        assert header_nav is not None
        header_links = [
            (attrs, text)
            for attrs, text in page.header_anchors
        ]
        texts = [text for _, text in header_links]
        assert texts == ["ID", "EN", "Github", download_label]
        assert any(
            attrs.get("href", "").startswith("https://github.com/FaaRamadhann/Faa-PyPatch")
            for attrs, text in header_links
            if text == "Github"
        )
        assert any(
            attrs.get("href", "").startswith("#")
            for attrs, text in header_links
            if text == download_label
        )
        assert any(
            attrs.get("href", "").startswith(
                "https://github.com/FaaRamadhann/Faa-PyPatch/releases/latest/download/"
            )
            for attrs, _ in page.anchors
        )
