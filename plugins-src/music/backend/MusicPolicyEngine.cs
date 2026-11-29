using BotAgent.Services.Music;

namespace BotAgent.Packages.Music;

/// <summary>Owns per-conversation music listen cooldowns, one-shot listening notes, and share deduplication.</summary>
public sealed class MusicPolicyEngine : IMusicPolicyContribution
{
    private const int MaxTrackedConversations = 4096;
    private const int MaxNoteLength = 4000;
    private static readonly TimeSpan EntryTtl = TimeSpan.FromHours(24);
    private readonly object _sync = new();
    private readonly Dictionary<string, DateTimeOffset> _lastListen = new(StringComparer.Ordinal);
    private readonly Dictionary<string, (string Text, long Seq)> _notes = new(StringComparer.Ordinal);
    private readonly Dictionary<string, (string SongId, DateTimeOffset At)> _recentShares = new(StringComparer.Ordinal);
    private long _noteSeq;

    public bool TryBeginListen(string sourceKey, int cooldownSeconds, DateTimeOffset now, out string reason)
    {
        reason = string.Empty;
        var cooldown = TimeSpan.FromSeconds(Math.Max(0, cooldownSeconds));
        lock (_sync)
        {
            if (_lastListen.TryGetValue(sourceKey, out var lastAt) && now - lastAt < cooldown)
            {
                reason = $"「{Math.Round((now - lastAt).TotalSeconds)}s」前刚听过";
                return false;
            }

            EvictTimedDictionary(_lastListen, sourceKey, static at => at, now);
            _lastListen[sourceKey] = now;
            return true;
        }
    }

    public void AddNote(string sourceKey, string note)
    {
        if (string.IsNullOrEmpty(note)) return;
        lock (_sync)
        {
            if (!_notes.ContainsKey(sourceKey) && _notes.Count >= MaxTrackedConversations)
            {
                var oldestKey = _notes.OrderBy(static kvp => kvp.Value.Seq).First().Key;
                _notes.Remove(oldestKey);
            }

            var combined = _notes.TryGetValue(sourceKey, out var existing)
                ? existing.Text + "\n\n" + note
                : note;
            _notes[sourceKey] = (TruncateSafe(combined, MaxNoteLength), ++_noteSeq);
        }
    }

    public bool HasNote(string sourceKey)
    {
        lock (_sync) return _notes.ContainsKey(sourceKey);
    }

    public string? TakeNote(string sourceKey)
    {
        lock (_sync)
        {
            return _notes.Remove(sourceKey, out var entry) ? entry.Text : null;
        }
    }

    public bool TryRecordShare(string sourceKey, string songId, TimeSpan dedupWindow, DateTimeOffset now)
    {
        lock (_sync)
        {
            if (dedupWindow > TimeSpan.Zero &&
                _recentShares.TryGetValue(sourceKey, out var prev) &&
                string.Equals(prev.SongId, songId, StringComparison.OrdinalIgnoreCase) &&
                now - prev.At < dedupWindow)
            {
                return false;
            }

            EvictTimedDictionary(_recentShares, sourceKey, static entry => entry.At, now);
            _recentShares[sourceKey] = (songId, now);
            return true;
        }
    }

    public void ClearConversation(string sourceKey)
    {
        lock (_sync)
        {
            _lastListen.Remove(sourceKey);
            _recentShares.Remove(sourceKey);
            _notes.Remove(sourceKey);
        }
    }

    private static string TruncateSafe(string text, int maxLength)
    {
        if (text.Length <= maxLength) return text;
        var len = maxLength;
        if (len > 0 && char.IsHighSurrogate(text[len - 1]))
        {
            len--;
        }
        return text[..len];
    }

    private static void EvictTimedDictionary<TValue>(
        Dictionary<string, TValue> dict,
        string incomingKey,
        Func<TValue, DateTimeOffset> getAt,
        DateTimeOffset now)
    {
        if (dict.Count < MaxTrackedConversations) return;
        List<string>? expired = null;
        foreach (var kvp in dict)
        {
            if (now - getAt(kvp.Value) > EntryTtl)
            {
                (expired ??= []).Add(kvp.Key);
            }
        }
        if (expired is not null)
        {
            foreach (var key in expired) dict.Remove(key);
        }
        if (dict.Count < MaxTrackedConversations || dict.ContainsKey(incomingKey)) return;
        var excess = dict.Count - MaxTrackedConversations + 1;
        foreach (var key in dict.OrderBy(kvp => getAt(kvp.Value)).Take(excess).Select(static kvp => kvp.Key).ToArray())
        {
            dict.Remove(key);
        }
    }
}
