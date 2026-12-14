"""Check the frozen 0.1.0 inventory against builds and fresh public GitHub downloads."""
import argparse
from datetime import datetime
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

from generate_catalog import document, serialize, synchronize
from validate import OFFICIAL_RELEASE_PREFIX, ROOT
from probe_host_010 import HOST, SDK_SHA

SOURCE = 'aa83a6f5fe27da73910cc16a7086fa6f7b4c1e71'
CATALOG = 'b29902bb7572c3c8d7d9c1e267876857e2937317'
INDEX_SHA = '8aec4345f6e68c4a1430199163219aad52ec00cb18fa7951263bc3f47148c7cd'
INPUT_SHA = 'ef8033a4e1882aa9f6c814ed1df1bcf53bab942cf98b8cc1554976cd5f768a1f'
API = 'https://api.github.com/repos/ZhaoJun233/bot-agent-plugins/'
API_BY_ID = 'https://api.github.com/repositories/1435816661/'
PAGE_SIZE = 10
RAW = 'https://raw.githubusercontent.com/ZhaoJun233/bot-agent-plugins/'
ECHO = 'community.example.python-echo'
PUBLISHED_AT = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:[0-5]\d)', re.ASCII)
ASSET_LOCATION = re.compile(
    r'https://release-assets\.githubusercontent\.com/github-production-release-asset/1435816661/'
    r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\?[^#\s\\]+')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def manifest_path(plugin):
    return ROOT / ('python-plugins' if plugin == ECHO else 'plugins') / plugin / '0.1.0/manifest.json'


def inventory():
    path = ROOT / 'tools/releases-0.1.0.json'
    index = ROOT / 'catalog/index.json'
    pins = document(path)
    rows = document(index)['Releases']
    require(digest(path.read_bytes()) == INPUT_SHA and digest(index.read_bytes()) == INDEX_SHA,
            'Pre-upload inventory or catalog hash changed')
    require(len(pins) == len(rows) == 15 and set(pins) == {r['Id'] for r in rows}, 'Incomplete release inventory')
    for row in rows:
        plugin = row['Id']
        tag = plugin + '-0.1.0'
        name = tag + '.zip'
        assets = pins[plugin]
        require(set(assets) == {name, 'manifest.json', 'SHA256SUMS'}, 'Incomplete asset set ' + tag)
        require(row['Version'] == '0.1.0' and row['Sha256'] == assets[name]['sha256']
                and row['DownloadUrl'] == OFFICIAL_RELEASE_PREFIX + tag + '/' + name, 'Catalog mismatch ' + tag)
        manifest = manifest_path(plugin)
        data = document(manifest)
        require(data['MinimumHostVersion'] == '0.1.0' and all(data[k] == v for k, v in row.items()),
                'Archived manifest mismatch ' + tag)
    return pins


def unique(rows, key, expected):
    matches = [row for row in rows if row[key] == expected]
    require(len(matches) == 1, 'Missing or duplicate ' + expected)
    return matches[0]


def validate_publication(tag, pins, releases, refs):
    require(len(releases) == len(refs) == 1, 'Expected only the selected release and ref')
    ref = unique(refs, 'ref', 'refs/tags/' + tag)['object']
    release = unique(releases, 'tag_name', tag)
    require(ref['type'] == 'commit' and ref['sha'] == SOURCE and release['target_commitish'] == SOURCE,
            'Unexpected tag or release target ' + tag)
    require(release.get('immutable') is True and release.get('draft') is False
            and release.get('prerelease') is False, 'Unconfirmed release ' + tag)
    published = release.get('published_at')
    require(isinstance(published, str) and PUBLISHED_AT.fullmatch(published), 'Invalid published_at ' + tag)
    datetime.fromisoformat(published)
    require(len(release['assets']) == len(pins), 'Wrong asset count ' + tag)
    for name, pin in pins.items():
        asset = unique(release['assets'], 'name', name)
        require(asset['state'] == 'uploaded' and type(asset['size']) is int and asset['size'] == pin['size']
                and asset['digest'] == 'sha256:' + pin['sha256']
                and asset['browser_download_url'] == OFFICIAL_RELEASE_PREFIX + tag + '/' + name,
                'Asset metadata mismatch ' + tag + '/' + name)


def readback_request(url):
    return urllib.request.Request(url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'marketplace-readback'})


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, new_url):
        # Only the official release URL may hand off once to this repository's asset store.
        if (code != 302 or not req.full_url.startswith(OFFICIAL_RELEASE_PREFIX)
                or headers.get_all('Location') != [new_url] or not ASSET_LOCATION.fullmatch(new_url)):
            fp.close()
            raise ValueError('Unexpected readback redirect')
        return readback_request(new_url)


