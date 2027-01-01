"""Read a snapshot from one user-specified anonymous OPC UA endpoint."""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import ipaddress
from itertools import islice
import threading
from typing import NamedTuple


class Point(NamedTuple):
    path: str
    node_id: str
    value: str
    type: str
    quality: str
    timestamp: str


def endpoint(host, port, path=""):
    try:
        host = host.strip()
        if host.startswith("[") and host.endswith("]") and ":" in host:
            host = host[1:-1]
        address = ipaddress.ip_address(host)
        if not 1 <= int(port) <= 65535:
            raise ValueError
    except ValueError as exc:
        raise ValueError("请检查 IP 地址和端口（1–65535）。") from exc
    path = path.strip().lstrip("/")
    if any(ch in "?#\\" or ord(ch) < 32 for ch in path) or "://" in path:
        raise ValueError("请仅填写端点路径，例如 /UA/Server。")
    name = str(address) if address.version == 4 else f"[{address}]"
    return f"opc.tcp://{name}:{port}/{path}"


def format_value(value):
    if value is None:
        return "—"
    if isinstance(value, bytes):
        return value.hex().upper()
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(map(format_value, value)) + "]"
    return str(getattr(value, "Text", value))


def _point(path, node, data):
    variant = data.Value
    kind = variant.VariantType.name if variant else "Null"
    if variant and variant.is_array:
        kind += "[]"
    stamp = data.SourceTimestamp or data.ServerTimestamp
    if stamp and stamp.tzinfo:
        stamp = stamp.astimezone(timezone.utc)
    stamp = stamp.isoformat(" ", timespec="milliseconds")[:23] if isinstance(stamp, datetime) else ""
    status = data.StatusCode
    quality = "Good" if status.is_good() else f"{status.name} 0x{status.value:08X}"
    return Point(path, node.to_string(), format_value(variant.Value if variant else None), kind, quality, stamp)


async def _snapshot(client):
    from asyncua import ua
    limits = {ua.StatusCodes.BadTooManyOperations, ua.StatusCodes.BadResponseTooLarge, ua.StatusCodes.BadEncodingLimitsExceeded}
    root = ua.NodeId(ua.ObjectIds.ObjectsFolder)
    queue = deque([(root, "Objects")])
    seen = {root}
    variables = []
    namespaces = None
    skipped, size = 0, 32
    while queue:
        parents = list(islice(queue, size))
        request = ua.BrowseParameters()
        request.RequestedMaxReferencesPerNode = 256
        for node, _ in parents:
            description = ua.BrowseDescription()
            description.NodeId = node
            description.BrowseDirection = ua.BrowseDirection.Forward
            description.ReferenceTypeId = ua.NodeId(ua.ObjectIds.HierarchicalReferences)
            description.IncludeSubtypes = True
            description.NodeClassMask = ua.NodeClass.Object | ua.NodeClass.Variable | ua.NodeClass.View
            description.ResultMask = ua.BrowseResultMask.All
            request.NodesToBrowse.append(description)
        try:
            pages = await client.uaclient.browse(request)
        except ua.UaStatusCodeError as exc:
            if exc.code not in limits or len(parents) == 1:
                raise
            size = max(1, len(parents) // 2)
            continue
        if len(pages) != len(parents):
            raise ValueError("OPC UA 浏览结果数量不匹配")
        for page in pages:
            parent, path = queue.popleft()
            if page.StatusCode.value == ua.StatusCodes.BadNoContinuationPoints and len(parents) > 1:
                size = 1
                queue.append((parent, path))
                continue
            while True:
                if not page.StatusCode.is_good():
                    if parent == root:
                        page.StatusCode.check()
                    skipped += 1
                    break
                for ref in page.References or ():
                    target = ref.NodeId
                    if getattr(target, "ServerIndex", 0):
                        skipped += 1
                        continue
                    index = target.NamespaceIndex
                    uri = getattr(target, "NamespaceUri", None)
                    if uri:
                        if namespaces is None:
                            namespaces = await client.get_namespace_array()
                        if uri not in namespaces:
                            skipped += 1
                            continue
                        index = namespaces.index(uri)
                    node = ua.NodeId(target.Identifier, index, target.NodeIdType)
                    if node in seen:
                        continue
                    seen.add(node)
                    label = ref.DisplayName.Text or ref.BrowseName.Name or node.to_string()
                    item = (node, f"{path}/{label}")
                    queue.append(item)
                    if ref.NodeClass == ua.NodeClass.Variable:
                        variables.append(item)
                if not page.ContinuationPoint:
                    break
                more = ua.BrowseNextParameters()
                more.ReleaseContinuationPoints = False
                more.ContinuationPoints = [page.ContinuationPoint]
                page, = await client.uaclient.browse_next(more)

    variables.sort(key=lambda item: item[0].NamespaceIndex == 0)
    points = []
    size = 128
    while len(points) < len(variables):
        batch = variables[len(points):len(points) + size]
        try:
            values = await client.read_attributes([client.get_node(node) for node, _ in batch], ua.AttributeIds.Value)
        except ua.UaStatusCodeError as exc:
            if exc.code not in limits or len(batch) == 1:
                raise
            size = max(1, len(batch) // 2)
            continue
        if len(values) != len(batch):
            raise ValueError("OPC UA 读取结果数量不匹配")
        points.extend(_point(path, node, data) for (node, path), data in zip(batch, values))
    return points, skipped


async def read_points(url):
    from asyncua import Client
    client = Client(url, timeout=8)
    connected = False
    try:
        await asyncio.wait_for(client.connect(), 12)
        connected = True
        return await _snapshot(client)
    finally:
        try:
            if connected:
                await asyncio.wait_for(client.disconnect(), 3)
        finally:
            client.disconnect_socket()


class Scan:
    """Own the worker's event loop and allow cancellation even during connection."""
    def __init__(self):
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._task = None

    def cancel(self):
        with self._lock:
            if self.cancelled.is_set():
                return
            self.cancelled.set()
            if self._task is not None:
                self._task.get_loop().call_soon_threadsafe(self._task.cancel)

    async def _run(self, url):
        with self._lock:
            if self.cancelled.is_set():
                return None
            self._task = asyncio.current_task()
        try:
            return await read_points(url)
        except asyncio.CancelledError:
            return None
        except (TimeoutError, asyncio.TimeoutError) as error:
            raise TimeoutError("连接或读取超时，请检查地址、端口和端点路径") from error
        finally:
            with self._lock:
                self._task = None

    def run(self, url):
        return asyncio.run(self._run(url))
