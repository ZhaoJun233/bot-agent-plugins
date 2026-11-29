using System.Net;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace BotAgent.Services.Net;

/// <summary>研究包内链接预览与网页正文共用的 HTML 文本提取。</summary>
public static partial class HtmlText
{
    static HtmlText() => Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);

    [GeneratedRegex(@"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<!--[\s\S]*?-->", RegexOptions.IgnoreCase, matchTimeoutMilliseconds: 1000)]
    private static partial Regex NoiseRegex();

    [GeneratedRegex(@"<[^>]+>", RegexOptions.None, matchTimeoutMilliseconds: 1000)]
    private static partial Regex TagRegex();

    [GeneratedRegex(@"charset\s*=\s*[""']?\s*(?<c>[\w\-]+)", RegexOptions.IgnoreCase, matchTimeoutMilliseconds: 1000)]
    private static partial Regex CharsetRegex();

    /// <summary>
    /// 按页面自己声明的编码解码（支持 GBK/GB18030 等扩展 codepage，无法识别时回退 UTF-8）。
    /// </summary>
    public static string Decode(byte[] body)
    {
        var head = Encoding.ASCII.GetString(body, 0, Math.Min(body.Length, 2048));
        string charset;
        try
        {
            charset = CharsetRegex().Match(head).Groups["c"].Value;
        }
        catch (RegexMatchTimeoutException)
        {
            charset = string.Empty;
        }
        var encoding = Encoding.UTF8;
        if (charset.Length > 0 &&
            !charset.Equals("utf-8", StringComparison.OrdinalIgnoreCase) &&
            !charset.Equals("utf8", StringComparison.OrdinalIgnoreCase))
        {
            try
            {
                encoding = Encoding.GetEncoding(charset);
            }
            catch (Exception)
            {
                encoding = Encoding.UTF8;
            }
        }

        return encoding.GetString(body);
    }

    /// <summary>把 HTML 压成纯文本（去脚本/样式/注释/标签，压缩空白）。</summary>
    public static string ToPlainText(string html)
    {
        try
        {
            var text = NoiseRegex().Replace(html, " ");
            text = TagRegex().Replace(text, " ");
            text = WebUtility.HtmlDecode(text);
            return Regex.Replace(text, @"\s+", " ", RegexOptions.None, TimeSpan.FromSeconds(1)).Trim();
        }
        catch (RegexMatchTimeoutException)
        {
            return WebUtility.HtmlDecode(html).Trim();
        }
    }

    /// <summary>压空白 + 截断（超长加省略号）。</summary>
    public static string Clip(string text, int max)
        => text.Length <= max ? text : text[..max] + "…";
}
