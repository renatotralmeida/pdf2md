"""Orquestração completa com um conversor falso (sem modelos do Docling)."""
from docling_core.types.doc import DocItemLabel, DoclingDocument, Size

from pdf2md.markdown import read_frontmatter
from pdf2md.pipeline import Options, process_pdf


class FakeConverter:
    """Devolve um parágrafo por página com o texto da página."""

    def __init__(self):
        self.calls = []

    def convert(self, pdf_path, start, end):
        import pymupdf
        self.calls.append((start, end))
        ddoc = DoclingDocument(name="fake")
        with pymupdf.open(pdf_path) as pdf:
            for i in range(start, end + 1):
                ddoc.add_page(page_no=i + 1, size=Size(width=595, height=842))
                first = pdf[i].get_text().splitlines()[0]
                if first[:1].isdigit():
                    ddoc.add_heading(text=first, level=1)
                ddoc.add_text(label=DocItemLabel.TEXT, text=f"conteúdo da pág {i + 1}")
        return ddoc


def make_manual(make_pdf):
    pages = ["Capa", "Sumário", "1 Intro", "texto", "2 Body", "texto", "texto", "Glossary"]
    toc = [[1, "1 Intro", 3], [2, "1.1 Scope", 3], [1, "2 Body", 5], [1, "Appendix", 8], [2, "Glossary", 8]]
    return make_pdf(pages, toc=toc, name="manual.pdf")


def test_divisao_em_capitulos_gera_arquivos_e_indice(make_pdf):
    pdf = make_manual(make_pdf)
    conv = FakeConverter()
    assert process_pdf(pdf, Options(split_level="chapter", max_pages=2), conv)
    out = pdf.parent
    names = sorted(p.name for p in out.glob("manual_*"))
    assert names == sorted(["manual_appendix_final.md", "manual_ch00_summary.md", "manual_ch01_final.md",
                            "manual_ch02_final.md", "manual_front_final.md"])
    ch2 = (out / "manual_ch02_final.md").read_text(encoding="utf-8")
    meta, body = read_frontmatter(ch2)
    assert meta["source_file"] == "manual.pdf" and meta["section"] == "2 Body"
    assert "conteúdo da pág 5" in body and "conteúdo da pág 7" in body
    assert "conteúdo da pág 8" not in body  # apêndice separado
    summary = (out / "manual_ch00_summary.md").read_text(encoding="utf-8")
    assert "| 0 | Pré-capítulo | — | [Pré-capítulo](./manual_front_final.md) |" in summary
    assert "| 1 | 1 Intro | 1.1 Scope | [1 Intro](./manual_ch01_final.md) |" in summary
    assert "| 3 | Appendix | Glossary | [Appendix](./manual_appendix_final.md) |" in summary
    # páginas 1..8 convertidas uma única vez cada, em blocos de até 2
    pages = sorted(p for s, e in conv.calls for p in range(s, e + 1))
    assert pages == list(range(8))


def test_cache_pula_sem_mudancas_e_force_reconverte(make_pdf):
    pdf = make_manual(make_pdf)
    opts = Options(split_level="chapter")
    process_pdf(pdf, opts, FakeConverter())
    second = FakeConverter()
    assert process_pdf(pdf, opts, second)
    assert second.calls == []
    third = FakeConverter()
    process_pdf(pdf, Options(split_level="chapter", force=True), third)
    assert third.calls
    block = FakeConverter()
    process_pdf(pdf, Options(split_level="chapter", max_pages=1), block)  # só o tamanho do bloco
    assert block.calls == []
    changed = FakeConverter()
    process_pdf(pdf, Options(split_level="chapter", crop=(1, 7)), changed)  # intervalo mudou
    assert changed.calls


def test_recorte_sem_divisao(make_pdf):
    pdf = make_manual(make_pdf)
    conv = FakeConverter()
    assert process_pdf(pdf, Options(crop=(3, 6), max_pages=10), conv)
    assert conv.calls == [(2, 5)]
    body = read_frontmatter((pdf.parent / "manual_final.md").read_text(encoding="utf-8"))[1]
    assert "conteúdo da pág 3" in body and "conteúdo da pág 6" in body and "pág 7" not in body


def test_pasta_de_saida_e_resultado(make_pdf, tmp_path):
    pdf = make_manual(make_pdf)
    out = tmp_path / "saida"
    events = []
    result = process_pdf(pdf, Options(split_level="chapter", max_pages=4), FakeConverter(),
                         out_dir=out, progress=events.append)
    assert result.ok
    assert sorted(p.name for p in result.files) == sorted(p.name for p in out.glob("manual_*.md"))
    assert not list(pdf.parent.glob("manual_*.md"))
    assert [e["section"] for e in events if e["event"] == "section"] == [
        "manual_front", "manual_ch01", "manual_ch02", "manual_appendix"]


def test_progresso_pode_cancelar(make_pdf):
    import pytest
    pdf = make_manual(make_pdf)

    class Cancelled(Exception):
        pass

    def cancel(event):
        if event["event"] == "block":
            raise Cancelled
    with pytest.raises(Cancelled):
        process_pdf(pdf, Options(), FakeConverter(), progress=cancel)


def test_bloco_automatico_pela_memoria():
    from pdf2md.pipeline import auto_block_pages
    assert auto_block_pages(1000) == 2
    assert auto_block_pages(2300) == 7
    assert auto_block_pages(16000) == 10
