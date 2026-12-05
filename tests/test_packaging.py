"""FR-001, FR-011, D-D: stdlib-only runtime, payload shape, history, install.py unchanged."""
import ast
import json
import shutil
import subprocess
import sys
import unittest

from lardva_helpers import KIT, SRC, engine
from lardva import __version__

PAYLOAD = KIT / 'payload'
PRE_PHASE3_INSTALL_PY_REV = 'df18a71'  # PR #4 merge; install.py unchanged since


def payload_paths():
    return sorted(p.relative_to(PAYLOAD).as_posix() for p in PAYLOAD.rglob('*') if p.is_file())


class PackagingTests(unittest.TestCase):
    def test_runtime_imports_only_stdlib(self):
        allowed = set(sys.stdlib_module_names) | {'lardva'}
        for f in (SRC / 'lardva').glob('*.py'):
            for node in ast.walk(ast.parse(f.read_text(encoding='utf-8'))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
                for n in names:
                    self.assertIn(n.split('.')[0], allowed, f'{f.name}: {n}')

    def test_payload_paths_grammar_roles_and_no_casefold_collisions(self):
        paths = payload_paths()
        self.assertEqual(len({p.casefold() for p in paths}), len(paths))
        for p in paths:
            self.assertTrue(engine.check_path(p), p)
            self.assertNotIn('__pycache__', p)
            self.assertTrue(engine.ownership_role(p) or p == engine.PROFILE, p)

    def test_payload_is_lf_utf8_text(self):
        for p in PAYLOAD.rglob('*'):
            if p.is_file():
                data = p.read_bytes()
                data.decode('utf-8')
                self.assertNotIn(b'\r', data, p)

    def test_21_skills_and_shims(self):
        skills = sorted(p.parent.name for p in (PAYLOAD / '.agents/skills').glob('*/SKILL.md'))
        shims = sorted(p.parent.name for p in (PAYLOAD / '.claude/skills').glob('*/SKILL.md'))
        self.assertEqual(len(skills), 21)
        self.assertEqual(skills, shims)

    def test_history_has_legacy_snapshots(self):
        hist = json.loads((SRC / 'lardva/history.json').read_text())
        self.assertTrue({'legacy-v1.0', 'legacy-ec78356', 'legacy-df18a71'} <= set(hist['snapshots']))
        self.assertEqual(len(hist['snapshots']['legacy-v1.0']), 58)

    def test_release_snapshot_matches_payload_when_present(self):
        # The release commit adds the snapshot for __version__ (RELEASE-CHECKLIST); once present it must
        # equal payload/, the same contract as `scripts/gen_history.py --check`.
        snap = json.loads((SRC / 'lardva/history.json').read_text())['snapshots'].get(__version__)
        if snap is None:
            self.skipTest(f'no {__version__} snapshot before the release commit')
        self.assertEqual(snap, {p: engine.text_hash((PAYLOAD / p).read_bytes()) for p in payload_paths()})

    def test_version_command(self):
        r = subprocess.run([sys.executable, '-B', '-m', 'lardva', '--version'], capture_output=True, text=True,
                           env={'PYTHONPATH': str(SRC), 'SYSTEMROOT': __import__('os').environ.get('SYSTEMROOT', '')})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, f'lardva {__version__}'))

    @unittest.skipUnless(shutil.which('git') and (KIT / '.git').exists(), 'needs a git checkout')
    def test_install_py_byte_identical_to_pre_phase3(self):
        for name in ('install.py', 'tests/test_install.py'):
            r = subprocess.run(['git', 'show', f'{PRE_PHASE3_INSTALL_PY_REV}:{name}'], cwd=KIT, capture_output=True)
            if r.returncode:
                self.skipTest(f'revision {PRE_PHASE3_INSTALL_PY_REV} unavailable')
            # compare the committed blob with the working file, ignoring checkout line-ending conversion only
            self.assertEqual(r.stdout.replace(b'\r\n', b'\n'), (KIT / name).read_bytes().replace(b'\r\n', b'\n'), name)


if __name__ == '__main__':
    unittest.main()
