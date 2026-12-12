using System.IO;
using System.Text.Json;
using LinkLab.Core;

namespace LinkLab.App;

internal static class TrafficSmoke
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new IOException("Traffic smoke: " + message);
    }

    internal static async Task Run(string output)
    {
        var hub = new Hub();
        var monitor = new MonitorVm(hub) { Filter = "match" };
        var mqtt = new MqttVm(hub);
        var now = DateTimeOffset.Now;
        try
        {
            var simulator = new SimulatorVm(hub);
            simulator.Refresh();
            simulator.Start = "1"; simulator.Rows[0].Value = "8";
            simulator.ApplyCommand.Execute(null);
            Check(simulator.Memory.Get(DataArea.HoldingRegisters, 0) == 2300 && hub.Notice.Contains("刷新"), "stale simulator range");
            hub.Clear();
            var builder = new WorkbenchVm(hub);
            builder.ApplyTemplate("""{"name":"qt","hex":"aa bb 00 01"}""");
            builder.Generate();
            Check(builder.Frame == "AA BB 00 01" && builder.LengthText.StartsWith("4 "), "Qt template must not gain another checksum");
            builder.Frame = "AA BB 00";
            Check(builder.LengthText.StartsWith("3 "), "edited frame length");
            for (int i = 0; i < 2500; i++) hub.Record(new(now, "test", "RX", [1], i.ToString()));
            hub.Flush();
            Check(hub.Logs.Count == 2000 && hub.Logs[0].Peer == "500" && hub.RxText == $"{2500:N0} B", "burst retention and byte totals");
            var data = new byte[1024 * 1024];
            for (int i = 0; i < 17; i++) hub.Record(new(now, "test", "TX", data));
            hub.Flush();
            Check(hub.Logs.Count == 16, "byte budget across batches");
            hub.Clear();
            for (int i = 0; i < 600; i++) mqtt.Enqueue(new(now, "RX", i.ToString(), [0], 1, false, 70000));
            mqtt.Flush(); hub.Flush();
            Check(mqtt.Messages.Count == 500 && mqtt.Messages[0].Topic == "100" && mqtt.Messages[^1].Topic == "599", "MQTT newest messages");
            Check(hub.RxText == $"{42000000:N0} B", "MQTT byte totals before truncation");
            byte[] payload = [.. new byte[500], .. "match"u8];
            hub.Record(new(now, "test", "RX", payload, Note: "=formula"), 0);
            hub.Flush();
            var records = monitor.View.Cast<LogRow>().ToArray();
            Check(records.Length == 1 && !records[0].TextPreview.Contains("match") && hub.RxText == $"{42000000:N0} B", "full payload filter or offline counters");
            string json = Path.Combine(output, "traffic.json"), csv = Path.Combine(output, "traffic.csv");
            var export = MonitorVm.WriteRows(json, records);
            hub.Clear();
            await export;
            await MonitorVm.WriteRows(csv, records);
            Check(File.ReadAllText(csv).Contains("'=formula"), "CSV formula escape");
            try { await RecordExport.Write(json, _ => throw new IOException("simulated write failure")); }
            catch (IOException ex) when (ex.Message == "simulated write failure") { }
            Check(JsonSerializer.Deserialize<WireEvent[]>(File.ReadAllText(json))!.Single().Data.SequenceEqual(payload), "export snapshot or failed replacement");
            Check(hub.Logs.Count == 0 && hub.RxText == "0 B", "clear");
        }
        finally { await mqtt.Close(); hub.Close(); }
    }
}
