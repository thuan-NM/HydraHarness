"""FR-011, NFR-003, SDD §4: record validation order, determinism, privacy, unknown entries, versions."""
import json
import unittest

from lardva_helpers import Base, V1, V2, engine, th


def rec(files, version='1.0.0', **extra):
    return json.dumps({'schema': 1, 'lardva_version': version, 'files': files, **extra}).encode()


class RecordTests(Base):
    def parse(self, data, mutating=True, version='1.0.0'):
        return engine.parse_record(data, self.ctx(V1, version=version), mutating)

    def err(self, data, **kw):
        with self.assertRaises(engine.LardvaError) as cm:
            self.parse(data, **kw)
        return cm.exception.exit_code, cm.exception.code

    def test_validation_order(self):
        self.assertEqual(self.err(b'{'), (2, 'invalid_record'))
        self.assertEqual(self.err(b'[]'), (2, 'invalid_record'))
        self.assertEqual(self.err(b'{"schema": 2, "junk": 1}'), (3, 'newer_schema'))
        self.assertEqual(self.err(rec({}, extra=1)), (2, 'invalid_record'))
        self.assertEqual(self.err(rec({}, version='01.0.0')), (2, 'invalid_record'))
        # a newer version with a path this package forbids still reports downgrade first (CL-S3-002)
        self.assertEqual(self.err(rec({'.gemini/x': {'category': 'managed', 'sha256': '0' * 64}}, version='9.0.0')),
                         (3, 'downgrade'))
        self.assertEqual(self.err(rec({'.agents/PROJECT.md': {'category': 'managed', 'sha256': '0' * 64}})),
                         (2, 'invalid_record'))
        self.assertEqual(self.err(rec({'../x': {'category': 'external'}})), (2, 'invalid_record'))
        self.assertEqual(self.err(rec({'AGENTS.md': {'category': 'managed', 'sha256': 'ABC'}})), (2, 'invalid_record'))
        self.assertEqual(self.err(rec({'AGENTS.md': {'category': 'external', 'sha256': '0' * 64}})), (2, 'invalid_record'))

    def test_newer_version_is_readable_when_not_mutating(self):
        self.assertIsNotNone(self.parse(rec({}, version='9.0.0'), mutating=False))

    def test_unknown_entry_is_valid(self):
        r = self.parse(rec({'.agents/only-in-dev.md': {'category': 'managed', 'sha256': '1' * 64}}))
        self.assertNotIn('.agents/only-in-dev.md', self.ctx(V1).P)
        self.assertIn('.agents/only-in-dev.md', r['files'])

    def test_golden_bytes_and_privacy(self):
        data = engine.serialize_record({'schema': 1, 'lardva_version': '2.0.0',
                                        'files': {'AGENTS.md': {'category': 'managed', 'sha256': 'a' * 64},
                                                  '.agents/PROJECT.md': {'category': 'user-config'}}})
        self.assertEqual(data, b'{\n  "files": {\n    ".agents/PROJECT.md": {\n      "category": "user-config"\n    },\n'
                               b'    "AGENTS.md": {\n      "category": "managed",\n      "sha256": "' + b'a' * 64 +
                               b'"\n    }\n  },\n  "lardva_version": "2.0.0",\n  "schema": 1\n}\n')

    def test_init_record_has_no_machine_data(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        text = (self.root / '.agents/lardva.json').read_text()
        for leak in (str(self.root), str(self.tmp), '\\', 'time'):
            self.assertNotIn(leak, text)
        again = engine.serialize_record(self.record())
        self.assertEqual(again, (self.root / '.agents/lardva.json').read_bytes())

    def test_unknown_entries_preserved_and_listed(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        r = self.record()
        r['files']['.agents/dev-only.md'] = {'category': 'managed', 'sha256': th(b'dev\n')}
        self.write('.agents/dev-only.md', b'dev\n')
        self.write('.agents/lardva.json', engine.serialize_record(r))
        code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'update', trust_record=engine.confirmation_code(
            self.ctx(V2), (self.root / '.agents/lardva.json').read_bytes()))
        self.assertEqual((code, err), (1, 'attention'))
        self.assertIn('.agents/dev-only.md', self.record()['files'])
        self.assertEqual(self.read('.agents/dev-only.md'), b'dev\n')
        code, err, res = self.run_cmd(self.ctx(V2, version='1.1.0'), 'uninstall')
        self.assertEqual(code, 1)
        self.assertIn({'path': '.agents/dev-only.md', 'action': 'keep', 'reason': 'unknown to this version; left in place'},
                      res['actions'])
        self.assertEqual(self.read('.agents/dev-only.md'), b'dev\n')

    def test_newer_record_version_blocks_mutation_with_3(self):
        self.assertEqual(self.run_cmd(self.ctx(V1), 'init')[0], 0)
        r = self.record()
        r['lardva_version'] = '1.5.0'
        r['files']['.gemini/agents/a.md'] = {'category': 'external'}
        self.write('.agents/lardva.json', engine.serialize_record(r))
        for cmd in ('update', 'uninstall', 'init'):
            self.assertEqual(self.run_cmd(self.ctx(V1), cmd)[:2], (3, 'downgrade'), cmd)


class VersionTests(unittest.TestCase):
    def test_grammar(self):
        for v in ('0.0.0', '2.0.0', '10.20.30'):
            self.assertEqual(len(engine.version_tuple(v)), 3)
        for v in ('2.0', '02.0.0', '2.0.0-dev', 'v2.0.0', '2.0.0.1', ''):
            with self.assertRaises(ValueError):
                engine.version_tuple(v)
        self.assertGreater(engine.version_tuple('2.10.0'), engine.version_tuple('2.9.9'))


if __name__ == '__main__':
    unittest.main()
