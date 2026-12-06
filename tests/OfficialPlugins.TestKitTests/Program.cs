// Synthetic BotAgent.TestKit verification covering all 13/13 official SPI 2.0 feature plugins.
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;
using BotAgent.Domain.Messaging;
using BotAgent.Domain.Ops;
using BotAgent.Domain.Permissions;
using BotAgent.Domain.Platforms;
using BotAgent.Domain.Plugins;
using BotAgent.Domain.Ports;
using BotAgent.Plugins.Execution;
using BotAgent.Plugins.Net;
using BotAgent.Services.Net;
using BotAgent.Services.Poke;
using BotAgent.Services.Stickers;
using BotAgent.Services.Tools;
using BotAgent.TestKit;

var repoRoot = ResolveRepoRoot();
var clock = new FakeClock();
var adapter = new FakePlatformAdapter(
    new PlatformContext(PlatformId.Local),
    PlatformCapabilities.Local,
    displayName: "Marketplace TestKit",
    tag: "local",
    clock: clock);

var checks = 0;
void Check(bool ok, string label)
{
    if (!ok) throw new InvalidOperationException("OFFICIAL_TESTKIT_FAILED: " + label);
    checks++;
}

async Task<(AssemblyLoadContext Ctx, IBotPlugin Plugin, IPluginContributionSource Source)> LoadAsync(
    string folder, string assemblyName, string entryType, TestServices? services = null)
{
    var manifestPath = Path.Combine(repoRoot, "plugins-src", folder, "manifest.template.json");
    using var manifestDoc = JsonDocument.Parse(File.ReadAllText(manifestPath));
    var expectedVersion = manifestDoc.RootElement.GetProperty("Version").GetString()
        ?? throw new InvalidOperationException($"Missing Version in {manifestPath}");
    var dll = Path.Combine(repoRoot, "plugins-src", folder, "backend", "bin", "Release", "net10.0", assemblyName + ".dll");
    if (!File.Exists(dll)) throw new FileNotFoundException("Built plugin DLL missing: " + dll);
    var ctx = new PluginLoadContext(Path.GetDirectoryName(dll)!);
    var asm = ctx.LoadFromAssemblyPath(dll);
    var type = asm.GetType(entryType, throwOnError: true)!;
    var plugin = (IBotPlugin)Activator.CreateInstance(type)!;
    Check(plugin.Version == expectedVersion, $"{plugin.Id} reports Version {expectedVersion} (actual={plugin.Version})");
    await plugin.InitializeAsync(new PluginContext(services ?? new TestServices(clock), null), CancellationToken.None);
    var source = plugin as IPluginContributionSource
        ?? throw new InvalidOperationException($"{plugin.Id} missing IPluginContributionSource");
    return (ctx, plugin, source);
}

// 1. Write-tool ToolCategory upgrades (ADR-0007 / ADR-0011)
var writeChecks = new (string Folder, string Asm, string Type, (string ToolId, ToolCategory Expected)[] Tools)[]
{
    ("knowledge", "BotAgent.Package.Knowledge", "BotAgent.Packages.Knowledge.KnowledgePackagePlugin",
        [("kb.search", ToolCategory.ConversationRead), ("kb.save", ToolCategory.KnowledgeWrite), ("kb.forget", ToolCategory.KnowledgeWrite)]),
    ("scheduler", "BotAgent.Package.Scheduler", "BotAgent.Packages.Scheduler.SchedulerPackagePlugin",
        [("reminder.list", ToolCategory.ConversationRead), ("reminder.create", ToolCategory.SchedulerWrite), ("reminder.pause", ToolCategory.SchedulerWrite), ("reminder.delete", ToolCategory.SchedulerWrite)]),
    ("personal-todo", "BotAgent.Package.PersonalTodo", "BotAgent.Packages.Todo.PersonalTodoPackagePlugin",
        [("todo.list", ToolCategory.ConversationRead), ("todo.add", ToolCategory.TodoWrite), ("todo.complete", ToolCategory.TodoWrite), ("todo.delete", ToolCategory.TodoWrite)]),
};

