using BotAgent.Domain.Plugins;
using BotAgent.Services.Net;

namespace BotAgent.Packages.WebSearch;

/// <summary>
/// 联网研究用例（批次 4 从 <c>BotAgentHost</c> 抽出）：搜索 / 读页面的冷却、结果笔记、
/// 以及面板自测入口。
///
/// 边界：**"搜回来的东西怎么用"留在回复流程里** —— 谁触发（模型填 search/read）、
/// 要不要过能力闸门、搜完要不要再给模型一次开口机会、失败要不要记一次参与状态，
/// 都属于"一次回复该怎么走"。这里只做"出网拿资料 + 把资料攒成一段笔记"。
/// </summary>
internal sealed class ResearchCoordinator : IResearchUseCase, IResearchDiagnostics, IConversationLifecycleContribution
{
    private const int MaxTrackedSessions = 256;

    private readonly IWebSearch? _search;
    private readonly Action<string> _log;
    private readonly Func<DateTimeOffset> _now;
    private readonly object _gate = new();

    /// <summary>每个会话最近一次联网搜索的时间（冷却：搜索是真出网 + 几秒等待；LRU 有界）。</summary>
    private readonly BoundedLruMap<DateTimeOffset> _lastSearch = new(MaxTrackedSessions);

    /// <summary>每会话攒下的"查回来的资料"：下一轮生成时注入，然后取走（一次性；LRU 有界）。</summary>
    private readonly BoundedLruMap<string> _notes = new(MaxTrackedSessions);

    public ResearchCoordinator(IWebSearch? search, Action<string> log, Func<DateTimeOffset> now)
    {
        _search = search;
        _log = log;
        _now = now;
    }

    /// <summary>搜索服务就绪（模型动作与面板自测都要先看它）。</summary>
    public bool IsReady => _search is not null;

    /// <summary>
    /// 冷却门。返回 true 表示这次可以搜（并**已经记上时间**）；false 时 <paramref name="reason" /> 给日志。
    /// </summary>
    public bool TryBeginSearch(string sourceKey, int cooldownSeconds, out string reason)
    {
        reason = string.Empty;
        var now = _now();
        var cooldown = TimeSpan.FromSeconds(Math.Max(0, cooldownSeconds));
        lock (_gate)
        {
            if (cooldown > TimeSpan.Zero && _lastSearch.TryGetValue(sourceKey, out var last) && now - last < cooldown)
            {
                reason = $"同会话 {cooldown.TotalSeconds:F0}s 内刚搜过";
                return false;
            }

            _lastSearch.Set(sourceKey, now);
            return true;
        }
    }

    /// <summary>搜一次并把有效结果攒进笔记。返回结果本身（调用方据此判断有没有内容）。</summary>
    public Task<WebSearchResult?> SearchAsync(string sourceKey, string query, CancellationToken ct = default)
        => SearchAsync(sourceKey, query, recordNote: true, ct);

    internal async Task<WebSearchResult?> SearchAsync(string sourceKey, string query, bool recordNote, CancellationToken ct = default)
    {
        if (_search is null)
        {
            return null;
        }

        var result = await _search.SearchAsync(query, ct);
        if (result is null)
        {
            return null;
        }

        if (recordNote && result.HasContent)
        {
            AddNote(sourceKey, result.Describe());
        }

        return result;
    }

    /// <summary>读一个页面并把有效正文攒进笔记。返回正文；失败返回 null 且不污染跨轮笔记。</summary>
    public Task<string?> ReadPageAsync(string sourceKey, string url, CancellationToken ct = default)
        => ReadPageAsync(sourceKey, url, recordNote: true, ct);

    internal async Task<string?> ReadPageAsync(string sourceKey, string url, bool recordNote, CancellationToken ct = default)
    {
        if (_search is null)
        {
            return null;
        }

        var (text, error) = await _search.ReadPageAsync(url, ct);
        if (recordNote && !string.IsNullOrWhiteSpace(text))
        {
            AddNote(sourceKey, $"页面 {url} 的正文（已抽取）：\n{text}");
        }

        _log(text is null ? $"[Search] 读页面失败：{error}" : $"[Search] 已读到页面正文（{text.Length} 字）");
        return text;
    }

