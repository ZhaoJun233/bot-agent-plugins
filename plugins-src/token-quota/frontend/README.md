# 配额前端

TokenQuotaDialog.vue 持有配额页面、额度草稿、CAS 保存、原操作键核对与明确同键重试。presentation.ts 是标题、摘要与功能 ID 的来源；quotas.ts 持有 HTTP DTO、校验和三个客户端方法。组件只导入 Vue、本包源码及 sdk/ui 公开类型，不导入宿主 ZbaClient、配置页或全局状态。

宿主传入冻结的 QuotaClient 三方法视图，以及绑定身份和操作类型的 PluginUiBridge。通用弹窗负责焦点、Escape、背景隔离和回焦；插件开关仍由宿主管理配置版本与回执，包通过 description 插槽提供业务说明。开关的权限与插件 ID 由宿主固定，包只传 blocked 与 runtimeState。操作登记仅投影不可变 key/target/meta/state，保留原作用域的晚到结论，但身份或权限变化后不能登记新操作。桥中不含令牌、全局客户端或完整操作注册器。

在本目录执行 `npm ci --ignore-scripts --no-audit --no-fund` 和 `npm run build`，并将静态产物同步至插件 `web/` 目录（含 `module-ownership.json`）。构建需要同一相对布局中的 `sdk/ui`；Vue 3.5.45 是唯一外部运行依赖，其余公开 UI 契约为类型。构建守卫拒绝目录外源码和非 Vue 外部依赖。`.github/workflows/tooling.yml` 的 `native-tooling` job 会自动执行相同构建检查。

本包的静态 `web/` 产物与 `manifest.template.json` 中的 `Ui` 资源清单已支持在宿主 `/web/` 管理控制台中经 `origin === "null"` 沙箱 iframe 按代次独立加载。
