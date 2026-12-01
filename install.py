#!/usr/bin/env python3
"""Install the Lardva payload into an existing or new project without overwriting files."""
import argparse
from pathlib import Path
import shutil
import sys

def main():
    p=argparse.ArgumentParser(prog='install.py',description=__doc__+' Dry run unless --apply is given.'); p.add_argument('project',type=Path,help='target project directory (created if missing)'); p.add_argument('--apply',action='store_true',help='write files; without it nothing is written'); a=p.parse_args()
    src=Path(__file__).resolve().parent/'payload'; dst=a.project.resolve()
    paths=sorted(x for x in src.rglob('*') if x.is_file() and '__pycache__' not in x.parts)
    conflicts=[]; pending=[]
    for x in paths:
        rel=x.relative_to(src); target=dst/rel
        if any(y.is_symlink() for y in [target,*target.parents] if y != dst.parent): conflicts.append(str(rel)+' (symlink)'); continue
        if target.exists():
            if not target.is_file() or target.read_bytes()!=x.read_bytes(): conflicts.append(str(rel))
        elif any(y.exists() and not y.is_dir() for y in target.parents): conflicts.append(str(rel)+' (parent is not directory)')
        else: pending.append((x,target))
    ignore=dst/'.gitignore'; rule='/.agent-runs/'
    if ignore.is_symlink() or (ignore.exists() and not ignore.is_file()): conflicts.append('.gitignore')
    if conflicts:
        print('Lardva: conflicting existing files; no installation performed. Merge manually from payload/:\n'+'\n'.join(conflicts),file=sys.stderr); return 1
    print(f'Lardva: {len(pending)} new files; {len(paths)-len(pending)} identical files; target: {dst}')
    if not a.apply:
        print('Dry run only. Add --apply to install.'); return 0
    for x,target in pending:
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as out: out.write(x.read_bytes())
    existing=ignore.read_text(encoding='utf-8') if ignore.exists() else ''
    if rule not in existing.splitlines():
        with ignore.open('a',encoding='utf-8') as f: f.write(('\n' if existing and not existing.endswith('\n') else '')+rule+'\n')
    print('Lardva installed. Restart agent sessions, then run context-sync (or fill .agents/PROJECT.md). No provider installed or executed.'); return 0
if __name__=='__main__': sys.exit(main())
