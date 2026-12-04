# BotAgent 插件 SDK 与测试工具指南（SPI 2.0）

简体中文 | [English](README.en.md)

本目录提供面向 `.NET 10`（SPI 2.0）与 `net8.0` 兼容插件的编译期 SDK 与共享契约：

1. **[`BotAgent.PluginApi`](BotAgent.PluginApi/BotAgent.PluginApi.csproj)**：多目标 **`net8.0;net10.0`** 编译期垫片。声明 `IBotPlugin`、`PluginCategory`、`PluginContext`；在 `net10.0` 下同时引用 `BotAgent.Plugin.Contracts` 并通过 [`HostApiSurface.cs`](BotAgent.PluginApi/HostApiSurface.cs) 暴露与宿主一致的类型转发与 SPI 2.0 表面（程序集名保持 `BotAgent.Core`，兼容 `1.0.0` 标识）。
2. **[`sdk/contracts/`](contracts/)（4 个 SPI `2.0.0` 契约工程，`net10.0`）**：
   - `BotAgent.Plugin.Contracts`：核心 SPI 2.0 契约（含 `ITurnContextContributor`、`ITurnDeliveryContributor`、`IPluginCommandContributor`、`IPluginEventContributor`、`IPluginScheduledJobContributor`、`IConversationLifecycleContribution` 等）。
   - `BotAgent.Media.Contracts`、`BotAgent.Profiles.Contracts`、`BotAgent.Quota.Contracts`：媒体、画像与配额共享业务契约（`Version = 2.0.0`）。
3. **[`sdk/ui/`](ui/README.md)**：供插件前端共享 `PluginUiBridge`、对话框与深浅主题变量的 TypeScript 契约。

## 本地构建与验证

```sh
# 构建全部 13 个官方 SPI 2.0 插件与 4 个契约工程
dotnet build OfficialPlugins.slnx -c Release

# 运行全部 13 个官方插件的 BotAgent.TestKit 合成校验（需指向宿主导出的 plugin-sdk 目录）
dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk

# 构建传统 net8.0 示例或模板
dotnet build examples/HelloPlugin/HelloPlugin.csproj -c Release
dotnet build templates/PluginTemplate/PluginTemplate.csproj -c Release -p:BotAgentCorePath=/absolute/path/to/BotAgent.Core.dll
dotnet run --project tests/ContractProbe -c Release -- sdk/BotAgent.PluginApi/bin/Release/net8.0/BotAgent.Core.dll examples/HelloPlugin/bin/Release/net8.0/HelloPlugin.dll
```

> **禁止打包**：**严禁**将 `BotAgent.Core.dll`、`BotAgent.Plugin.Contracts.dll` 或 `BotAgent.TestKit.dll` 复制到插件发布 ZIP 中；只有清单显式声明的业务共享契约 DLL（`Media` / `Profiles` / `Quota`）可随插件一起校验打包。运行时以宿主自身加载的程序集为准；在正式发布前请务必基于真实宿主 SDK 运行 [`ContractProbe`](../tests/ContractProbe/Program.cs) 或 [`OfficialPlugins.TestKitTests`](../tests/OfficialPlugins.TestKitTests/Program.cs)（`PluginSdkPath` 指向真实宿主 `plugin-sdk`）。

开源归属见 [NOTICE](../NOTICE) 与 [LICENSE](../LICENSE)。
