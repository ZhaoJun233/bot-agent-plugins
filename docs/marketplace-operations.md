# 市场维护手册

本流程面向单维护者。目录收录、CI 校验、人工审核、资产发布和宿主运行是不同证据；绿色工作流不能替代插件代码审核。正式 feed 只收录已发布且独立下载核验过的包，不能先合并占位下载地址。

## 一次性 bootstrap 与保护配置

1. 固定 bootstrap PR 的 base/head，完成生成器、原生测试、旧版及当前真实宿主 ABI 检查，并由维护者审核准确提交。bootstrap 同时引入工具和初始规范目录，是唯一的一次性混合变更；后续 PR 必须按下面三类分开。
2. 合并 bootstrap 后配置 main：要求 PR，必需状态为 GitHub Actions 的 `marketplace-gate`，要求基于最新 base；禁止强推和删除。要求他人批准的数量为 0，不要求单维护者无法满足的第二人审批。
3. 创建 `marketplace-review` environment，指定维护者为 required reviewer，允许 self-review，并按维护者决定保留管理员绕过审核。记录设置的 API 回读结果；文档和 YAML 不代表配置已经生效。
4. Actions 默认 token 保持 read。允许 GitHub Actions 创建 PR 的仓库开关也允许其提交 approve review；本工具仅创建/更新 PR，从不调用 approve、merge API。只有治理准备 job 获得 contents/pull-requests/issues/actions write，最终 gate job 仅有 statuses write。
5. 为新 Release 启用不可变发布。已有 Hello 1.0.0 不重新上传、不移动 tag，以原固定 SHA256 核验。不可变设置不追溯证明旧 Release 不可变。

## 三类 PR 和准确候选审核

| 路由 | 可改内容 | 校验 |
| --- | --- | --- |
| contributor | 规范投稿和对应生成目录 | 可信 base 校验器读取候选数据，不运行投稿代码 |
| maintainer | 审核、治理、内置资料及其生成结果 | 同上，额外比较历史撤销记录和治理时间 |
| tooling | 工具、schema、模板、示例源代码、文档、工作流 | 独立原生 CI；只读权限，无持久化凭据；仍需人工 gate |

工具和目录数据不能混在长期 PR 中。PR 校验器、路由及 workflow 均来自可信 base；tooling job 才运行候选代码。所有带鉴权的 checkout 在候选代码之前完成，凭据不保留。

公开仓库默认限制 `pull_request_target`。面向 main 的 `pull_request` 仅发无权限通知，不能作为校验成功的证据。默认分支上的 `Validate marketplace` 由 `workflow_run` 触发，不消费上游制品；通过 API 复核唯一开放 PR、来源仓库、分支及双方 SHA。复审时按 snapshot 输出核对 PR 和 SHA，并确认路由与 native 两个作业实际成功。该运行关联默认分支 SHA，不是候选状态；通知缺失、被改写、合并冲突、等待 fork 批准或默认分支变化时，不得据通知放行。首次引入时须先经独立人工 gate 安装到默认分支，再以单独的工具和数据 PR 验证自动链路。

通知、自动校验、维护者审核和复用的原生工作流均声明 `cache-mode: none`，禁止读写 Actions 缓存。原生作业同时关闭 setup-node 自动包管理器缓存。工具候选不会经默认分支缓存向后续作业传递数据。

每次审核从当前 main 显式 dispatch `maintainer-review.yml`，输入 `pr_number`、`base_sha`、`candidate_sha`。不要依赖机器人创建 PR 后自动触发的事件。准备 job 校验 PR 的实时 base/head；人工 environment gate 通过后，独立、无 checkout 的 job 再查一次，并只给准确 candidate SHA 写 `marketplace-gate`。候选或 base 变化须重新 dispatch 和批准。

合并前在已固定的可信 base checkout 中执行以下只读检查，然后以同一 head 合并；任何非零退出都停止合并：

~~~sh
python tools/marketplace_gate.py premerge --repository OWNER/REPO --pr NUMBER --base-sha FULL_BASE_SHA --candidate-sha FULL_HEAD_SHA
~~~

它重新核对 PR、Actions 写入的成功 gate，以及本次变更的治理时间。GitHub 的成功状态本身没有 24 小时自动失效机制，因此该合并前检查是维护步骤，不能仅凭网页上早前的绿灯合并。bootstrap 使用固定差异与人工审批，不宣称已有尚未安装的 gate。

## 源码、产物和目录发布

1. 独立源码 PR 合并得到 S；从 S 构建，并为构建输入、完整清单、ZIP、canonical SDK 记录 SHA256。显式传入打包输入/清单/输出，旧回归资产与新候选分目录存放。
2. 维护者审核固定 S 和产物 H；tag 指向 S，以固定文件名发布 Release。草稿可修复，公开后不替换同版本资产、不移动 tag；有误则停止目录发布并另发新版本。
3. 在独立目录下载刚发布的资产，核对完整清单与 ZIP 的哈希、大小和结构。目录 PR 此时仍保持未合并。
4. 添加 canonical submission、维护者 review 和生成目录，形成候选 C；`sourceRevision` 指向 S，不指向包含其自身证据的 C。review 绑定 ID、版本、源提交和 ZIP 哈希。C 的审核和 gate 另行记录。
5. 下载验证和 C 的候选检查通过后才合并目录。生成器会直接广告所有未被 withdrawn/revoked 的投稿，没有 pending 发布状态。

正式发行经独立下载验证后，用 `python tools/generate_catalog.py --release-index` 首次生成 `catalog/index.json`。它列出两个运行时的可安装固定版本、下载 URL 与 ZIP SHA-256，不替代仅限 .NET 的根 `index.json`。后续普通生成和 `--check` 均同步该清单。已下架版本通过既有治理记录从活动目录移除，原投稿、审核和归档清单保持不变。

