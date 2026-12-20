# pdf2md

Converte arquivos `.pdf` em `.md` com o [Docling](https://github.com/docling-project/docling), extraindo as figuras e ligando cada uma ao seu lugar no texto. Refatoração do `pdf_to_md_pipeline_v12.py` e do `md_single_to_md_multichapter_v1.py`, com as mesmas opções e os mesmos nomes de saída.

## Instalação

Requer Python 3.12. Todas as dependências ficam no `.venv` do projeto. Na primeira conversão, o Docling baixa os modelos do Hugging Face (cerca de 500 MB, em `~/.cache/huggingface`), então essa execução precisa de internet.

### Ubuntu Linux Server

O Ubuntu 24.04 já traz o Python 3.12. No 22.04, instale o `python3.12` pelo PPA deadsnakes antes.

```bash
sudo apt-get install -y python3.12-venv libglib2.0-0
./scripts/install_ubuntu.sh
.venv/bin/pdf2md <pasta-ou-arquivo.pdf> [opções]
```

O script cria o `.venv`, instala o PyTorch só para CPU quando não há GPU NVIDIA (evita vários GB de bibliotecas CUDA), instala o pdf2md e roda os testes. Para conversões longas numa sessão SSH, use `nohup` ou `tmux`:

```bash
nohup .venv/bin/pdf2md docs/ --split-level chapter > pdf2md.log 2>&1 &
```

### Windows

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## `pdf2md`: PDF para Markdown

```powershell
.venv\Scripts\pdf2md <pasta-ou-arquivo.pdf> [opções]
```

| Opção | Padrão | Descrição |
|---|---|---|
| `root_dir` | — | Pasta (busca `.pdf` recursivamente) ou um arquivo `.pdf` |
| `--force` | off | Reconverte mesmo que a saída esteja atualizada |
| `--max-pages N` | `5` | Páginas por bloco enviado ao Docling |
| `--crop S-E` | — | Processa só as páginas S a E (1-based) |
| `--split-level {none,chapter}` | `none` | `chapter`: um `.md` por capítulo + índice |
| `--toc-crop S-E` | — | Páginas do sumário impresso; só usado se o PDF não tiver bookmarks |
| `--expected-chapters N` | — | Avisa se o nº de capítulos detectados for diferente de N |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING` ou `ERROR` |

### Saída

Com `--split-level none`:

```
manual.pdf
manual_final.md        ← frontmatter YAML + texto
manual_img/manual_img_1.png …
```

Com `--split-level chapter`:

```
manual_ch00_summary.md        ← índice: Nº | Capítulo | Assunto Principal | Link
manual_front_final.md         ← páginas antes do 1º capítulo (se houver)
manual_ch01_final.md + manual_ch01_img/
…
manual_appendix_final.md + manual_appendix_img/   ← se houver Part "Appendix"
```

- **Capítulos:** vêm dos bookmarks do PDF (títulos `N Título`, N de 1 a 99). Sem bookmarks, vêm do sumário impresso indicado em `--toc-crop`; o deslocamento entre a página impressa e a página real é calculado sozinho.
- **Intervalo:** com `--crop`, todas as páginas do intervalo são convertidas. Um capítulo que começa antes do intervalo entra recortado.
- **Cache:** cada `_final.md` guarda um `cache_key` no frontmatter. Uma nova execução só reconverte a seção se o PDF, o intervalo de páginas, o `--max-pages` ou a versão mudarem.
- **Figuras:** recortadas do PDF a 200 DPI. Figuras menores que 10 pt ou repetidas na mesma seção (ex.: logotipo) são descartadas, sem deslocar as outras.

## `pdf2md-split-md`: dividir um `.md` pronto em capítulos

```powershell
.venv\Scripts\pdf2md-split-md manual_final.md [--img-dir DIR] [--output-dir DIR] [--force] [--keep-source]
```

Detecta os capítulos pelos títulos numerados (`# 1 Título`), copia as imagens de cada capítulo para `<stem>_chNN_img/` e gera o mesmo `_ch00_summary.md`. **Sem `--keep-source`, o `.md` original é apagado** (como no v1).

## Testes

```powershell
.venv\Scripts\python.exe -m pytest
```

Os testes usam PDFs sintéticos e um conversor falso, então rodam em segundos e não precisam dos modelos do Docling.

## Licença

GNU Affero General Public License v3.0 (AGPL-3.0). Veja [LICENSE](LICENSE). A licença acompanha a do PyMuPDF, uma das dependências.
