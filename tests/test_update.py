"""FR-005: one test per SDD §7.3 row, with synthetic old and new payloads."""
import unittest

from lardva_helpers import Base, V1, V2, engine, th


class UpdateTests(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)

    def update(self, **kw):
        return self.run_cmd(self.ctx(V2, version='1.1.0'), 'update', **kw)

    def test_clean_update_rows(self):  # rows 1-3 + add; AC-005a, AC-005g
        code, err, res = self.update()
        self.assertEqual((code, err), (0, None), res)
        self.assertEqual(self.read('AGENTS.md'), b'agents v2\n')          # replace
        self.assertEqual(self.read('.agents/same.md'), b'same\n')        # unchanged
        self.assertIsNone(self.read('.agents/gone.md'))                  # delete
        self.assertEqual(self.read('.agents/new.md'), b'new\n')          # add
        files = self.record()['files']
        self.assertNotIn('.agents/gone.md', files)
        self.assertEqual(files['AGENTS.md']['sha256'], th(b'agents v2\n'))
        self.assertEqual(self.record()['lardva_version'], '1.1.0')
        self.assertEqual(self.update()[0], 0)  # second run: empty plan

    def test_modified_file_conflicts_and_nothing_written(self):  # row 5, AC-005b
        self.write('.agents/changed.md', b'my edit\n')
        before = self.tree()
        code, err, res = self.update()
        self.assertEqual((code, err), (1, 'conflicts'))
        self.assertEqual(self.tree(), before)

    def test_matching_new_payload_is_still_a_conflict(self):  # L = N != B (CX-S3-005)
        self.write('AGENTS.md', b'agents v2\n')
        self.assertEqual(self.update()[:2], (1, 'conflicts'))

    def test_crlf_only_change_counts_unmodified(self):
        self.write('AGENTS.md', b'agents v1\r\n')
        self.assertEqual(self.update()[0], 0)
        self.assertEqual(self.read('AGENTS.md'), b'agents v2\n')

    def test_missing_file_stays_missing(self):  # row 6, AC-005f
        (self.root / '.agents/same.md').unlink()
        code, err, res = self.update()
        self.assertEqual((code, err), (1, 'attention'))
        self.assertIsNone(self.read('.agents/same.md'))
        self.assertIn('.agents/same.md', self.record()['files'])
        code, err, _ = self.update(keep=['.agents/same.md'])
        self.assertEqual(code, 0)
        self.assertEqual(self.record()['files']['.agents/same.md'], {'category': 'external'})

    def test_missing_and_removed_upstream_drops_entry(self):  # row 7
        (self.root / '.agents/gone.md').unlink()
        self.assertEqual(self.update()[0], 0)
        self.assertNotIn('.agents/gone.md', self.record()['files'])

    def test_user_owned_never_written(self):  # row 8, AC-005c
        self.write('.agents/PROJECT.md', b'mine\n')
        self.write('.agents/context/manifest.json', b'{}')
        self.write('.agent-runs/history/x', b'run')
        self.assertEqual(self.update()[0], 0)
        self.assertEqual(self.read('.agents/PROJECT.md'), b'mine\n')
        self.assertEqual(self.read('.agents/context/manifest.json'), b'{}')
        self.assertEqual(self.read('.agent-runs/history/x'), b'run')

    def test_unrecorded_file_at_new_path_conflicts_until_keep(self):  # row 10
        self.write('.agents/new.md', b'mine\n')
        self.assertEqual(self.update()[:2], (1, 'conflicts'))
        code, _, _ = self.update(keep=['.agents/new.md'])
        self.assertEqual(code, 0)
        self.assertEqual(self.read('.agents/new.md'), b'mine\n')
        self.assertEqual(self.record()['files']['.agents/new.md'], {'category': 'external'})

    def test_keep_releases_and_is_permanent(self):  # row 11
        self.write('.agents/changed.md', b'my edit\n')
        self.assertEqual(self.update(keep=['.agents/changed.md'])[0], 0)
        self.assertEqual(self.read('.agents/changed.md'), b'my edit\n')
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'uninstall')[0], 0)
        self.assertEqual(self.read('.agents/changed.md'), b'my edit\n')

    def test_keep_profile_is_usage_error(self):
        self.assertEqual(self.update(keep=['.agents/PROJECT.md'])[:2], (2, 'usage'))

    def test_dry_run_equals_apply(self):  # AC-005e
        before = self.tree()
        dry = self.update(dry_run=True)
        self.assertEqual(self.tree(), before)
        real = self.update()
        self.assertEqual(dry[2]['actions'], real[2]['actions'])

    def test_record_only_change_is_a_transaction(self):  # AC-005g
        code, _, _ = self.run_cmd(self.ctx(V1, version='1.0.1'), 'update')
        self.assertEqual(code, 0)
        self.assertEqual(self.record()['lardva_version'], '1.0.1')

    def test_downgrade_exits_3(self):  # AC-005d
        self.update()
        before = self.tree()
        self.assertEqual(self.run_cmd(self.ctx(V1, version='1.0.0'), 'update')[:2], (3, 'downgrade'))
        self.assertEqual(self.tree(), before)


class UninstallTests(Base):
    def setUp(self):
        super().setUp()
        self.write('.gitignore', b'node_modules/\r\nnode_modules/')
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)

    def test_full_uninstall(self):  # AC-006a-d
        gi = self.read('.gitignore')
        self.write('.agents/context/manifest.json', b'{}')
        self.write('.agent-runs/run1/log', b'x')
        code, err, res = self.run_cmd(self.ctx(V1), 'uninstall')
        self.assertEqual((code, err), (0, None), res)
        left = sorted(self.tree())
        self.assertEqual(left, ['.agent-runs/run1/log', '.agents/PROJECT.md', '.agents/context/manifest.json', '.gitignore'])
        self.assertEqual(self.read('.gitignore'), gi)
        self.assertTrue((self.root / '.claude/skills/x').is_dir())  # directories stay
        self.assertFalse(engine.os.path.exists(engine.state_path(self.ctx(V1))))
        self.assertTrue(any('.gitignore' in n for n in res['notes']))

    def test_modified_kept(self):
        self.write('AGENTS.md', b'edited\n')
        code, err, res = self.run_cmd(self.ctx(V1), 'uninstall')
        self.assertEqual((code, err), (1, 'attention'))
        self.assertEqual(self.read('AGENTS.md'), b'edited\n')
        self.assertIsNone(self.read('.agents/lardva.json'))

    def test_dry_run_writes_nothing(self):
        before = self.tree()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'uninstall', dry_run=True)[0], 0)
        self.assertEqual(self.tree(), before)


if __name__ == '__main__':
    unittest.main()
