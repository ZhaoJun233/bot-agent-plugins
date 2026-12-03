# Contributing and Release Checklist

English | [简体中文](CONTRIBUTING.md)

## 1. Official Plugins & Tooling (`tooling` lane)

1. Official `preset.feature.*` plugin sources live under `plugins-src/` and compile together with [`sdk/BotAgent.PluginApi`](sdk/README.en.md) and [`sdk/contracts/`](sdk/contracts/) (4 SPI `2.0.0` contract projects) via [`OfficialPlugins.slnx`](OfficialPlugins.slnx).
2. Changes to plugin code, contracts, `sdk/`, `tools/`, docs, or workflows travel in the **`tooling` lane** and must not mix catalog data edits (`submissions/`, `reviews/`, `governance/`, root generated catalogs) in the same PR.
3. Local build & verification:
   ```sh
   dotnet build OfficialPlugins.slnx -c Release
   python tools/build_official_releases.py --output artifacts/official-releases
   python tools/generate_catalog.py --check
   python -m unittest discover -s tools -p 'test_*.py'
   dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk
   ```
   When updating sandbox UI bundles (such as `token-quota` or `websearch`), rebuild inside each plugin's `frontend/` directory and sync the emitted assets into `web/`.

---

## 2. Community Contributor Data (`contributor` lane)

1. Start from the [SDK and templates](sdk/README.en.md). Pick a unique non-`preset.` / non-`system.` ID, fixed SemVer, and public source commit; build locally because the contributor-data lane never executes build scripts or plugins.
2. Package deterministically with `tools/package.py` (never bundle `BotAgent.Core.dll` or `BotAgent.Plugin.Contracts.dll`; declared `SharedContracts` DLLs and `web/` UI assets are validated explicitly):
   ```sh
   python tools/package.py --manifest submissions/community.example.hello/1.0.1.json --input examples/HelloPlugin-1.0.1/bin/Release/net8.0 --output artifacts/staging --check-catalog
   ```
3. Submit `submissions/<id>/<version>.json` conforming to [the submission schema](schemas/submission.schema.json) with real ZIP SHA-256 hashes (immutable once published), then regenerate catalogs:
   ```sh
   python tools/generate_catalog.py
   python tools/generate_catalog.py --check
   ```
4. Contributor CI reads candidate JSON using trusted base validators and a read-only token, rejecting reviews, governance, validators, workflows, and code changes. Passing validation checks syntax and hashes only—**never human approval or safety proof**.

---

## 3. Protected Maintainer Review & Releases (`maintainer` lane)

5. Maintainers inspect exact source commits, declared permissions, shared contracts, UI assets, and synthetic test evidence (`ContractProbe` and `OfficialPlugins.TestKitTests` execute in protected maintainer/tooling CI).
6. Record version- and hash-pinned reviews in `reviews/<id>/<version>.json` matching [the review schema](schemas/review.schema.json), and follow the [operations runbook](docs/marketplace-operations.md) (`marketplace-review` gate and `marketplace_gate.py premerge`).
7. Keep release tag `<Id>-<Version>` and asset `<Id>-<Version>.zip` immutable; verify pre-publish vs independently downloaded ZIPs with `tools/verify_release.py` before merging catalog updates:
   ```sh
   python tools/verify_release.py --manifest submissions/community.example.hello/1.0.1.json --before artifacts/staging/community.example.hello-1.0.1.zip --after artifacts/downloaded/community.example.hello-1.0.1.zip
   ```
   Never install GitHub auto-generated source archives.

---

## 4. Governance & Python Workers

- **Governance Ledger**: Maintainers edit [`governance/ledger.json`](governance/ledger.json) and regenerate [`governance.json`](governance.json) (`deprecated`, `withdrawn`, `revoked`; revoked tuples are permanent tombstones).
- **Python Workers**: Follow the [Python author/runtime guide](docs/python-worker.md) (strict `ApiVersion: 2`, dedicated `python-repository.json` feed, canonical host SDK packaging, stdlib-only runtime, and non-sandboxed process isolation).
