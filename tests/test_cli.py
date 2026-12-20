from pdf2md.cli import find_pdfs, main, output_dir_for


def test_find_pdfs_nao_ignora_nomes_com_part(tmp_path):  # bug B4 do v12
    (tmp_path / "sub").mkdir()
    for name in ["manual_parte1.pdf", "sub/guia.PDF", "notas.txt"]:
        (tmp_path / name).write_bytes(b"%PDF")
    assert [p.name for p in find_pdfs(tmp_path)] == ["manual_parte1.pdf", "guia.PDF"]
    assert find_pdfs(tmp_path / "manual_parte1.pdf") == [tmp_path / "manual_parte1.pdf"]


def test_intervalo_invalido_retorna_2(tmp_path):
    assert main([str(tmp_path), "--crop", "10-5"]) == 2
    assert main([str(tmp_path), "--max-pages", "0"]) == 2
    assert main([str(tmp_path / "nao_existe")]) == 2


def test_output_dir_reproduz_subpastas(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    pdf = tmp_path / "a" / "b" / "x.pdf"
    pdf.write_bytes(b"%PDF")
    assert output_dir_for(pdf, tmp_path, None) is None
    assert output_dir_for(pdf, tmp_path, "out") == tmp_path.__class__("out") / "a" / "b"
    assert output_dir_for(pdf, pdf, "out") == tmp_path.__class__("out")
