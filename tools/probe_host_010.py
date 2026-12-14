"""Run after the historical tooling probes, using a separate published host checkout."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree

from generate_catalog import document
from validate import ROOT

HOST = ROOT / 'artifacts/host-v010'
REVISION = '7d321bc82e137d49e358c87c0027d692a55dcbbd'
SDK_SHA = '6459860e926101a14171771d2ea4f8695b2f19d923088ad56ebbd28242719560'
OUTPUT = ROOT / 'artifacts/compat-010'


def run(*args):
    print('>', subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, check=True, cwd=ROOT, timeout=300)


def check_checkout():
    def git(*args):
        return subprocess.run(['git', '-C', HOST, *args], check=True, capture_output=True,
                              encoding='utf-8', timeout=30).stdout.strip()

    sdk = HOST / 'src/BotAgent.Mcp/PythonWorkerSdk/botagent_worker.py'
    if (git('rev-parse', 'HEAD') != REVISION or git('status', '--porcelain', '--ignored')
            or ElementTree.parse(HOST / 'Directory.Build.props').findtext('.//Version') != '0.1.0'
            or hashlib.sha256(sdk.read_bytes()).hexdigest() != SDK_SHA):
        raise ValueError('Expected clean published host and pinned canonical SDK')
    print('Published host', REVISION, 'SDK', SDK_SHA, flush=True)
    return sdk


def contracts(core):
    probe = 'tests/ContractProbe/bin/Release/net10.0/ContractProbe.dll'
    for version, folder in [('0.1.0', 'HelloPlugin-0.1.0'), ('1.0.0', 'HelloPlugin'), ('1.0.1', 'HelloPlugin-1.0.1')]:
        run('dotnet', probe, '--published-010', core, f'examples/{folder}/bin/Release/net8.0/HelloPlugin.dll',
            'Marketplace.Examples.HelloPlugin', 'community.example.hello', version)
    manifests = sorted((ROOT / 'plugins').glob('preset.feature.*/0.1.0/manifest.json'))
    if len(manifests) != 13:
        raise ValueError('Expected all thirteen official 0.1.0 manifests')
    for path in manifests:
        m = document(path)
        folder = path.parents[1].name.removeprefix('preset.feature.')
        dll = ROOT / 'plugins-src' / folder / 'backend/bin/Release/net10.0' / m['EntryAssembly']
        run('dotnet', probe, '--official', core.parent, core, dll, m['EntryType'], m['Id'], '0.1.0')


def main():
    sdk = check_checkout()
    OUTPUT.mkdir()
    run('dotnet', 'build', HOST / 'src/BotAgent.Core/BotAgent.Core.csproj', '-c', 'Release')
    core = HOST / 'src/BotAgent.Core/bin/Release/net10.0/BotAgent.Core.dll'
    contracts(core)
    # Separate both intermediate and runtime outputs from the older net10 TestKit.
    kit = OUTPUT / 'sdk'
    tests = OUTPUT / 'tests'
    run('dotnet', 'build', HOST / 'src/BotAgent.TestKit/BotAgent.TestKit.csproj', '-c', 'Release', '-o', kit)
    # MSBuild can select the old bin/ assemblies ahead of HintPath even with a new output path.
    project = OUTPUT / 'project'
    shutil.copytree(ROOT / 'tests/OfficialPlugins.TestKitTests', project, ignore=shutil.ignore_patterns('bin', 'obj'))
    run('dotnet', 'build', project, '-c', 'Release', '-o', tests, f'-p:PluginSdkPath={kit}')
    for name in ('BotAgent.Core.dll', 'BotAgent.TestKit.dll', 'BotAgent.Plugin.Contracts.dll',
                 'BotAgent.Media.Contracts.dll', 'BotAgent.Profiles.Contracts.dll', 'BotAgent.Quota.Contracts.dll'):
        if (tests / name).read_bytes() != (kit / name).read_bytes():
            raise ValueError('TestKit runtime assembly differs from the published build: ' + name)
    run('dotnet', tests / 'OfficialPlugins.TestKitTests.dll')
    run(sys.executable, 'tools/package.py', '--input', 'examples/PythonEcho', '--manifest',
        'python-plugins/community.example.python-echo/0.1.0/manifest.json', '--sdk', sdk,
        '--output', OUTPUT / 'echo', '--check-catalog')
    run(sys.executable, 'tests/PythonExampleProbe/probe.py', '--sdk', sdk, '--current', OUTPUT / 'echo',
        'artifacts/python-echo-1.0.0-release', 'artifacts/python-echo-1.0.1-release')


if __name__ == '__main__':
    main()
