"""Structural and contract checks for frontend/*.html."""

from html.parser import HTMLParser
from pathlib import Path


class _TagBalanceParser(HTMLParser):
    VOID = {"meta", "link", "br", "hr", "img", "input", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.scripts = 0
        self.unclosed_scripts = 0

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.scripts += 1
            self.unclosed_scripts += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self.unclosed_scripts -= 1


def test_frontend_html_files_exist_and_are_well_formed():
    root = Path(__file__).resolve().parent.parent / "frontend"
    cri = root / "cognitive_index.html"
    p2p = root / "p2pool_portal.html"
    assert cri.is_file()
    assert p2p.is_file()

    for html_file in (cri, p2p):
        text = html_file.read_text(encoding="utf-8")
        assert "<html" in text.lower()
        assert "</html>" in text.lower()
        parser = _TagBalanceParser()
        parser.feed(text)
        assert parser.scripts >= 1
        assert parser.unclosed_scripts == 0

    cri_text = cri.read_text(encoding="utf-8")
    assert "BETA" in cri_text
    assert "/api/cri/sessions" in cri_text
