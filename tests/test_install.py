"""Installer compatibility tests. Run from the kit root:
python -B -m unittest discover -s tests -v
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
PAYLOAD = KIT / 'payload'


def install(target, *flags):
    return subprocess.run([sys.executable, '-B', str(KIT / 'install.py'), str(target), *flags],
                          capture_output=True, text=True)


def payload_files():
    return sorted(p.relative_to(PAYLOAD) for p in PAYLOAD.rglob('*') if p.is_file() and '__pycache__' not in p.parts)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / 'project'

    def test_payload_ships_21_skills_and_no_generated_context(self):
        skills = sorted(p.parent.name for p in (PAYLOAD / '.agents/skills').glob('*/SKILL.md'))
        shims = sorted(p.parent.name for p in (PAYLOAD / '.claude/skills').glob('*/SKILL.md'))
        self.assertEqual(len(skills), 21)
        self.assertEqual(skills, shims)
        self.assertFalse((PAYLOAD / '.agents/context').exists())
        self.assertFalse((PAYLOAD / '.agent-runs').exists())

    def test_dry_run_writes_nothing(self):
        r = install(self.target)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.target.exists())

    def test_fresh_install_and_idempotent_rerun(self):
        files = payload_files()
        r = install(self.target, '--apply')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'{len(files)} new files; 0 identical', r.stdout)
        for rel in files:
            self.assertEqual((self.target / rel).read_bytes(), (PAYLOAD / rel).read_bytes(), rel)
        r = install(self.target, '--apply')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'0 new files; {len(files)} identical', r.stdout)
        self.assertEqual((self.target / '.gitignore').read_text(encoding='utf-8').splitlines().count('/.agent-runs/'), 1)

    def test_existing_user_context_preserved(self):
        ctx = self.target / '.agents/context'
        ctx.mkdir(parents=True)
        (ctx / 'architecture.md').write_text('user architecture\n', encoding='utf-8')
        (ctx / 'manifest.json').write_text('{"user": 1}\n', encoding='utf-8')
        r = install(self.target, '--apply')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((ctx / 'architecture.md').read_text(encoding='utf-8'), 'user architecture\n')
        self.assertEqual((ctx / 'manifest.json').read_text(encoding='utf-8'), '{"user": 1}\n')

    def test_conflicting_user_file_blocks_install_without_writes(self):
        self.target.mkdir()
        (self.target / 'AGENTS.md').write_text('my rules\n', encoding='utf-8')
        r = install(self.target, '--apply')
        self.assertEqual(r.returncode, 1)
        self.assertIn('AGENTS.md', r.stderr)
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), ['AGENTS.md'])
        self.assertEqual((self.target / 'AGENTS.md').read_text(encoding='utf-8'), 'my rules\n')

    def test_installed_tests_pass_in_target(self):
        self.assertEqual(install(self.target, '--apply').returncode, 0)
        r = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', '.agents/scripts', '-p', 'test_context.py'],
                           cwd=self.target, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])


class BrandingTests(unittest.TestCase):
    LEGACY = re.compile(r'hydra[\s_-]*harness', re.I)

    def test_installed_copy_has_no_legacy_branding(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'project'
            r = install(target, '--apply')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('Lardva', r.stdout)
            hits = [str(p) for p in target.rglob('*') if p.is_file()
                    and self.LEGACY.search(p.read_text(encoding='utf-8', errors='replace'))]
            self.assertEqual(hits, [])
            self.assertIn('Lardva', (target / 'AGENTS.md').read_text(encoding='utf-8').splitlines()[0])

    def test_legacy_name_only_in_historical_records(self):
        # CHANGELOG.md (history) and README.md (pre-rename clone URL) may name it intentionally.
        for p in [KIT / 'install.py', KIT / 'CONTRIBUTING.md', KIT / 'SECURITY.md', *KIT.glob('.github/**/*.*')]:
            self.assertNotRegex(p.read_text(encoding='utf-8'), self.LEGACY, p)

    def test_readme_brand_story_is_exact(self):
        readme = (KIT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('## The story behind Lardva\n\nLardva is a blend of *Lard* and *Larva*, inspired by two '
                      'affectionate nicknames. A little piece of our story, built into something bigger.\n', readme)


if __name__ == '__main__':
    unittest.main()