def download(url, limit):
    # All request URLs are constructed here from pinned identities, never supplied by a PR manifest.
    require(url.startswith((API, RAW, OFFICIAL_RELEASE_PREFIX)), 'Unexpected readback origin')
    with urllib.request.build_opener(ReleaseRedirect()).open(readback_request(url), timeout=30) as response:
        require(response.status == 200 and response.url.startswith('https://') and 'Content-Range' not in response.headers,
                'Unexpected download response')
        require(response.url == url or url.startswith(OFFICIAL_RELEASE_PREFIX) and ASSET_LOCATION.fullmatch(response.url),
                'Unexpected final readback URL')
        data = response.read(limit + 1)
        lengths = response.headers.get_all('Content-Length', [])
        require(not lengths or lengths == [str(len(data))], 'Incomplete download ' + url)
        links = response.headers.get_all('Link', [])
    require(len(data) <= limit, 'Oversize response ' + url)
    return data, links


def fetch(url, limit):
    return download(url, limit)[0]


def check_links(links, endpoint, page, last):
    expected = {}
    if page > 1:
        expected.update(prev=page - 1, first=1)
    if page < last:
        expected.update(next=page + 1, last=last)
    # GitHub emits numeric repository URLs. Verify every relation but never follow supplied URLs.
    parts = [part.strip() for header in links for part in header.split(',')]
    for base in (API_BY_ID, API):
        wanted = [f'<{base}{endpoint}?per_page={PAGE_SIZE}&page={number}>; rel="{rel}"'
                  for rel, number in expected.items()]
        if sorted(parts) == sorted(wanted):
            return
    raise ValueError(f'Unexpected pagination Link for {endpoint} page {page}')


def fetch_pages(output, endpoint, count):
    last = (count + PAGE_SIZE - 1) // PAGE_SIZE
    rows = []
    for page in range(1, last + 1):
        url = f'{API}{endpoint}?per_page={PAGE_SIZE}&page={page}'
        data, links = download(url, 2 ** 21)
        path = output / f'{endpoint}-{page}.json'
        path.write_bytes(data)
        check_links(links, endpoint, page, last)
        batch = document(path)
        require(isinstance(batch, list) and len(batch) == min(PAGE_SIZE, count - len(rows)),
                f'Unexpected {endpoint} count on page {page}')
        path.with_suffix('.links.json').write_text(serialize(links), encoding='utf-8', newline='\n')
        rows.extend(batch)
    (output / f'{endpoint}.json').write_text(serialize(rows), encoding='utf-8', newline='\n')
    return rows


def exact_index(rows, key, expected):
    require(isinstance(rows, list) and len(rows) == len(expected)
            and all(isinstance(row, dict) and isinstance(row.get(key), str) for row in rows),
            'Invalid inventory for ' + key)
    index = {row[key]: row for row in rows}
    require(index.keys() == expected, 'Missing, duplicate or unexpected ' + key)
    return index


def check_publications(output, pins):
    expected = {plugin + '-0.1.0' for plugin in pins}
    releases = exact_index(fetch_pages(output, 'releases', len(pins)), 'tag_name', expected)
    tags = exact_index(fetch_pages(output, 'tags', len(pins)), 'name', expected)
    # matching-refs is unpaginated. It also distinguishes direct commits from annotated tags.
    data, links = download(API + 'git/matching-refs/tags/', 2 ** 21)
    require(not links, 'Unexpected matching-refs pagination')
    path = output / 'refs.json'
    path.write_bytes(data)
    refs = exact_index(document(path), 'ref', {'refs/tags/' + tag for tag in expected})
    for plugin, assets in pins.items():
        tag = plugin + '-0.1.0'
        require(tags[tag]['commit']['sha'] == SOURCE, 'Unexpected tag target ' + tag)
        validate_publication(tag, assets, [releases[tag]], [refs['refs/tags/' + tag]])


def check_files(folder, pins, *, rebuild=False):
    require({p.name for p in folder.iterdir()} == set(pins), 'Unexpected files in ' + str(folder))
    for name, pin in pins.items():
        path = folder / name
        require(path.is_file() and not any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))
                and path.stat().st_size <= pin['size'], 'Invalid asset ' + str(path))
        data = path.read_bytes()
        if rebuild and not name.endswith('.zip'):
            # The original text assets were packaged on Windows. Never normalize downloaded bytes.
            data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
        require(len(data) == pin['size'] and digest(data) == pin['sha256'], 'Asset mismatch ' + str(path))


