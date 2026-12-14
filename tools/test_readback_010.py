"""Offline evidence mutations. No test opens a network connection or runs downloaded code."""
import copy
from email.message import Message
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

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

    def test_valid_publication_times(self):
        for value in ('2024-02-29T23:59:59Z', '2026-01-01T00:00:00.1234567+08:00', '2026-01-01T00:00:00-03:30'):
            with self.subTest(value=value):
                gate.validate_publication(self.tag, self.pins, [dict(self.release, published_at=value)], [self.ref])

    def test_invalid_publication_times(self):
        for value in (True, False, 1, None, {'x': 1}, ['x'], '', ' ', 'junk', '2026-01-01', '2026-01-01T00:00:00',
                      '2026-02-29T00:00:00Z', '2026-01-01T24:00:00Z', '2026-01-01T00:00:60Z',
                      '2026-01-01T12:00:00+24:00', '2026-01-01T12:00:00-01:60', '2026-01-01T00:00:00Z ',
                      '2026-01-01T00:00:00Z\n', '2026-01-01X12:00:00Z', '2026-01-01T00:00:00+00:00:01'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                gate.validate_publication(self.tag, self.pins, [dict(self.release, published_at=value)], [self.ref])

    def test_unrelated_publications_are_not_ignored(self):
        for tag in ('extra-0.1.0', 'community.example.hello-0.2.0'):
            extra = dict(self.release, tag_name=tag)
            ref = dict(self.ref, ref='refs/tags/' + tag)
            for releases, refs in (([extra], []), ([], [ref]), ([extra], [ref])):
                with self.subTest(tag=tag, releases=len(releases), refs=len(refs)), self.assertRaises(ValueError):
                    gate.validate_publication(self.tag, self.pins, [self.release, *releases], [self.ref, *refs])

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


class PublicationInventoryTests(unittest.TestCase):
    def setUp(self):
        self.pins = gate.inventory()
        self.rows = {'releases': [], 'tags': [], 'refs': []}
        for plugin, pins in self.pins.items():
            tag = plugin + '-0.1.0'
            assets = [dict(name=name, state='uploaded', size=pin['size'], digest='sha256:' + pin['sha256'],
                           browser_download_url=gate.OFFICIAL_RELEASE_PREFIX + tag + '/' + name)
                      for name, pin in pins.items()]
            self.rows['releases'].append(dict(tag_name=tag, target_commitish=gate.SOURCE, assets=assets,
                                              immutable=True, draft=False, prerelease=False, published_at='2026-01-01T00:00:00Z'))
            self.rows['tags'].append(dict(name=tag, commit={'sha': gate.SOURCE}))
            self.rows['refs'].append(dict(ref='refs/tags/' + tag, object={'type': 'commit', 'sha': gate.SOURCE}))

    def responses(self):
        for endpoint in ('releases', 'tags'):
            base = gate.API_BY_ID + endpoint + '?per_page=10&page='
            yield self.rows[endpoint][:10], [f'<{base}2>; rel="next", <{base}2>; rel="last"']
            yield self.rows[endpoint][10:], [f'<{base}1>; rel="prev"', f'<{base}1>; rel="first"']
        yield self.rows['refs'], []

    def check(self, responses):
        pages = [(json.dumps(rows).encode('utf-8'), links) for rows, links in responses]
        with tempfile.TemporaryDirectory() as tmp, patch.object(gate, 'download', side_effect=pages) as download:
            output = Path(tmp)
            gate.check_publications(output, self.pins)
            for key, rows in self.rows.items():
                self.assertEqual(rows, gate.document(output / (key + '.json')))
            return [call.args[0] for call in download.call_args_list]

    def test_exact_inventory_on_two_pages_in_independent_order(self):
        self.rows['tags'].reverse()
        self.rows['refs'].reverse()
        urls = self.check(self.responses())
        self.assertEqual([gate.API + endpoint + '?per_page=10&page=' + page
                          for endpoint in ('releases', 'tags') for page in ('1', '2')]
                         + [gate.API + 'git/matching-refs/tags/'], urls)

    def test_extra_missing_duplicate_or_substituted_rows(self):
        for key, field in [('releases', 'tag_name'), ('tags', 'name'), ('refs', 'ref')]:
            rows = self.rows[key]
            for tag in ('extra-0.1.0', 'community.example.hello-0.2.0'):
                extra = dict(rows[0], **{field: ('refs/tags/' if key == 'refs' else '') + tag})
                for tail in ([], [rows[0]], [extra], [rows[-1], extra], [None], [{}]):
                    with self.subTest(key=key, tag=tag, tail=len(tail)), self.assertRaises(ValueError):
                        with patch.dict(self.rows, {key: rows[:-1] + tail}):
                            self.check(self.responses())

    def test_incomplete_or_non_array_page(self):
        for page in range(5):
            for bad in ([], {}, None, {'truncated': True}, self.rows['tags'][:9]):
                pages = list(self.responses())
                pages[page] = bad, pages[page][1]
                with self.subTest(page=page, shape=type(bad)), self.assertRaises(ValueError):
                    self.check(pages)

    def test_missing_malformed_duplicate_foreign_or_inconsistent_links(self):
        for page in range(4):
            pages = list(self.responses())
            rows, links = pages[page]
            header = ', '.join(links)
            for bad in ([], [''], ['bad'], links * 2, [header.split(',')[0]],
                        [header.replace(gate.API_BY_ID, 'https://example.com/')],
                        [header.replace('page=10', 'page=20')], [header.replace('&page=', '&page=3')],
                        [header, f'<{gate.API_BY_ID}tags?per_page=10&page=3>; rel="next"']):
                pages[page] = rows, bad
                with self.subTest(page=page, links=bad), self.assertRaisesRegex(ValueError, 'Link'):
                    self.check(pages)
        pages = list(self.responses())
        pages[-1] = pages[-1][0], pages[0][1]
        with self.assertRaisesRegex(ValueError, 'matching-refs'):
            self.check(pages)

    def test_paginated_tag_and_direct_ref_targets_must_agree(self):
        for key, field in (('tags', 'commit'), ('refs', 'object')):
            with patch.dict(self.rows[key][-1][field], sha='0' * 40), self.assertRaises(ValueError):
                self.check(self.responses())

    def test_second_page_invalid_publication_times_block_inventory(self):
        for value in (True, 'junk', {'x': 1}, ' ', '2026-01-01', '2026-02-30T00:00:00Z'):
            with self.subTest(value=value), patch.dict(self.rows['releases'][-1], published_at=value):
                with self.assertRaises(ValueError):
                    self.check(self.responses())

    def test_truncated_json_and_transport_failures(self):
        url = gate.API + 'releases?per_page=10&page=1'
        for status, body, size in [(200, b'[]', 10), (200, b'[{', 2), (206, b'[]', 2)]:
            response = io.BytesIO(body)
            response.url, response.status, response.headers = url, status, Message()
            response.headers['Content-Length'] = str(size)
            response.headers['Link'] = next(self.responses())[1][0]
            with tempfile.TemporaryDirectory() as tmp, patch('urllib.request.OpenerDirector.open', return_value=response):
                with self.assertRaisesRegex(ValueError, 'Incomplete download|Expecting property name|Unexpected download'):
                    gate.fetch_pages(Path(tmp), 'releases', 15)
        for error in (HTTPError(url, 403, 'denied', {}, None), HTTPError(url, 503, 'unavailable', {}, None),
                      URLError('offline')):
            with patch('urllib.request.OpenerDirector.open', side_effect=error), self.assertRaises(URLError):
                gate.download(url, 1024)


class RedirectTests(unittest.TestCase):
    asset = gate.OFFICIAL_RELEASE_PREFIX + 'community.example.hello-0.1.0/manifest.json'
    store = ('https://release-assets.githubusercontent.com/github-production-release-asset/1435816661/'
             '00000000-0000-0000-0000-000000000001?example=1')
    api = gate.API + 'releases?per_page=10&page=1'
    raw = gate.RAW + gate.CATALOG + '/catalog/index.json'

    def check_chain(self, source, redirects, expected, *, accepted=False):
        requests = []

        def respond(request):
            requests.append(request.full_url)
            response = io.BytesIO(b'[]')
            response.headers = Message()
            response.info = lambda: response.headers
            response.url, response.msg = request.full_url, 'synthetic'
            status = 200
            if len(requests) <= len(redirects):
                status, *locations = redirects[len(requests) - 1]
                for location in locations:
                    response.headers['Location'] = location
            response.code = response.status = status
            return response

        with patch('urllib.request.HTTPSHandler.https_open', side_effect=respond), \
                patch('urllib.request.HTTPHandler.http_open', side_effect=respond):
            if accepted:
                self.assertEqual((b'[]', []), gate.download(source, 1024))
            else:
                with self.assertRaises(ValueError):
                    gate.download(source, 1024)
        self.assertEqual(expected, requests)

    def test_direct_downloads_and_single_repository_asset_handoff(self):
        for source in (self.api, self.raw, self.asset):
            self.check_chain(source, [], [source], accepted=True)
        self.check_chain(self.asset, [(302, self.store)], [self.asset, self.store], accepted=True)

    def test_untrusted_redirect_never_contacts_target(self):
        for source in (self.api, self.raw, self.asset):
            for target in ('https://example.com/', '//example.com/', 'http://example.com/', self.api, self.raw,
                           self.asset, '/other', self.store.replace('1435816661', '10001'),
                           self.store.replace('.com/', '.com.example.com/'), self.store.replace('.com/', '.com:443/'),
                           self.store.replace('.com/', '.com@example.com/'), self.store.replace('https:', 'http:'),
                           self.store.replace('0001?', '0001/../other?'), self.store + '#fragment'):
                with self.subTest(source=source, target=target):
                    self.check_chain(source, [(302, target)], [source])
        for source in (self.api, self.raw):
            self.check_chain(source, [(302, self.store)], [source])

    def test_asset_handoff_rejects_other_status_duplicate_location_and_further_redirects(self):
        for status in (301, 303, 307, 308):
            self.check_chain(self.asset, [(status, self.store)], [self.asset])
        self.check_chain(self.asset, [(302, self.store, 'https://example.com/')], [self.asset])
        for target in (self.store, 'https://example.com/'):
            self.check_chain(self.asset, [(302, self.store), (302, target)], [self.asset, self.store])

    def test_unknown_initial_origin_is_not_requested(self):
        for source in ('https://example.com/', self.store, self.api.replace('https:', 'http:')):
            self.check_chain(source, [], [])
