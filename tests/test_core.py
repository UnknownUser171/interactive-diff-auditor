from pathlib import Path
import subprocess
import tempfile
import unittest

from diff_auditor.core import apply_edit, audit, checked_path


class AuditorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def test_scope_exclusions_binary_and_read_only(self):
        self.write('src/a.py', 'print("hello")\n# TODO later\n')
        for folder in ('.git', 'node_modules', '.venv'):
            self.write(f'src/{folder}/x.py', 'print("ignored")\n')
        self.write('src/image.bin', b'print(\x00')
        self.write('src/doc.pdf', 'print("ignored")')
        self.write('outside.py', 'print("outside")')
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        findings = audit(self.root, ['src'])
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual([(f.path, f.line) for f in findings], [('src/a.py', 1), ('src/a.py', 2)])

    def test_approval_preserves_newlines_and_rejects_stale_file(self):
        path = self.write('a.py', b'try:\r\n    pass\r\nexcept:\r\n    pass\r\n')
        finding = audit(self.root, ['a.py'])[0]
        self.assertEqual(finding.replacement, 'except Exception:')
        apply_edit(self.root, finding, finding.replacement)
        self.assertEqual(path.read_bytes(), b'try:\r\n    pass\r\nexcept Exception:\r\n    pass\r\n')
        with self.assertRaises(ValueError):
            apply_edit(self.root, finding, 'except ValueError:')

    def test_no_automatic_edit_for_secret_or_todo(self):
        self.write('a.py', 'pass' + 'word = "abcdefghi"\n# TODO finish\n')
        for finding in audit(self.root, ['a.py']):
            self.assertEqual(finding.original, finding.replacement)
            with self.assertRaises(ValueError):
                apply_edit(self.root, finding, finding.replacement)

    def test_path_escape_and_exclusion(self):
        for path in ('../outside', '.git/config', 'node_modules/x'):
            with self.assertRaises(ValueError):
                checked_path(self.root, Path(path))

    def test_symlink_skipped(self):
        target = self.write('real.py', 'print("x")')
        try:
            (self.root / 'link.py').symlink_to(target)
        except OSError:
            self.skipTest('Brak uprawnień do dowiązań')
        with self.assertRaises(ValueError):
            checked_path(self.root, Path('link.py'))
        self.assertEqual(len(audit(self.root, ['.'])), 1)

    def test_git_staged_only_added_lines(self):
        def git(*args):
            return subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)
        git('init', '-q')
        path = self.write('a.py', 'print("staged")\n')
        git('add', 'a.py')
        path.write_text('print("working")\n# TODO\n', encoding='utf-8')
        findings = audit(self.root, ['.'], staged=True)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].original, 'print("staged")')
        self.assertFalse(findings[0].editable)
        with self.assertRaises(ValueError):
            apply_edit(self.root, findings[0], '')

    def test_base_compares_worktree(self):
        def git(*args):
            return subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)
        git('init', '-q')
        git('config', 'user.email', 'test@example.invalid')
        git('config', 'user.name', 'Test')
        path = self.write('a.py', 'print("old")\n')
        git('add', 'a.py')
        git('commit', '-qm', 'initial')
        path.write_text('print("old")\n# TODO new\n', encoding='utf-8')
        findings = audit(self.root, ['a.py'], base='HEAD')
        self.assertEqual([(f.line, f.severity) for f in findings], [(2, 'LOW')])


if __name__ == '__main__':
    unittest.main()
