#!/usr/bin/env python3
"""Maintainer tool (not packaged): record payload snapshots in src/lardva/history.json.

  gen_history.py LABEL REV   add the payload at git revision REV as snapshot LABEL
  gen_history.py --check     assert the snapshot for __version__ equals the working payload

Snapshots are only ever added; an existing label is never rewritten.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / 'src' / 'lardva' / 'history.json'


def text_hash(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True).stdout


def snapshot(rev):
    names = git('ls-tree', '-r', '--name-only', rev, '--', 'payload').decode('utf-8').splitlines()
    return {n[len('payload/'):]: text_hash(git('show', f'{rev}:{n}'))
            for n in names if '__pycache__' not in n.split('/')}


def working_payload():
    base = ROOT / 'payload'
    return {p.relative_to(base).as_posix(): text_hash(p.read_bytes())
            for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts}


def load():
    return json.loads(HISTORY.read_text(encoding='utf-8')) if HISTORY.exists() else {'schema': 1, 'snapshots': {}}


def save(hist):
    HISTORY.write_bytes((json.dumps(hist, sort_keys=True, indent=1, ensure_ascii=True) + '\n').encode('ascii'))


def main(argv):
    if argv == ['--check']:
        version = re.search(r'__version__ = "([^"]+)"', (ROOT / 'src/lardva/__init__.py').read_text()).group(1)
        snap = load()['snapshots'].get(version)
        if snap != working_payload():
            print(f'history.json: snapshot {version!r} is missing or differs from payload/', file=sys.stderr)
            return 1
        print(f'history.json: snapshot {version} matches payload/')
        return 0
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    label, rev = argv
    hist = load()
    if label in hist['snapshots']:
        print(f'snapshot {label!r} already exists; snapshots are only added', file=sys.stderr)
        return 1
    hist['snapshots'][label] = snapshot(rev)
    save(hist)
    print(f'added {label}: {len(hist["snapshots"][label])} files from {rev}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
