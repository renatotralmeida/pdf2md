from pdf2md.markdown import clean_markdown, cut_at_next_section, frontmatter, merge_blocks, read_frontmatter


def test_preserva_blocos_de_codigo():  # bug B2 do v12
    md = "Texto\n\n```c\nint x = 1;\n42\n```\n\n12\n\nFim"
    out = clean_markdown(md)
    assert "```c\nint x = 1;\n42\n```" in out
    assert "\n12\n" not in out


def test_remove_numeros_de_pagina_e_linhas_em_branco_repetidas():
    md = "A\n\n\n\nPage 3 of 10\n3 / 10\nB"
    assert clean_markdown(md) == "A\n\nB"


def test_merge_sem_separador_artificial_e_sem_titulo_repetido():
    blocks = ["# Manual\n\nParte 1", "# Manual\n\nParte 2", "Parte 3"]
    out = merge_blocks(blocks)
    assert out == "# Manual\n\nParte 1\n\nParte 2\n\nParte 3"
    assert "---" not in out


def test_corte_so_em_linha_de_titulo():
    md = "## 1 Intro\n\nVer 2 Body para detalhes.\n\n## 2 Body\n\nresto"
    assert cut_at_next_section(md, "2 Body") == "## 1 Intro\n\nVer 2 Body para detalhes."
    assert cut_at_next_section(md, "9 Nada") == md
    assert cut_at_next_section(md, None) == md


def test_frontmatter_escapa_aspas_e_roundtrip():
    fm = frontmatter('a "b".pdf', 'Cap "1"', "abc123")
    data, body = read_frontmatter(fm + "corpo")
    assert data["source_file"] == 'a "b".pdf'
    assert data["section"] == 'Cap "1"'
    assert data["cache_key"] == "abc123"
    assert body.strip() == "corpo"
