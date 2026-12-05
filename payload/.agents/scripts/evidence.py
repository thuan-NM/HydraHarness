#!/usr/bin/env python3
"""Local snapshot/evidence validator. Python 3.11+, no dependencies.
Checks citations, not semantic truth. Run only in a sanitized workspace.
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path, PurePosixPath


IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # Windows junction; Path.is_junction needs Python 3.12


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def safe_path(root, name):
    if not isinstance(name, str) or not name or '\\' in name:
        raise ValueError('expected repository-relative POSIX path')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or name != p.as_posix() or name == '.':
        raise ValueError('unsafe or noncanonical path')
    if any(part.lower() in {'.git', '.agent-runs', 'node_modules', '.venv'} or part.lower().startswith('.env') for part in p.parts):
        raise ValueError('excluded sensitive or generated path')
    target = root
    for part in p.parts:
        target = target / part
        if target.is_symlink():
            raise ValueError('symlinks are not accepted')
        if os.path.lexists(target) and getattr(os.lstat(target), 'st_reparse_tag', 0) == IO_REPARSE_TAG_MOUNT_POINT:
            raise ValueError('junctions are not accepted')
    if not target.resolve().is_relative_to(root):
        raise ValueError('path escapes root')
    return target


def inventory(root, paths):
    files = {}
    for name in paths:
        p = safe_path(root, name)
        if p.is_file():
            candidates = [p]
        elif p.is_dir():
            candidates = sorted(p.rglob('*'))
        else:
            raise ValueError(f'missing path: {name}')
        for f in candidates:
            rel = f.relative_to(root).as_posix()
            safe_path(root, rel)
            if f.is_file():
                files[rel] = digest(f.read_bytes())
            elif not f.is_dir():
                raise ValueError(f'not a regular file: {rel}')
    if not files:
        raise ValueError('empty snapshot')
    return dict(sorted(files.items()))


def snapshot(root, paths):
    body = {'version': 1, 'paths': sorted(set(paths)), 'files': inventory(root, paths)}
    return {**body, 'snapshot_id': digest(canonical(body))}


def check(root, manifest):
    if set(manifest) != {'version','paths','files','snapshot_id'} or manifest['version'] != 1:
        raise ValueError('invalid snapshot structure')
    expected = snapshot(root, manifest['paths'])
    if expected != manifest:
        raise ValueError('snapshot mismatch: source changed, files added/removed or manifest corrupted')


def load_result(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict) and 'snapshot_id' not in data:
        if data.get('is_error') is True:
            raise ValueError('provider returned an error envelope')
        if isinstance(data.get('structured_output'), dict):
            data = data['structured_output']
        elif isinstance(data.get('result'), str):
            data = json.loads(data['result'])
    if not isinstance(data, dict):
        raise ValueError('expected JSON object')
    return data


def validate(root, manifest, data):
    check(root, manifest)
    if data.get('snapshot_id') != manifest['snapshot_id']:
        raise ValueError('finding snapshot_id mismatch')
    findings = 'findings' in data
    key = 'findings' if findings else 'rulings'
    expected = {'snapshot_id', 'findings', 'verdict', 'limitations'} if findings else {'snapshot_id', 'rulings'}
    if set(data) != expected or not isinstance(data.get(key), list):
        raise ValueError('invalid result fields')
    if findings:
        if data['verdict'] not in ('approve', 'request_changes', 'inconclusive'):
            raise ValueError('invalid verdict')
        if not isinstance(data['limitations'], list) or any(not isinstance(v,str) for v in data['limitations']):
            raise ValueError('invalid limitations')
        if data['verdict'] == 'approve' and (data[key] or data['limitations']):
            raise ValueError('approval cannot contain findings or limitations')
        if data['verdict'] == 'request_changes' and not data[key]:
            raise ValueError('request_changes needs at least one finding')
        if data['verdict'] == 'inconclusive' and not data['limitations']:
            raise ValueError('inconclusive needs limitations')
    seen, results = set(), []
    for item in data[key]:
        label = item.get('id', '?') if isinstance(item,dict) else '?'
        try:
            fields = {'id','file','line','snippet'} | ({'severity','claim','evidence','evidence_level','artifacts'} if findings else {'ruling','reason'})
            if not isinstance(item,dict) or set(item) != fields:
                raise ValueError('invalid item fields')
            for k in fields - {'line','artifacts'}:
                if not isinstance(item[k], str) or not item[k].strip():
                    raise ValueError(f'empty or invalid {k}')
            if item['id'] in seen:
                raise ValueError('duplicate ID')
            seen.add(item['id'])
            if findings:
                if item['severity'] not in ('high','medium','low') or item['evidence_level'] not in ('E1','E2','E3','E4','E5','E6'):
                    raise ValueError('invalid severity or evidence level')
                if not isinstance(item['artifacts'],list) or any(not isinstance(a,str) or not a.strip() for a in item['artifacts']):
                    raise ValueError('invalid artifact references')
                if item['evidence_level'] != 'E1' and not item['artifacts']:
                    raise ValueError('higher evidence levels require artifact references')
            elif item['ruling'] not in ('confirmed','refuted','unsure'):
                raise ValueError('invalid ruling')
            path = safe_path(root, item['file'])
            if item['file'] not in manifest['files']:
                raise ValueError('file outside reviewed snapshot')
            raw = path.read_bytes()
            if digest(raw) != manifest['files'][item['file']]:
                raise ValueError('source hash changed')
            lines = raw.decode('utf-8').splitlines()
            n = item['line']
            if type(n) is not int or not 1 <= n <= len(lines):
                raise ValueError('invalid line number')
            if '\n' in item['snippet'] or '\r' in item['snippet'] or lines[n-1].strip() != item['snippet'].strip():
                raise ValueError('exact line mismatch')
            results.append({'id':label,'status':'CITATION_VALID','file':item['file'],'line':n})
        except (ValueError, OSError, UnicodeError) as exc:
            results.append({'id':label,'status':'INVALID','reason':str(exc)})
    return {'ok':all(r['status']=='CITATION_VALID' for r in results),'snapshot_id':manifest['snapshot_id'],'results':results,'note':'Citation validity does not establish semantic correctness or validate referenced artifacts.'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest='cmd',required=True)
    for name in ('snapshot','check','validate'):
        p = sp.add_parser(name)
        p.add_argument('--root',type=Path,default=Path('.'))
        if name == 'snapshot':
            p.add_argument('--paths',nargs='+',required=True)
            p.add_argument('--out',type=Path,required=True)
        else:
            p.add_argument('--snapshot',type=Path,required=True)
            if name=='validate': p.add_argument('--input',type=Path,required=True)
    args=ap.parse_args(); root=args.root.resolve()
    try:
        if args.cmd=='snapshot':
            result=snapshot(root,args.paths)
            with args.out.open('x',encoding='utf-8') as f:
                json.dump(result,f,indent=2,ensure_ascii=False); f.write('\n')
            print(json.dumps({'ok':True,'snapshot_id':result['snapshot_id'],'files':len(result['files'])}))
        else:
            m=json.loads(args.snapshot.read_text(encoding='utf-8'))
            if args.cmd=='check':
                check(root,m); print(json.dumps({'ok':True,'snapshot_id':m['snapshot_id']}))
            else:
                result=validate(root,m,load_result(args.input)); print(json.dumps(result,ensure_ascii=False,indent=2)); return 0 if result['ok'] else 1
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'ok':False,'error':str(exc)},ensure_ascii=False),file=sys.stderr); return 1

if __name__=='__main__':
    sys.exit(main())
