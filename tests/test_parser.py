import io
import subprocess
import tempfile

import pytest
from fastapi.testclient import TestClient
from reportlab.platypus import SimpleDocTemplate, Table

import main

SECRET = "synthetic-only-" + "x" * 32
HEADERS = {"authorization": "Bearer " + SECRET, "content-type": "application/pdf"}


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv("PDF_PARSER_SHARED_SECRET", SECRET)


@pytest.fixture
def synthetic_pdf():
    stream = io.BytesIO()
    SimpleDocTemplate(stream).build([Table([
        ["Synthetic marker", "7.2", "units", "5-9"],
        ["Nonfinite", "NaN", "units", "1-2"],
    ], style=[("GRID", (0, 0), (-1, -1), 1, "black")])])
    return stream.getvalue()


def test_valid_pdf_no_filename_or_temp_file(synthetic_pdf, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with TestClient(main.app) as client:
        response = client.post("/parse-pdf", headers=HEADERS, content=synthetic_pdf)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["tests"] == [{"name": "Synthetic marker", "value": "7.2", "unit": "units", "reference_range": "5-9"}]
    assert data["metadata"]["pages"] == 1
    assert "filename" not in data["metadata"]
    assert response.headers["cache-control"] == "no-store"
    assert list(tmp_path.iterdir()) == []


def test_auth_and_missing_secret(synthetic_pdf, monkeypatch):
    with TestClient(main.app) as client:
        assert client.post("/parse-pdf", content=synthetic_pdf).status_code == 401
        assert client.post("/parse-pdf", headers={**HEADERS, "authorization": "Bearer incorrect"}, content=synthetic_pdf).status_code == 401
        monkeypatch.delenv("PDF_PARSER_SHARED_SECRET")
        assert client.post("/parse-pdf", headers=HEADERS, content=synthetic_pdf).status_code == 503


def test_input_bounds_and_generic_errors(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 100)
    with TestClient(main.app) as client:
        assert client.post("/parse-pdf", headers=HEADERS, content=b"x"*101).status_code == 413
        assert client.post("/parse-pdf", headers=HEADERS, content=iter([b"%PDF-", b"x"*96])).status_code == 413
        assert client.post("/parse-pdf", headers=HEADERS, content=b"not pdf").status_code == 422
        assert client.post("/parse-pdf", headers={**HEADERS, "content-type": "text/plain"}, content=b"%PDF-").status_code == 415
        response = client.post("/parse-pdf", headers=HEADERS, content=b"%PDF-invalid-synthetic")
        assert response.status_code == 422
        assert "invalid-synthetic" not in response.text


def test_timeout_and_no_cors(monkeypatch, synthetic_pdf):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="synthetic", timeout=1)
    monkeypatch.setattr(main.subprocess, "run", timeout)
    with TestClient(main.app) as client:
        response = client.post("/parse-pdf", headers=HEADERS, content=synthetic_pdf)
        assert response.status_code == 504
        preflight = client.options("/parse-pdf", headers={"origin": "https://untrusted.invalid", "access-control-request-method": "POST"})
        assert "access-control-allow-origin" not in preflight.headers


def test_page_limit(monkeypatch):
    from reportlab.pdfgen import canvas
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    for i in range(51):
        pdf.drawString(40, 40, "Synthetic page")
        pdf.showPage()
    pdf.save()
    with TestClient(main.app) as client:
        result = client.post("/parse-pdf", headers=HEADERS, content=buffer.getvalue())
    assert result.status_code == 422
    assert "Synthetic page" not in result.text
