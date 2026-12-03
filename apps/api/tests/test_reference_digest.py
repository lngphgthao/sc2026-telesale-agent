"""The eval reference digest names the BTC pack's content, not where it sits or how lines end.

Moving the pack in the repo (BTC-cap-nhat-11-2026/ -> reference/) once blocked every eval run with
"Test database reference data does not match this checkout" although no byte of data had changed.
"""
from vectoriis.eval import environment


def _pack(root, text, layout="reference"):
    for directory, name in (("catalog", "products.csv"), ("policy", "faq.md")):
        path = root / layout / directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def _digest(monkeypatch, root):
    monkeypatch.setattr(environment, "ROOT", root)
    return environment.reference_digest()


def test_line_endings_do_not_change_the_digest(tmp_path, monkeypatch):
    lf = _digest(monkeypatch, _pack(tmp_path / "lf", "a,b\nc,d\n"))
    crlf = _digest(monkeypatch, _pack(tmp_path / "crlf", "a,b\r\nc,d\r\n"))
    assert lf == crlf


def test_content_changes_the_digest(tmp_path, monkeypatch):
    before = _digest(monkeypatch, _pack(tmp_path / "a", "a,b\n"))
    after = _digest(monkeypatch, _pack(tmp_path / "b", "a,c\n"))
    assert before != after


def test_the_reviewed_overlay_is_not_part_of_the_base_pack(tmp_path, monkeypatch):
    root = _pack(tmp_path, "x\n")
    before = _digest(monkeypatch, root)
    (root / "reference" / "policy" / "bo-sung.md").write_text("# overlay\n", encoding="utf-8")
    assert _digest(monkeypatch, root) == before
