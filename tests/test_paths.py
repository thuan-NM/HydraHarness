"""NFR-001, SDD §3: path grammar, roles and on-disk checks."""
import os
import subprocess
import unittest

from lardva_helpers import Base, V1, engine


class GrammarTests(unittest.TestCase):
    def test_grammar(self):
        ok = ['AGENTS.md', '.agents/skills/x/SKILL.md', '.codex/agents/r.toml', 'a_b/c-d.e']
        bad = ['', '../x', 'a/../b', 'a/./b', '/abs', 'C:/x', '//server/x', 'a//b', '.git/x', 'a/.GIT/b',
               'NUL', 'nul.txt', 'COM1.md', 'a/LPT9', 'dot.', 'a\\b', '-x', '.']
        for p in ok:
            self.assertTrue(engine.check_path(p), p)
        for p in bad:
            self.assertFalse(engine.check_path(p), p)

    @unittest.skipUnless(os.name == 'nt', 'Windows path length rule')
    def test_windows_length_bound(self):
        self.assertFalse(engine.check_path('a' * 200, 'C:\\' + 'r' * 60))
        self.assertTrue(engine.check_path('a' * 20, 'C:\\r'))

    def test_roles(self):
        self.assertEqual(engine.role('.agents/PROJECT.md'), 'project-profile')
        self.assertEqual(engine.role('CLAUDE.md'), 'root-instructions')
        for p in ('.agents/lardva.json', '.agents/context/x', '.agent-runs/x', 'src/main.py', '.gitignore'):
            self.assertEqual(engine.role(p), 'forbidden', p)
        self.assertFalse(engine.category_allowed('.agents/PROJECT.md', 'managed'))
        self.assertTrue(engine.category_allowed('.claude/a', 'external'))


class DiskTests(Base):
    def test_absent_and_regular(self):
        self.assertIsNone(engine.disk_check(str(self.root), 'a/b/c.md'))
        self.write('a/b/c.md', b'x')
        self.assertIsNone(engine.disk_check(str(self.root), 'a/b/c.md'))

    def test_parent_not_directory_and_target_dir(self):
        self.write('a', b'x')
        self.assertEqual(engine.disk_check(str(self.root), 'a/b.md'), 'parent is not a directory')
        (self.root / 'd.md').mkdir()
        self.assertEqual(engine.disk_check(str(self.root), 'd.md'), 'not a regular file')

    def test_case_alias(self):
        self.write('agents.md', b'x')
        alias = (self.root / 'AGENTS.md').exists()
        r = engine.disk_check(str(self.root), 'AGENTS.md')
        self.assertEqual(r, 'case alias of an existing name' if alias else None)

    def test_symlink_is_blocker(self):
        (self.tmp / 'outside').mkdir()
        try:
            os.symlink(self.tmp / 'outside', self.root / '.agents', target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f'symlinks unavailable: {e}')
        self.assertEqual(engine.disk_check(str(self.root), '.agents/x.md'), 'link or junction')

    @unittest.skipUnless(os.name == 'nt', 'junctions are Windows-only')
    def test_junction_is_blocker(self):
        (self.tmp / 'outside').mkdir()
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(self.root / '.claude'), str(self.tmp / 'outside')],
                       check=True, capture_output=True)
        self.assertEqual(engine.disk_check(str(self.root), '.claude/x.md'), 'link or junction')

    def test_runtime_link_blocks_mutation(self):
        (self.tmp / 'outside').mkdir()
        try:
            if os.name == 'nt':
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(self.root / '.agent-runs'), str(self.tmp / 'outside')],
                               check=True, capture_output=True)
            else:
                os.symlink(self.tmp / 'outside', self.root / '.agent-runs', target_is_directory=True)
        except (OSError, subprocess.CalledProcessError) as e:
            self.skipTest(f'links unavailable: {e}')
        code, err, _ = self.run_cmd(self.ctx(V1), 'init')
        self.assertEqual((code, err), (1, 'blocked'))
        self.assertEqual(list((self.tmp / 'outside').iterdir()), [])
        self.assertFalse((self.root / '.agents').exists())

    def test_state_dir_inside_project_refused(self):
        ctx = engine.Ctx(self.root, payload=V1, history={'schema': 1, 'snapshots': {}},
                         state_dir=str(self.root / 'state'))
        with self.assertRaises(engine.LardvaError) as cm:
            ctx.check_state_dir()
        self.assertEqual(cm.exception.exit_code, 2)

    def test_state_dir_link_into_project_refused(self):
        (self.root / 'st').mkdir()
        link = self.tmp / 'statelink'
        try:
            if os.name == 'nt':
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(self.root / 'st')], check=True, capture_output=True)
            else:
                os.symlink(self.root / 'st', link, target_is_directory=True)
        except (OSError, subprocess.CalledProcessError) as e:
            self.skipTest(f'links unavailable: {e}')
        env = dict(self.env, LARDVA_STATE_DIR=str(link))
        out = self.lardva('status', env=env)
        self.assertEqual((out['exit_code'], out['error']['code']), (2, 'usage'))


if __name__ == '__main__':
    unittest.main()
