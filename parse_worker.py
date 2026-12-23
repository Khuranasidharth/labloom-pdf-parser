"""Bounded isolated PDF extraction worker. No network, temp files, or PHI logs."""
import io
import json
import math
import re
import sys

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 50
MAX_TESTS = 1000
MAX_FIELD = 256


def limit_resources():
    try:
        import resource
    except ImportError:
        return  # wall-clock timeout remains enforced on non-POSIX dev machines
    if hasattr(resource, "RLIMIT_AS") and sys.platform.startswith("linux"):
        ceiling = 320 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))


def extract(contents):
    import pdfplumber

    extracted = []
    with pdfplumber.open(io.BytesIO(contents)) as pdf:
        pages = len(pdf.pages)
        if not 1 <= pages <= MAX_PAGES:
            raise ValueError("unsupported page count")
        for page in pdf.pages:
            try:
                for table in page.extract_tables():
                    for row in table:
                        if not row or len(row) < 2:
                            continue
                        cells = [(cell or "").strip() for cell in row[:4]]
                        if any(len(cell) > MAX_FIELD for cell in cells):
                            continue
                        name, value, unit, ref = (cells + [""] * 4)[:4]
                        try:
                            number = float(value)
                        except ValueError:
                            continue
                        if not name or not math.isfinite(number) or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', value):
                            continue
                        extracted.append({
                            "name": name, "value": value,
                            "unit": unit or None, "reference_range": ref or None,
                        })
                        if len(extracted) > MAX_TESTS:
                            raise ValueError("too many results")
            finally:
                page.close()
    return {
        "report_type": "Parsed via tables", "tests": extracted, "summary": "",
        "metadata": {"pages": pages, "extraction_quality": "good" if len(extracted) > 2 else "poor"},
    }


if __name__ == "__main__":
    try:
        limit_resources()
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
            raise ValueError("invalid PDF")
        print(json.dumps(extract(data), ensure_ascii=True, allow_nan=False))
    except Exception:
        # No exception text or trace is printed; it may contain report contents.
        sys.exit(1)
