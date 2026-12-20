"""Servidor MCP pelo protocolo, com o cliente MCP em processo e o conversor falso."""
import asyncio
import json

from mcp import Client

from pdf2md.mcp_server import JobManager, make_server
from test_pipeline import FakeConverter, make_manual


def call(server, tool, **args):
    async def run():
        async with Client(server) as client:
            result = await client.call_tool(tool, args)
            text = result.content[0].text if result.content else ""
            return result.is_error, (result.structured_content or json.loads(text)
                                     if not result.is_error else text)
    return asyncio.run(run())


def structured(value):
    return value.get("result", value) if isinstance(value, dict) else value


def test_ferramentas_listadas():
    async def run():
        async with Client(make_server(JobManager(FakeConverter))) as client:
            return sorted(t.name for t in (await client.list_tools()).tools)
    assert asyncio.run(run()) == ["cancel_conversion", "get_conversion_status", "inspect_pdf",
                                  "split_markdown", "start_conversion"]


def test_inspect_pdf_mostra_capitulos(make_pdf):
    pdf = make_manual(make_pdf)
    err, info = call(make_server(JobManager(FakeConverter)), "inspect_pdf", pdf_path=str(pdf))
    info = structured(info)
    assert not err
    assert info["pages"] == 8 and info["toc_source"] == "bookmarks"
    assert [(c["number"], c["start_page"]) for c in info["chapters"]] == [(1, 3), (2, 5)]
    assert [s["file"] for s in info["sections_if_split"]] == [
        "manual_front_final.md", "manual_ch01_final.md", "manual_ch02_final.md",
        "manual_appendix_final.md"]


def test_inspect_pdf_caminho_invalido(tmp_path):
    err, msg = call(make_server(JobManager(FakeConverter)), "inspect_pdf",
                    pdf_path=str(tmp_path / "nao.pdf"))
    assert err and "Não é um arquivo .pdf" in msg


def test_conversao_em_segundo_plano(make_pdf, tmp_path):
    pdf = make_manual(make_pdf)
    manager = JobManager(FakeConverter)
    server = make_server(manager)
    out = tmp_path / "saida"
    err, started = call(server, "start_conversion", pdf_path=str(pdf), split_by_chapter=True,
                        output_dir=str(out))
    started = structured(started)
    assert not err and started["status"] == "queued"
    job = manager.get(started["job_id"])
    assert manager.wait(job, 30)
    err, status = call(server, "get_conversion_status", job_id=started["job_id"])
    status = structured(status)
    assert status["status"] == "done", status
    names = sorted(p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in status["markdown_files"])
    assert names == sorted(["manual_ch00_summary.md", "manual_front_final.md", "manual_ch01_final.md",
                            "manual_ch02_final.md", "manual_appendix_final.md"])
    assert all(p.startswith(str(out)) for p in status["markdown_files"])


def test_cancelar_tarefa_na_fila(make_pdf):
    import threading
    pdf = make_manual(make_pdf)
    gate = threading.Event()

    class SlowConverter(FakeConverter):
        def convert(self, *a):
            gate.wait(10)
            return super().convert(*a)

    manager = JobManager(SlowConverter)
    server = make_server(manager)
    first = structured(call(server, "start_conversion", pdf_path=str(pdf), split_by_chapter=True)[1])
    second = structured(call(server, "start_conversion", pdf_path=str(pdf), force=True)[1])
    err, cancelled = call(server, "cancel_conversion", job_id=second["job_id"])
    assert structured(cancelled)["status"] == "cancelled"
    err, running = call(server, "cancel_conversion", job_id=first["job_id"])
    gate.set()
    job = manager.get(first["job_id"])
    assert manager.wait(job, 30) and job.status == "cancelled"


def test_status_de_tarefa_desconhecida():
    err, msg = call(make_server(JobManager(FakeConverter)), "get_conversion_status", job_id="x")
    assert err and "desconhecido" in msg


def test_split_markdown_nao_apaga_o_original(tmp_path):
    md = tmp_path / "doc_final.md"
    md.write_text("# 1 Intro\n\ntexto\n\n# 2 Corpo\n\nmais\n", encoding="utf-8")
    err, result = call(make_server(JobManager(FakeConverter)), "split_markdown",
                       markdown_path=str(md))
    result = structured(result)
    assert not err and result["ok"]
    assert md.exists()
    assert len(result["markdown_files"]) == 3   # índice + 2 capítulos


def test_saida_padrao_na_pasta_de_cada_pdf(make_pdf, tmp_path):
    """Sem output_dir, cada PDF de uma pasta com subpastas tem a saída ao lado dele."""
    for sub in ("a", "b/c"):
        (tmp_path / sub).mkdir(parents=True)
        make_pdf(["texto"], name=f"{sub}/doc_{sub[0]}.pdf")
    manager = JobManager(FakeConverter)
    server = make_server(manager)
    job_id = structured(call(server, "start_conversion", pdf_path=str(tmp_path))[1])["job_id"]
    assert manager.wait(manager.get(job_id), 30)
    status = structured(call(server, "get_conversion_status", job_id=job_id)[1])
    assert status["status"] == "done", status
    assert sorted(status["markdown_files"]) == sorted(
        [str((tmp_path / "a" / "doc_a_final.md").resolve()),
         str((tmp_path / "b" / "c" / "doc_b_final.md").resolve())])
