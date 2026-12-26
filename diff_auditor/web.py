from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import secrets
from threading import RLock
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .core import apply_edit, audit, checked_path, digest, git, read_text


class Decision(BaseModel):
    replacement: str = Field(max_length=100_000)


def create_app(root: Path, scopes: list[str], base: str | None = None, staged: bool = False) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    token = secrets.token_urlsafe(32)
    findings = {f.id: f for f in audit(root, scopes, base, staged)}
    rejected: set[str] = set()
    lock = RLock()
    template = Path(__file__).with_name('index.html').read_text(encoding='utf-8')

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        if request.url.hostname not in {'localhost', '127.0.0.1', '::1'}:
            return JSONResponse({'detail': 'Niedozwolony host'}, status_code=403)
        if request.method != 'GET':
            origin = request.headers.get('origin')
            if origin and urlsplit(origin).netloc != request.headers.get('host'):
                return JSONResponse({'detail': 'Niedozwolone źródło'}, status_code=403)
            if not secrets.compare_digest(request.headers.get('x-auditor-token', ''), token):
                return JSONResponse({'detail': 'Brak zgody sesji'}, status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        return response

    def refresh():
        fresh = audit(root, scopes, base, staged)
        findings.clear()
        findings.update((f.id, f) for f in fresh)

    @app.get('/', response_class=HTMLResponse)
    def index():
        return template.replace('__SESSION_TOKEN__', token)

    @app.get('/api/findings')
    def list_findings():
        with lock:
            return [asdict(f) for f in findings.values() if f.id not in rejected]

    @app.get('/api/findings/{finding_id}/file')
    def file_view(finding_id: str):
        with lock:
            finding = findings.get(finding_id)
            if finding is None or finding_id in rejected:
                raise HTTPException(404, 'Nie znaleziono propozycji')
            try:
                path = checked_path(root, Path(finding.path))
                loaded = read_text(path)
                if loaded is None or digest(loaded[0]) != finding.digest:
                    raise ValueError('Plik zmienił się. Odśwież audyt.')
                content = git(root, 'show', ':' + finding.path).decode('utf-8') if staged else loaded[1]
                lines = content.splitlines()
                if len(lines) < finding.line or lines[finding.line - 1] != finding.original:
                    raise ValueError('Wersja zmieniła się. Odśwież audyt.')
            except (ValueError, OSError) as exc:
                raise HTTPException(409, str(exc)) from exc
            return {'lines': lines}

    @app.post('/api/refresh')
    def refresh_findings():
        with lock:
            refresh()
            rejected.clear()
        return {'ok': True}

    @app.post('/api/findings/{finding_id}/reject')
    def reject(finding_id: str):
        with lock:
            if finding_id not in findings:
                raise HTTPException(404, 'Nie znaleziono propozycji')
            rejected.add(finding_id)
        return {'ok': True}

    @app.post('/api/findings/{finding_id}/approve')
    def approve(finding_id: str, decision: Decision):
        with lock:
            finding = findings.get(finding_id)
            if finding is None or finding_id in rejected:
                raise HTTPException(404, 'Nie znaleziono aktywnej propozycji')
            try:
                apply_edit(root, finding, decision.replacement)
            except (ValueError, OSError) as exc:
                raise HTTPException(409, str(exc)) from exc
            # A saved change invalidates all proposals for that file.
            refresh()
        return {'ok': True}

    return app
