using BotAgent.Domain.Plugins;

namespace Marketplace.Examples;

public sealed class HelloPlugin : IBotPlugin
{
    public string Id => "community.example.hello";
    public string Name => "Hello lifecycle example";
    public string Version => typeof(HelloPlugin).Assembly.GetName().Version?.ToString(3)
        ?? throw new InvalidOperationException("Plugin assembly version missing");
    public string Description => "Inert example that demonstrates the plugin lifecycle.";
    public PluginCategory Category => PluginCategory.Feature;
    public bool IsPreset => false;
    public Task InitializeAsync(PluginContext context, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        return Task.CompletedTask;
    }
    public Task ShutdownAsync(CancellationToken ct) => Task.CompletedTask;
}
