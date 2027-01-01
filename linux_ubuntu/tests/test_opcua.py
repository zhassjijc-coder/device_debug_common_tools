import asyncio
import json
import os
import socket
import unittest
from unittest.mock import AsyncMock
from asyncua import Server, ua

from linklab.protocols.opcua import endpoint, read_points, Scan, _snapshot


def local_port():
    with socket.socket() as stream:
        stream.bind(("127.0.0.1", 0))
        return stream.getsockname()[1]


class OpcTests(unittest.IsolatedAsyncioTestCase):
    def test_endpoint(self):
        self.assertEqual(endpoint("127.0.0.1", 4840), "opc.tcp://127.0.0.1:4840/")
        self.assertEqual(endpoint("::1", 5555, "UA/Plant"), "opc.tcp://[::1]:5555/UA/Plant")
        for host, port in [("bad@host", 123), ("127.0.0.1", 0), ("127.0.0.1", 99999)]:
            with self.assertRaises(ValueError):
                endpoint(host, port)

    async def test_failure_and_cancel(self):
        url = endpoint("127.0.0.1", local_port())
        with self.assertRaises((OSError, ConnectionError)):
            await read_points(url)
        scan = Scan()
        scan.cancel()
        self.assertIsNone(await asyncio.to_thread(scan.run, url))

    async def test_paging_shared_target_and_bad_quality(self):
        client = AsyncMock()
        client.get_node = lambda node: node
        ref = ua.ReferenceDescription()
        ref.NodeClass = ua.NodeClass.Variable
        ref.NodeId = ua.ExpandedNodeId("val", 2)
        ref.DisplayName = ua.LocalizedText("Value")
        first = ua.BrowseResult()
        first.ContinuationPoint = b"more"
        second = ua.BrowseResult()
        second.References = [ref, ref]
        client.uaclient.browse.side_effect = [[first], [second]]
        client.uaclient.browse_next.return_value = [second]
        bad = ua.DataValue(ua.Variant(42, ua.VariantType.Int32), ua.StatusCode(ua.StatusCodes.BadNotReadable))
        client.read_attributes.return_value = [bad]
        rows, skipped = await _snapshot(client)
        self.assertEqual((len(rows), skipped), (1, 0))
        self.assertIn("BadNotReadable", rows[0].quality)
        self.assertEqual(rows[0].node_id, "ns=2;s=val")
        self.assertFalse(client.uaclient.browse_next.call_args.args[0].ReleaseContinuationPoints)

    async def test_loopback(self):
        port = local_port()
        url = endpoint("127.0.0.1", port)
        server = Server()
        await server.init()
        server.set_endpoint(url)
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:linklab:test")
        plant = await server.nodes.objects.add_object(ns, "Plant")
        machine = await plant.add_object(ns, "Machine")
        temperature = await machine.add_variable(ns, "Temperature", 23.5, ua.VariantType.Double)
        await temperature.add_property(ns, "Unit", "deg C", ua.VariantType.String)
        await machine.add_variable(ns, "Enabled", True, ua.VariantType.Boolean)
        await machine.add_variable(ns, "Samples", [1, 2, 3], ua.VariantType.Int32)
        await machine.add_reference(plant.nodeid, ua.NodeId(ua.ObjectIds.Organizes))
        for i in range(135):
            await plant.add_variable(ns, f"Tag{i}", i, ua.VariantType.Int32)
        async with server:
            rows, skipped = await asyncio.wait_for(read_points(url), 25)
            actual = {r.path: r for r in rows if r.path.startswith("Objects/Plant/")}
            self.assertEqual(len(actual), 139)
            self.assertEqual(len({r.node_id for r in rows}), len(rows))
            key = "Objects/Plant/Machine/Temperature"
            self.assertEqual((actual[key].value, actual[key].type, actual[key].quality), ("23.5", "Double", "Good"))
            self.assertEqual(actual[key + "/Unit"].value, "deg C")
            self.assertEqual(actual["Objects/Plant/Machine/Samples"].value, "[1, 2, 3]")
            self.assertEqual(actual["Objects/Plant/Tag134"].value, "134")
            if os.getenv("LINKLAB_DOTNET_TESTS"):
                process = await asyncio.create_subprocess_exec(
                    "dotnet", os.environ["LINKLAB_DOTNET_TESTS"], "--opc-loopback", str(port),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                output, errors = await asyncio.wait_for(process.communicate(), 35)
                self.assertEqual(process.returncode, 0, errors.decode(errors="replace"))
                result = json.loads(output)
                other = {r["Path"]: r for r in result["Points"] if r["Path"].startswith("Objects/Plant/")}
                self.assertEqual(other.keys(), actual.keys())
                for path, row in actual.items():
                    self.assertEqual((other[path]["NodeId"], other[path]["Value"], other[path]["Quality"]),
                                     (row.node_id, row.value, row.quality), path)
