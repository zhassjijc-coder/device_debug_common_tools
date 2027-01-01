using System.Text.Json;
using System.Windows.Data;
using LinkLab.Core;
using Microsoft.Win32;

namespace LinkLab.App;

public sealed class OpcVm : PageVm
{
    private string _host = "127.0.0.1", _port = "4840", _path = "", _search = "";
    private const string Initial = "从 Objects 递归读取可访问的变量，每次读取完成后自动断开。";
    private string _status = Initial;
    private CancellationTokenSource? _read;
    [Saved] public string Host { get => _host; set { if (Set(ref _host, value)) Reset(); } }
    [Saved] public string Port { get => _port; set { if (Set(ref _port, value)) Reset(); } }
    [Saved] public string Path { get => _path; set { if (Set(ref _path, value)) Reset(); } }
    public string Search
    {
        get => _search;
        set
        {
            if (!Set(ref _search, value)) return;
            Points.Refresh();
            Refresh();
        }
    }
    public string Status { get => _status; private set => Set(ref _status, value); }
    public ListCollectionView Points { get; private set; } = new(new List<OpcPoint>());
    public string Count => $"{Points.Count} / {Points.SourceCollection.Cast<OpcPoint>().Count()}";
    public bool CanConfigure => _read is null;
    public bool CanCancel => _read is { IsCancellationRequested: false };
    public bool CanExport => CanConfigure && !Points.IsEmpty;
    public AsyncCommand ReadCommand { get; }
    public Command CancelCommand { get; }
    public AsyncCommand ExportCommand { get; }

    public OpcVm(Hub hub) : base(hub)
    {
        ReadCommand = Async(Read);
        CancelCommand = new(Cancel);
        ExportCommand = Async(Export);
    }

    public void Cancel()
    {
        if (!CanCancel) return;
        Status = "正在取消…";
        _read!.Cancel();
        Refresh();
    }

    private void Reset()
    {
        Points = new(new List<OpcPoint>());
        Raise(nameof(Points));
        Status = Initial;
        Refresh();
    }

    private void Refresh()
    {
        Raise(nameof(Count));
        Raise(nameof(CanConfigure));
        Raise(nameof(CanCancel));
        Raise(nameof(CanExport));
    }

    private bool Matches(object row)
    {
        var p = (OpcPoint)row;
        var query = Search.Trim();
        return query.Length == 0 || p.Path.Contains(query, StringComparison.OrdinalIgnoreCase)
            || p.NodeId.Contains(query, StringComparison.OrdinalIgnoreCase)
            || p.Value.Contains(query, StringComparison.OrdinalIgnoreCase)
            || p.Type.Contains(query, StringComparison.OrdinalIgnoreCase)
            || p.Quality.Contains(query, StringComparison.OrdinalIgnoreCase)
            || p.Timestamp.Contains(query, StringComparison.OrdinalIgnoreCase);
    }

    private async Task Read()
    {
        Reset();
        using var cancel = new CancellationTokenSource();
        _read = cancel;
        Refresh();
        try
        {
            string host = Host, path = Path;
            int port = Int(Port, 1, 65535, "端口");
            var url = OpcUaReader.Endpoint(host, port, path);
            Status = $"正在浏览并读取 {url} …";
            var snapshot = await Task.Run(() => OpcUaReader.ReadAsync(host, port, path, cancel.Token));
            cancel.Token.ThrowIfCancellationRequested();
            Points = new(snapshot.Points) { Filter = Matches };
            Raise(nameof(Points));
            var bad = snapshot.Points.Count(p => p.Quality != "Good");
            Status = $"已读取 {snapshot.Points.Count} 个点位 · 质量异常 {bad} · 未能浏览 {snapshot.Incomplete} · 已断开";
        }
        catch (Exception) when (cancel.IsCancellationRequested) { Status = "读取已取消"; }
        catch (Exception ex)
        {
            var reason = ex is OperationCanceledException ? "连接或读取超时" : ex.GetBaseException().Message;
            Hub.Notice = Status = $"读取失败，请检查地址、端点路径和匿名访问权限。{reason}";
        }
        finally
        {
            _read = null;
            Refresh();
        }
    }

    private async Task Export()
    {
        if (!CanExport) return;
        var dialog = new SaveFileDialog { Title = "导出筛选结果", FileName = "opc-ua.json", Filter = "JSON|*.json" };
        if (dialog.ShowDialog() != true) return;
        var rows = Points.Cast<OpcPoint>().ToArray();
        await RecordExport.Write(dialog.FileName, stream => JsonSerializer.Serialize(stream, rows));
        Hub.Notice = $"已导出 {rows.Length} 个点位";
    }
}