foreach (var (folder, asm, type, expectedTools) in writeChecks)
{
    var (ctx, plugin, source) = await LoadAsync(folder, asm, type);
    try
    {
        var toolContrib = source.GetContribution(typeof(IToolContribution)) as IToolContribution
            ?? throw new InvalidOperationException($"{plugin.Id} missing IToolContribution");
        var byId = toolContrib.DescribeTools().ToDictionary(t => t.Spec.Id, t => t.Spec.Category, StringComparer.Ordinal);
        foreach (var (toolId, expectedCat) in expectedTools)
        {
            Check(byId.TryGetValue(toolId, out var actual) && actual == expectedCat,
                $"{plugin.Id} {toolId} has category {expectedCat} (actual={actual})");
        }
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally
    {
        ctx.Unload();
    }
}

// 2. IConversationLifecycleContribution across all 9 lifecycle plugins
var lifecyclePlugins = new (string Folder, string Asm, string Type)[]
{
    ("digest", "BotAgent.Package.Digest", "BotAgent.Packages.Digest.DigestPackagePlugin"),
    ("knowledge", "BotAgent.Package.Knowledge", "BotAgent.Packages.Knowledge.KnowledgePackagePlugin"),
    ("music", "BotAgent.Package.Music", "BotAgent.Packages.Music.MusicPackagePlugin"),
    ("poke", "BotAgent.Package.Poke", "BotAgent.Packages.Poke.PokePackagePlugin"),
    ("profiles", "BotAgent.Package.Profiles", "BotAgent.Packages.Profiles.ProfilesPackagePlugin"),
    ("stickers", "BotAgent.Package.Stickers", "BotAgent.Packages.Stickers.StickersPackagePlugin"),
    ("vibes", "BotAgent.Package.Vibes", "BotAgent.Packages.Vibes.VibesPackagePlugin"),
    ("voice", "BotAgent.Package.Voice", "BotAgent.Packages.Voice.VoicePackagePlugin"),
    ("websearch", "BotAgent.Package.WebSearch", "BotAgent.Packages.WebSearch.ResearchControlPlugin"),
};

foreach (var (folder, asm, type) in lifecyclePlugins)
{
    var (ctx, plugin, source) = await LoadAsync(folder, asm, type);
    try
    {
        var lifecycle = source.GetContribution(typeof(IConversationLifecycleContribution)) as IConversationLifecycleContribution;
        Check(lifecycle is not null, $"{plugin.Id} exposes IConversationLifecycleContribution");
        TestKitHarness.NotifyConversationDeleted(lifecycle!, "group:10001");
        checks++;
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally
    {
        ctx.Unload();
    }
}

// 3. FakeClock deterministic cooldown + lifecycle purge on poke & stickers
{
    var (ctx, plugin, source) = await LoadAsync("poke", "BotAgent.Package.Poke", "BotAgent.Packages.Poke.PokePackagePlugin");
    try
    {
        var poke = (IPokePolicy)source.GetContribution(typeof(IPokePolicy))!;
        var lifecycle = (IConversationLifecycleContribution)source.GetContribution(typeof(IConversationLifecycleContribution))!;
        var first = poke.EvaluateInbound("group:10001", 10002, 60, clock.UtcNow);
        clock.Advance(TimeSpan.FromSeconds(10));
        var second = poke.EvaluateInbound("group:10001", 10002, 60, clock.UtcNow);
        Check(first.ShouldReply && !second.ShouldReply, "poke cooldown enforced under FakeClock");

        TestKitHarness.NotifyConversationDeleted(lifecycle, "group:10001");
        var afterDelete = poke.EvaluateInbound("group:10001", 10002, 60, clock.UtcNow);
        Check(afterDelete.ShouldReply, "poke cooldown cleared via IConversationLifecycleContribution");
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally { ctx.Unload(); }
}

{
    var (ctx, plugin, source) = await LoadAsync("stickers", "BotAgent.Package.Stickers", "BotAgent.Packages.Stickers.StickersPackagePlugin");
    try
    {
        var stickers = (IStickerPolicyContribution)source.GetContribution(typeof(IStickerPolicyContribution))!;
        var lifecycle = (IConversationLifecycleContribution)source.GetContribution(typeof(IConversationLifecycleContribution))!;
        Check(stickers.Allow("group:10001", "stk-1", 30, clock.UtcNow, out _), "sticker allowed initially");
        stickers.NoteSent("group:10001", "stk-1", clock.UtcNow);
        clock.Advance(TimeSpan.FromSeconds(5));
        Check(!stickers.Allow("group:10001", "stk-2", 30, clock.UtcNow, out _), "sticker cooldown blocked within 30s");
        TestKitHarness.NotifyConversationDeleted(lifecycle, "group:10001");
        Check(stickers.Allow("group:10001", "stk-2", 30, clock.UtcNow, out _), "sticker state cleared via IConversationLifecycleContribution");
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally { ctx.Unload(); }
}

// 4. Complete 13/13 coverage: websearch lifecycle cooldown + documents tool + token-quota control/ABI
{
    var (ctx, plugin, source) = await LoadAsync("websearch", "BotAgent.Package.WebSearch", "BotAgent.Packages.WebSearch.ResearchControlPlugin");
    try
    {
        var research = (IResearchUseCase)source.GetContribution(typeof(IResearchUseCase))!;
        var lifecycle = (IConversationLifecycleContribution)source.GetContribution(typeof(IConversationLifecycleContribution))!;
        Check(research.TryBeginSearch("group:10001", 60, out _), "websearch initial search allowed");
        clock.Advance(TimeSpan.FromSeconds(10));
        Check(!research.TryBeginSearch("group:10001", 60, out _), "websearch cooldown enforced under FakeClock");
        TestKitHarness.NotifyConversationDeleted(lifecycle, "group:10001");
        Check(research.TryBeginSearch("group:10001", 60, out _), "websearch cooldown cleared via IConversationLifecycleContribution");
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally { ctx.Unload(); }
}

{
    var (ctx, plugin, source) = await LoadAsync("documents", "BotAgent.Package.Documents", "BotAgent.Packages.Documents.DocumentsPackagePlugin");
    try
    {
        var toolContrib = source.GetContribution(typeof(IToolContribution)) as IToolContribution;
        Check(toolContrib is not null && toolContrib.DescribeTools().Any(t => t.Spec.Id == "doc.read"),
            "documents v2 exposes doc.read tool");
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally { ctx.Unload(); }
}

{
    var (ctx, plugin, source) = await LoadAsync("token-quota", "BotAgent.Package.TokenQuota", "BotAgent.Packages.TokenQuota.QuotaPlugin");
    try
    {
        var control = plugin as IPluginControlModule;
        Check(control is not null, "token-quota implements IPluginControlModule");
        await control!.PrepareControlAsync(new PluginContext(new TestServices(clock), null), CancellationToken.None);
        var quotaMgmt = control.GetControlContribution(typeof(ITenantQuotaManagement)) as ITenantQuotaManagement;
        Check(quotaMgmt is not null && typeof(ITenantQuotaManagement).Assembly.GetName().Version == new Version(2, 0, 0, 0),
            "token-quota v2 binds BotAgent.Quota.Contracts v2 control contribution");
        await control.ShutdownControlAsync(CancellationToken.None);
        await plugin.ShutdownAsync(CancellationToken.None);
    }
    finally { ctx.Unload(); }
}

// 5. Outbound assertion DSL sanity with TestKit FakePlatformAdapter
{
    var group = TestKitHarness.SyntheticGroup();
    await adapter.SendAsync(adapter.Context, new OutboundMessage(group, "hello official 2.0.0", ReplyToMessageId: "m-1")
    {
        Segments = [new ReplyRefSegment("m-1"), new TextSegment("hello official 2.0.0")]
    });
    adapter.AssertOutbound()
        .HasCount(1)
        .LastTargetIs(group)
        .LastReplyTo("m-1")
        .LastTextContains("2.0.0")
        .LastSegmentTypesEqual(typeof(ReplyRefSegment), typeof(TextSegment));
    checks++;
}

Console.WriteLine($"PASS OfficialPlugins.TestKitTests: {checks} checks passed.");
return 0;

static string ResolveRepoRoot()
{
    var dir = new DirectoryInfo(AppContext.BaseDirectory);
    while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "OfficialPlugins.slnx")))
        dir = dir.Parent;
    return dir?.FullName ?? throw new DirectoryNotFoundException("OfficialPlugins.slnx not found.");
}

sealed class TestServices(IClock clock) : IServiceProvider
{
    public object? GetService(Type serviceType)
        => serviceType == typeof(IClock) ? clock
            : serviceType == typeof(Action<string>) ? (Action<string>)(_ => { })
            : serviceType == typeof(IGroundedTextModel) ? TestNoopProxy.Create<IGroundedTextModel>()
            : serviceType == typeof(IWebPageTransport) ? TestNoopProxy.Create<IWebPageTransport>()
            : serviceType == typeof(IToolExecution) ? TestNoopProxy.Create<IToolExecution>()
            : serviceType == typeof(IPackageDataStore) ? TestNoopProxy.Create<IPackageDataStore>()
            : serviceType == typeof(IPluginConfiguration) ? new EmptyPluginConfig()
            : null;
}

sealed class EmptyPluginConfig : IPluginConfiguration
{
    public PluginConfigurationSnapshot Read() => new(1, new Dictionary<string, JsonElement>());
}

class TestNoopProxy : DispatchProxy
{
    public static T Create<T>() where T : class => Create<T, TestNoopProxy>();
    protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
    {
        if (targetMethod?.ReturnType is not { } rt || rt == typeof(void)) return null;
        if (rt == typeof(Task)) return Task.CompletedTask;
        if (rt.IsGenericType && rt.GetGenericTypeDefinition() == typeof(Task<>))
        {
            var inner = rt.GetGenericArguments()[0];
            var val = inner.IsValueType ? Activator.CreateInstance(inner) : null;
            return typeof(Task).GetMethod(nameof(Task.FromResult))!.MakeGenericMethod(inner).Invoke(null, [val]);
        }
        return rt.IsValueType ? Activator.CreateInstance(rt) : null;
    }
}

sealed class PluginLoadContext(string pluginDir) : AssemblyLoadContext(isCollectible: true)
{
    protected override Assembly? Load(AssemblyName assemblyName)
    {
        if (string.IsNullOrWhiteSpace(assemblyName.Name)) return null;
        if (string.Equals(assemblyName.Name, typeof(IBotPlugin).Assembly.GetName().Name, StringComparison.OrdinalIgnoreCase))
            return typeof(IBotPlugin).Assembly;
        if (string.Equals(assemblyName.Name, typeof(IPluginContribution).Assembly.GetName().Name, StringComparison.OrdinalIgnoreCase))
            return typeof(IPluginContribution).Assembly;
        var hostMatch = Default.Assemblies.FirstOrDefault(a =>
            string.Equals(a.GetName().Name, assemblyName.Name, StringComparison.OrdinalIgnoreCase));
        if (hostMatch is not null) return hostMatch;
        var hostSdk = Path.Combine(AppContext.BaseDirectory, assemblyName.Name + ".dll");
        if (assemblyName.Name.EndsWith(".Contracts", StringComparison.OrdinalIgnoreCase) && File.Exists(hostSdk))
            return Default.LoadFromAssemblyPath(hostSdk);
        var local = Path.Combine(pluginDir, assemblyName.Name + ".dll");
        return File.Exists(local) ? LoadFromAssemblyPath(local) : null;
    }
}
