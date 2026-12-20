from pdf2md.markdown import read_frontmatter
from pdf2md.split_md import process

SOURCE = """---
source_file: "manual.pdf"
processed_at: "2026-01-01"
---

Texto antes do primeiro capítulo.

# 1 Intro

![Fig A](./manual_img/manual_img_1.png)

## 1.1 Scope

Ver 3.3 V no texto.

```
# 9 isto é código, não capítulo
```

# 2 Body

![Fig B](./manual_img/manual_img_2.png)
![Fig A de novo](./manual_img/manual_img_1.png)

# Appendix

## Glossary
"""


def setup(tmp_path):
    md = tmp_path / "manual_final.md"
    md.write_text(SOURCE, encoding="utf-8")
    img = tmp_path / "manual_img"
    img.mkdir()
    (img / "manual_img_1.png").write_bytes(b"A")
    (img / "manual_img_2.png").write_bytes(b"B")
    return md


def test_divide_em_capitulos_com_imagens_e_indice(tmp_path):
    md = setup(tmp_path)
    assert process(md, None, None, force=False, keep_source=True) == 0
    ch2 = (tmp_path / "manual_ch02_final.md").read_text(encoding="utf-8")
    meta, body = read_frontmatter(ch2)
    assert meta["source_file"] == "manual.pdf" and meta["section"] == "2 Body"
    assert "![Fig B](./manual_ch02_img/manual_ch02_img_1.png)" in body
    assert "![Fig A de novo](./manual_ch02_img/manual_ch02_img_2.png)" in body
    assert (tmp_path / "manual_ch02_img" / "manual_ch02_img_2.png").read_bytes() == b"A"
    assert "Texto antes" in (tmp_path / "manual_front_final.md").read_text(encoding="utf-8")
    summary = (tmp_path / "manual_ch00_summary.md").read_text(encoding="utf-8")
    assert "| 1 | 1 Intro | 1.1 Scope | [1 Intro](./manual_ch01_final.md) |" in summary
    assert "| 3 | Appendix | Glossary | [Appendix](./manual_appendix_final.md) |" in summary
    assert "9 isto é código" in (tmp_path / "manual_ch01_final.md").read_text(encoding="utf-8")
    assert md.exists()


def test_sem_force_nao_sobrescreve_e_sem_keep_source_remove_original(tmp_path):
    md = setup(tmp_path)
    (tmp_path / "manual_ch01_final.md").write_text("antigo", encoding="utf-8")
    assert process(md, None, None, force=False, keep_source=True) == 4
    assert process(md, None, None, force=True, keep_source=False) == 0
    assert not md.exists()
