"""
SIHA haberleşme PDF metnini stdout'a döker (anahtar araması için).

Kullanım (PowerShell):
  pip install pypdf
  python tools\\dump_siha_pdf_text.py

PDF yolu: docs/SIHA_Haberlesme_Dokumani_2026_7Vnfu.pdf
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "docs" / "SIHA_Haberlesme_Dokumani_2026_7Vnfu.pdf"


def main() -> int:
    try:
        from pypdf import PdfReader
    except ImportError:
        print("Eksik paket: pip install pypdf", file=sys.stderr)
        return 1

    if not PDF.is_file():
        print(f"PDF bulunamadı: {PDF}", file=sys.stderr)
        print("Dosyayı docs klasörüne kopyalayın.", file=sys.stderr)
        return 2

    reader = PdfReader(str(PDF))
    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        print(f"\n--- Sayfa {i + 1} ---\n")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
