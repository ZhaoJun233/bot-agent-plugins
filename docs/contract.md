# 插件目录与清单契约（.NET API 1 / SPI 2.0）

简体中文 | [English](contract.en.md)

规范的索引（Index）对象严格包含 `SchemaVersion`（整数 1）与 `Plugins`（完整清单数组，最多 1024 项）。JSON 键名采用 PascalCase，严格拒绝未知字段（校验规范见 [`schemas/manifest.schema.json`](../schemas/manifest.schema.json) 与 [`tools/validate.py`](../tools/validate.py)）。Python Worker 插件使用独立的 `ApiVersion: 2` Schema（见 [Python Worker 指南](python-worker.md)）。

## 清单字段（Manifest fields）

| 字段 | 必填 | 含义与校验规则 |
| :--- | :--- | :--- |
| `Id` | 是 | 1–80 个小写字母、数字、点号或连字符，以字母开头。禁止 `system.*` 前缀、非官方 `preset.*` 前缀（仅官方市场功能插件允许 `preset.feature.*`）、连续点号、末尾点号或系统保留设备名。 |
| `Version` | 是 | 严格 `major.minor.patch`（可选预发布标识），禁止范围、`latest`、前导零数值或构建元数据。 |
| `EntryAssembly` | 是 | 安全相对 `.dll` 路径（≤ 240 字符，禁止路径穿越/反斜杠）。 |
| `EntryType` | 是 | 实现 `IBotPlugin` 的公共具体类全限定名，具备公共无参构造函数（≤ 512 字符）。 |
| `Sha256` | 是 | 锁定**整个 ZIP 压缩包字节**的 64 位小写十六进制哈希，禁止占位符。 |
| `DownloadUrl` | 是 | 固定的 GitHub HTTPS Release 资产链接（Tag 与资产为 `Id-Version` / `Id-Version.zip`），禁止凭据、查询参数、`#` 或 `latest` 重定向。 |
| `ApiVersion` | 是 | 整数 `1`（`.NET` 插件清单版本标识；SPI 2.0 通过 2.0.0 共享契约程序集版本与能力字段体现）。 |
| `TargetFramework` | 否 | 支持 **`net8.0`** 或 **`net10.0`**（默认 `net8.0`；官方 SPI 2.0 插件统一为 `net10.0`）。 |
| `MinimumHostVersion` | 否 | `null` 或 2–4 段版本号，与宿主程序集版本比对。 |
| `Permissions` | 否 | 最多 64 个唯一权限字符串（`^[a-z][a-z0-9.-]{0,79}$`）。**仅供信息披露**，不是沙箱隔离边界。 |
| `Dependencies` | 否 | 最多 64 个固定 `{Id, Version}` 对象；无自引用与环路，不自动联网下载。 |
| `Settings` | 否 | 最多 128 个声明式设置项定义（支持可选 `NumberConstraints` 数值边界约束，无脚本/HTML）。 |
| `ToolApiVersion` | 否 | 声明支持托管聊天工具的包设为 `1`（触发宿主冷加载验证 `IToolContribution`）。 |
| `SharedContracts` | 否 | 声明引用的宿主共享业务契约（`ContractName`、`Version`、`Sha256`、`Owner`；例如 `BotAgent.Media.Contracts`、`BotAgent.Profiles.Contracts`、`BotAgent.Quota.Contracts`）。禁止在其中声明宿主 `BotAgent.Core` 或 `BotAgent.Plugin.Contracts`。 |
| `Data` | 否 | 包隔离持久化声明（如存储空间标识与配额上限）。 |
| `Control` | 否 | 声明式控制面模块集成（如 `IPluginControlModule`、受控端点绑定）。 |
| `Configuration` | 否 | `IPluginConfigurationDefinition` 强绑定配置字段映射。 |
| `Ui` | 否 | 独立沙箱前端静态资源清单（`web/` 目录下文件与各自 SHA-256 摘要，总额度限制 ≤ 4 MiB）。 |
| `Adoption` / `ExclusiveResources` | 否 | 宿主采纳代次标记与独占资源冲突声明。 |

清单序列化长度上限为 32768 字符（缺省可选数组在目录规范化后视为空数组 `[]`）。

## 设置项定义（Setting definitions）

- 必填：`Key`、`Label`（≤ 200 字符）、`Type`（`string` / `boolean` / `number` / `secret` / `select`）。
- 可选：`DefaultValue`（≤ 4096 字符）、`Required`（布尔）、`Choices`（≤ 100 项）、`NumberConstraints`（仅适用于 `number` 类型的最小/最大值与步长/整数约束）。`secret` 默认值必须省略或为 `null`；严禁写入真实密钥。

## 压缩包与生命周期（Archive and lifecycle）

- **包大小与白名单载荷**：压缩后 ≤ 32 MiB，解压后 ≤ 128 MiB，总条目 ≤ 2048，单文件 ≤ 32 MiB。ZIP 内仅允许插件自身编译产物（`.dll`）、声明对应的 `SharedContracts` DLL（如有）以及声明对应的 `web/` UI 静态资源（≤ 4 MiB）；**严禁包含 `BotAgent.Core.dll`、`BotAgent.Plugin.Contracts.dll`**、安装器、符号链接、源码或安装后脚本。
- **身份与生命周期**：宿主校验完整 ZIP SHA-256 后暂存不可变版本；支持热应用的宿主可在启用/升级/回滚/卸载时热加载，兼容宿主需重启（以操作回执为准）。社区插件必须 `IsPreset = false`，官方市场插件为 `preset.feature.*` + `OfficialPresetPolicy` 受控权限收口。

参见示例清单 [`plugins/community.example.hello/1.0.1/manifest.json`](../plugins/community.example.hello/1.0.1/manifest.json) 与官方 SPI 2.0 模板 [`plugins-src/`](../plugins-src/)。