def verify_one(plugin, pins, fixed, downloaded):
    tag = plugin + '-0.1.0'
    name = tag + '.zip'
    manifest = manifest_path(plugin)
    check_files(downloaded, pins)
    require(document(downloaded / 'manifest.json') == document(manifest), 'Published manifest drift ' + tag)
    args = [sys.executable, ROOT / 'tools/verify_release.py', '--manifest', manifest,
            '--before', fixed / name, '--after', downloaded / name]
    print('>', subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, check=True, timeout=30)


def rebuild():
    source = ROOT / 'artifacts/source-010'
    sdk = HOST / 'src/BotAgent.Mcp/PythonWorkerSdk/botagent_worker.py'

    def command(*args):
        print('>', subprocess.list2cmdline(args), flush=True)
        subprocess.run(args, cwd=source, check=True, timeout=240)

    def git(*args):
        return subprocess.run(['git', *args], cwd=source, check=True, capture_output=True,
                              encoding='utf-8', timeout=30).stdout.strip()

    require(git('rev-parse', 'HEAD') == SOURCE and not git('status', '--porcelain', '--ignored'),
            'Expected a clean pinned release source')
    require(digest(sdk.read_bytes()) == SDK_SHA, 'Unexpected host SDK')
    command('dotnet', 'build', 'OfficialPlugins.slnx', '-c', 'Release')
    command(sys.executable, 'tools/build_official_releases.py', '--output', 'artifacts/fixed')
    command('dotnet', 'build', 'examples/HelloPlugin-0.1.0/HelloPlugin.csproj', '-c', 'Release')
    command(sys.executable, 'tools/package.py', '--input', 'examples/HelloPlugin-0.1.0/bin/Release/net8.0',
            '--manifest', 'examples/HelloPlugin-0.1.0/plugin.json', '--output', 'artifacts/fixed/community.example.hello')
    command(sys.executable, 'tools/package.py', '--input', 'examples/PythonEcho', '--sdk', sdk,
            '--manifest', 'examples/PythonEcho-0.1.0.manifest.json', '--output', 'artifacts/fixed/' + ECHO)
    return source / 'artifacts/fixed'


def readback(output, before=None):
    synchronize(ROOT, check=True)
    pins = inventory()
    output.mkdir(parents=True)
    rebuilt = rebuild()
    require({p.name for p in rebuilt.iterdir()} == set(pins), 'Incomplete pinned build')
    remote = fetch(RAW + CATALOG + '/catalog/index.json', 2 ** 21)
    require(digest(remote) == INDEX_SHA, 'Pinned remote catalog differs')
    (output / 'catalog.json').write_bytes(remote)
    check_publications(output, pins)
    report = []
    for plugin, assets in pins.items():
        tag = plugin + '-0.1.0'
        name = tag + '.zip'
        group = 'official-releases' if plugin.startswith('preset.feature.') else 'example-releases'
        check_files(ROOT / 'artifacts' / group / plugin, assets, rebuild=True)
        built = rebuilt / plugin
        check_files(built, assets, rebuild=True)
        fixed = built if before is None else before / plugin
        if before is not None:
            check_files(fixed, assets)
            require(not (built / name).samefile(fixed / name), 'Expected separate pre-upload archive')
        downloaded = output / plugin
        downloaded.mkdir()
        for filename, pin in assets.items():
            data = fetch(OFFICIAL_RELEASE_PREFIX + tag + '/' + filename, pin['size'])
            with (downloaded / filename).open('xb') as stream:
                stream.write(data)
        verify_one(plugin, assets, fixed, downloaded)
        report.append(dict(tag=tag, source=SOURCE, immutable=True, catalog=CATALOG, catalog_sha256=INDEX_SHA,
                           assets=assets, before='rebuild' if before is None else 'original',
                           before_sha256=digest((fixed / name).read_bytes()),
                           after_sha256=digest((downloaded / name).read_bytes()), verify_exit=0))
    (output / 'verified.json').write_text(serialize(report), encoding='utf-8', newline='\n')
    print(f'Verified {len(report)} immutable 0.1.0 releases, source={SOURCE} catalog={INDEX_SHA}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New directory for fresh downloads and evidence')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--before', type=Path, help='Require the original pre-upload directory')
    mode.add_argument('--rebuild-before', action='store_true', help='CI replay using the pinned clean rebuild')
    args = parser.parse_args()
    readback(args.output, args.before)
