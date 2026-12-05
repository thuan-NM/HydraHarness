"""FR-010: local ownership confirmation, project-bound code, state outside the project."""
import shutil
import unittest

from lardva_helpers import Base, V1, V2, engine, th


class ConfirmTests(Base):
    def clone(self):
        """Copy the installed project to a second checkout with no local state for it."""
        other = self.tmp / 'clone'
        shutil.copytree(self.root, other, ignore=shutil.ignore_patterns('.agent-runs'))
        return other

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)

    def test_clone_needs_confirmation_for_destructive_actions(self):  # AC-010a/b
        other = self.clone()
        ctx = self.ctx(V2, version='1.1.0', root=other)
        before = sorted(p.relative_to(other).as_posix() for p in other.rglob('*'))
        code, err, res = self.run_cmd(ctx, 'update')
        self.assertEqual((code, err), (1, 'confirmation_required'))
        self.assertTrue(any(a['action'] == 'replace' for a in res['actions']))
        self.assertEqual(sorted(p.relative_to(other).as_posix() for p in other.rglob('*')), before)
        code_str = res['confirmation_code']
        self.assertEqual(self.run_cmd(ctx, 'update', trust_record='000000000000')[:2], (2, 'usage'))
        self.assertEqual(self.run_cmd(ctx, 'update', trust_record=code_str)[0], 0)
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0', root=other), 'status')[2]['confirmed'], True)

    def test_add_only_update_proceeds_unconfirmed(self):
        other = self.clone()
        v = {**V1, '.agents/extra.md': b'extra\n'}
        code, _, _ = self.run_cmd(self.ctx(v, version='1.0.1', root=other), 'update')
        self.assertEqual(code, 0)
        self.assertEqual((other / '.agents/extra.md').read_bytes(), b'extra\n')

    def test_code_from_another_checkout_is_rejected(self):  # CX-S4-003
        other = self.clone()
        mine = self.run_cmd(self.ctx(V1), 'uninstall', dry_run=True)[2]['confirmation_code']
        theirs = self.run_cmd(self.ctx(V1, root=other), 'uninstall', dry_run=True)[2]['confirmation_code']
        self.assertNotEqual(mine, theirs)
        self.assertEqual(self.run_cmd(self.ctx(V1, root=other), 'uninstall', trust_record=mine)[:2], (2, 'usage'))
        self.assertTrue((other / 'AGENTS.md').exists())

    def test_changed_record_needs_reconfirmation(self):  # AC-010c
        r = self.record()
        r['files']['CLAUDE.md'] = {'category': 'managed', 'sha256': th(b'claude v1\n')}
        r['files']['.agents/same.md'] = {'category': 'managed', 'sha256': th(b'same\n')}
        r['files']['.claude/skills/x/SKILL.md'] = {'category': 'external'}
        self.write('.agents/lardva.json', engine.serialize_record(r))
        self.assertEqual(self.run_cmd(self.ctx(V1), 'uninstall')[:2], (1, 'confirmation_required'))

    def test_committed_fake_state_has_no_effect(self):  # AC-010d, T14
        other = self.clone()
        st = self.state
        shutil.copytree(st, other / '.agent-runs' / 'lardva', dirs_exist_ok=True)
        self.assertEqual(self.run_cmd(self.ctx(V1, root=other), 'uninstall')[:2], (1, 'confirmation_required'))

    def test_uninstall_deletes_state(self):  # CX-S4-016
        self.assertEqual(self.run_cmd(self.ctx(V1), 'uninstall')[0], 0)
        self.assertFalse(engine.os.path.exists(engine.state_path(self.ctx(V1))))


class StatusTests(Base):
    def test_clean_modified_missing(self):  # AC-004a/b
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        self.assertEqual(self.run_cmd(self.ctx(V1), 'status')[0], 0)
        self.write('AGENTS.md', b'edit\n')
        (self.root / 'CLAUDE.md').unlink()
        code, _, res = self.run_cmd(self.ctx(V1), 'status')
        states = {f['path']: f['state'] for f in res['files']}
        self.assertEqual((code, states['AGENTS.md'], states['CLAUDE.md']), (1, 'modified', 'missing'))
        self.assertEqual(states['.agents/PROJECT.md'], 'kept')

    def test_autocrlf_checkout_is_clean(self):  # AC-004c
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        for p in self.root.rglob('*'):
            if p.is_file() and '.agent-runs' not in p.parts:
                p.write_bytes(p.read_bytes().replace(b'\n', b'\r\n'))
        code, _, res = self.run_cmd(self.ctx(V1), 'status')
        self.assertEqual(code, 0, res)
        self.assertTrue(all(f['state'] in ('clean', 'kept') for f in res['files']))

    def test_not_installed(self):  # AC-004e
        self.assertEqual(self.run_cmd(self.ctx(V1), 'status')[:2], (1, 'attention'))

    def test_reports_unconfirmed_and_missing_gitignore_line(self):  # AC-004d
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        engine.delete_state(self.ctx(V1))
        (self.root / '.gitignore').write_text('')
        code, _, res = self.run_cmd(self.ctx(V1), 'status')
        self.assertEqual(code, 0)
        self.assertFalse(res['confirmed'])
        self.assertFalse(res['gitignore_line'])
        self.assertTrue(any('code' in n for n in res['notes']))


if __name__ == '__main__':
    unittest.main()
