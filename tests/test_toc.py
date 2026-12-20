import pymupdf

from pdf2md.toc import Toc, TocEntry, extract_toc, from_bookmarks, from_text, is_chapter, parse_toc_lines


def test_is_chapter():
    assert is_chapter("1") and is_chapter("31")
    assert not is_chapter("1.1") and not is_chapter("356") and not is_chapter("0") and not is_chapter("IV")


def test_bookmarks_filtra_numerados_e_detecta_apendice(make_pdf):
    pdf = make_pdf(["p"] * 8, toc=[
        [1, "I Part One", 1],
        [2, "1 Intro", 2],
        [3, "1.1 Scope", 2],
        [3, "1.2 Terms", 3],
        [2, "2 Body", 4],
        [3, "2.1 Detail", 5],
        [1, "VII Appendix", 7],
        [2, "Glossary", 7],
        [2, "Revision History", 8],
    ])
    with pymupdf.open(pdf) as doc:
        toc = from_bookmarks(doc)
    assert [(c.num, c.title, c.page) for c in toc.chapters()] == [("1", "1 Intro", 1), ("2", "2 Body", 3)]
    assert toc.subsections("1") == ["1.1 Scope", "1.2 Terms"]
    assert toc.appendix_page == 6
    assert toc.appendix_titles == ["Glossary", "Revision History"]


def test_sem_bookmarks_e_sem_toc_crop_retorna_none(make_pdf):
    with pymupdf.open(make_pdf(["a", "b"])) as doc:
        assert extract_toc(doc, None) is None


def test_parse_toc_tres_layouts():
    three = ["1", "Intro", "5", "1.1", "Scope", "6"]
    two = ["1", "Sensor Performance............. 2", "2", "Specifications ......... 6"]
    one = ["3 Pin Assignment ........ 8", "3.1 Pads   9", "Texto qualquer 2024"]
    assert parse_toc_lines(three) == [("1", "Intro", 5), ("1.1", "Scope", 6)]
    assert parse_toc_lines(two) == [("1", "Sensor Performance", 2), ("2", "Specifications", 6)]
    assert parse_toc_lines(one) == [("3", "Pin Assignment", 8), ("3.1", "Pads", 9)]


def test_from_text_calcula_deslocamento_de_pagina(make_pdf):
    # sumário na pág 1 diz Intro=1 e Body=2, mas no PDF elas estão nos índices 2 e 3
    pdf = make_pdf([
        "Contents\n1\nIntro ........ 1\n2\nBody ........ 2",
        "Capa interna",
        "1 Intro\ntexto",
        "2 Body\ntexto",
    ])
    with pymupdf.open(pdf) as doc:
        toc = from_text(doc, 1, 1)
    assert [(c.title, c.page) for c in toc.chapters()] == [("1 Intro", 2), ("2 Body", 3)]


def test_toc_subsections_so_nivel_2():
    toc = Toc([TocEntry("1", "1 A", 0), TocEntry("1.1", "1.1 B", 0), TocEntry("1.1.1", "1.1.1 C", 0),
               TocEntry("10.1", "10.1 D", 5)])
    assert toc.subsections("1") == ["1.1 B"]
