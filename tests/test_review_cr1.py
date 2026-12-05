"""Regression tests for the CR1 code-review findings (Codex CX-CR1-*, reproductions adapted)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from lardva_helpers import Base, SRC, V1, V2, cli, engine


class CodexCR1Tests(Base):
    @unittest.skipUnless(os.name == 'nt', 'junction')
    def test_001_seed_rechecks_for_a_junction_created_after_planning(self):
        sibling = self.root / 'user-directory'
        sibling.mkdir()
        original = engine.atomic_write

        def publish(path, data):
            original(path, data)
            if path.endswith('journal.json'):
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(self.root / '.agents'), str(sibling)],
                               capture_output=True, check=True)
        with mock.patch.object(engine, 'atomic_write', publish):
            code, err, _ = self.run_cmd(self.ctx(V1), 'init')
        self.assertEqual((code, err), (1, 'changed'))
        self.assertEqual(list(sibling.iterdir()), [])

    def test_002_unsaved_progress_keeps_entry_in_flight(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        original = engine.save_state

        def save(ctx, st):
            if st['txn'] and st['txn']['done'] == 1:
                raise OSError('simulated progress write failure')
            original(ctx, st)
        with mock.patch.object(engine, 'save_state', save):
            code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (1, 'changed'))
        act = {a['path']: a['action'] for a in res['actions']}
        self.assertEqual(act['.agents/changed.md'], 'preserve')
        self.assertEqual(self.read('.agents/changed.md'), b'changed v2\n')

    def test_003_runtime_blocker_found_before_any_write_and_in_dry_run(self):
        (self.root / engine.BACKUP / '0').mkdir(parents=True)
        for opts in (('--dry-run',), ()):
            out = self.lardva('init', *opts)
            self.assertEqual((out['exit_code'], out['error']['code']), (1, 'blocked'), opts)
            self.assertFalse((self.root / engine.LOCK).exists())

    def test_004_unverified_recover_writes_no_lock(self):
        self.write(engine.JOURNAL, json.dumps({'schema': 1, 'command': 'init', 'entries': [
            {'path': engine.RECORD, 'op': 'add', 'before': None, 'after': '0' * 64}]}).encode())
        out = self.lardva('recover')
        self.assertEqual(out['error']['code'], 'unverified_journal')
        self.assertFalse((self.root / engine.LOCK).exists())

    def test_006_trust_record_without_record_is_usage(self):
        out = self.lardva('uninstall', '--trust-record', 'wrong')
        self.assertEqual((out['exit_code'], out['error']['code']), (2, 'usage'))

    def test_008_result_shapes(self):
        mut = {'from_version', 'to_version', 'confirmation_code', 'actions', 'notes'}
        self.assertEqual(set(self.lardva('recover')['result']), mut)
        self.assertEqual(set(self.lardva('init')['result']), mut)
        self.assertEqual(set(self.lardva('doctor')['result']), {'checks'})
        self.assertEqual(set(self.lardva('status')['result']),
                         {'installed_version', 'package_version', 'confirmed', 'transaction', 'gitignore_line',
                          'files', 'notes'})

    @unittest.skipUnless(os.name == 'nt', 'Windows path length rule')
    def test_010_overlong_path_is_a_conflict_at_plan_time(self):
        q = max(engine.read_payload(engine.payload_root()), key=len)
        target = self.tmp / ('x' * max(1, 260 - len(str(self.tmp)) - 1 - len(q) - 16 + 1))
        if len(str(target)) > 240:
            self.skipTest('temp path already too long')
        out = self.lardva('init', '--dry-run', root=target)
        self.assertEqual(out['exit_code'], 1)
        self.assertTrue(any(a['path'] == q and a['action'] == 'conflict' for a in out['result']['actions']))

    def test_011_journal_removal_failure_is_structured(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        with mock.patch.object(engine, 'finish_journal', side_effect=OSError('simulated')):
            code, err, _ = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (4, 'interrupted'))
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'recover')[0], 1)  # new.md preserved

    def test_014_summary_line_first(self):
        r = subprocess.run([sys.executable, '-B', '-m', 'lardva', 'init', str(self.root), '--dry-run'],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.stdout.splitlines()[0], 'dry run; nothing written')


class RecheckCR2Tests(Base):
    """CL-CR2-001 (recover honors a held lock) and CL-CR2-002 (status/doctor I/O errors keep a result)."""

    HOLD = (
        'import os, sys, time\n'
        'f = open(sys.argv[1], "a+b")\n'
        'if os.name == "nt":\n'
        '    import msvcrt; f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n'
        'else:\n'
        '    import fcntl; fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
        'print("locked", flush=True); time.sleep(60)\n')

    def test_cr2_001_recover_reports_held_lock(self):
        (self.root / engine.RUNTIME).mkdir(parents=True)
        holder = subprocess.Popen([sys.executable, '-c', self.HOLD, str(self.root / engine.LOCK)],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (holder.kill(), holder.wait(), holder.stdout.close()))
        self.assertEqual(holder.stdout.readline().strip(), 'locked')
        out = self.lardva('recover')
        self.assertEqual((out['exit_code'], out['error']['code']), (4, 'locked'))
        self.write(engine.JOURNAL, json.dumps({'schema': 1, 'command': 'init', 'entries': [
            {'path': engine.RECORD, 'op': 'add', 'before': None, 'after': '0' * 64}]}).encode())
        out = self.lardva('recover')
        self.assertEqual((out['exit_code'], out['error']['code']), (4, 'locked'))

    def test_cr2_002_io_error_keeps_result_shape(self):
        for cmd, keys in (('status', {'files', 'notes'}), ('doctor', {'checks'})):
            buf = io.StringIO()
            with mock.patch.object(engine, 'journal_status', side_effect=PermissionError(13, 'denied')), \
                    contextlib.redirect_stdout(buf):
                code = cli.main([cmd, str(self.root), '--json'])
            out = json.loads(buf.getvalue())
            self.assertEqual(code, 1)
            self.assertTrue(keys <= set(out['result']), cmd)


    def test_cx_cr2_001_progress_saved_then_error_uses_disk_count(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        original = engine.save_state

        def save(ctx, st):
            original(ctx, st)
            if st['txn'] and st['txn']['done'] == 1:
                raise OSError(5, 'directory fsync failed after replace')
        with mock.patch.object(engine, 'save_state', save):
            code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (1, 'changed'))
        self.assertEqual(self.read('.agents/changed.md'), b'changed v1\n')

    def test_cx_cr2_002_held_lock_outranks_journal_errors(self):
        (self.root / engine.RUNTIME).mkdir(parents=True)
        holder = subprocess.Popen([sys.executable, '-c', self.HOLD, str(self.root / engine.LOCK)],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (holder.kill(), holder.wait(), holder.stdout.close()))
        self.assertEqual(holder.stdout.readline().strip(), 'locked')
        self.write(engine.JOURNAL, b'{bad')
        out = self.lardva('recover')
        self.assertEqual((out['exit_code'], out['error']['code']), (4, 'locked'))

    def test_cx_cr2_003_backup_cleanup_failure_after_journal_removal_is_complete(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        real = os.unlink

        def unlink(path, *a, **k):
            if '/backup/' in str(path).replace(os.sep, '/'):
                raise PermissionError(13, 'denied')
            return real(path, *a, **k)
        with mock.patch.object(os, 'unlink', unlink):
            code, err, _ = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual(code, 0)
        self.assertIsNone(self.read(engine.JOURNAL))
        self.assertEqual(self.read('.agents/changed.md'), b'changed v2\n')


if __name__ == '__main__':
    unittest.main()
