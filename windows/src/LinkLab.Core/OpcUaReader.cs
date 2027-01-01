using System.Globalization;
using System.Net;
using Workstation.ServiceModel.Ua;
using Workstation.ServiceModel.Ua.Channels;

namespace LinkLab.Core;

public sealed record OpcPoint(string Path, string NodeId, string Value, string Type, string Quality, string Timestamp);
public sealed record OpcSnapshot(List<OpcPoint> Points, int Incomplete);

/// <summary>A single, anonymous, read-only snapshot. The channel is never shared across targets.</summary>
public static class OpcUaReader
{
    private sealed record Entry(NodeId Id, string Path);
    private static readonly NodeId Hierarchy = NodeId.Parse(ReferenceTypeIds.HierarchicalReferences);
    public static string Endpoint(string host, int port, string path)
    {
        host = host.Trim();
        if (!IPAddress.TryParse(host, out var ip) || port is < 1 or > 65535 ||
            (ip.AddressFamily == System.Net.Sockets.AddressFamily.InterNetwork && ip.ToString() != host))
            throw new ArgumentException("请检查 IP 地址和端口（1–65535）。");
        path = path.Trim().TrimStart('/');
        if (path.IndexOfAny(['?', '#', '\\']) >= 0 || path.Contains("://") || path.Any(char.IsControl))
            throw new ArgumentException("请仅填写端点路径，例如 /UA/Server。");
        return new UriBuilder("opc.tcp", ip.ToString(), port, path).Uri.AbsoluteUri;
    }

    public static async Task<OpcSnapshot> ReadAsync(string host, int port, string path, CancellationToken cancel)
    {
        var endpoint = Endpoint(host, port, path);
        cancel.ThrowIfCancellationRequested();
        var description = new ApplicationDescription
        {
            ApplicationName = "LinkLab", ApplicationUri = $"urn:{Dns.GetHostName()}:LinkLab",
            ApplicationType = ApplicationType.Client
        };
        var channel = new ClientSessionChannel(description, null, new AnonymousIdentity(), endpoint, SecurityPolicyUris.None,
            options: new ClientSessionChannelOptions { TimeoutHint = 8000, SessionTimeout = 60000 });
        try
        {
            using (var opening = CancellationTokenSource.CreateLinkedTokenSource(cancel))
            {
                opening.CancelAfter(TimeSpan.FromSeconds(12));
                await channel.OpenAsync(opening.Token).WaitAsync(opening.Token).ConfigureAwait(false);
            }
            var result = await Snapshot(channel, cancel).ConfigureAwait(false);
            using var closing = new CancellationTokenSource(TimeSpan.FromSeconds(3));
            await channel.CloseAsync(closing.Token).WaitAsync(closing.Token).ConfigureAwait(false);
            return result;
        }
        catch
        {
            using var abort = new CancellationTokenSource(TimeSpan.FromSeconds(2));
            try { await channel.AbortAsync(abort.Token).WaitAsync(abort.Token).ConfigureAwait(false); }
            catch (Exception) { /* Preserve the original service failure. */ }
            throw;
        }
    }

