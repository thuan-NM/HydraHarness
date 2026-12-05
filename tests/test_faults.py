"""FR-007 / TEST-STRATEGY §4 kill checkpoints, injected with tests/kill_at.py (os._exit in a subprocess).

update V1 -> V2 journal entries: 0 .agents/changed.md replace, 1 .agents/gone.md delete,
2 .agents/new.md add, 3 AGENTS.md replace, 4 .agents/lardva.json replace.
"""
import shutil
import unittest

from lardva_helpers import Base, V1, V2, ctx_spec, engine, run_killed

UPD = ['update']


class KillTests(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        self.pre = self.tree()
        self.spec2 = ctx_spec(self, V2, version='1.1.0')

    def kill(self, patch, n=1, when='after', match=None, argv=UPD, spec=None):
        r = run_killed(self, spec or self.spec2, argv + [str(self.root)], patch, n, when, match)
        self.assertEqual(r.returncode, 70, r.stderr)
        lock = engine.Lock(self.ctx(V2))  # lock is free after the kill
        lock.release()

    def recover(self):
        return self.run_cmd(self.ctx(V2, version='1.1.0'), 'recover')

    def preserved(self, res):
        return {a['path'] for a in res['actions'] if a['action'] == 'preserve'}

    def test_4_kill_before_journal_published(self):
        self.kill('engine.atomic_write', match='journal.json', when='before')
        self.assertIsNone(self.read('.agent-runs/lardva/journal.json'))
        self.assertEqual(self.tree(), self.pre)
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')[0], 0)

    def test_5_kill_before_first_operation(self):
        self.kill('engine._apply_entry', n=1, when='before')
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')[:2], (4, 'interrupted'))
        code, _, res = self.recover()
        self.assertEqual(code, 0, res)
        self.assertEqual(self.tree(), self.pre)

    def test_6_kill_after_entry_and_progress(self):
        self.kill('engine.save_state', n=4)  # txn start + entries 0,1,2 done
        code, err, res = self.recover()
        self.assertEqual((code, err), (1, 'attention'))
        self.assertEqual(self.preserved(res), {'.agents/new.md'})
        tree = self.tree()
        self.assertEqual(self.read('.agents/new.md'), b'new\n')
        tree.pop('.agents/new.md')
        self.assertEqual(tree, self.pre)

    def test_7_kill_after_entry_before_progress(self):
        self.kill('engine._apply_entry', n=2)  # gone.md deleted, not marked done
        code, _, res = self.recover()
        self.assertEqual(code, 1)
        self.assertEqual(self.preserved(res), {'.agents/gone.md'})
        self.assertIsNone(self.read('.agents/gone.md'))
        self.assertEqual(self.read('.agents/changed.md'), b'changed v1\n')

    def test_8_kill_after_record_write_before_progress(self):
        self.kill('engine._apply_entry', n=5)
        code, _, res = self.recover()
        self.assertEqual(code, 1)
        self.assertEqual(self.preserved(res), {'.agents/new.md', '.agents/lardva.json'})
        self.assertEqual(self.record()['lardva_version'], '1.1.0')  # record preserved, never auto-restored
        self.assertEqual(self.read('AGENTS.md'), b'agents v1\n')

    def test_9_kill_after_journal_deleted(self):
        self.kill('engine.finish_journal', n=1)
        self.assertIsNone(self.read('.agent-runs/lardva/journal.json'))
        code, _, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'status')
        self.assertEqual(code, 0, res)
        self.assertFalse(res['confirmed'])
        self.assertEqual(self.run_cmd(self.ctx(V1, version='1.2.0'), 'update')[:2], (1, 'confirmation_required'))

    def test_10_kill_during_recover_then_recover_again(self):
        self.kill('engine.save_state', n=4)
        self.kill('engine.safe_publish', n=1, argv=['recover'])  # gone.md restored, then killed
        code, _, res = self.recover()
        self.assertEqual(code, 1)
        tree = self.tree()
        tree.pop('.agents/new.md')
        self.assertEqual(tree, self.pre)

    def test_11_user_edit_after_kill_is_preserved(self):
        self.kill('engine.save_state', n=4)
        self.write('.agents/changed.md', b'user edit\n')
        code, _, res = self.recover()
        self.assertEqual(code, 1)
        self.assertIn('.agents/changed.md', self.preserved(res))
        self.assertEqual(self.read('.agents/changed.md'), b'user edit\n')
        self.assertEqual(self.read('.agents/gone.md'), b'gone\n')

    def test_12_user_copy_at_add_path_is_never_deleted(self):
        self.kill('engine.save_state', n=4)
        (self.root / '.agents/new.md').unlink()
        self.write('.agents/new.md', b'new\n')  # identical bytes restored by the user
        code, _, res = self.recover()
        self.assertEqual(self.read('.agents/new.md'), b'new\n')
        self.assertIn('.agents/new.md', self.preserved(res))

    def test_13_invalid_current_record_does_not_block_recover(self):
        self.kill('engine.save_state', n=4)
        self.write('.agents/lardva.json', b'<<<<<<< conflict\n')
        code, _, res = self.recover()
        self.assertEqual(code, 1)
        self.assertEqual(self.read('.agents/changed.md'), b'changed v1\n')
        self.assertEqual(self.read('.agents/gone.md'), b'gone\n')
        self.write('.agents/lardva.json', b'{"schema": 9}')
        self.assertEqual(self.recover()[:2], (1, 'nothing_to_recover'))

    def test_14_committed_journal_in_fresh_clone_is_report_only(self):
        self.kill('engine.save_state', n=4)
        clone = self.tmp / 'clone'
        shutil.copytree(self.root, clone)
        before = {p.relative_to(clone).as_posix(): p.read_bytes() for p in clone.rglob('*') if p.is_file()}
        ctx = self.ctx(V2, version='1.1.0', root=clone)
        self.assertEqual(self.run_cmd(ctx, 'recover')[:2], (1, 'unverified_journal'))
        self.assertEqual(self.run_cmd(ctx, 'update')[:2], (4, 'unverified_journal'))
        after = {p.relative_to(clone).as_posix(): p.read_bytes() for p in clone.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_15_project_progress_file_has_no_effect(self):
        self.kill('engine.save_state', n=2)  # only entry 0 done
        self.write('.agent-runs/lardva/progress', b'0\n1\n2\n3\n4\n')
        code, _, res = self.recover()
        self.assertEqual(code, 0, res)
        self.assertEqual(self.tree(), self.pre)

    def test_16_lost_state_is_report_only(self):
        self.kill('engine.save_state', n=4)
        engine.delete_state(self.ctx(V2))
        self.assertEqual(self.recover()[:2], (1, 'unverified_journal'))

    def test_17_kill_during_profile_seed(self):
        fresh = self.tmp / 'fresh'
        fresh.mkdir()
        spec = ctx_spec(self, V1)
        spec['root'] = str(fresh)
        r = run_killed(self, spec, ['init', str(fresh)], 'os.link', 1, 'before', None)
        self.assertEqual(r.returncode, 70, r.stderr)
        self.assertFalse((fresh / '.agents/PROJECT.md').exists())
        ctx = self.ctx(V1, root=fresh)
        self.assertEqual(len(engine.tmp_leftovers(ctx)), 1)

    def test_18_replace_killed_before_os_replace(self):
        self.kill('os.replace', n=1, when='before', match='changed.md')
        self.assertEqual(self.read('.agents/changed.md'), b'changed v1\n')
        self.assertEqual(len(engine.tmp_leftovers(self.ctx(V2))), 1)
        code, _, res = self.recover()
        self.assertEqual(code, 0, res)
        self.assertEqual(self.tree(), self.pre)


class InitKillTests(Base):
    def test_12_init_add_preserved_after_kill(self):
        spec = ctx_spec(self, V1)
        r = run_killed(self, spec, ['init', str(self.root)], 'engine._apply_entry', 1, 'before', None)
        self.assertEqual(r.returncode, 70, r.stderr)
        self.write('AGENTS.md', b'agents v1\n')  # user copies the shipped file meanwhile
        code, _, res = self.run_cmd(self.ctx(V1), 'recover')
        self.assertEqual(code, 1)
        self.assertEqual(self.read('AGENTS.md'), b'agents v1\n')
        code, _, _ = self.run_cmd(self.ctx(V1), 'init', adopt=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.record()['files']['AGENTS.md']['category'], 'managed')


if __name__ == '__main__':
    unittest.main()
