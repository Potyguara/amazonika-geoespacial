"""Separa o PDF emitido (planta + memorial) em dois documentos."""
from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader, PdfWriter

TITLES = {"planta": "Planta georreferenciada", "memorial": "Memorial descritivo"}


def _plant_pages(reader: PdfReader) -> int:
    """Documentos emitidos antes da separação não guardam o número de folhas da planta."""
    for index, page in enumerate(reader.pages):
        if index and "MEMORIAL" in (page.extract_text() or "").upper():
            return index
    raise ValueError("Não foi possível separar este documento. Gere a planta e o memorial novamente.")


def extract_part(pdf: bytes, part: str, plant_pages: int | None = None, title: str = "") -> bytes:
    reader = PdfReader(BytesIO(pdf))
    count = plant_pages or _plant_pages(reader)
    if not 0 < count < len(reader.pages):
        raise ValueError("Não foi possível separar este documento. Gere a planta e o memorial novamente.")
    writer = PdfWriter()
    for page in (reader.pages[:count] if part == "planta" else reader.pages[count:]):
        writer.add_page(page)
    writer.add_metadata({"/Title": " - ".join(t for t in (TITLES[part], title) if t)})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
