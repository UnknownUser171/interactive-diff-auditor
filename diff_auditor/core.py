"""Scoped, read-only scanning and explicit, optimistic-concurrency edits."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass

EXCLUDED = {'.git', 'node_modules', '.venv'}
BINARY_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.pdf', '.zip', '.gz', '.tar', '.7z', '.exe', '.dll', '.so', '.dylib', '.pyc', '.class', '.woff', '.woff2', '.ttf', '.mp3', '.mp4', '.wav', '.sqlite', '.db'}
MAX_BYTES = 1_048_576
RULES = (
    ('HIGH', 'Możliwy sekret lub klucz API', re.compile(r'''\b(api_key|secret|token|password)\s*=\s*['"][^'"\r\n]{6,}['"]''', re.I), 'Przenieś wartość do bezpiecznej konfiguracji i obróć ujawniony sekret.'),
    ('MEDIUM', 'Instrukcja debugowania', re.compile(r'\b(?:print\(|console\.log\()'), 'Usuń zbędny debug lub użyj odpowiedniego loggera. Sprawdź skutki uboczne argumentów.'),
    ('LOW', 'Niedokończone TODO / FIXME', re.compile(r'\b(?:TODO|FIXME)\b'), 'Uzupełnij zadanie lub opisz je w systemie zgłoszeń.'),
    ('MEDIUM', 'Ogólny except bez typu', re.compile(r'^\s*except\s*:'), 'Rozważ obsługę konkretnych wyjątków. Zmiana może wpłynąć na zachowanie programu.'),
)


@dataclass(frozen=True)
class Finding:
    id: str
    path: str
    line: int
    severity: str
    message: str
    advice: str
    original: str
    replacement: str
    digest: str
    editable: bool


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked_path(root: Path, path: Path) -> Path:
    """Reject paths outside root, excluded components and symlinks/junctions."""
    root = root.resolve()
    candidate = Path(os.path.abspath(root / path))
    try:
        parts = candidate.relative_to(root).parts
    except ValueError as exc:
        raise ValueError('Ścieżka poza katalogiem roboczym') from exc
    if any(p.lower() in EXCLUDED for p in parts):
        raise ValueError('Wykluczona ścieżka')
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, 'is_junction') and current.is_junction()):
            raise ValueError('Dowiązania są pomijane')
    if candidate.resolve() != candidate:
        raise ValueError('Dowiązania są pomijane')
    return candidate


def scoped_files(root: Path, scopes: list[str]):
    seen = set()
    def visit(path: Path):
        try:
            path = checked_path(root, path)
            if path.is_dir():
                for child in sorted(path.iterdir()):
                    yield from visit(child)
            elif path.is_file() and path not in seen:
                seen.add(path)
                yield path
        except (OSError, ValueError):
            return
    for scope in scopes:
        path = checked_path(root, Path(scope))
        if not path.exists():
            raise ValueError(f'Nie istnieje: {scope}')
        yield from visit(path)


def read_text(path: Path) -> tuple[bytes, str] | None:
    try:
        if path.suffix.lower() in BINARY_SUFFIXES:
            return None
        if path.stat().st_size > MAX_BYTES:
            return None
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or b'\0' in data:
            return None
        text = data.decode('utf-8')
        if any(ord(c) < 32 and c not in '\t\r\n\f' for c in text):
            return None
        return data, text
    except (OSError, UnicodeDecodeError):
        return None


def git(root: Path, *args: str) -> bytes:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')
    result = subprocess.run(['git', '--no-pager', '--literal-pathspecs', '-c', 'core.fsmonitor=false', *args], cwd=root, env=env, capture_output=True)
    if result.returncode:
        raise ValueError('Git: ' + result.stderr.decode('utf-8', 'replace').strip())
    return result.stdout


def diff_revision(root: Path, base: str | None, staged: bool) -> list[str] | None:
    if base and staged:
        raise ValueError('Wybierz --base albo --staged')
    if not base and not staged:
        return None
    top = Path(git(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve()
    if top != root.resolve():
        raise ValueError('Tryb Git wymaga uruchomienia z katalogu głównego repozytorium')
    if staged:
        return ['--cached']
    commit = git(root, 'rev-parse', '--verify', '--end-of-options', f'{base}^{{commit}}').decode().strip()
    merge_base = git(root, 'merge-base', commit, 'HEAD').decode().strip()
    return [merge_base]


def added_lines(root: Path, rel: str, revision: list[str]) -> set[int]:
    patch = git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--unified=0', *revision, '--', rel)
    result = set()
    number = None
    for line in patch.splitlines():
        match = re.match(rb'^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@', line)
        if match:
            number = int(match.group(1))
        elif number is not None:
            if line.startswith(b'+'):
                result.add(number)
                number += 1
            elif line.startswith(b' '):
                number += 1
            elif not line.startswith((b'-', b'\\')):
                number = None
    return result


def propose(line: str, message: str) -> str:
    if message == 'Ogólny except bez typu':
        return re.sub(r'^(\s*)except\s*:', r'\1except Exception:', line, count=1)
    if message == 'Instrukcja debugowania' and re.fullmatch(r'\s*(?:print|console\.log)\([^()]*\)\s*;?\s*(?:#.*)?', line):
        return ''
    return line


def audit(root: Path, scopes: list[str], base: str | None = None, staged: bool = False) -> list[Finding]:
    root = root.resolve()
    revision = diff_revision(root, base, staged)
    changed = None
    if revision is not None:
        allowed = [checked_path(root, Path(s)).relative_to(root).as_posix() for s in scopes]
        names = git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--name-only', '-z', *revision, '--', *allowed)
        changed = {os.fsdecode(name) for name in names.split(b'\0') if name}
    findings = []
    for path in scoped_files(root, scopes):
        rel = path.relative_to(root).as_posix()
        if changed is not None and rel not in changed:
            continue
        current = read_text(path)
        if current is None:
            continue
        selected = added_lines(root, rel, revision) if revision is not None else None
        if selected is not None and not selected:
            continue
        data, content = current
        editable = True
        if staged:
            snapshot = git(root, 'show', ':' + rel)
            if len(snapshot) > MAX_BYTES or b'\0' in snapshot:
                continue
            try:
                content = snapshot.decode('utf-8')
            except UnicodeDecodeError:
                continue
            editable = snapshot == data
        checksum = digest(data)
        for n, line in enumerate(content.splitlines(), 1):
            if selected is not None and n not in selected:
                continue
            for severity, message, pattern, advice in RULES:
                if pattern.search(line):
                    key = digest(f'{rel}\0{n}\0{message}\0{checksum}'.encode())[:24]
                    findings.append(Finding(key, rel, n, severity, message, advice, line, propose(line, message), checksum, editable))
    return findings


def apply_edit(root: Path, finding: Finding, replacement: str) -> None:
    """Called only after explicit approval. Replace one line if file is unchanged."""
    if not finding.editable:
        raise ValueError('Wersja staged różni się od pliku roboczego')
    if '\n' in replacement or '\r' in replacement or '\0' in replacement:
        raise ValueError('Propozycja musi zawierać jedną linię')
    path = checked_path(root, Path(finding.path))
    loaded = read_text(path)
    if loaded is None or digest(loaded[0]) != finding.digest:
        raise ValueError('Plik zmienił się. Odśwież audyt przed zatwierdzeniem.')
    data, content = loaded
    lines = content.splitlines(keepends=True)
    index = finding.line - 1
    if index >= len(lines) or lines[index].rstrip('\r\n') != finding.original:
        raise ValueError('Linia zmieniła się. Odśwież audyt.')
    if replacement == finding.original:
        raise ValueError('Brak zmiany do zatwierdzenia')
    ending = lines[index][len(finding.original):]
    lines[index] = replacement + ending if replacement else ''
    updated = ''.join(lines).encode('utf-8')
    mode = stat.S_IMODE(path.stat().st_mode)
    # Temporary file is created only after approval and validation.
    fd, temp = tempfile.mkstemp(prefix='.diff-auditor-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        checked_path(root, Path(finding.path))
        latest = read_text(path)
        if latest is None or digest(latest[0]) != finding.digest:
            raise ValueError('Plik zmienił się podczas zapisu')
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
