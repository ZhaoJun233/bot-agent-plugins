# BotAgent 插件市场

简体中文 | [English](README.en.md)

面向 [BotAgent](https://github.com/ZhaoJun233/bot-agent) 的公开、版本锁定、不可变发布的官方与社区插件仓库。本仓库独立演进与发布，并非宿主提交历史的镜像。

> [!CAUTION]
> **执行模型与安全声明**：`.NET` 插件在宿主进程内以完全信任执行（**无沙箱隔离**）；Python 插件运行在独立子进程中（同样**不是 OS 沙箱**）。SHA-256 仅证实文件字节与目录一致，不证明代码安全；清单 `Permissions` 仅作信息披露，不构成强制隔离边界。新安装插件默认禁用，热应用或需重启均以宿主回执为准。严禁安装 GitHub 自动生成的源码归档包。

---

## 仓库双轨架构（当前状态）

| 板块 | 当前内容与说明 |
| :--- | :--- |
| **13 个官方 `preset.feature.*` 插件源码** | 位于 [`plugins-src/`](plugins-src/)（`digest`、`documents`、`knowledge`、`music`、`personal-todo`、`poke`、`profiles`、`scheduler`、`stickers`、`token-quota`、`vibes`、`voice`、`websearch`），由 [`OfficialPlugins.slnx`](OfficialPlugins.slnx) 统一构建：<br/>• `main` 目录当前提供 `1.1.1` / `1.1.2`（配合 `v1.5.x` 宿主）；<br/>• `dev` 分支已升级至 **.NET 10 + SPI `2.0.0`**（4 个契约工程位于 [`sdk/contracts/`](sdk/contracts/)），并接入 [`OfficialPlugins.TestKitTests`](tests/OfficialPlugins.TestKitTests/Program.cs)（13/13 插件 / 58 项校验）与 `tools/build_official_releases.py`。 |
| **正式目录与社区 Feed** | • **`.NET` 技术索引**：[`index.json`](index.json) 与 [`repository.json`](repository.json) 当前收录 **14 个已发布插件**（13 个官方功能插件 + `community.example.hello`）；<br/>• **Python Worker Feed**：[`python-repository.json`](python-repository.json) 与 [`python-presentation.json`](python-presentation.json) 已收录 `community.example.python-echo`（`1.0.0`、`1.0.1`）；<br/>• **展示、审核与治理**：[`presentation.json`](presentation.json) 提供中文展示与兼容性元数据；[`reviews/`](reviews/) 存放版本绑定审核记录；[`catalog/builtins.json`](catalog/builtins.json) 为空（原内置能力已全部迁出至官方市场）；[`governance.json`](governance.json) 发布 `deprecated` / `withdrawn` / `revoked` 治理状态。 |

---

## 核心文档导航

| 文档 | 内容说明 |
| :--- | :--- |
| [契约规范（`docs/contract.md`）](docs/contract.md) | 索引 / 清单 / 设置项 Schema 约束、`net8.0`/`net10.0`、`SharedContracts`、`Ui` 资产与压缩包限制 |
| [SDK 与模板指南（`sdk/README.md`）](sdk/README.md) | `BotAgent.PluginApi`（`net8.0;net10.0`）、4 个 SPI 2.0 契约工程与 `BotAgent.TestKit` 用法 |
| [贡献与发布清单（`CONTRIBUTING.md`）](CONTRIBUTING.md) | 投稿 data-only / 维护者 review / tooling 三通道流程、固定 Release 核验与治理规则 |
| [安全与隐私策略（`SECURITY.md`）](SECURITY.md) | 进程内威胁模型、禁打包规则与私密漏洞报告渠道 |
| [市场维护手册（`docs/marketplace-operations.md`）](docs/marketplace-operations.md) | 单维护者保护门、候选 SHA 核对、官方与社区发布及治理刷新 |
| [Python Worker 指南（`docs/python-worker.md`）](docs/python-worker.md) | API 2 清单、独立 Python Feed、宿主 canonical SDK 与标准库约束 |
| [仓库与展示契约](docs/repository.md) · [展示规范](docs/presentation.md) | `repository.json` 多版本候选预览模型与 `presentation.json` 规范 |

---

## 本地构建与验证（维护者工具）

请使用 [global.json](global.json) 锁定的 **.NET SDK `10.0.101`**（含 `.NET 8` 运行时以兼容历史示例）与 Python 3.12+/3.13；以下仅为**开发机 / CI 维护工具**，绝非宿主运行时安装步骤：

```sh
python -m pip install -r tools/requirements.txt

# 1. 构建 13 个官方插件 + 4 个 SPI 2.0 契约 + BotAgent.PluginApi，并打确定性包
dotnet build OfficialPlugins.slnx -c Release
python tools/build_official_releases.py --output artifacts/official-releases

# 2. 构建传统兼容示例（net8.0）并校验目录与 Schema 一致性
dotnet build examples/HelloPlugin/HelloPlugin.csproj -c Release
python tools/validate.py
python tools/validate_repository.py
python tools/validate_presentation.py
python tools/generate_catalog.py --check
python -m unittest discover -s tools -p 'test_*.py'

# 3. 契约探针与 BotAgent.TestKit 集成校验（PluginSdkPath 指向宿主发布的 SDK 目录）
dotnet run --project tests/ContractProbe -c Release -- sdk/BotAgent.PluginApi/bin/Release/net8.0/BotAgent.Core.dll examples/HelloPlugin/bin/Release/net8.0/HelloPlugin.dll
dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk
```

> **禁止打包宿主程序集**：`tools/validate.py` 与 CI 严禁任何插件 ZIP 内含 `BotAgent.Core.dll` 或 `BotAgent.Plugin.Contracts.dll`（编译器 SDK 仅用于构建，绝不可分发进插件包）。

---

## 开发新插件

- **`.NET` 插件**：推荐针对 **.NET 10 / SPI 2.0** 使用 [SDK 指南](sdk/README.md) 与 `BotAgent.TestKit` 开发；需要兼容早期 `net8.0` 宿主时可复制 [最小模板](templates/PluginTemplate/Plugin.cs)（选择非 `preset.` / 非 `system.` 唯一 ID，`IsPreset = false`）。
- **Python Worker 插件**：参考 [Python 作者指南](docs/python-worker.md) 与 [投稿模板](templates/PythonWorker/submission.template.json)，使用宿主同版 canonical SDK 打包。
- **提交流程**：本地构建并使用 `tools/package.py` 生成固定 ZIP 与真实 SHA-256 → 在 `submissions/<id>/<version>.json` 提交规范投稿并运行 `tools/generate_catalog.py` → 经维护者审核 `reviews/` 与发布固定 Release 后合并目录。

开源许可证：MIT，详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。
