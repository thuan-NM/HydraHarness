"""Test-only kill injector (TEST-STRATEGY §4). Not part of the runtime.

python kill_at.py CONFIG.json
CONFIG: {"ctx": {root, state, version, payload, history}, "argv": [...], "patch": "engine.NAME" | "os.NAME",
         "n": N, "when": "before" | "after", "match": substring of the first argument or null}
The Nth matching call of the patched function exits the process with os._exit(70).
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from lardva import cli, engine  # noqa: E402

cfg = json.loads(Path(sys.argv[1]).read_text())
spec = cfg['ctx']
payload = {k: v.encode('latin-1') for k, v in spec['payload'].items()}
Real = engine.Ctx
cli.engine.Ctx = lambda root: Real(spec['root'], payload=payload, history=spec['history'],
                                   state_dir=spec['state'], version=spec['version'])

owner_name, attr = cfg['patch'].split('.')
owner = {'engine': engine, 'os': os}[owner_name]
orig = getattr(owner, attr)
calls = [0]


def wrapper(*args, **kwargs):
    hit = cfg['match'] is None or (args and cfg['match'] in str(args[0])) or \
        (len(args) > 1 and cfg['match'] in str(args[1]))
    if hit:
        calls[0] += 1
        if calls[0] == cfg['n'] and cfg['when'] == 'before':
            os._exit(70)
    out = orig(*args, **kwargs)
    if hit and calls[0] == cfg['n'] and cfg['when'] == 'after':
        os._exit(70)
    return out


setattr(owner, attr, wrapper)
sys.exit(cli.main(cfg['argv']))