    private static async Task<OpcSnapshot> Snapshot(ClientSessionChannel channel, CancellationToken ct)
    {
        var root = NodeId.Parse(ObjectIds.ObjectsFolder);
        var queue = new Queue<Entry>();
        queue.Enqueue(new(root, "Objects"));
        HashSet<NodeId> seen = [root];
        List<Entry> variables = [];
        int skipped = 0, batchSize = 32;
        while (queue.Count != 0)
        {
            ct.ThrowIfCancellationRequested();
            var parents = queue.Take(batchSize).ToArray();
            BrowseResult?[]? results;
            try
            {
                var request = new BrowseRequest
                {
                    View = new ViewDescription(), RequestedMaxReferencesPerNode = 256,
                    NodesToBrowse = parents.Select(p => new BrowseDescription
                    {
                        NodeId = p.Id, BrowseDirection = BrowseDirection.Forward, ReferenceTypeId = Hierarchy,
                        IncludeSubtypes = true, NodeClassMask = (uint)(NodeClass.Object | NodeClass.Variable | NodeClass.View),
                        ResultMask = 63
                    }).ToArray()
                };
                results = (await channel.BrowseAsync(request, ct).ConfigureAwait(false)).Results;
            }
            catch (ServiceResultException ex) when (parents.Length > 1 && TooLarge(ex.StatusCode))
            {
                batchSize = Math.Max(1, parents.Length / 2);
                continue;
            }
            if (results?.Length != parents.Length) throw new IOException("OPC UA 浏览结果数量不匹配。");
            foreach (var parent in parents) queue.Dequeue();
            for (int i = 0; i < parents.Length; i++)
            {
                var parent = parents[i];
                var page = results[i] ?? throw new IOException("OPC UA 缺少浏览结果。");
                if (page.StatusCode.Value == StatusCodes.BadNoContinuationPoints && parents.Length > 1)
                {
                    queue.Enqueue(parent); batchSize = 1; continue;
                }
                while (true)
                {
                    ct.ThrowIfCancellationRequested();
                    if (!StatusCode.IsGood(page.StatusCode))
                    {
                        if (parent.Id.Equals(root)) throw new IOException($"无法浏览 Objects，状态码 0x{page.StatusCode.Value:X8}");
                        skipped++; break;
                    }
                    foreach (var reference in page.References ?? [])
                    {
                        if (reference?.NodeId is not { ServerIndex: 0 }) { skipped++; continue; }
                        var id = ExpandedNodeId.ToNodeId(reference.NodeId, channel.NamespaceUris);
                        if (id is null) { skipped++; continue; }
                        if (!seen.Add(id)) continue;
                        var item = new Entry(id, $"{parent.Path}/{reference.DisplayName?.Text ?? reference.BrowseName?.Name ?? id.ToString()}");
                        queue.Enqueue(item); // Variables can also own properties and child variables.
                        if (reference.NodeClass == NodeClass.Variable) variables.Add(item);
                    }
                    if (page.ContinuationPoint is not { Length: > 0 } continuation) break;
                    var next = new BrowseNextRequest { ContinuationPoints = [continuation], ReleaseContinuationPoints = false };
                    page = (await channel.BrowseNextAsync(next, ct).ConfigureAwait(false)).Results?.Single()
                        ?? throw new IOException("OPC UA 缺少分页结果。");
                }
            }
        }
        var points = new List<OpcPoint>(variables.Count);
        batchSize = 128;
        variables = variables.OrderBy(item => item.Id.NamespaceIndex == 0).ToList();
        while (points.Count < variables.Count)
        {
            ct.ThrowIfCancellationRequested();
            var batch = variables.GetRange(points.Count, Math.Min(batchSize, variables.Count - points.Count));
            var request = new ReadRequest
            {
                TimestampsToReturn = TimestampsToReturn.Both,
                NodesToRead = batch.Select(v => new ReadValueId { NodeId = v.Id, AttributeId = AttributeIds.Value }).ToArray()
            };
            DataValue?[]? values;
            try { values = (await channel.ReadAsync(request, ct).ConfigureAwait(false)).Results; }
            catch (ServiceResultException ex) when (batch.Count > 1 && TooLarge(ex.StatusCode))
            {
                batchSize = Math.Max(1, batch.Count / 2); continue;
            }
            if (values?.Length != batch.Count) throw new IOException("OPC UA 读取结果数量不匹配。");
            for (int i = 0; i < values.Length; i++)
            {
                var data = values[i] ?? throw new IOException("OPC UA 缺少读取结果。");
                var status = data.StatusCode;
                var quality = StatusCode.IsGood(status) ? "Good" : (StatusCode.IsBad(status) ? "Bad" : "Uncertain") + $" 0x{status.Value:X8}";
                var time = data.SourceTimestamp == default ? data.ServerTimestamp : data.SourceTimestamp;
                var type = data.Variant.Type.ToString() + (data.Variant.ArrayDimensions is null ? "" : "[]");
                points.Add(new(batch[i].Path, batch[i].Id.ToString(), Format(data.Value), type, quality,
                    time == default ? "" : time.ToUniversalTime().ToString("yyyy-MM-dd HH:mm:ss.fff", CultureInfo.InvariantCulture)));
            }
        }
        return new(points, skipped);
    }
    private static bool TooLarge(StatusCode code) => code.Value is StatusCodes.BadTooManyOperations
        or StatusCodes.BadResponseTooLarge or StatusCodes.BadEncodingLimitsExceeded;
    private static string Format(object? value) => value switch
    {
        null => "—", byte[] bytes => Convert.ToHexString(bytes),
        Array array => "[" + string.Join(", ", array.Cast<object?>().Select(Format)) + "]",
        DateTime time => time.ToString("O", CultureInfo.InvariantCulture),
        LocalizedText text => text.Text ?? "",
        _ => Convert.ToString(value, CultureInfo.InvariantCulture) ?? ""
    };
}
