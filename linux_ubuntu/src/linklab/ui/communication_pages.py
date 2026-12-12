from __future__ import annotations

from collections import deque
import threading
from PySide6.QtCore import QTimer, Signal, Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QCheckBox, QLabel
from serial.tools import list_ports
from .common import Page, combo, line, spin, button, row, form, text_area
from ..protocols import codec
from ..protocols.transport import SerialTransport, NetworkTransport


CHECKSUMS = ["None", "CRC16", "CRC32", "SUM8", "XOR8", "LRC"]


class SendPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.mode = combo(["HEX", "UTF-8", "ASCII"])
        self.checksum = combo(CHECKSUMS)
        self.payload = text_area("01 03 00 00 00 03", height=110)
        self.period = spin(1000, 50, 3600000)
        self.periodic = QCheckBox("定时发送")
        self.timer = QTimer(self)
        self._cached = None
        for signal in (self.mode.currentIndexChanged, self.checksum.currentIndexChanged, self.payload.textChanged):
            signal.connect(self._invalidate)
        self.timer.timeout.connect(self.send)
        self.periodic.toggled.connect(self._toggle)
        self.period.valueChanged.connect(lambda value: self.timer.setInterval(value))
        layout.addLayout(row("编码", self.mode, "校验", self.checksum))
        layout.addWidget(self.payload)
        layout.addLayout(row(button("发送", self.send, True), self.periodic, self.period, "毫秒"))

    def _toggle(self, checked):
        if checked:
            self.timer.start(self.period.value())
        else:
            self.timer.stop()

    def _invalidate(self):
        self._cached = None

    def data(self):
        if self._cached is None:
            raw = codec.encode(self.payload.toPlainText(), self.mode.currentText())
            if not raw:
                raise ValueError("请输入发送内容")
            self._cached = raw + codec.checksum(raw, self.checksum.currentText())
        return self._cached

    def send(self):
        if self.owner.busy or self.owner.closed:
            return
        try:
            raw = self.data()
            if not raw:
                raise ValueError("请输入发送内容")
            if self.owner.session is None:
                raise ValueError("请先打开连接")
            session = self.owner.session
            self.owner.submit(lambda: session.send(raw), lambda _: self.owner.hub.log(self.owner.source, "TX", raw))
        except Exception as exc:
            self.timer.stop()
            self.periodic.setChecked(False)
            self.owner.hub.set_notice(str(exc))

    def stop(self):
        self.timer.stop()
        self.periodic.setChecked(False)


class StreamPage(Page):
    connection_lost = Signal(object, str)
    state_changed = Signal(str)

    def __init__(self, hub, parent=None):
        super().__init__(hub, parent)
        self.session = None
        self.source = "连接"
        self._starting = None
        self._rx_lock = threading.Lock()
        self._previews = deque(maxlen=300)
        self._skipped = 0
        self.status = QLabel("尚未连接")
        self.status.setObjectName("statusBanner")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.connection_lost.connect(self._lost, Qt.ConnectionType.QueuedConnection)
        self.hub.counters_changed.connect(self._flush_output)
        self.state_changed.connect(hub.set_notice)

    def add_io(self):
        card = self.card("02  收发工作区", "收发报文同时记录到监视与工具，可按模块筛选并导出。")
        self.sender = SendPanel(self)
        card.addWidget(self.sender)
        self.receive_mode = combo(["HEX", "UTF-8", "ASCII"])
        self.auto_reply = combo(["不自动回复", "原样回显", "固定回复"])
        self.reply = line("OK")
        self.auto_reply.currentIndexChanged.connect(self._configure_reply)
        self.reply.textChanged.connect(self._configure_reply)
        self._configure_reply()
        card.addLayout(row("接收显示", self.receive_mode, "回复", self.auto_reply, self.reply))
        self.output = text_area(readonly=True, height=220)
        self.output.document().setMaximumBlockCount(1500)
        card.addWidget(self.output)
        card.addLayout(row(button("清空显示", self._clear_output), "长报文仅预览前 1,024 字节，完整报文见监视与工具"))
        self.layout.addStretch()

    def _configure_reply(self):
        self._reply = self.auto_reply.currentIndex(), self.reply.text().encode("utf-8")

    def _clear_output(self):
        with self._rx_lock:
            self._previews.clear()
            self._skipped = 0
        self.output.clear()

    def _flush_output(self, *_):
        with self._rx_lock:
            if not self._previews or self.closed:
                return
            batch, skipped = self._previews, self._skipped
            self._previews = deque(maxlen=batch.maxlen)
            self._skipped = 0
        mode = self.receive_mode.currentText()
        lines = [f"[高流量：本次跳过 {skipped} 条预览]"] if skipped else []
        for peer, preview, size in batch:
            suffix = f" … ({size} B)" if size > len(preview) else ""
            lines.append(f"{peer}  {codec.decode(preview, mode)}{suffix}")
        self.output.appendPlainText("\n".join(lines))

    def on_receive(self, session, data, peer):
        if self.closed or (session is not self.session and session is not self._starting):
            return
        with self._rx_lock:
            if len(self._previews) == self._previews.maxlen:
                self._skipped += 1
            self._previews.append((peer, data[:1024], len(data)))
        self.hub.log(self.source, "RX", data, peer)
        mode, fixed = self._reply
        if mode:
            reply = data if mode == 1 else fixed
            try:
                session.send(reply, peer=peer)
                self.hub.log(self.source, "TX", reply, peer)
            except (OSError, ValueError, RuntimeError) as exc:
                self.hub.log(self.source, "ERR", note=f"{peer} 自动回复失败：{exc}")

    def _connection_state(self, message, tone="neutral"):
        self.status.setText(message)
        if self.status.property("statusTone") != tone:
            self.status.setProperty("statusTone", tone)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        for field in self.connection_fields:
            field.setEnabled(self.session is None and self._starting is None)

    def _start(self, session):
        self._starting = session
        self._connection_state("正在建立连接…", "info")
        session.on_data = lambda data, peer: self.on_receive(session, data, peer)
        session.on_closed = self.connection_lost.emit
        self.open_button.setEnabled(False)
        self.submit(session.start, self.opened)

    def operation_failed(self, message):
        super().operation_failed(message)
        if self._starting is not None:
            self._starting = None
            self.open_button.setEnabled(True)
            self._connection_state(f"连接失败：{message}", "error")
        self.hub.log(self.source, "ERR", note=message)

    def _lost(self, session, reason):
        if self.closed or (session is not self.session and session is not self._starting):
            return
        self.disconnect_session()
        self._connection_state(reason, "error")
        self.hub.log(self.source, "ERR", note=reason)
        self.hub.set_notice(reason)

    def opened(self, session):
        if self.closed or self._starting is not session:
            session.stop()
            return
        self.session = session
        self._starting = None
        self.hub.register(self.source, session.send)
        if isinstance(session, NetworkTransport):
            message = f"{session.mode} · 本地 {session.bound_host}:{session.bound_port}"
            if session.mode != "TCP Server":
                message += f" · 远端 {session.host}:{session.port}"
        else:
            message = f"串口已打开 · {session.port} · {session.baudrate} 波特"
        self._connection_state(message, "success")
        self.hub.set_notice(message)
        self.open_button.setEnabled(False)
        self.close_button.setEnabled(True)

    def disconnect_session(self):
        self.sender.stop()
        session = self.session or self._starting
        self.session = self._starting = None
        self.hub.unregister(self.source)
        if session:
            session.stop()
            session.on_data = session.on_closed = None
        self._flush_output()
        self._connection_state("已断开连接")
        self.open_button.setEnabled(True)
        self.close_button.setEnabled(False)

    def close_resources(self):
        super().close_resources()
        self.disconnect_session()


