"""Where report PDFs are kept: ``PdfStore``, with private Firestore documents as the store.

Firestore allows 1 MiB per document, so a PDF is split into chunks of ``CHUNK_BYTES`` (well under the limit, leaving
room for the field name and the document's own overhead), stored as
``healthReports/{reportId}/pdfChunks_{lang}/{000, 001, ...}`` (bytes fields; one set per language). The report keeps the PDF's size, chunk count
and SHA-256; loading puts the chunks back together and refuses a PDF whose size, chunk count or checksum differs
(``PdfIntegrityError``), so a damaged or partial file is never served.

No Firestore rule matches ``healthReports``: only the backend (Admin SDK) reads or writes it, and PDFs reach people
only through the backend's authorization-checked endpoints. Another store (Firebase Storage) can replace this one
behind the same interface.
"""

import hashlib
from dataclasses import dataclass
from typing import Protocol

REPORTS = "healthReports"
CHUNKS = "pdfChunks"  # one sub-collection per language: pdfChunks_en, pdfChunks_ar (plain pdfChunks: older reports)

# 700 KB per chunk: Firestore's document limit is 1 MiB (1,048,576 bytes) including field names and overhead
CHUNK_BYTES = 700_000
FIRESTORE_DOC_LIMIT = 1_048_576
# A 14-day report is about 10-200 KB; anything over this is refused rather than stored
MAX_PDF_BYTES = 8_000_000


class PdfIntegrityError(Exception):
    """The stored PDF does not match its recorded size, chunk count or SHA-256."""


class PdfTooLargeError(Exception):
    """A PDF larger than ``MAX_PDF_BYTES`` (never stored)."""


@dataclass(frozen=True)
class StoredPdf:
    size: int
    chunks: int
    sha256: str
    part: str = CHUNKS  # the sub-collection holding the chunks

    def to_dict(self) -> dict:
        return {"size": self.size, "chunks": self.chunks, "sha256": self.sha256, "part": self.part}

    @staticmethod
    def from_dict(d: dict) -> "StoredPdf":
        return StoredPdf(int(d["size"]), int(d["chunks"]), str(d["sha256"]), str(d.get("part") or CHUNKS))


class PdfStore(Protocol):
    def save(self, report_id: str, pdf: bytes, *, part: str = CHUNKS) -> StoredPdf: ...

    def load(self, report_id: str, expected: StoredPdf) -> bytes: ...


def split(pdf: bytes, size: int = CHUNK_BYTES) -> list[bytes]:
    return [pdf[i : i + size] for i in range(0, len(pdf), size)] or [b""]


class FirestorePdfStore:
    def __init__(self, db, collection: str = REPORTS) -> None:
        self._db = db
        self.collection = collection

    def _chunks(self, report_id: str, part: str = CHUNKS):
        return self._db.collection(self.collection).document(report_id).collection(part)

    def save(self, report_id: str, pdf: bytes, *, part: str = CHUNKS) -> StoredPdf:
        """Stores the PDF in chunks (writing the same report again replaces its chunks) and returns its record."""
        if len(pdf) > MAX_PDF_BYTES:
            raise PdfTooLargeError(f"{len(pdf)} bytes (limit {MAX_PDF_BYTES})")
        parts = split(pdf)
        if any(len(p) > FIRESTORE_DOC_LIMIT - 1024 for p in parts):  # never with CHUNK_BYTES; guards a bad setting
            raise PdfTooLargeError("a chunk would not fit in one Firestore document")
        col = self._chunks(report_id, part)
        batch = self._db.batch()
        for i, chunk in enumerate(parts):
            batch.set(col.document(f"{i:03d}"), {"i": i, "data": chunk})
        batch.commit()
        return StoredPdf(len(pdf), len(parts), hashlib.sha256(pdf).hexdigest(), part)

    def load(self, report_id: str, expected: StoredPdf) -> bytes:
        """The PDF, put back together and checked against ``expected``."""
        parts = []
        for i in range(expected.chunks):
            snap = self._chunks(report_id, expected.part).document(f"{i:03d}").get()
            data = (snap.to_dict() or {}).get("data") if snap.exists else None
            if not isinstance(data, (bytes, bytearray)):
                raise PdfIntegrityError(f"chunk {i} of {expected.chunks} is missing")
            parts.append(bytes(data))
        pdf = b"".join(parts)
        if len(pdf) != expected.size or hashlib.sha256(pdf).hexdigest() != expected.sha256:
            raise PdfIntegrityError("size or SHA-256 differs from the stored record")
        return pdf
