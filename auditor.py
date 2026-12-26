"""Run with Python 3.10+ from the repository root."""
import sys

# Auditing must not create __pycache__ files in the scanned workspace.
sys.dont_write_bytecode = True
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from diff_auditor.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
