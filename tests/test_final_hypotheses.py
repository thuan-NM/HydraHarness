"""Final safety hypotheses (pre-release verification): H1 unsafe journal path, H2 Windows retry guard,
H3 manual actions after a partial restore."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from lardva_helpers import Base, V1, V2, ctx_spec, engine, run_killed


class FinalHypothesisTests(Base):
    def journal_obj(self):
        return json.dumps({'schema': 1, 'command': 'update', 'entries': [
            {'path': engine.RECORD, 'op': 'replace', 'before': 'a' * 64, 'after': 'b' * 64}]})

    def test_h1_journal_that_is_not_a_regular_file_blocks(self):
        self.assertEqual(self.lardva('init')['exit_code'], 0)
        (self.root / engine.JOURNAL).mkdir()
        for cmd in ('status', 'doctor', 'recover', 'update', 'uninstall', 'init'):
            out = self.lardva(cmd)
            self.assertEqual((out['exit_code'], out['error']['code']), (1, 'blocked'), cmd)

    def test_h1_symlinked_journal_blocks(self):
        self.assertEqual(self.lardva('init')['exit_code'], 0)
        outside = self.tmp / 'outside.json'
        outside.write_text(self.journal_obj())
        try:
            os.symlink(outside, self.root / engine.JOURNAL)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f'symlinks unavailable: {e}')
        for cmd in ('status', 'update', 'recover'):
            self.assertEqual(self.lardva(cmd)['error']['code'], 'blocked', cmd)
        self.assertIn('b' * 64, outside.read_text())

    @unittest.skipUnless(os.name == 'nt', 'the retry exists on Windows only')
    def test_h2_retry_never_overwrites_a_target_changed_between_attempts(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        real, calls = os.replace, [0]

        def flaky(src, dst, *a, **k):
            if str(dst).endswith('changed.md'):
                calls[0] += 1
                if calls[0] == 1:
                    Path(dst).write_bytes(b'user edit during retry\n')
                    raise PermissionError(13, 'held by another process')
            return real(src, dst, *a, **k)
        with mock.patch.object(os, 'replace', flaky):
            code, err, _ = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (1, 'changed'))
        self.assertEqual(self.read('.agents/changed.md'), b'user edit during retry\n')
        self.assertEqual(engine.tmp_leftovers(self.ctx(V2)), [])

    @unittest.skipUnless(os.name == 'nt', 'the retry exists on Windows only')
    def test_h2_transient_lock_on_unchanged_target_succeeds(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        real, calls = os.replace, [0]

        def flaky(src, dst, *a, **k):
            if str(dst).endswith('changed.md'):
                calls[0] += 1
                if calls[0] == 1:
                    raise PermissionError(13, 'held by another process')
            return real(src, dst, *a, **k)
        with mock.patch.object(os, 'replace', flaky):
            self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')[0], 0)
        self.assertEqual(self.read('.agents/changed.md'), b'changed v2\n')

    def test_h3_partial_restore_reports_every_entry_and_resumes(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        pre = self.tree()
        self.assertEqual(run_killed(self, ctx_spec(self, V2, version='1.1.0'), ['update', str(self.root)],
                                    'engine.save_state', n=4).returncode, 70)
        with mock.patch.object(engine, 'replace_file', side_effect=OSError(5, 'restore failed')):
            code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'recover')
        self.assertEqual((code, err), (4, 'interrupted'))
        acts = {a['path']: a for a in res['actions']}
        self.assertEqual(acts['.agents/gone.md']['action'], 'add')
        self.assertEqual(acts['.agents/changed.md']['action'], 'preserve')
        self.assertIn('re-run lardva recover', acts['.agents/changed.md']['reason'])
        self.assertEqual(acts['.agents/new.md']['action'], 'preserve')
        self.assertIsNotNone(self.read(engine.JOURNAL))
        code, _, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'recover')
        self.assertEqual(code, 1)  # new.md is still preserved by design
        tree = self.tree()
        tree.pop('.agents/new.md')
        self.assertEqual(tree, pre)


if __name__ == '__main__':
    unittest.main()
