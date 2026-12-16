"""Turn any invoice file into page images (and the PDF text layer when there is one).

Every page goes to the model as an image, so text PDFs, scans and image-only
PDFs follow one path. The text layer is kept as a second, independent source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

SUPPORTED = {".pdf", ".jpg", ".jpeg", ".png"}
RENDER_DPI = 200


@dataclass
class Page:
    image: bytes
    mime_type: str


@dataclass
class Document:
    path: Path
    pages: list[Page]
    text_layer: str = ""  # empty for scans
    notes: list[str] = field(default_factory=list)


def load(path: Path) -> Document:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return Document(path, [Page(path.read_bytes(), "image/jpeg")])
    if suffix == ".png":
        return Document(path, [Page(path.read_bytes(), "image/png")])
    if suffix == ".pdf":
        return _load_pdf(path)
    raise ValueError(f"Unsupported file type: {path.name}")


def _load_pdf(path: Path) -> Document:
    pages, texts = [], []
    with pymupdf.open(path) as pdf:
        for page in pdf:
            pix = page.get_pixmap(dpi=RENDER_DPI)
            pages.append(Page(pix.tobytes("png"), "image/png"))
            texts.append(page.get_text().strip())
    text = "\n\n--- page break ---\n\n".join(t for t in texts if t)
    return Document(path, pages, text_layer=text)


def find_invoices(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in SUPPORTED)