class SerialPage(StreamPage):
    def __init__(self, hub, parent=None):
        super().__init__(hub, parent)
        self.source = "串口"
        card = self.card("01  串口 / RS485", "选择系统现有端口，打开连接后收发；RS485 方向切换由适配器及驱动负责。")
        self.port = combo([], editable=True)
        self.baud = combo([1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800], 9600, True)
        self.bits = combo([5, 6, 7, 8], 8)
        self.parity = combo(["N", "E", "O", "M", "S"])
        self.stopbits = combo(["1", "1.5", "2"])
        self.open_button = button("打开串口", self.connect_serial, True)
        self.close_button = button("关闭", self.disconnect_session)
        self.close_button.setEnabled(False)
        card.addLayout(form(端口=self.port, 波特率=self.baud, 数据位=self.bits, 校验位=self.parity, 停止位=self.stopbits))
        refresh = button("刷新端口", self.refresh_ports)
        self.connection_fields = (self.port, self.baud, self.bits, self.parity, self.stopbits, refresh)
        card.addLayout(row(refresh, self.open_button, self.close_button))
        card.addWidget(self.status)
        self.add_io()
        self.refresh_ports()

    def refresh_ports(self):
        try:
            ports = list_ports.comports()
        except OSError as exc:
            self._connection_state(f"读取串口列表失败，可手动输入端口：{exc}", "error")
            return
        current = self.port.currentText()
        self.port.clear()
        for item in ports:
            self.port.addItem(item.device)
            self.port.setItemData(self.port.count()-1, item.description, 3)
        if current:
            self.port.setCurrentText(current)
        self._connection_state(f"检测到 {len(ports)} 个串口，可手动输入端口")

    def connect_serial(self):
        if self.session or self.busy:
            return
        try:
            config = dict(port=self.port.currentText().strip(), baudrate=int(self.baud.currentText()),
                          bytesize=int(self.bits.currentText()), parity=self.parity.currentText(), stopbits=float(self.stopbits.currentText()))
            if not config["port"]:
                raise ValueError("请选择串口")
            self._start(SerialTransport(**config))
        except Exception as exc:
            self.hub.set_notice(str(exc))


class NetworkPage(StreamPage):
    def __init__(self, hub, parent=None):
        super().__init__(hub, parent)
        self.source = "TCP / UDP"
        card = self.card("01  网络连接", "TCP 客户端、多个客户端连接的服务器与 UDP 收发。服务器发送默认发给全部已连接客户端。")
        self.mode = combo(["TCP Client", "TCP Server", "UDP"])
        self.host = line("127.0.0.1")
        self.port = spin(9000, 1)
        self.local_host = line("0.0.0.0")
        self.local_port = spin(0, 0)
        self.open_button = button("启动连接", self.connect_network, True)
        self.close_button = button("停止", self.disconnect_session)
        self.close_button.setEnabled(False)
        card.addLayout(form(模式=self.mode, 远端地址=self.host, 远端端口=self.port, 本地地址=self.local_host, 本地端口_0自动=self.local_port))
        self.connection_fields = (self.mode, self.host, self.port, self.local_host, self.local_port)
        card.addLayout(row(self.open_button, self.close_button))
        card.addWidget(self.status)
        self.add_io()

    def connect_network(self):
        if self.session or self.busy:
            return
        config = dict(mode=self.mode.currentText(), host=self.host.text().strip(), port=self.port.value(),
                      local_host=self.local_host.text().strip(), local_port=self.local_port.value(),
                      on_state=self.state_changed.emit)
        self._start(NetworkTransport(**config))
