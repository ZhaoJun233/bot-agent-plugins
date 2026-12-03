# Catalog and Manifest Contract (.NET API 1 / SPI 2.0)

English | [简体中文](contract.md)

The canonical catalog index contains `SchemaVersion` (integer `1`) and `Plugins` (up to `1024` complete manifests). All JSON keys are PascalCase and unknown fields are strictly rejected (validated by [`schemas/manifest.schema.json`](../schemas/manifest.schema.json) and [`tools/validate.py`](../tools/validate.py)). Python workers use the separate `ApiVersion: 2` schema ([Python worker guide](python-worker.md)).

## Manifest Fields

| Field | Required | Meaning / Validation |
| :--- | :--- | :--- |
| `Id` | yes | 1–80 lowercase letters, digits, dots, or hyphens starting with a letter. Prohibits `system.*`, non-official `preset.*` (only official marketplace plugins may use `preset.feature.*`), consecutive/trailing dots, or reserved device names. |
| `Version` | yes | Exact SemVer `major.minor.patch` (optional prerelease), no ranges, `latest`, leading zeros, or build metadata. |
| `EntryAssembly` | yes | Safe relative `.dll` path (`<= 240` chars, no traversal or backslashes). |
| `EntryType` | yes | Fully qualified public concrete `IBotPlugin` type with a public parameterless constructor (`<= 512` chars). |
| `Sha256` | yes | 64 lowercase hex characters pinning the **entire ZIP file bytes**, non-placeholder. |
| `DownloadUrl` | yes | Pinned GitHub HTTPS release asset (`Id-Version` tag and `Id-Version.zip` asset); no credentials, queries, fragments, or `latest` redirects. |
| `ApiVersion` | yes | Integer `1` for `.NET` plugin manifests (SPI 2.0 capabilities are expressed via `2.0.0` shared contract versions and manifest capability blocks). |
| `TargetFramework` | no | Supports **`net8.0`** or **`net10.0`** (default `net8.0`; official SPI 2.0 plugins target `net10.0`). |
| `MinimumHostVersion` | no | `null` or 2–4 numeric components checked against the host assembly version. |
| `Permissions` | no | Up to 64 unique permission strings (`^[a-z][a-z0-9.-]{0,79}$`). **Disclosure only**, not a sandbox boundary. |
| `Dependencies` | no | Up to 64 fixed `{Id, Version}` pins; acyclic catalog dependency graph, no auto-downloading. |
| `Settings` | no | Up to 128 declarative settings definitions (supports optional `NumberConstraints`, no scripts/HTML). |
| `ToolApiVersion` | no | `1` for managed chat tool packages (enables cold-load `IToolContribution` validation). |
| `SharedContracts` | no | Shared business contracts referenced by the plugin (`ContractName`, `Version`, `Sha256`, `Owner`, e.g. `BotAgent.Media.Contracts`, `BotAgent.Profiles.Contracts`, `BotAgent.Quota.Contracts`). Never claim `BotAgent.Core` or `BotAgent.Plugin.Contracts`. |
| `Data` | no | Scoped isolated package storage declaration. |
| `Control` | no | Declarative control-plane binding (`IPluginControlModule`). |
| `Configuration` | no | Strongly bound `IPluginConfigurationDefinition` settings schema. |
| `Ui` | no | Sandboxed frontend static UI assets manifest (`web/` entries + SHA-256 digests, capped at `<= 4 MiB`). |
| `Adoption` / `ExclusiveResources` | no | Host adoption generation tracking and exclusive-resource conflict markers. |

Maximum serialized manifest length is `32768` characters.

## Setting Definitions

- Required: `Key`, `Label` (`<= 200` chars), `Type` (`string`, `boolean`, `number`, `secret`, or `select`).
- Optional: `DefaultValue` (`<= 4096` chars), `Required` (boolean), `Choices` (`<= 100` entries), `NumberConstraints` (min/max/integer hints for `number` fields). Secret defaults must be omitted or `null`; never publish real secrets.

## Archive & Lifecycle Rules

- **Archive Caps & Allowed Payloads**: Compressed `<= 32 MiB`, expanded `<= 128 MiB`, entries `<= 2048`, max file `<= 32 MiB`. Archives may contain only compiled plugin assemblies, declared `SharedContracts` DLLs, and declared `web/` static UI assets (`<= 4 MiB`). **`BotAgent.Core.dll` and `BotAgent.Plugin.Contracts.dll` are strictly forbidden** alongside native installers, symlinks, source files, or scripts.
- **Identity & Lifecycle**: Hosts validate SHA-256 before staging immutable releases; capable hosts hot-apply enable/upgrade/rollback/uninstall, whereas compatibility hosts require restart (the operation receipt is authoritative). Community plugins must set `IsPreset = false`.

See [`plugins/community.example.hello/1.0.1/manifest.json`](../plugins/community.example.hello/1.0.1/manifest.json) and the SPI 2.0 official plugin sources under [`plugins-src/`](../plugins-src/).
