# BotAgent Plugin Marketplace

English | [简体中文](README.md)

The public, version-pinned, immutable release repository for official and community plugins targeting [BotAgent](https://github.com/ZhaoJun233/bot-agent). This is an independent marketplace repository, not a mirror of the host's commit history.

> [!CAUTION]
> **Execution & Security Model**: `.NET` plugins run inside the host process with full trust (**no sandbox**); Python plugins run in separate OS processes (also **not an OS sandbox**). SHA-256 digests verify byte integrity against a trusted catalog and do not prove code safety. Declared `Permissions` are informational disclosure only. Newly installed plugins start disabled; whether changes hot-apply or require restart is authoritative in the host operation receipt. Never install GitHub's auto-generated source archives.

---

## Repository Architecture (Current State)

| Area | Contents & Status |
| :--- | :--- |
| **13 Official `preset.feature.*` Plugin Sources** | Located under [`plugins-src/`](plugins-src/) (`digest`, `documents`, `knowledge`, `music`, `personal-todo`, `poke`, `profiles`, `scheduler`, `stickers`, `token-quota`, `vibes`, `voice`, `websearch`), built via [`OfficialPlugins.slnx`](OfficialPlugins.slnx):<br/>• `main` currently publishes `1.1.1` / `1.1.2` for `v1.5.x` hosts;<br/>• `dev` targets **.NET 10 + SPI `2.0.0`** (with 4 contract projects under [`sdk/contracts/`](sdk/contracts/)), verified by [`OfficialPlugins.TestKitTests`](tests/OfficialPlugins.TestKitTests/Program.cs) (13/13 plugins / 58 checks) and packaged deterministically by `tools/build_official_releases.py`. |
| **Catalogs & Community Feeds** | • **`.NET` Technical Feeds**: [`index.json`](index.json) and [`repository.json`](repository.json) currently advertise **14 plugins** (13 official feature plugins + `community.example.hello`);<br/>• **Python Worker Feeds**: [`python-repository.json`](python-repository.json) and [`python-presentation.json`](python-presentation.json) include `community.example.python-echo` (`1.0.0`, `1.0.1`);<br/>• **Presentation, Reviews & Governance**: [`presentation.json`](presentation.json) supplies Chinese metadata; [`reviews/`](reviews/) holds version- and hash-pinned maintainer reviews; [`catalog/builtins.json`](catalog/builtins.json) is empty (`0` bundled presets); [`governance.json`](governance.json) publishes `deprecated` / `withdrawn` / `revoked` entries. |

---

## Documentation Hub

| Document | Scope |
| :--- | :--- |
| [Catalog & Manifest Contract (`docs/contract.en.md`)](docs/contract.en.md) | Index/manifest/setting schemas, `net8.0`/`net10.0`, `SharedContracts`, `Ui` assets & archive limits |
| [SDK & Templates Guide (`sdk/README.en.md`)](sdk/README.en.md) | Multi-targeted `BotAgent.PluginApi`, 4 SPI 2.0 contract projects & `BotAgent.TestKit` usage |
| [Contributing & Release Checklist (`CONTRIBUTING.en.md`)](CONTRIBUTING.en.md) | Contributor-data / maintainer-review / tooling lanes, immutable releases & governance |
| [Security & Privacy Policy (`SECURITY.en.md`)](SECURITY.en.md) | In-process threat model, forbidden archive payloads & private vulnerability reporting |
| [Marketplace Operations Runbook (`docs/marketplace-operations.md`)](docs/marketplace-operations.md) | Single-maintainer gates, exact-SHA review workflow, release steps & governance refresh |
| [Python Worker Guide (`docs/python-worker.md`)](docs/python-worker.md) | API 2 manifests, separate Python feed, canonical host SDK & stdlib-only limits |
| [Repository Contract](docs/repository.md) · [Presentation Contract](docs/presentation.md) | Multi-version discovery/preview model (`repository.json`) & display metadata |

---

## Build and Verify Locally (Maintainer Tools)

Uses the exact **.NET SDK `10.0.101`** pinned in [global.json](global.json) (plus `.NET 8` runtime for legacy sample compatibility) and Python 3.12+/3.13. These are **maintainer/CI tools**, never runtime host steps:

```sh
python -m pip install -r tools/requirements.txt

# 1. Build all 13 official plugins + 4 SPI 2.0 contracts + PluginApi and produce deterministic ZIPs
dotnet build OfficialPlugins.slnx -c Release
python tools/build_official_releases.py --output artifacts/official-releases

# 2. Build legacy net8.0 example and run all schema/catalog/unit validators
dotnet build examples/HelloPlugin/HelloPlugin.csproj -c Release
python tools/validate.py
python tools/validate_repository.py
python tools/validate_presentation.py
python tools/generate_catalog.py --check
python -m unittest discover -s tools -p 'test_*.py'

# 3. Contract probe & BotAgent.TestKit verification (PluginSdkPath points to host plugin-sdk dir)
dotnet run --project tests/ContractProbe -c Release -- sdk/BotAgent.PluginApi/bin/Release/net8.0/BotAgent.Core.dll examples/HelloPlugin/bin/Release/net8.0/HelloPlugin.dll
dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk
```

> **Forbidden Host Assemblies**: `tools/validate.py` and CI reject any plugin ZIP containing `BotAgent.Core.dll` or `BotAgent.Plugin.Contracts.dll`. Compile-time shims/contracts belong in build environments only.

---

## Authoring a New Plugin

- **`.NET` Plugins**: Prefer **.NET 10 / SPI 2.0** using the [SDK guide](sdk/README.en.md) and `BotAgent.TestKit`; for legacy `net8.0` compatibility, copy [the minimal template](templates/PluginTemplate/Plugin.cs), choose a unique non-`preset.` / non-`system.` ID, and set `IsPreset = false`.
- **Python Workers**: Follow the [Python author guide](docs/python-worker.md) and [submission template](templates/PythonWorker/submission.template.json) with the host's canonical SDK.
- **Submission Flow**: Build and package deterministically with `tools/package.py` → submit `submissions/<id>/<version>.json` and regenerate catalogs with `tools/generate_catalog.py` → await maintainer review (`reviews/`) and fixed release asset verification before catalog merge.

License: MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