    /// <summary>把一段资料追加到某个会话的笔记里（注入给下一轮）。</summary>
    public void AddNote(string sourceKey, string note)
    {
        if (string.IsNullOrWhiteSpace(sourceKey) || string.IsNullOrWhiteSpace(note))
        {
            return;
        }

        lock (_gate)
        {
            var merged = _notes.TryGetValue(sourceKey, out var old) ? old + "\n\n" + note : note;
            _notes.Set(sourceKey, merged);
        }
    }

    /// <summary>
    /// 这一轮没用上（审批/提问/被守卫拦下）时把资料**原地放回**，别丢 —— 下一轮还能接着用。
    /// </summary>
    public void KeepNote(string sourceKey, string? note, string why)
    {
        if (string.IsNullOrWhiteSpace(note))
        {
            return;
        }

        AddNote(sourceKey, note);
        // ⚠ 这句话是运维与集成测试都在看的现场（harness 按它判断"资料没被白扔"），措辞别随手改
        _log($"[Search] 查到的资料这次没说出去（{why}）→ 留着下一轮说");
    }

    /// <summary>取走这个会话的资料（一次性：注入过就不再重复注入）。</summary>
    public string? TakeNote(string sourceKey)
    {
        lock (_gate)
        {
            return _notes.TryRemove(sourceKey, out var note) ? note : null;
        }
    }

    public void ClearConversation(string sourceKey)
    {
        if (string.IsNullOrWhiteSpace(sourceKey)) return;
        lock (_gate)
        {
            _lastSearch.TryRemove(sourceKey, out _);
            _notes.TryRemove(sourceKey, out _);
        }
    }

    public void OnConversationDeleted(string sourceKey) => ClearConversation(sourceKey);

    /// <summary>面板自测：真跑一次搜索，把结果（或失败原因）原样给面板看。</summary>
    public async Task<WebSearchResult> TestSearchAsync(string query, CancellationToken ct)
    {
        if (_search is null)
        {
            return new WebSearchResult(query, null, Array.Empty<WebSearchHit>(), "无", "搜索服务还没初始化");
        }

        return await _search.SearchAsync(query, ct)
            ?? new WebSearchResult(query, null, Array.Empty<WebSearchHit>(), "无", "搜索没有返回结果");
    }

    /// <summary>面板自测：真读一个页面。</summary>
    public Task<(string? Text, string? Error)> TestReadPageAsync(string url, CancellationToken ct)
        => _search is null ? Task.FromResult<(string?, string?)>((null, "搜索服务还没初始化")) : _search.ReadPageAsync(url, ct);

    private sealed class BoundedLruMap<TValue>(int capacity)
    {
        private readonly Dictionary<string, (TValue Value, LinkedListNode<string> Node)> _entries = new(StringComparer.Ordinal);
        private readonly LinkedList<string> _order = new();

        public bool TryGetValue(string key, out TValue value)
        {
            if (_entries.TryGetValue(key, out var entry))
            {
                _order.Remove(entry.Node);
                _order.AddFirst(entry.Node);
                value = entry.Value;
                return true;
            }

            value = default!;
            return false;
        }

        public void Set(string key, TValue value)
        {
            if (_entries.TryGetValue(key, out var existing))
            {
                _order.Remove(existing.Node);
                _order.AddFirst(existing.Node);
                _entries[key] = (value, existing.Node);
                return;
            }

            var node = _order.AddFirst(key);
            _entries[key] = (value, node);
            while (_entries.Count > capacity && _order.Last is { } oldest)
            {
                _order.RemoveLast();
                _entries.Remove(oldest.Value);
            }
        }

        public bool TryRemove(string key, out TValue value)
        {
            if (_entries.Remove(key, out var entry))
            {
                _order.Remove(entry.Node);
                value = entry.Value;
                return true;
            }

            value = default!;
            return false;
        }
    }
}
