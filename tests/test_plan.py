import pymupdf
import pytest

from pdf2md.plan import page_window, parse_range, plan_blocks, plan_chapters, table_continues
from pdf2md.toc import Toc, TocEntry


def make_toc(pages, appendix_page=None):
    entries = [TocEntry(str(i + 1), f"{i + 1} Cap{i + 1}", p) for i, p in enumerate(pages)]
    entries.append(TocEntry("1.1", "1.1 Sub", pages[0]))
    return Toc(entries, appendix_page=appendix_page, appendix_titles=["Glossary"] if appendix_page else [])


def spans(sections):
    return [(s.stem, s.start, s.end) for s in sections]


def covered(sections):
    pages = set()
    for s in sections:
        pages.update(range(s.start, s.end + 1))
    return pages


def test_parse_range():
    assert parse_range("29-771", "--crop") == (29, 771)
    for bad in ["29", "10-5", "0-3", "a-b"]:
        with pytest.raises(ValueError):
            parse_range(bad, "--crop")


def test_page_window():
    assert page_window(10, None) == (0, 9)
    assert page_window(10, (3, 50)) == (2, 9)
    with pytest.raises(ValueError):
        page_window(10, (11, 12))


def test_sem_recorte_inclui_pre_capitulo():
    secs = plan_chapters(make_toc([2, 5]), "m", (0, 9))
    assert spans(secs) == [("m_front", 0, 1), ("m_ch01", 2, 4), ("m_ch02", 5, 9)]
    assert secs[0].next_title == "1 Cap1" and secs[1].next_title == "2 Cap2"
    assert secs[1].subjects == ["1.1 Sub"]


def test_recorte_no_meio_de_capitulo_nao_perde_paginas():  # bug B3 do v12
    secs = plan_chapters(make_toc([2, 5]), "m", (3, 7))
    assert spans(secs) == [("m_ch01", 3, 4), ("m_ch02", 5, 7)]


def test_recorte_antes_do_primeiro_capitulo():
    secs = plan_chapters(make_toc([4, 6]), "m", (1, 8))
    assert spans(secs) == [("m_front", 1, 3), ("m_ch01", 4, 5), ("m_ch02", 6, 8)]


def test_capitulos_depois_do_recorte_sao_ignorados():
    secs = plan_chapters(make_toc([0, 3, 7]), "m", (0, 5))
    assert spans(secs) == [("m_ch01", 0, 2), ("m_ch02", 3, 5)]


def test_apendice():
    secs = plan_chapters(make_toc([0, 4], appendix_page=8), "m", (0, 9))
    assert spans(secs) == [("m_ch01", 0, 3), ("m_ch02", 4, 7), ("m_appendix", 8, 9)]
    assert secs[1].next_title == "Appendix" and secs[2].subjects == ["Glossary"]


def test_apendice_fora_do_recorte_fica_no_ultimo_capitulo():
    secs = plan_chapters(make_toc([0, 4], appendix_page=8), "m", (0, 6))
    assert spans(secs) == [("m_ch01", 0, 3), ("m_ch02", 4, 6)]


@pytest.mark.parametrize("window", [(0, 19), (0, 3), (5, 12), (7, 7), (11, 19), (14, 19)])
def test_cobertura_exata_da_janela(window):
    secs = plan_chapters(make_toc([2, 6, 6, 11], appendix_page=15), "m", window)
    assert covered(secs) == set(range(window[0], window[1] + 1))


def test_blocos(make_pdf):
    with pymupdf.open(make_pdf(["p"] * 12)) as doc:
        assert plan_blocks(doc, 0, 11, 5) == [(0, 4), (5, 9), (10, 11)]
        assert plan_blocks(doc, 3, 3, 5) == [(3, 3)]


def test_blocos_estendem_quando_tabela_continua(make_pdf):
    pages = ["p"] * 12
    pages[4] = "tabela\nCont'd on next page"
    pages[5] = "Table 3 - cont'd from previous page\nresto"
    with pymupdf.open(make_pdf(pages)) as doc:
        assert plan_blocks(doc, 0, 11, 5) == [(0, 5), (6, 10), (11, 11)]


def test_table_continues():
    assert table_continues("x\nContinued on next page", "Continued from previous page")
    assert not table_continues("x\nContinued on next page", "nova página")


def test_capitulo_no_meio_da_pagina_divide_a_pagina():
    toc = make_toc([2, 5])
    toc.entries[1].y = 400.0           # cap. 2 começa no meio da pág 5
    secs = plan_chapters(toc, "m", (0, 9))
    ch1, ch2 = secs[1], secs[2]
    assert (ch1.start, ch1.end, ch1.start_y, ch1.end_y) == (2, 5, None, 400.0)
    assert (ch2.start, ch2.end, ch2.start_y, ch2.end_y) == (5, 9, 400.0, None)


def test_primeiro_capitulo_no_meio_da_pagina_divide_com_pre_capitulo():
    toc = make_toc([2, 5])
    toc.entries[0].y = 300.0
    front, ch1 = plan_chapters(toc, "m", (0, 9))[:2]
    assert (front.start, front.end, front.end_y) == (0, 2, 300.0)
    assert (ch1.start, ch1.start_y) == (2, 300.0)


def test_capitulo_no_inicio_do_recorte_nao_corta_a_pagina():
    toc = make_toc([2, 5])
    toc.entries[0].y = 300.0
    secs = plan_chapters(toc, "m", (3, 9))   # cap. 1 começa antes do recorte
    assert secs[0].stem == "m_ch01" and secs[0].start_y is None
