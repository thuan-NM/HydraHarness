"""FR-007: in-process undo, recover, safe publish (TEST-STRATEGY §4 rows 1-3 and safe publish)."""
import errno
import os
import unittest
from unittest import mock

from lardva_helpers import Base, V1, V2, engine


class InProcessUndoTests(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        self.pre = self.tree()

    def failing_apply(self, k):
        real, calls = engine._apply_entry, [0]

        def fake(ctx, e):
            calls[0] += 1
            if calls[0] == k:
                raise OSError(errno.EACCES, 'injected')
            return real(ctx, e)
        return fake

    def test_oserror_at_each_entry_undoes(self):  # row 1; entries: changed, gone, new(add), AGENTS, record
        for k in range(1, 6):
            with self.subTest(k=k), mock.patch.object(engine, '_apply_entry', self.failing_apply(k)):
                code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
                self.assertEqual((code, err), (1, 'changed'))
                preserved = {a['path'] for a in res['actions'] if a['action'] == 'preserve'}
                self.assertEqual(preserved, {'.agents/new.md'} if k > 3 else set())
                tree = self.tree()
                tree.pop('.agents/new.md', None)
                self.assertEqual(tree, self.pre)
                self.assertIsNone(self.read('.agent-runs/lardva/journal.json'))
                if self.read('.agents/new.md') is not None:
                    (self.root / '.agents/new.md').unlink()

    def test_oserror_in_safe_publish_leaves_no_partial_file(self):  # row 2
        real = os.link

        def boom(src, dst, *a, **k):
            if dst.endswith('new.md'):
                raise OSError(errno.EPERM, 'no links here')
            return real(src, dst, *a, **k)
        with mock.patch.object(os, 'link', boom):
            code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (1, 'changed'))
        self.assertIsNone(self.read('.agents/new.md'))
        self.assertEqual(self.tree(), self.pre)
        self.assertEqual(engine.tmp_leftovers(self.ctx(V2)), [])

    def test_undo_failure_leaves_journal_then_recover(self):  # row 3
        real_replace, calls = engine.replace_file, [0]

        def flaky(path, data, guard=None):
            if 'lardva' not in path and '.agent-runs' not in path and 'state' not in path:
                calls[0] += 1
                if calls[0] == 2:  # first write of the undo
                    raise OSError(errno.EIO, 'undo write failed')
            return real_replace(path, data, guard=guard)
        with mock.patch.object(engine, '_apply_entry', self.failing_apply(3)), \
                mock.patch.object(engine, 'replace_file', flaky):
            code, err, _ = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')
        self.assertEqual((code, err), (4, 'interrupted'))
        self.assertIsNotNone(self.read('.agent-runs/lardva/journal.json'))
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'update')[:2], (4, 'interrupted'))
        self.assertEqual(self.run_cmd(self.ctx(V2, version='1.1.0'), 'status')[0], 1)
        code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'recover')
        self.assertEqual(code, 0, res)
        self.assertEqual(self.tree(), self.pre)


class SafePublishTests(Base):
    def test_create_and_never_overwrite(self):
        p = str(self.root / 'a.md')
        engine.safe_publish(p, b'one')
        with self.assertRaises(FileExistsError):
            engine.safe_publish(p, b'two')
        self.assertEqual(self.read('a.md'), b'one')
        self.assertEqual([n for n in os.listdir(self.root) if n.endswith('.tmp')], [])

    def test_link_unsupported_fails_safely_on_init(self):  # AC-007k
        with mock.patch.object(os, 'link', side_effect=OSError(errno.EPERM, 'not supported')):
            code, err, res = self.run_cmd(self.ctx(V1), 'init')
        self.assertEqual((code, err), (1, 'changed'))
        self.assertIsNone(self.read('.agents/PROJECT.md'))
        self.assertIsNone(self.read('.agents/lardva.json'))
        self.assertEqual([p for p in self.tree() if p != '.gitignore'], [])

    def test_existing_profile_never_replaced(self):
        self.write('.agents/PROJECT.md', b'mine\n')
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        self.assertEqual(self.read('.agents/PROJECT.md'), b'mine\n')


class TamperedJournalTests(Base):
    """T5/T12: a verified journal whose entries point at protected paths never causes a write."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init', keep=['CLAUDE.md'])[0], 0)
        self.write('.agents/PROJECT.md', b'mine\n')
        self.write('CLAUDE.md', b'my kept instructions\n')

    def journal(self, entries, backups=None):
        import json
        rec = self.read('.agents/lardva.json')
        entries = entries + [{'path': '.agents/lardva.json', 'op': 'replace',
                              'before': engine.raw_hash(rec), 'after': engine.raw_hash(rec)}]
        data = (json.dumps({'schema': 1, 'command': 'update', 'entries': entries}) + '\n').encode()
        self.write('.agent-runs/lardva/journal.json', data)
        for i, b in (backups or {}).items():
            self.write(f'.agent-runs/lardva/backup/{i}', b)
        self.write(f'.agent-runs/lardva/backup/{len(entries) - 1}', rec)
        ctx = self.ctx(V1)
        st = engine.load_state(ctx)
        st['txn'] = {'journal': engine.raw_hash(data), 'done': len(entries)}
        engine.save_state(ctx, st)
        return data

    def test_protected_paths_preserved(self):
        h = lambda b: engine.raw_hash(b)
        before = self.tree()
        self.journal([
            {'path': '.agents/PROJECT.md', 'op': 'replace', 'before': h(b'x'), 'after': h(b'mine\n')},
            {'path': 'CLAUDE.md', 'op': 'replace', 'before': h(b'x'), 'after': h(self.read('CLAUDE.md'))},
            {'path': 'src/main.py', 'op': 'delete', 'before': h(b'x'), 'after': None},
            {'path': 'AGENTS.md', 'op': 'replace', 'before': h(b'x'), 'after': h(self.read('AGENTS.md'))},
            {'path': '.agents/same.md', 'op': 'add', 'before': None, 'after': h(self.read('.agents/same.md'))},
        ], backups={0: b'x', 1: b'x', 2: b'x', 3: b'wrong backup'})
        code, err, res = self.run_cmd(self.ctx(V1), 'recover')
        self.assertEqual(code, 1, res)
        self.assertEqual({a['action'] for a in res['actions'] if a['path'] != '.agents/lardva.json'}, {'preserve'})
        self.assertEqual(self.tree(), before)

    def test_structural_tampering_is_unreadable(self):
        h = engine.raw_hash(b'x')
        for bad in ([{'path': 'AGENTS.md', 'op': 'chmod', 'before': h, 'after': h}],
                    [{'path': 'AGENTS.md', 'op': 'replace', 'before': h, 'after': h}] * 2,
                    [{'path': 'AGENTS.md', 'op': 'add', 'before': h, 'after': h}]):
            with self.subTest(bad=bad[0]['op']):
                self.journal(bad)
                self.assertEqual(self.run_cmd(self.ctx(V1), 'recover')[:2], (2, 'invalid_journal'))

    def test_gitignore_byte_identical_after_recover(self):
        gi = b'a\r\nb\n/.agent-runs/\nb'
        self.write('.gitignore', gi)
        self.journal([])
        self.run_cmd(self.ctx(V1), 'recover')
        self.assertEqual(self.read('.gitignore'), gi)


if __name__ == '__main__':
    unittest.main()
