# BotAgent Plugin SDK & TestKit Guide (SPI 2.0)

English | [简体中文](README.md)

This directory provides the compile-time SDK shims and shared contract projects for `.NET 10` (SPI 2.0) and `net8.0` plugins:

1. **[`BotAgent.PluginApi`](BotAgent.PluginApi/BotAgent.PluginApi.csproj)**: Multi-targeted (`net8.0;net10.0`) compile-time API shim exposing `IBotPlugin`, `PluginCategory`, and `PluginContext` under assembly name `BotAgent.Core` (`1.0.0` compatibility identity). On `net10.0`, it references `BotAgent.Plugin.Contracts` and forwards the host SPI 2.0 surface via [`HostApiSurface.cs`](BotAgent.PluginApi/HostApiSurface.cs).
2. **[`sdk/contracts/`](contracts/) (4 SPI `2.0.0` contract projects targeting `net10.0`)**:
   - `BotAgent.Plugin.Contracts`: Core SPI 2.0 interfaces (`ITurnContextContributor`, `ITurnDeliveryContributor`, `IPluginCommandContributor`, `IPluginEventContributor`, `IPluginScheduledJobContributor`, `IConversationLifecycleContribution`, etc.).
   - `BotAgent.Media.Contracts`, `BotAgent.Profiles.Contracts`, and `BotAgent.Quota.Contracts` (`Version = 2.0.0`).
3. **[`sdk/ui/`](ui/README.md)**: TypeScript shared UI bridge types (`PluginUiBridge`) and theme tokens for sandboxed plugin UIs.

## Building & Testing Locally

```sh
# Build all 13 official SPI 2.0 plugins, PluginApi, and the 4 contract assemblies
dotnet build OfficialPlugins.slnx -c Release

# Run the full 13-plugin BotAgent.TestKit verification suite against a host plugin-sdk drop
dotnet run --project tests/OfficialPlugins.TestKitTests -c Release -p:PluginSdkPath=/absolute/path/to/plugin-sdk

# Build the legacy net8.0 example / template and verify ABI assignability
dotnet build examples/HelloPlugin/HelloPlugin.csproj -c Release
dotnet build templates/PluginTemplate/PluginTemplate.csproj -c Release -p:BotAgentCorePath=/absolute/path/to/BotAgent.Core.dll
dotnet run --project tests/ContractProbe -c Release -- sdk/BotAgent.PluginApi/bin/Release/net8.0/BotAgent.Core.dll examples/HelloPlugin/bin/Release/net8.0/HelloPlugin.dll
```

> **Never Bundle Host Assemblies**: Never place `BotAgent.Core.dll`, `BotAgent.Plugin.Contracts.dll`, or `BotAgent.TestKit.dll` inside a plugin ZIP; only explicitly declared business contract DLLs (`Media`, `Profiles`, `Quota`) belong alongside plugin assemblies. Always verify against a real host SDK via [`ContractProbe`](../tests/ContractProbe/Program.cs) or [`OfficialPlugins.TestKitTests`](../tests/OfficialPlugins.TestKitTests/Program.cs) before release.

MIT attribution is preserved in [NOTICE](../NOTICE) and [LICENSE](../LICENSE).
