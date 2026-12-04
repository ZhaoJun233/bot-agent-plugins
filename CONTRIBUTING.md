# 贡献与发布清单

简体中文 | [English](CONTRIBUTING.en.md)

## 一、官方插件源码与工具链（`tooling` 通道）

1. 本仓库托管的 13 个 `preset.feature.*` 官方功能插件源码位于 `plugins-src/`，随 [`sdk/BotAgent.PluginApi`](sdk/README.md) 与 [`sdk/contracts/`](sdk/contracts/)（4 个 SPI `2.0.0` 契约工程）通过 [`OfficialPlugins.slnx`](OfficialPlugins.slnx) 统一编译。
2. 改动插件源码、契约、`sdk/`、`tools/`、文档或工作流属于 **`tooling` 通道**，不得在同一 PR 中混改 `submissions/`、`reviews/`、`governance/` 或根目录生成目录 JSON。
3. 本地构建与全量校验：
   ```sh
   dotnet build OfficialPlugins.slnx -c Release
   python tools/build_official_releases.py --output artifacts/official-releases
   python tools/generate_catalog.py --check
   python -m unittest discover -s tools -p 'test_*.py'
   dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk
   ```
   若需更新独立前端（如 `token-quota` / `websearch`），请在对应 `frontend/` 目录完成构建并将产物同步至插件 `web/` 目录。

---

## 二、社区投稿数据通道（`contributor` 通道）

1. 使用 [SDK 与模板](sdk/README.md) 选择非 `preset.` / 非 `system.` 唯一 ID、固定 SemVer 及公开源码提交，在本地完成构建；投稿数据通道不执行也不接纳构建脚本或工作流。
2. 使用 [离线打包工具](tools/package.py) 打包（`--manifest` 指向规范投稿 JSON 或清单，`--input` 指向预编译输出目录，可通过 `--archive-layout` / `Ui` 规则声明 `SharedContracts` 与 `web/` UI 资产；**严禁**包含 `BotAgent.Core.dll` 或 `BotAgent.Plugin.Contracts.dll`）：
   ```sh
   python tools/package.py --manifest submissions/community.example.hello/1.0.1.json --input examples/HelloPlugin-1.0.1/bin/Release/net8.0 --output artifacts/staging --check-catalog
   ```
3. 唯一投稿入口为 `submissions/<id>/<version>.json`（遵守 [投稿 schema](schemas/submission.schema.json)），新版本先打包再将真实 ZIP SHA-256 写入投稿，禁止改写已发布的旧版本技术清单；随后运行生成并提交：
   ```sh
   python tools/generate_catalog.py
   python tools/generate_catalog.py --check
   ```
4. 投稿 CI 仅从可信 base 读取校验器与 schema，用只读令牌读取候选 JSON（不执行插件、不访问 `reviews/`/`governance/`）。校验全绿仅代表格式与哈希结构合法，不代表人工代码审核或安全背书。

---

## 三、维护者审核与固定资产（`maintainer` 通道）

5. 维护者人工核对准确源码 commit、版本、权限声明、共享契约、`Ui` 资源与合成测试证据（`ContractProbe` 与 `OfficialPlugins.TestKitTests` 在受保护维护者 CI 中运行）。
6. 在 `reviews/<id>/<version>.json` 写入版本与 ZIP 哈希绑定的审核记录（[审核 schema](schemas/review.schema.json)），按 [维护手册](docs/marketplace-operations.md) 走单维护者 `marketplace-review` gate 与 `marketplace_gate.py premerge` 检查。
7. 固定 tag `<Id>-<Version>` 与资产 `<Id>-<Version>.zip` 发布后不可覆盖；用 [固定资产校验器](tools/verify_release.py) 核对发布前与独立下载后的 ZIP 一致后，再合并目录 PR：
   ```sh
   python tools/verify_release.py --manifest submissions/community.example.hello/1.0.1.json --before artifacts/staging/community.example.hello-1.0.1.zip --after artifacts/downloaded/community.example.hello-1.0.1.zip
   ```
   切勿安装 GitHub 自动生成的源码压缩包。

---

## 四、治理与 Python Worker

- **治理账本**：维护者编辑 [`governance/ledger.json`](governance/ledger.json) 后由 `generate_catalog.py` 生成 [`governance.json`](governance.json)（`deprecated` / `withdrawn` / `revoked`，其中 `revoked` 为永久安全墓碑不可删改）。
- **Python 工作进程**：参见 [Python 作者与运行时指南](docs/python-worker.md)（严格 `ApiVersion: 2`、独立 `python-repository.json` Feed、宿主同版 canonical SDK、标准库限定与独立进程隔离边界）。
