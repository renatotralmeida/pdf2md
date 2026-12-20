"""Teste de fumaça da instalação: inicia o pdf2md-mcp instalado (pelo PATH), como um
harness faria, e converte um PDF de uma página pelo protocolo MCP, com o Docling real.

Uso: uv run --no-project --with mcp==2.4.0 python tests/smoke_mcp.py
"""
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters


def tiny_pdf(path: Path) -> None:
    """PDF mínimo de uma página com texto, escrito sem bibliotecas."""
    text = b"BT /F1 18 Tf 72 720 Td (1 Introduction) Tj 0 -30 Td /F1 12 Tf (Hello from pdf2md.) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


def value(result):
    if result.is_error:
        raise SystemExit(f"erro da ferramenta: {result.content[0].text}")
    data = result.structured_content or json.loads(result.content[0].text)
    return data.get("result", data)


async def main() -> int:
    command = shutil.which("pdf2md-mcp")
    if not command:
        raise SystemExit("pdf2md-mcp não está no PATH")
    work = Path(tempfile.mkdtemp())
    pdf = work / "smoke.pdf"
    tiny_pdf(pdf)
    async with Client(StdioServerParameters(command=command, args=[])) as client:
        tools = sorted(t.name for t in (await client.list_tools()).tools)
        print("ferramentas:", tools)
        info = value(await client.call_tool("inspect_pdf", {"pdf_path": str(pdf)}))
        print("inspect_pdf:", info["pages"], "página(s), modelos prontos:", info["models_ready"])
        job = value(await client.call_tool("start_conversion", {"pdf_path": str(pdf)}))["job_id"]
        for _ in range(180):
            await asyncio.sleep(5)
            status = value(await client.call_tool("get_conversion_status", {"job_id": job}))
            if status["status"] not in ("queued", "running"):
                break
    print("status:", status)
    md = Path(status["markdown_files"][0]) if status["markdown_files"] else None
    ok = status["status"] == "done" and md and "Hello from pdf2md" in md.read_text(encoding="utf-8")
    print("OK" if ok else "FALHOU")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
