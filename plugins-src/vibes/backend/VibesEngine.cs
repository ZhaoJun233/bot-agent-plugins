using System.Collections.Concurrent;
using BotAgent.Domain.Plugins;
using BotAgent.Services.Conversations;

namespace BotAgent.Packages.Vibes;

/// <summary>
/// Tracks per-conversation atmosphere snapshots with a 45-minute sliding TTL and classifies sober moods
/// where media/poke/voice responses should stay restrained.
/// </summary>
public sealed class VibesEngine : IVibesContribution, IConversationLifecycleContribution
{
    private const int MaxTrackedConversations = 4096;
    private static readonly TimeSpan Ttl = TimeSpan.FromMinutes(45);
    private readonly object _evictSync = new();
    private readonly ConcurrentDictionary<string, (string Vibe, string Note, DateTimeOffset At)> _vibes = new(StringComparer.Ordinal);

    public void Remember(string sourceKey, string? vibe, string? note, DateTimeOffset now)
    {
        if (string.IsNullOrWhiteSpace(vibe) || vibe == "中性")
        {
            _vibes.TryRemove(sourceKey, out _);
            return;
        }

        var trimmedNote = (note ?? string.Empty).Trim();
        lock (_evictSync)
        {
            if (_vibes.Count >= MaxTrackedConversations)
            {
                SweepAndEvict(sourceKey, now);
            }
            _vibes[sourceKey] = (vibe, trimmedNote, now);
        }
    }

    public string Current(string sourceKey, DateTimeOffset now)
    {
        if (!_vibes.TryGetValue(sourceKey, out var v))
        {
            return string.Empty;
        }
        if (now - v.At > Ttl)
        {
            _vibes.TryRemove(new KeyValuePair<string, (string Vibe, string Note, DateTimeOffset At)>(sourceKey, v));
            return string.Empty;
        }
        return v.Vibe;
    }

    public string? Hint(string sourceKey, DateTimeOffset now)
    {
        if (!_vibes.TryGetValue(sourceKey, out var v))
        {
            return null;
        }
        if (now - v.At > Ttl)
        {
            _vibes.TryRemove(new KeyValuePair<string, (string Vibe, string Note, DateTimeOffset At)>(sourceKey, v));
            return null;
        }

        return v.Note.Length > 0 ? $"{v.Vibe}：{v.Note}" : v.Vibe;
    }

    public bool IsSober(string sourceKey, DateTimeOffset now)
        => Current(sourceKey, now) is "低落" or "求助" or "吵架" or "生气" or "吐槽";

    public void ClearConversation(string sourceKey)
        => _vibes.TryRemove(sourceKey, out _);

    public void OnConversationDeleted(string sourceKey) => ClearConversation(sourceKey);

    private void SweepAndEvict(string incomingKey, DateTimeOffset now)
    {
        foreach (var kvp in _vibes)
        {
            if (now - kvp.Value.At > Ttl)
            {
                _vibes.TryRemove(kvp);
            }
        }
        if (_vibes.Count < MaxTrackedConversations || _vibes.ContainsKey(incomingKey)) return;
        var excess = _vibes.Count - MaxTrackedConversations + 1;
        foreach (var kvp in _vibes.OrderBy(static item => item.Value.At).Take(excess).ToArray())
        {
            _vibes.TryRemove(kvp);
        }
    }
}
