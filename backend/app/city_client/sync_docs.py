import asyncio
import io
import json
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy import select

from app.agent.pdf_ocr import ocr_endpoint
from app.city_client.client import city
from app.db.models import Document
from app.db.session import Session

DATA = Path(__file__).resolve().parents[2] / "data"


async def store(documents, scope="BASE"):
    async with Session.begin() as db:
        for doc in documents:
            row = await db.scalar(
                select(Document).where(Document.scope == scope, Document.document_id == doc["id"])
            )
            if row:
                row.data = doc
            else:
                db.add(Document(scope=scope, document_id=doc["id"], issuer=doc["issuer"], data=doc))


async def sync():
    documents = []
    offset = 0
    while True:
        page = await city.request("GET", "/v1/documents", params={"limit": 50, "offset": offset})
        documents.extend(page["documents"])
        offset += len(page["documents"])
        if offset >= page["total"]:
            break
        if not page["documents"]:
            raise RuntimeError("Document pagination stopped before total")
    DATA.mkdir(exist_ok=True)
    (DATA / "pdfs").mkdir(exist_ok=True)
    for doc in documents:
        if doc.get("attachment"):
            content = await city.request("GET", doc["attachment"]["url"], binary=True)
            (DATA / "pdfs" / f"{doc['id']}.pdf").write_bytes(content)
            doc["extracted_text"] = "\n".join(
                p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages
            )
            if len(doc["extracted_text"].strip()) < 40:  # A scan: there is no text layer to read.
                doc["extracted_text"] = await ocr_endpoint(content)
    await store(documents)
    temp = DATA / "documents.tmp"
    temp.write_text(
        json.dumps({"total": len(documents), "documents": documents}, ensure_ascii=False), encoding="utf-8"
    )
    temp.replace(DATA / "documents.json")
    return len(documents)


if __name__ == "__main__":

    async def main():
        try:
            print(f"Synced {await sync()} documents")
        finally:
            await city.close()

    asyncio.run(main())
