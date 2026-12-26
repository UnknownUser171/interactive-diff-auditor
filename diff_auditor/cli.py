from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .core import audit


def main() -> int:
    parser = argparse.ArgumentParser(description='Interactive Diff Auditor — audyt wybranego zakresu')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('scan', 'serve'):
        command = commands.add_parser(name, help='Audyt w terminalu' if name == 'scan' else 'Lokalny interfejs FastAPI')
        command.add_argument('paths', nargs='+', help='Dozwolone pliki lub katalogi względem bieżącego katalogu')
        mode = command.add_mutually_exclusive_group()
        mode.add_argument('--base', help='Porównaj śledzone pliki robocze z punktem wspólnym gałęzi i HEAD')
        mode.add_argument('--staged', action='store_true', help='Sprawdź dodane linie w indeksie Git')
        if name == 'scan':
            command.add_argument('--json', action='store_true', help='Raport JSON bez treści kodu')
        else:
            command.add_argument('--port', type=int, default=8765)
            command.add_argument('--open', action='store_true', help='Otwórz przeglądarkę')
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        findings = audit(root, args.paths, args.base, args.staged)
        if args.command == 'scan':
            if args.json:
                print(json.dumps([{'path': f.path, 'line': f.line, 'severity': f.severity, 'message': f.message, 'advice': f.advice} for f in findings], ensure_ascii=True, indent=2))
            else:
                for f in findings:
                    print(f'[{f.severity}] {f.path}:{f.line} — {f.message}\n  {f.advice}')
                print(f'Znaleziono: {len(findings)}')
            return 1 if any(f.severity == 'HIGH' for f in findings) else 0
        if not 1 <= args.port <= 65535:
            parser.error('Port musi należeć do zakresu 1–65535')
        import uvicorn
        from .web import create_app
        app = create_app(root, args.paths, args.base, args.staged)
        url = f'http://127.0.0.1:{args.port}'
        print(f'Interfejs lokalny: {url}', flush=True)
        if args.open:
            import threading
            import webbrowser
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print(f'Błąd: {exc}', file=sys.stderr)
        return 2
