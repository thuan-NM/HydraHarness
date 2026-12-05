"""Shared helpers for the lardva tests. Every test uses a temporary LARDVA_STATE_DIR."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
SRC = KIT / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from lardva import cli, engine  # noqa: E402


def th(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def history_of(*payloads, labels=None):
    labels = labels or [f'v{i}' for i in range(len(payloads))]
    return {'schema': 1, 'snapshots': {l: {p: th(b) for p, b in pl.items()} for l, pl in zip(labels, payloads)}}


V1 = {'AGENTS.md': b'agents v1\n', 'CLAUDE.md': b'claude v1\n', '.agents/PROJECT.md': b'profile template\n',
      '.agents/same.md': b'same\n', '.agents/changed.md': b'changed v1\n', '.agents/gone.md': b'gone\n',
      '.claude/skills/x/SKILL.md': b'shim\n', '.codex/agents/r.toml': b'r = 1\n'}
V2 = {**{k: v for k, v in V1.items() if k != '.agents/gone.md'},
      'AGENTS.md': b'agents v2\n', '.agents/changed.md': b'changed v2\n', '.agents/new.md': b'new\n'}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / 'proj'
        self.root.mkdir()
        self.state = self.tmp / 'state'
        env = os.environ.copy()
        env['LARDVA_STATE_DIR'] = str(self.state)
        env['PYTHONPATH'] = str(SRC)
        self.env = env
        self._old_state = os.environ.get('LARDVA_STATE_DIR')
        os.environ['LARDVA_STATE_DIR'] = str(self.state)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._old_state is None:
            os.environ.pop('LARDVA_STATE_DIR', None)
        else:
            os.environ['LARDVA_STATE_DIR'] = self._old_state

    # --- real payload through the CLI subprocess ---
    def lardva(self, *args, root=None, env=None):
        r = subprocess.run([sys.executable, '-B', '-m', 'lardva', *args, str(root or self.root), '--json'],
                           capture_output=True, text=True, env=env or self.env, cwd=str(self.tmp))
        try:
            out = json.loads(r.stdout)
        except ValueError:
            self.fail(f'not JSON (exit {r.returncode}): {r.stdout!r} {r.stderr!r}')
        self.assertEqual(out['exit_code'], r.returncode)
        return out

    # --- synthetic payloads in process ---
    def ctx(self, payload, history=None, version='1.0.0', root=None):
        return engine.Ctx(root or self.root, payload=payload, history=history or history_of(V1, V2),
                          state_dir=str(self.state), version=version)

    def run_cmd(self, ctx, command, **opts):
        args = argparse.Namespace(command=command, json=True, dry_run=opts.pop('dry_run', False),
                                  adopt=opts.pop('adopt', False), keep=opts.pop('keep', []),
                                  trust_record=opts.pop('trust_record', None), path=str(ctx.root))
        assert not opts, opts
        try:
            if command == 'recover':
                result = cli.run_recover(args, ctx)
            elif command == 'status':
                result = cli.run_status(args, ctx)
            else:
                result = cli.run_mutating(args, ctx)
            return 0, None, result
        except engine.LardvaError as e:
            return e.exit_code, e.code, e.result

    def write(self, rel, data):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def read(self, rel):
        p = self.root / rel
        return p.read_bytes() if p.exists() else None

    def tree(self, exclude_runtime=True):
        out = {}
        for p in sorted(self.root.rglob('*')):
            rel = p.relative_to(self.root).as_posix()
            if p.is_file() and not (exclude_runtime and rel.startswith('.agent-runs/lardva/')) \
                    and not p.name.startswith('.lardva-'):
                out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        return out

    def record(self):
        return json.loads((self.root / '.agents/lardva.json').read_text(encoding='utf-8'))


def run_killed(test, ctx_spec, argv, patch, n=1, when='after', match=None):
    """Run a command in a subprocess that calls os._exit(70) at the Nth call of `patch`."""
    cfg = test.tmp / 'kill.json'
    cfg.write_text(json.dumps({'ctx': ctx_spec, 'argv': argv, 'patch': patch, 'n': n, 'when': when, 'match': match}))
    r = subprocess.run([sys.executable, '-B', str(KIT / 'tests' / 'kill_at.py'), str(cfg)],
                       capture_output=True, text=True, env=test.env)
    return r


def ctx_spec(test, payload, history=None, version='1.0.0'):
    return {'root': str(test.root), 'state': str(test.state), 'version': version,
            'payload': {k: v.decode('latin-1') for k, v in payload.items()},
            'history': history or history_of(V1, V2)}
