"""Private authenticated PDF parser. Accepts raw PDF bytes, never filenames."""
import asyncio
import hmac
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

MAX_BYTES = 10 * 1024 * 1024
READ_TIMEOUT_SECONDS = 15
PARSE_TIMEOUT_SECONDS = 35
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
# Keep memory and CPU bounded even on a small free-tier instance.
slots = asyncio.Semaphore(1)
WORKER = Path(__file__).with_name("parse_worker.py")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    return {"status": "ok"}


async def read_pdf(request: Request) -> bytes:
    content_type = request.headers.get("content-type", "").split(";")[0].lower()
    if content_type != "application/pdf":
        raise HTTPException(415, "Only PDF files are supported.")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError:
            raise HTTPException(400, "Invalid content length.")
        if length <= 0 or length > MAX_BYTES:
            raise HTTPException(413, "PDF exceeds the allowed size.")

    data = bytearray()
    try:
        async with asyncio.timeout(READ_TIMEOUT_SECONDS):
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_BYTES:
                    raise HTTPException(413, "PDF exceeds the allowed size.")
                data.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "PDF upload timed out.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Invalid PDF content.")
    return bytes(data)


def run_parser(contents: bytes) -> dict:
    # The child reads bytes from stdin; no temporary medical file exists.
    # A killed worker cannot continue consuming resources after a timeout.
    try:
        outcome = subprocess.run(
            [sys.executable, str(WORKER)],
            input=contents,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=PARSE_TIMEOUT_SECONDS,
            check=False,
            # Never inherit service credentials into the untrusted PDF parser.
            env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "PDF processing timed out.")
    if outcome.returncode != 0 or len(outcome.stdout) > MAX_OUTPUT_BYTES:
        raise HTTPException(422, "The PDF could not be read or is too complex.")
    try:
        result = json.loads(outcome.stdout)
    except (ValueError, UnicodeError):
        raise HTTPException(422, "The PDF could not be read.")
    return result


@app.post("/parse-pdf")
async def parse_pdf(request: Request):
    secret = os.environ.get("PDF_PARSER_SHARED_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Parser unavailable.")
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied.encode(), ("Bearer " + secret).encode()):
        raise HTTPException(401, "Unauthorized.")
    if slots.locked():
        raise HTTPException(429, "Parser busy. Please retry shortly.")
    async with slots:
        contents = await read_pdf(request)
        result = await run_in_threadpool(run_parser, contents)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})
