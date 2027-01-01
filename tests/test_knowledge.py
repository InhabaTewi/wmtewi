from io import BytesIO

import pytest
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from packages.knowledge.documents import DocumentParseError, parse_document
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.schemas.knowledge import KnowledgeDocumentCreate


def test_updated_document_replaces_active_knowledge_version(session) -> None:
    service = KnowledgeService(session, HashEmbeddingProvider())
    first = service.ingest(
        KnowledgeDocumentCreate(source_uri="knowledge/world.md", content="# World\nOld capital is Kyoto.")
    )
    second = service.ingest(
        KnowledgeDocumentCreate(source_uri="knowledge/world.md", content="# World\nNew capital is Tokyo.")
    )
    session.commit()

    chunks = service.search("Tokyo")

    assert second.version == first.version + 1
    assert len(chunks) == 1
    assert "Tokyo" in chunks[0].content


def test_reindex_creates_a_new_document_version(session) -> None:
    service = KnowledgeService(session, HashEmbeddingProvider())
    document = service.ingest(
        KnowledgeDocumentCreate(source_uri="knowledge/faq.md", content="# FAQ\nUse Memory Service.")
    )

    reindexed = service.reindex(document.id)

    assert reindexed.version == document.version + 1


@pytest.mark.asyncio
async def test_reindex_does_not_resurrect_document_removed_while_embedding(session, monkeypatch):
    provider = HashEmbeddingProvider()
    service = KnowledgeService(session, provider)
    document = service.ingest(KnowledgeDocumentCreate(source_uri="archive.md", content="Synthetic record"))

    async def remove_during_embedding(texts):
        service.delete(document.id)
        session.commit()
        return provider.embed(texts)

    monkeypatch.setattr(provider, "aembed", remove_during_embedding)
    with pytest.raises(KnowledgeNotFoundError):
        await service.areindex(document.id)
    assert service.list_documents() == []


def test_extracts_all_five_supported_formats_and_rejects_empty_or_mistyped_files():
    docx = Document()
    docx.add_heading("Word fixture", 1)
    docx.add_table(rows=1, cols=2).rows[0].cells[1].text = "DOCX beacon S6"
    word = BytesIO()
    docx.save(word)

    workbook = Workbook()
    workbook.active.title = "Shipping fixture"
    workbook.active.append(["Reference", 9183])
    sheet = BytesIO()
    workbook.save(sheet)
    workbook.close()

    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject("/F1"): DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }),
    })})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 100 Td (PDF Beacon W8) Tj ET")
    page.replace_contents(stream)
    pdf = BytesIO()
    writer.write(pdf)

    assert parse_document("entry.txt", b"\xef\xbb\xbfPlain synthetic fact") == "Plain synthetic fact"
    assert parse_document("entry.md", b"# Markdown\n\nCode E2").endswith("Code E2")
    assert "DOCX beacon S6" in parse_document("entry.docx", word.getvalue())
    assert "Reference | 9183" in parse_document("entry.xlsx", sheet.getvalue())
    assert "PDF Beacon W8" in parse_document("entry.pdf", pdf.getvalue())
    with pytest.raises(DocumentParseError, match="could not be parsed"):
        parse_document("mislabeled.xlsx", b"not a workbook")
    with pytest.raises(DocumentParseError, match="without a path"):
        parse_document("../entry.txt", b"valid text")