"""FR-009 and the JSON contract (SDD §6.3) on every exit path."""
import json
import os
import stat
import unittest

from lardva_helpers import Base, engine


class DoctorTests(Base):
    def test_never_executes_path_programs(self):  # AC-009b
        bindir = self.tmp / 'bin'
        bindir.mkdir()
        marker = self.tmp / 'ran'
        for name in ('claude', 'codex', 'git'):
            if os.name == 'nt':
                (bindir / f'{name}.bat').write_text(f'@echo off\r\necho x > "{marker}"\r\n')
            else:
                p = bindir / name
                p.write_text(f'#!/bin/sh\necho x > "{marker}"\n')
                p.chmod(p.stat().st_mode | stat.S_IEXEC)
        env = dict(self.env, PATH=str(bindir) + os.pathsep + self.env.get('PATH', ''))
        self.assertEqual(self.lardva('init', env=env)['exit_code'], 0)
        out = self.lardva('doctor', env=env)
        self.assertFalse(marker.exists())
        ids = {c['id'] for c in out['result']['checks']}
        self.assertTrue({'python', 'git', 'record', 'confirmation', 'journal', 'gitignore', 'providers',
                         'context-manifest'} <= ids)
        text = json.dumps(out)
        self.assertNotIn(str(bindir), text)

    def test_exit_codes(self):  # AC-009c
        self.assertEqual(self.lardva('doctor')['exit_code'], 1)  # not installed -> warning
        self.lardva('init')
        self.assertIn(self.lardva('doctor')['exit_code'], (0, 1))
        self.write('.agents/lardva.json', b'{bad')
        self.assertEqual(self.lardva('doctor')['exit_code'], 2)
        self.write('.agents/lardva.json', b'{"schema": 7}')
        self.assertEqual(self.lardva('doctor')['exit_code'], 3)


class JsonContractTests(Base):
    def test_every_exit_path_is_one_json_object(self):
        cases = []
        cases.append(('status', (), 1))
        cases.append(('recover', (), 1))
        cases.append(('init', ('--dry-run',), 0))
        cases.append(('init', (), 0))
        cases.append(('update', (), 0))
        cases.append(('update', ('--trust-record', 'nope'), 2))
        cases.append(('uninstall', ('--dry-run',), 0))
        for cmd, extra, want in cases:
            out = self.lardva(cmd, *extra)
            self.assertEqual(out['exit_code'], want, (cmd, out))
            self.assertEqual(set(out), {'schema', 'command', 'exit_code', 'dry_run', 'error', 'result'})
            if want in (2, 3):
                self.assertIsNone(out['result'])
        self.write('.agent-runs/lardva/journal.json', b'garbage')
        out = self.lardva('update')
        self.assertEqual((out['exit_code'], out['error']['code']), (2, 'invalid_journal'))
        self.write('.agents/lardva.json', b'{"schema": 2}')
        (self.root / '.agent-runs/lardva/journal.json').unlink()
        out = self.lardva('status')
        self.assertEqual((out['exit_code'], out['error']['code'], out['result']), (3, 'newer_schema', None))


class ReviewRegressionTests(Base):
    """CL-CR1-001..005 and the trailing-newline regex finding."""

    def test_journal_outranks_record_errors_for_status_and_doctor(self):  # CL-CR1-001
        self.lardva('init')
        self.write('.agent-runs/lardva/journal.json', (
            '{"schema": 1, "command": "update", "entries": [{"path": ".agents/lardva.json", "op": "replace", '
            '"before": "' + 'a' * 64 + '", "after": "' + 'b' * 64 + '"}]}').encode())
        for bad in (b'{"schema": 9}', b'{bad'):
            self.write('.agents/lardva.json', bad)
            for cmd in ('status', 'doctor'):
                out = self.lardva(cmd)
                self.assertEqual(out['exit_code'], 1, (cmd, bad, out))
                self.assertIsNotNone(out['result'])

    def test_exit_1_and_4_carry_a_result(self):  # CL-CR1-002, CL-CR1-003
        out = self.lardva('update')
        self.assertEqual(out['exit_code'], 1)
        self.assertEqual(set(out['result']), {'from_version', 'to_version', 'confirmation_code', 'actions', 'notes'})
        self.lardva('init')
        self.write('.agent-runs/lardva/journal.json', (
            '{"schema": 1, "command": "update", "entries": [{"path": ".agents/lardva.json", "op": "replace", '
            '"before": "' + 'a' * 64 + '", "after": "' + 'b' * 64 + '"}]}').encode())
        out = self.lardva('update')
        self.assertEqual((out['exit_code'], out['error']['code']), (4, 'unverified_journal'))
        self.assertIsNotNone(out['result'])
        out = self.lardva('recover')
        self.assertEqual(out['error']['code'], 'unverified_journal')
        self.assertTrue({'from_version', 'to_version', 'confirmation_code', 'actions'} <= set(out['result']))

    def test_gitignore_directory_does_not_crash(self):  # CL-CR1-004
        self.lardva('init')
        (self.root / '.gitignore').unlink()
        (self.root / '.gitignore').mkdir()
        self.assertEqual(self.lardva('status')['result']['gitignore_line'], False)
        checks = {c['id']: c['status'] for c in self.lardva('doctor')['result']['checks']}
        self.assertEqual(checks['gitignore'], 'warning')

    def test_unexpected_oserror_is_reported_as_json(self):  # CL-CR1-004
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        buf = io.StringIO()
        with mock.patch.object(engine, 'journal_status', side_effect=PermissionError(13, 'denied')), redirect_stdout(buf):
            code = __import__('lardva.cli').cli.main(['status', str(self.root), '--json'])
        out = json.loads(buf.getvalue())
        self.assertEqual((code, out['exit_code'], out['error']['code']), (1, 1, 'blocked'))

    def test_usage_errors_are_json(self):  # CL-CR1-005
        for argv in (['update', '--trust-record'], ['update', '--bogus']):
            r = __import__('subprocess').run([__import__('sys').executable, '-B', '-m', 'lardva', *argv, '--json'],
                                             capture_output=True, text=True, env=self.env)
            out = json.loads(r.stdout)
            self.assertEqual((r.returncode, out['error']['code'], out['result']), (2, 'usage', None))

    def test_trailing_newline_rejected(self):
        self.assertFalse(engine.check_path('.agents/x.md\n'))
        self.assertIsNone(engine.HEX64.fullmatch('a' * 64 + '\n'))
        with self.assertRaises(ValueError):
            engine.version_tuple('2.0.0\n')


if __name__ == '__main__':
    unittest.main()
