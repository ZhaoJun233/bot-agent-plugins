using System.Collections.Concurrent;
using BotAgent.Services.Voice;

namespace BotAgent.Packages.Voice;

/// <summary>Owns per-conversation voice burst-breaker state and eagerness-to-interval cadence policy.</summary>
public sealed class VoicePolicyEngine : IVoicePolicyContribution
{
    private const int MaxTrackedConversations = 4096;
    private static readonly TimeSpan EntryTtl = TimeSpan.FromHours(24);
    private readonly object _evictSync = new();
    private readonly ConcurrentDictionary<string, DateTimeOffset> _lastSent = new(StringComparer.Ordinal);

    public bool Allow(string sourceKey, int breakerSeconds, DateTimeOffset now, out string reason)
    {
        reason = string.Empty;
        if (!_lastSent.TryGetValue(sourceKey, out var last))
        {
            return true;
        }

        var since = now - last;
        var limit = Math.Max(0, breakerSeconds);
        if (limit > 0 && since < TimeSpan.FromSeconds(limit))
        {
            reason = $"{since.TotalSeconds:F0} 秒前刚发过语音（同一会话 {limit} 秒内不连发）";
            return false;
        }

        return true;
    }

    public void MarkSent(string sourceKey, DateTimeOffset now)
    {
        if (_lastSent.Count >= MaxTrackedConversations)
        {
            EvictIfNeeded(sourceKey, now);
        }
        _lastSent[sourceKey] = now;
    }

    private void EvictIfNeeded(string incomingKey, DateTimeOffset now)
    {
        lock (_evictSync)
        {
            if (_lastSent.Count < MaxTrackedConversations) return;
            foreach (var kvp in _lastSent)
            {
                if (now - kvp.Value > EntryTtl)
                {
                    _lastSent.TryRemove(kvp);
                }
            }
            if (_lastSent.Count < MaxTrackedConversations || _lastSent.ContainsKey(incomingKey)) return;
            var excess = _lastSent.Count - MaxTrackedConversations + 1;
            foreach (var kvp in _lastSent.OrderBy(static item => item.Value).Take(excess).ToArray())
            {
                _lastSent.TryRemove(kvp);
            }
        }
    }

    public int SuggestIntervalSeconds(int eagerness)
        => VoiceCadence.IntervalSeconds(eagerness);

    public void ClearConversation(string sourceKey)
        => _lastSent.TryRemove(sourceKey, out _);
}