Hello 1.0.0 的既有资产保持原样；Hello 1.0.1 与 Python 示例（`community.example.python-echo` 1.0.0/1.0.1）均已完成发布与审核并收录于各自目录。跨仓库规则以合成契约测试与 `OfficialPlugins.TestKitTests` 验证，不宣称已经完成真实外部作者演练。

## 治理刷新和失败处理

- 每天 UTC 01:00（北京时间 09:00）读取默认分支的远端治理 feed。发布满 72 小时，创建或更新唯一分支 `automation/governance-refresh` 的同一个待审 PR；仅改 `governance/ledger.json` 和 `governance.json` 的 `generatedAt`，其余字节不变。
- 先核对分支和 PR 的归属及差异。无法确认归属、有额外改动或默认分支变化时停止，保留现场；不 force push、不覆盖用户改动。已 squash 合并且核验为该流程产生的分支可以复用。
- 候选未超过 24 小时则保持同一 SHA，不重复 dispatch。按 main、base SHA、审核工作流、PR 号和完整候选 SHA 核验最新运行，只有仍在执行、等待或已成功的匹配运行才可返回待审。缺少记录、查询失败、结果截断或最新运行失败时保持 `refresh_blocked` 和告警。维护者核对真实运行后，必要时按同一组准确输入手动派发，下一轮确认匹配运行后才恢复。超过 24 小时则生成新 SHA、重跑验证、重新人工批准。过期批准不能被沿用。
- 远端超过 120 小时未刷新、HTTP 失败、解析失败和源数据不一致分别记录状态；仅状态变化时在同一运营 issue 中提醒，恢复时通知。准备了本地 PR 不等于远端已经发布，不能因此停止告警。
- 不自动 approve、merge 或撤销正常示例包。真实演练要保留创建 PR、显式 dispatch、候选检查与最终远端下载的记录。撤销测试使用隔离合成治理源；目录修复不能删除历史 tombstone，包回滚不能自动逆转用户数据。

## 原生检查与验收记录

运行 `dotnet build OfficialPlugins.slnx -c Release`、`python tools/build_official_releases.py`、`python tools/generate_catalog.py --check`、`python -m unittest discover -s tools -p 'test_*.py'`，构建 Hello 和模板，执行工作流中的 `ContractProbe` 与 `OfficialPlugins.TestKitTests` 探针。固定包另用 `tools/verify_release.py` 对比发布前和独立下载副本，不能把同一文件传两次当成网络发布证明。

交付记录逐项写明：源码/目录提交、SDK 与包哈希、用户批准、真实 Release URL、Windows/Linux 原生命令和退出码、合成/真实范围及未通过项。仓库设置、治理演练、宿主界面和生命周期各有独立证据；不得由目录单测推断整个市场验收完成。

## 已发布 0.1.0 的兼容性与只读回读

按 `tooling.yml` 准备独立干净检出，先完成原有构建、打包、历史宿主与协议测试。额外的两个固定检出均在运行候选代码前完成，不保留凭据。以下步骤无发布权限，无需提供令牌，任何失败均阻断验证。

1. `python tools/probe_host_010.py` 核对 `artifacts/host-v010` 的宿主提交 `7d321bc82e137d49e358c87c0027d692a55dcbbd`、版本和 SDK 原始字节。使用独立的 Core、TestKit 及 Python Echo 输出运行契约和协议。Hello 在该通道按已发布宿主的 `PluginPackageLoader` 规则共享 Core，旧 net8 和 net10 探针仍按原规则运行。
2. `python tools/readback_010.py --rebuild-before --output artifacts/readback-010` 从 `artifacts/source-010` 的 `aa83a6f5fe27da73910cc16a7086fa6f7b4c1e71` 重建 13 个官方包和两个示例。当前候选构建与固定重建均需匹配 `tools/releases-0.1.0.json` 的上传前记录。仅重建的两类文本配件按原始 Windows 行尾复算，ZIP、原件与下载文件均逐字节核验。目录快照为 `b29902bb7572c3c8d7d9c1e267876857e2937317` 的 `catalog/index.json`。新增版本或变更活动目录时，须先审查新的清单与快照，保留历史证据。
3. 维护者签收时在全新副本改用 `python tools/readback_010.py --before <上传前原件根目录> --output <全新下载目录>`。每个 `<根目录>/<插件 ID>/` 必须有版本 ZIP、`manifest.json` 和 `SHA256SUMS`。两种模式均回读公开标签和正式不可变 Release，独立下载全部 45 个文件，逐包调用 `verify_release.py --manifest … --before … --after …`，全部通过才生成 `verified.json`。CI 的 `rebuild` 表示复现固定字节，原件签收记录为 `original`。不执行下载内容。网络错误、缺证或任一摘要不符时保留现场并停止，禁止复用旧下载目录。

当前签收范围是公开可见的全部 Release 和标签。两份列表按每页 10 项分别读取，核对两页的 `Link` 和 10 + 5 条记录，保存各页响应、链接和合并结果。另用不分页的 `git/matching-refs/tags/` 复核标签直接指向源码提交。三份名单都必须与固定的 15 项逐一对应，缺页、截断、重复或额外项均阻断签收。即使是同一插件的后续版本，也须先审查并更新清单、目录快照和校验规则，不按版本后缀过滤。

`published_at` 必须是含日期、时分秒和时区的有效时间戳，接受 `Z` 或 `±HH:MM`，秒可含小数。API 与原始目录请求禁止跳转。仅正式发行资产允许一次 302 跳转到本仓库对应的 GitHub 资产存储路径，发出请求前核对目标。若下载服务变更域名或路径，需先复核来源规则。
