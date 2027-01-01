from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import QFileDialog, QLabel, QTableView

from .common import Page, button, form, line, row, spin
from ..protocols.opcua import Scan, endpoint
from ..services.export import write_records


class PointModel(QAbstractTableModel):
    titles = ("点位路径", "NodeId", "当前值", "类型", "质量", "时间 (UTC)")

    def __init__(self, parent):
        super().__init__(parent)
        self.points = []

    def replace(self, points):
        self.beginResetModel()
        self.points = points
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.points)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.titles)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.titles[section]

    def data(self, index, role):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.points[index.row()][index.column()]


class OpcPage(Page):
    def __init__(self, hub, parent=None):
        super().__init__(hub, parent)
        self.scan = None
        config = self.card("OPC UA 服务器", "匿名只读 · 安全模式 None · 请在可信网络使用。默认只需填写 IP 和端口。")
        self.host = line("127.0.0.1")
        self.port = spin(4840, 1)
        self.path = line("", "可留空，例如 /UA/Server")
        config.addLayout(form(IP_地址=self.host, 端口=self.port, 端点路径=self.path))
        self.read_button = button("读取全部点位", self.read, True)
        self.cancel_button = button("取消", self.cancel_scan)
        config.addLayout(row(self.read_button, self.cancel_button))
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        config.addWidget(self.status)
        card = self.card("点位快照")
        self.search = line("", "筛选路径、NodeId、值或质量")
        self.search.setMinimumWidth(220)
        self.export_button = button("导出 JSON", self.export)
        self.count = QLabel()
        card.addLayout(row(self.search, self.export_button, self.count))
        self.model = PointModel(self)
        self.filtered = QSortFilterProxyModel(self)
        self.filtered.setSourceModel(self.model)
        self.filtered.setFilterKeyColumn(-1)
        self.filtered.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.table = QTableView()
        self.table.setModel(self.filtered)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setMinimumHeight(370)
        for i, width in enumerate((285, 165, 155, 115, 125, 205)):
            self.table.setColumnWidth(i, width)
        card.addWidget(self.table)
        self.layout.addStretch()
        self.search.textChanged.connect(self.filter_rows)
        self.busy_changed.connect(self.update_buttons)
        self.host.textChanged.connect(self.reset)
        self.port.valueChanged.connect(self.reset)
        self.path.textChanged.connect(self.reset)
        self.reset()

    def reset(self):
        self.model.replace([])
        self.status.setText("从 Objects 递归读取可访问的变量，每次读取完成后自动断开。")
        self.update_buttons()

    def filter_rows(self, text):
        self.filtered.setFilterFixedString(text.strip())
        self.update_buttons()

    def update_buttons(self):
        for widget in (self.host, self.port, self.path, self.read_button):
            widget.setEnabled(not self.busy)
        self.cancel_button.setEnabled(self.scan is not None and not self.scan.cancelled.is_set())
        n = self.filtered.rowCount()
        self.count.setText(f"{n} / {len(self.model.points)}")
        self.export_button.setEnabled(not self.busy and n > 0)

    def read(self):
        if self.busy or self.closed:
            return
        self.reset()
        try:
            url = endpoint(self.host.text(), self.port.value(), self.path.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        scan = self.scan = Scan()
        self.status.setText(f"正在浏览并读取 {url} …")

        def done(result):
            self.scan = None
            if result is None or scan.cancelled.is_set():
                self.status.setText("读取已取消")
                return
            points, skipped = result
            self.model.replace(points)
            bad = sum(p.quality != "Good" for p in points)
            self.status.setText(f"已读取 {len(points)} 个点位 · 质量异常 {bad} · 未能浏览 {skipped} · 已断开")

        self.submit(lambda: scan.run(url), done)

    def operation_failed(self, message):
        if self.scan:
            self.status.setText("读取已取消" if self.scan.cancelled.is_set() else
                                f"读取失败，请检查地址、端点路径和匿名访问权限。{message}")
            self.scan = None
        else:
            self.hub.set_notice(f"导出失败。{message}")

    def cancel_scan(self):
        if self.scan:
            self.scan.cancel()
            self.status.setText("正在取消…")
            self.update_buttons()

    def export(self):
        if self.busy or not self.filtered.rowCount():
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出筛选结果", "opc-ua.json", "JSON (*.json)")
        if not path:
            return
        rows = [self.model.points[self.filtered.mapToSource(self.filtered.index(i, 0)).row()]
                for i in range(self.filtered.rowCount())]
        keys = ("Path", "NodeId", "Value", "Type", "Quality", "Timestamp")
        self.submit(lambda: write_records(path, "json", keys, (dict(zip(keys, p)) for p in rows)),
                    lambda n: self.hub.set_notice(f"已导出 {n} 个点位"))
