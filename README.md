# Labloom PDF parser

Private server-to-server endpoint: POST /parse-pdf with raw application/pdf bytes and Authorization: Bearer <shared secret>. No CORS headers, public API docs, filename metadata, or direct browser access. Configure PDF_PARSER_SHARED_SECRET in the parser and in the Labloom Supabase Edge Function using the same unique, random 32+ character secret (never commit it, never expose to Vite). Missing configuration fails closed.

Limits: 10 MiB input, 50 pages, 1,000 finite numeric results, one active request per instance, 15s receive timeout and 35s isolated parser timeout. PDF bytes exist in memory only. Worker process has CPU and Linux address-space limits and no inherited credentials. HTTP failures contain generic fixed messages, not parser exceptions or report content.

Run tests: install requirements-dev.txt, then run python -m pytest -q. Do not use real reports. Coordinate rollout: configure the secret and authenticated Edge Function first; deploy the authenticated parser and frontend together, and verify only synthetic uploads before enabling the flow. Never reuse a production secret in staging.
