from __future__ import annotations

import re
from io import BytesIO


class ExtractionError(RuntimeError):
    pass


class ResumeExtractor:
    def extract(self, pdf_bytes: bytes) -> str:
        if not pdf_bytes:
            raise ExtractionError('PDF is empty')
        raw = pdf_bytes.decode('latin-1', errors='ignore')
        if 'Encrypt' in raw or '/Encrypt' in raw:
            raise ExtractionError('PDF is encrypted and cannot be read')
        extracted = ''
        try:
            from pypdf import PdfReader

            reader = PdfReader(BytesIO(pdf_bytes), strict=False)
            if reader.is_encrypted:
                raise ExtractionError('PDF is encrypted and cannot be read')
            extracted = '\n'.join(page.extract_text() or '' for page in reader.pages).strip()
        except ImportError as error:
            raise ExtractionError('PDF text extraction is unavailable; install the backend dependencies.') from error
        except ExtractionError:
            raise
        except Exception:
            # Keep support for tiny, uncompressed PDFs used by simple local fixtures.
            matches = re.findall(r'\((.*?)\)\s*Tj', raw, flags=re.DOTALL)
            extracted = '\n'.join(matches)
        if not extracted.strip():
            matches = re.findall(r'\((.*?)\)\s*Tj', raw, flags=re.DOTALL)
            extracted = '\n'.join(matches)
        if not extracted.strip():
            raise ExtractionError('No readable text was found in the PDF.')
        return extracted[:100000]
