from pdf2md.index import IndexEntry, summary_markdown


def test_formato_do_sumario():
    out = summary_markdown([
        IndexEntry("1", "1 Intro", ["1.1 A", "1.2 B"], "m_ch01_final.md"),
        IndexEntry("2", "Appendix", [], "m_appendix_final.md"),
    ])
    assert out == (
        "# Sumário\n\n"
        "| Nº | Capítulo | Assunto Principal | Link |\n"
        "|:--:|----------|-------------------|------|\n"
        "| 1 | 1 Intro | 1.1 A, 1.2 B | [1 Intro](./m_ch01_final.md) |\n"
        "| 2 | Appendix | — | [Appendix](./m_appendix_final.md) |\n"
    )


def test_pipe_no_titulo_nao_quebra_tabela():
    out = summary_markdown([IndexEntry("1", "1 A|B", [], "x.md")])
    assert "1 A\\|B" in out
