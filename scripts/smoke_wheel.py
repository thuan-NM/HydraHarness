#!/usr/bin/env python3
"""Maintainer/CI tool (not packaged): verify dist/ contents, then install the wheel with uv and pipx
in isolated directories and run the lifecycle in a temp project, with payload/ moved aside (NFR-005).

Run from the repository root after `uv build`. Uses `pipx` if on PATH, else `uv tool run pipx`.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = '.exe' if os.name == 'nt' else ''


def check(cond, msg):
    if not cond:
        sys.exit(f'FAIL: {msg}')
    print(f'ok: {msg}')


def verify_dist():
    wheels, sdists = list((ROOT / 'dist').glob('*.whl')), list((ROOT / 'dist').glob('*.tar.gz'))
    check(len(wheels) == 1 and len(sdists) == 1, 'exactly one wheel and one sdist')
    w = zipfile.ZipFile(wheels[0])
    names = w.namelist()
    payload = {p.relative_to(ROOT / 'payload').as_posix(): p.read_bytes()
               for p in (ROOT / 'payload').rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    bundled = {n[len('lardva/payload/'):]: w.read(n) for n in names if n.startswith('lardva/payload/')}
    check(bundled == payload, f'wheel payload equals payload/ byte for byte ({len(payload)} files)')
    for mod in ('__init__', '__main__', 'cli', 'engine', 'doctor'):
        check(f'lardva/{mod}.py' in names, f'wheel has lardva/{mod}.py')
    check('lardva/history.json' in names, 'wheel has history.json')
    check(any(n.endswith('.dist-info/licenses/LICENSE') for n in names), 'wheel has LICENSE')
    meta = w.read(next(n for n in names if n.endswith('.dist-info/METADATA'))).decode()
    check('Requires-Python: >=3.11' in meta and 'Requires-Dist' not in meta, 'Requires-Python >=3.11, no runtime deps')
    check('License-Expression: MIT' in meta, 'MIT license metadata')
    check('lardva = lardva.cli:main' in w.read(next(n for n in names if n.endswith('entry_points.txt'))).decode(),
          'console script lardva')
    check(not any(n.startswith(('docs/', 'tests/', 'scripts/')) or '__pycache__' in n for n in names),
          'no docs/, tests/, scripts/ or __pycache__ in the wheel')
    tn = tarfile.open(sdists[0]).getnames()
    check(any('/payload/.claude/' in n for n in tn) and any('/payload/.codex/' in n for n in tn),
          'sdist keeps payload dot-directories')
    return wheels[0].resolve()


def lifecycle(lardva, tmp, label):
    env = dict(os.environ, LARDVA_STATE_DIR=str(tmp / f'state-{label}'))
    proj = tmp / f'proj-{label}'

    def run(*args, ok=(0,)):
        r = subprocess.run([str(lardva), *args, str(proj), '--json'] if args[0] != '--version' else [str(lardva), '--version'],
                           capture_output=True, text=True, env=env, cwd=str(tmp))
        check(r.returncode in ok, f'{label}: lardva {args[0]} exit {r.returncode} in {ok}')
        return r

    run('--version')
    run('init')
    run('status')
    run('doctor', ok=(0, 1))  # warns when neither claude nor codex is on PATH
    run('update')
    run('uninstall')
    left = sorted(p.relative_to(proj).as_posix() for p in proj.rglob('*') if p.is_file())
    check(left == ['.agent-runs/lardva/lock', '.agents/PROJECT.md', '.gitignore'], f'{label}: uninstall leaves only user files')


def main():
    wheel = verify_dist()
    moved = ROOT / 'payload.moved-for-smoke'
    tmp = Path(tempfile.mkdtemp(prefix='lardva-smoke-'))
    (ROOT / 'payload').rename(moved)
    try:
        env = dict(os.environ, UV_TOOL_DIR=str(tmp / 'uv-tools'), UV_TOOL_BIN_DIR=str(tmp / 'uv-bin'))
        subprocess.run(['uv', 'tool', 'install', str(wheel)], check=True, env=env)
        lifecycle(tmp / 'uv-bin' / f'lardva{EXE}', tmp, 'uv')
        penv = dict(os.environ, PIPX_HOME=str(tmp / 'pipx-home'), PIPX_BIN_DIR=str(tmp / 'pipx-bin'))
        pipx = ['pipx'] if shutil.which('pipx') else ['uv', 'tool', 'run', 'pipx']
        subprocess.run([*pipx, 'install', str(wheel)], check=True, env=penv)
        lifecycle(tmp / 'pipx-bin' / f'lardva{EXE}', tmp, 'pipx')
    finally:
        moved.rename(ROOT / 'payload')
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({'smoke': 'passed', 'wheel': wheel.name}))


if __name__ == '__main__':
    main()
