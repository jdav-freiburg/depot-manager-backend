from pathlib import Path

from depot_server.logic.assets.sniff import detect_mime, is_external


def test_detect_mime_pdf_png_unknown(tmp_path: Path) -> None:
    pdf = tmp_path / "a"
    pdf.write_bytes(b"%PDF-1.7\n" + b"0" * 100)
    png = tmp_path / "b"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    other = tmp_path / "c"
    other.write_bytes(b"hello")
    assert detect_mime(pdf) == "application/pdf"
    assert detect_mime(png) == "image/png"
    assert detect_mime(other) is None


def test_is_external() -> None:
    assert is_external("http://x/y") and is_external("https://x/y")
    assert not is_external("file://a/b")
