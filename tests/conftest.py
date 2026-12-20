from pathlib import Path

import pymupdf
import pytest


@pytest.fixture
def make_pdf(tmp_path):
    """Cria um PDF sintético: uma string de texto por página, bookmarks opcionais."""

    def _make(pages: list[str], toc: list | None = None, name: str = "doc.pdf") -> Path:
        doc = pymupdf.open()
        for text in pages:
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 72), text, fontsize=11)
        if toc:
            doc.set_toc(toc)
        path = tmp_path / name
        doc.save(path)
        doc.close()
        return path

    return _make
