"""Offline evidence mutations. No test opens a network connection or runs downloaded code."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import readback_010 as gate
from probe_host_010 import REVISION
from test_workflow_contracts import workflow
from verify_release import verify_release


class ReleaseReadbackTests(unittest.TestCase):
    def setUp(self):
        self.tag = 'community.example.hello-0.1.0'
        self.files = {self.tag + '.zip': b'pretend zip', 'manifest.json': b'{}\r\n', 'SHA256SUMS': b'fixed\r\n'}
        self.pins = {name: {'size': len(raw), 'sha256': gate.digest(raw)} for name, raw in self.files.items()}
        self.ref = {'ref': 'refs/tags/' + self.tag, 'object': {'type': 'commit', 'sha': gate.SOURCE}}
        assets = [dict(name=name, state='uploaded', size=pin['size'], digest='sha256:' + pin['sha256'],
                       browser_download_url=gate.OFFICIAL_RELEASE_PREFIX + self.tag + '/' + name)
                  for name, pin in self.pins.items()]
        self.release = dict(tag_name=self.tag, target_commitish=gate.SOURCE, assets=assets, immutable=True,
                            draft=False, prerelease=False, published_at='2026-01-01T00:00:00Z')

    def test_catalog_and_pre_upload_pins(self):
        pins = gate.inventory()
        self.assertEqual(13, sum(name.startswith('preset.feature.') for name in pins))
        self.assertEqual({'community.example.hello', gate.ECHO}, {n for n in pins if not n.startswith('preset.')})
        self.assertEqual(45, sum(map(len, pins.values())))

    def test_incomplete_inventory_or_wrong_version_rejected(self):
        index = gate.document(gate.ROOT / 'catalog/index.json')
        pins = gate.inventory()
        for mutate in (lambda rows: rows.pop(), lambda rows: rows[0].update(Version='1.0.0'),
                       lambda rows: rows[0].update(Sha256='f' * 64), lambda rows: rows.__setitem__(0, rows[1])):
            changed = copy.deepcopy(index)
            mutate(changed['Releases'])
            with self.subTest(mutation=mutate), patch.object(gate, 'document', side_effect=[pins, changed]):
                with self.assertRaises(ValueError):
                    gate.inventory()

    def test_wrong_catalog_hash_rejected(self):
        with patch.object(gate, 'INDEX_SHA', '0' * 64), self.assertRaisesRegex(ValueError, 'hash'):
            gate.inventory()

    def test_complete_publication(self):
        gate.validate_publication(self.tag, self.pins, [self.release], [self.ref])

    def test_missing_duplicate_and_retargeted_refs(self):
        for refs in ([], [self.ref] * 2, [dict(self.ref, object={'type': 'commit', 'sha': 'f' * 40})],
                     [dict(self.ref, object={'type': 'tag', 'sha': gate.SOURCE})]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                gate.validate_publication(self.tag, self.pins, [self.release], refs)

    def test_release_requires_positive_immutable_evidence(self):
        for mutate in (lambda r: r.pop('immutable'), lambda r: r.update(immutable=1), lambda r: r.update(immutable=False),
                       lambda r: r.update(target_commitish='main'), lambda r: r.update(tag_name='other-1.0.0'),
                       lambda r: r.update(draft=True), lambda r: r.update(prerelease=True),
                       lambda r: r.pop('published_at'), lambda r: r['assets'].pop(),
                       lambda r: r['assets'].__setitem__(1, r['assets'][0])):
            release = copy.deepcopy(self.release)
            mutate(release)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                gate.validate_publication(self.tag, self.pins, [release], [self.ref])

    def test_asset_identity(self):
        for key, value in [('digest', 'sha256:' + 'a' * 64), ('size', True), ('size', 1), ('state', 'new'),
                           ('name', 'wrong.zip'), ('browser_download_url', 'https://example.com/fake.zip')]:
            release = copy.deepcopy(self.release)
            release['assets'][0][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                gate.validate_publication(self.tag, self.pins, [release], [self.ref])

    def test_missing_or_tampered_files_and_rebuilt_line_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, raw in self.files.items():
                (root / name).write_bytes(raw)
            gate.check_files(root, self.pins)
            for name, raw in self.files.items():
                path = root / name
                path.unlink()
                with self.assertRaises(ValueError):
                    gate.check_files(root, self.pins)
                path.write_bytes(b'!' * len(raw))
                with self.assertRaises(ValueError):
                    gate.check_files(root, self.pins)
                path.write_bytes(raw)
            (root / 'manifest.json').write_bytes(b'{}\n')
            gate.check_files(root, self.pins, rebuild=True)
            with self.assertRaises(ValueError):
                gate.check_files(root, self.pins)

    def test_same_file_or_hard_link_cannot_prove_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'fixed.zip'
            archive.write_bytes(b'synthetic')
            alias = archive.with_name('alias.zip')
            alias.hardlink_to(archive)
            for second in (archive, alias):
                with self.assertRaisesRegex(ValueError, 'independent'):
                    verify_release(Path(tmp) / 'manifest.json', archive, second)

    def test_checkout_pins_and_blocking_steps(self):
        steps = workflow('tooling')['jobs']['native-tooling']['steps']
        expected = [('host-reference', 'bot-agent', 'c37c818a16a1b489c3a4d5f2c6d7a9dce42776e7'),
                    ('host-current', 'bot-agent', 'f19e9be960270d67b15aa0fad162353f01b27070'),
                    ('host-v010', 'bot-agent', REVISION), ('source-010', 'bot-agent-plugins', gate.SOURCE)]
        first_run = next(i for i, step in enumerate(steps) if 'run' in step)
        for folder, repo, sha in expected:
            checkout, = [s['with'] for s in steps[:first_run] if s.get('uses', '').startswith('actions/checkout@')
                         and s['with']['path'] == 'candidate/artifacts/' + folder]
            self.assertEqual(('ZhaoJun233/' + repo, sha), (checkout['repository'], checkout['ref']))
        for command in ['python tools/probe_host_010.py',
                        'python tools/readback_010.py --rebuild-before --output artifacts/readback-010']:
            step, = [s for s in steps if s.get('run') == command]
            self.assertEqual({'name', 'run'}, set(step))
