"""Вкладка 3D-визуализации. Независимый куб и просмотр снимка транспорта из XML."""

from dataclasses import dataclass
from math import atan2, cos, isfinite, radians, sin, sqrt
from os.path import basename
import re

from PySide6.QtCore import (
    QEvent, QLineF, QObject, QPointF, QRectF, QSignalBlocker, QSortFilterProxyModel,
    QStringListModel, Qt, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient, QTransform, QVector3D, qGray,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListView, QPushButton, QToolButton, QVBoxLayout, QWidget,
)


IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
# Единая палитра граней и стрелок X, Y, Z в обеих темах.
AXIS_COLORS = ("#be4d3e", "#19794f", "#306ba4")


class VisualizationTab(QObject):
    """Переключает просмотр XML и независимую матрицу с ползунками."""

    def __init__(self, ui):
        super().__init__(ui.visTab)
        self.ui = ui
        self.dimensions = (ui.visCoordinateX, ui.visCoordinateY, ui.visCoordinateZ)
        self.sliders = []
        self.cells = {}
        self.values = {}
        self.steps = {}
        self.step_sliders = {}
        self.active_slider = None

        # Сначала диагональ, затем остальные ячейки построчно.
        # Например, Y→X означает, что к X прибавляется коэффициент, умноженный на Y.
        for key in ("X", "Y", "Z", "XY", "XZ", "YX", "YZ", "ZX", "ZY"):
            row, col = "XYZ".index(key[0]), "XYZ".index(key[-1])
            slider = getattr(ui, "visSlider" + key)
            label = getattr(ui, "visScale" + key)
            cell = ui.visMatrixGrid.itemAtPosition(row, col).widget()
            cell.setFixedWidth(ui.matrixRow1Col1Edit.width())
            cell.setProperty("role", "factor" if row == col else "number")
            label.setProperty("role", "scaleValue")
            getattr(ui, "visAxis" + key).setProperty("role", "axis")
            self.sliders.append(slider)
            self.cells[slider] = cell
            self.values[row, col] = (slider, label)
            self._add_steps(slider, label, key)
            slider.setCursor(Qt.PointingHandCursor)
            slider.installEventFilter(self)
            slider.valueChanged.connect(self._update_preview)

        for label in self.dimensions:
            label.setProperty("role", "number")
        ui.visSliderContent.setAutoFillBackground(False)
        ui.visSliderScroll.viewport().setAutoFillBackground(False)
        ui.visSliderScroll.verticalScrollBar().setSingleStep(15)
        ui.btnVis.clicked.connect(lambda: ui._show_tab(ui.visTab))
        ui.btnVisRestore.clicked.connect(self.reset_matrix)
        self._setup_viewer()
        self._update_preview()

    def _setup_viewer(self):
        ui = self.ui
        self.viewer = VehicleView(ui.visViewport)
        ui.visViewportLayout.insertWidget(0, self.viewer, 1)
        self.viewer.hide()
        self.viewer.picked.connect(self._pick)
        self.file_mode = False
        self._file_dirty = False
        self._last_editor_selection = None
        self._loaded_path = None
        self._saved_camera = None
        self.panel = QWidget(ui.visTab)
        self.panel.setObjectName("visObjectPanel")
        self.panel.setFixedWidth(290)
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.summary = QLabel()
        self.summary.setObjectName("visSummary")
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setFixedWidth(self.panel.width())
        layout.addWidget(self.summary)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setObjectName("visSearch")
        layout.addWidget(self.search)
        self.objects = QListView()
        self.objects.setObjectName("visObjects")
        self.objects.setUniformItemSizes(True)
        self.objects.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.objects.setEditTriggers(QListView.NoEditTriggers)
        self.names = QStringListModel(self.objects)
        self.matches = QSortFilterProxyModel(self.objects)
        self.matches.setSourceModel(self.names)
        self.matches.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.objects.setModel(self.matches)
        self.search.textChanged.connect(self.matches.setFilterFixedString)
        self.objects.selectionModel().currentChanged.connect(self._select_row)
        layout.addWidget(self.objects, 1)
        ui.visValuesLayout.insertWidget(ui.visValuesLayout.indexOf(ui.visSliderScroll), self.panel, 1)
        self.panel.hide()
        self.isolate_button = QPushButton(ui.visTab)
        self.isolate_button.setObjectName("btnVisIsolate")
        self.isolate_button.clicked.connect(self._toggle_isolation)
        self.mode_button = QPushButton(ui.visTab)
        self.mode_button.setObjectName("btnVisMode")
        self.mode_button.clicked.connect(lambda: self._set_file_mode(not self.file_mode))
        for button in (self.isolate_button, self.mode_button):
            button.setCursor(Qt.PointingHandCursor)
            ui.visValuesLayout.insertWidget(ui.visValuesLayout.indexOf(ui.btnVisRestore), button)
            button.hide()
        ui.visTitle.setTextFormat(Qt.PlainText)

    def clear_file(self):
        self._loaded_path = None
        self._last_editor_selection = None
        self._file_dirty = False
        self.viewer.set_scene([])
        self.viewer.selected = -1
        self.names.setStringList([])
        self.search.clear()
        if self.file_mode:
            self._set_file_mode(False)
        self.mode_button.hide()
        self.ui.btnVisSave.show()

    def file_changed(self):
        self._file_dirty = True
        if self.ui.mainTabs.currentWidget() is self.ui.visTab:
            self.refresh()

    def refresh(self):
        ui = self.ui
        if not ui.current_tree:
            return
        selected = ui.current_object_element
        if not self._file_dirty and selected is self._last_editor_selection:
            return
        new_file = ui.current_file_path != self._loaded_path
        previous = self.viewer.selected
        old_key = self.viewer.blocks[previous].key if previous >= 0 else None
        blocks, row = _components(ui.current_tree.getroot(), selected)
        if not blocks:
            self.clear_file()
            return
        # При обновлении файла из игры сохраняем локальный выбор и камеру.
        if self._file_dirty and not new_file and old_key:
            row = next((i for i, b in enumerate(blocks) if b.key == old_key), row)
        self._loaded_path = ui.current_file_path
        self._last_editor_selection = selected
        self._file_dirty = False
        self.viewer.set_scene(blocks)
        with QSignalBlocker(self.objects.selectionModel()):
            self.names.setStringList([b.name for b in blocks])
        if new_file:
            self.viewer.isolated = False
            self.viewer.reset_camera()
        self._pick(row if row is not None else 0)
        self._set_file_mode(new_file or self.file_mode)

    def _set_file_mode(self, enabled):
        ui = self.ui
        self.file_mode = enabled and bool(self.viewer.blocks)
        self._highlight(None)
        for widget in (self.viewer, self.panel, self.isolate_button):
            widget.setVisible(self.file_mode)
        for widget in (ui.visCube, ui.visSliderScroll, ui.btnVisRestore, ui.visLegendLine):
            widget.setVisible(not self.file_mode)
        ui.visSliderScroll.setEnabled(not self.file_mode)
        self.mode_button.setVisible(bool(self.viewer.blocks))
        ui.btnVisSave.setVisible(not self.viewer.blocks)
        ui.visTitle.setToolTip(self._loaded_path if self.file_mode else "")
        self.translate(self.texts)
        if not self.file_mode:
            self._update_preview()

    def _toggle_isolation(self):
        view = self.viewer
        if view.isolated:
            view.azimuth, view.elevation, view.zoom, view.pan = self._saved_camera
        else:
            self._saved_camera = view.azimuth, view.elevation, view.zoom, view.pan
            view.reset_camera()
        view.isolated = not view.isolated
        self._show_component()

    def _pick(self, row):
        source = self.names.index(row, 0)
        if not self.matches.mapFromSource(source).isValid():
            self.search.clear()
        index = self.matches.mapFromSource(source)
        self.objects.setCurrentIndex(index)
        self.objects.scrollTo(index)
        self.viewer.selected = row
        if self.file_mode:
            self._show_component()

    def _select_row(self, index):
        if index.isValid():
            self.viewer.selected = self.matches.mapToSource(index).row()
            if self.file_mode:
                self._show_component()

    def _show_component(self):
        view = self.viewer
        block = view.blocks[view.selected]
        texts = self.texts
        self.ui._set_object_summary(self.summary, view.selected + 1, len(view.blocks), block.body)
        self.isolate_button.setText(texts["vis_all" if view.isolated else "vis_isolate"])
        self.isolate_button.setToolTip(texts["tip_vis_all" if view.isolated else "tip_vis_isolate"])
        for (row, col), (slider, _) in self.values.items():
            value = block.matrix[row][col]
            cell = self.cells[slider]
            exact = f"{value:.0f}" if isinstance(value, int) or value.is_integer() else str(value)
            cell.setText(exact if cell.fontMetrics().horizontalAdvance(exact) <= 84 else f"{value:.4g}")
            cell.setToolTip(f"{slider.accessibleName()} = {exact}")
        for axis, label, value in zip("XYZ", self.dimensions, block.position):
            label.setText(f"{axis}  ·  {value:g}")
        view.update()

    def _add_steps(self, slider, label, key):
        grid = self.ui.visSliderGrid
        row, column, _, _ = grid.getItemPosition(grid.indexOf(label))
        grid.removeWidget(label)
        controls = QHBoxLayout()
        controls.setSpacing(3)
        controls.addWidget(label)
        self.steps[slider] = []
        for delta, name, symbol in ((-1, "Minus", "‹"), (1, "Plus", "›")):
            button = QToolButton(self.ui.visSliderContent)
            button.setObjectName(f"visStep{name}{key}")
            button.setText(symbol)
            button.setFixedSize(20, 26)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _, d=delta: slider.setValue(slider.value() + d))
            self.steps[slider].append(button)
            self.step_sliders[button] = slider
            button.installEventFilter(self)
            controls.addWidget(button)
        grid.addLayout(controls, row, column)

    def eventFilter(self, widget, event):
        slider = self.step_sliders.get(widget, widget)
        kind = event.type()
        if kind == QEvent.Wheel:
            # Колесо над ползунком прокручивает список, не меняя матрицу.
            event.ignore()
            return True
        if kind == QEvent.FocusIn and event.reason() != Qt.MouseFocusReason:
            self.ui.visSliderScroll.ensureWidgetVisible(slider, 0, 10)
        if kind in (QEvent.Enter, QEvent.FocusIn, QEvent.MouseButtonPress, QEvent.KeyPress):
            self._highlight(slider)
        elif kind in (QEvent.Leave, QEvent.FocusOut, QEvent.MouseButtonRelease):
            dragging = slider.isSliderDown() and kind != QEvent.MouseButtonRelease
            if self.active_slider is slider and not dragging and not slider.underMouse():
                self._highlight(None)
        return False

    def _highlight(self, slider):
        if self.active_slider is slider:
            return
        # Подсвечиваем всю дорожку вместе с бегунком и связанной ячейкой.
        for current in (self.active_slider, slider):
            if current is None:
                continue
            for widget, prop in ((current, "activeSlider"), (self.cells[current], "activeCell")):
                widget.setProperty(prop, current is slider)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
        self.active_slider = slider

    def _update_preview(self):
        if self.file_mode:
            return
        matrix = [[0] * 3 for _ in range(3)]
        for (row, col), (slider, label) in self.values.items():
            value = slider.value()
            matrix[row][col] = value
            self.cells[slider].setText(str(value))
            label.setText(f"{value}×" if row == col else str(value))
            minus, plus = self.steps[slider]
            minus.setEnabled(value > slider.minimum())
            plus.setEnabled(value < slider.maximum())

        self.ui.visCube.set_matrix(tuple(map(tuple, matrix)))
        for axis, label, size in zip("XYZ", self.dimensions, self.ui.visCube.dimensions):
            label.setText(f"{axis}  ·  {size}")

    def reset_matrix(self):
        for (row, col), (slider, _) in self.values.items():
            with QSignalBlocker(slider):
                slider.setValue(IDENTITY[row][col])
        self._update_preview()
        self.ui.visSliderScroll.verticalScrollBar().setValue(0)

    def apply_theme(self, monochrome):
        self.ui.visCube.monochrome = monochrome
        self.ui.visCube.update()

    def translate(self, texts):
        self.texts = texts
        ui = self.ui
        ui.btnVis.setToolTip(texts["tip_visualization"])
        ui.visTitle.setText(texts["vis_title"])
        ui.visBadge.setText(texts["vis_badge"])
        ui.visOriginal.setText(texts["vis_original"] + "  1 × 1 × 1")
        ui.visMatrixTitle.setText(texts["matrix_text"])
        ui.visScaleTitle.setText(texts["vis_scale"])
        ui.visShearTitle.setText(texts["vis_shear"])
        ui.btnVisSave.setText(texts["savematrix_btn"])
        ui.btnVisSave.setToolTip(texts["tip_vis_preview"])
        ui.btnVisRestore.setText(texts["vis_reset"])
        ui.btnVisRestore.setToolTip(texts["tip_vis_reset"])
        self.search.setPlaceholderText(texts["search_objects_placeholder"])
        self.isolate_button.setToolTip(texts["tip_vis_isolate"])
        self.mode_button.setText(texts["vis_manual" if self.file_mode else "vis_file"])
        self.mode_button.setToolTip(texts["tip_vis_manual" if self.file_mode else "tip_vis_read_only"])
        for (row, col), (slider, _) in self.values.items():
            name = "XYZ"[row] if row == col else f"{'XYZ'[col]} → {'XYZ'[row]}"
            title = texts["vis_scale" if row == col else "vis_shear"]
            slider.setAccessibleName(f"{title} {name}")
            for button, key in zip(self.steps[slider], ("tip_step_down", "tip_step_up")):
                button.setToolTip(texts[key])
                button.setAccessibleName(f"{name} · {texts[key]}")
            self.cells[slider].setToolTip(f"{title}  {name}")
        if self.file_mode:
            ui.visTitle.setText(ui.visTitle.fontMetrics().elidedText(
                basename(self._loaded_path), Qt.ElideMiddle, 363))
            ui.visBadge.setText(texts["vis_read_only"])
            ui.visOriginal.setText(texts["vis_controls"])
            self._show_component()


# Ортографическая проекция. Камера находится на 26° выше плоскости XZ,
# ровно между осями X и Z. Все три оси используют один масштаб.
_ELEVATION = radians(26)
_X = QPointF(1 / sqrt(2), sin(_ELEVATION) / sqrt(2))
_Y = QPointF(0, -cos(_ELEVATION))
_Z = QPointF(-_X.x(), _X.y())
_CAMERA = QVector3D(cos(_ELEVATION) / sqrt(2), sin(_ELEVATION), cos(_ELEVATION) / sqrt(2))


class CubeView(QWidget):
    """Рисует проекцию куба после применения матрицы 3 × 3 к его вершинам."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.monochrome = False
        self.set_matrix(IDENTITY)

    def set_matrix(self, matrix):
        self.matrix = matrix
        # Столбцы M — новые направления единичных рёбер при v' = M v.
        columns = [QVector3D(*column) for column in zip(*matrix)]
        self.edges = tuple(_X * v.x() + _Y * v.y() + _Z * v.z() for v in columns)
        # Габариты по мировым осям от минимальной до максимальной координаты.
        self.dimensions = tuple(sum(map(abs, row)) for row in matrix)

        # Определяем видимую сторону каждой пары граней. При отражении
        # ориентация векторного произведения меняется вместе со знаком определителя.
        normals = [QVector3D.crossProduct(columns[i - 2], columns[i - 1]) for i in range(3)]
        determinant = QVector3D.dotProduct(columns[0], normals[0])
        self.flat = determinant == 0
        if self.flat:
            # У сплющенного куба оставляем цвет грани с наибольшей площадью.
            self.flat_axis = max(range(3), key=lambda i: normals[i].lengthSquared())
        self.visible_sides = tuple(
            -1 if QVector3D.dotProduct(normal, _CAMERA) * determinant < 0 else 1
            for normal in normals
        )
        self.update()

    @property
    def scale(self):
        return tuple(self.matrix[i][i] for i in range(3))

    def _color(self, hex_color, alpha=255):
        color = QColor(hex_color)
        if self.monochrome:
            gray = qGray(color.rgb())
            color.setRgb(gray, gray, gray)
        color.setAlpha(alpha)
        return color

    def _unit_size(self):
        # Границы всех восьми вершин после проекции и исходного контура.
        width = max(2 * _X.x(), sum(abs(p.x()) for p in self.edges))
        height = max(2 * _X.y() - _Y.y(), sum(abs(p.y()) for p in self.edges))
        return max(1.0, min(self.height() * 0.32, (self.width() - 132) / width,
                            (self.height() - 112) / height))

    def paintEvent(self, event):
        unit = self._unit_size()
        original = [direction * (unit / 2) for direction in (_X, _Y, _Z)]
        axes = [edge * (unit / 2) for edge in self.edges]
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            bounds = [axis * size for axis, size in zip(original, self.dimensions)]
            self._draw_floor(painter, *bounds, unit)
            self._draw_box(painter, axes)
            if self.dimensions != (1, 1, 1) or self.flat:
                self._draw_reference(painter, *original)
            self._draw_axes(painter, axes)

    def _draw_floor(self, painter, x, y, z, unit):
        painter.save()
        painter.translate(-y)
        # Сетка привязана к единице модели. При отдалении убираем мелкие деления.
        step = unit / 4 if unit >= 120 else unit / 2 if unit >= 60 else unit
        step_x, step_z = _X * step, _Z * step
        radius = self.width() * 0.55
        grid = QRadialGradient(QPointF(), radius)
        grid.setColorAt(0, self._color("#95866c", 85))
        grid.setColorAt(0.65, self._color("#95866c", 50))
        grid.setColorAt(1, self._color("#95866c", 0))
        painter.setPen(QPen(grid, 0.9))
        n = int(radius / step_z.y()) + 1
        lines = []
        for i in range(-n, n + 1):
            for a, b in ((step_x, step_z), (step_z, step_x)):
                lines.append(QLineF(a * i - b * n, a * i + b * n))
        painter.drawLines(lines)

        shadow = QRadialGradient(QPointF(), 1)
        shadow.setColorAt(0, self._color("#294431", 90))
        shadow.setColorAt(1, self._color("#294431", 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(shadow)
        # Эллипс тени лежит в той же плоскости XZ, что и основание.
        a = x * 1.18 + _X * 28
        b = z * 1.18 + _Z * 28
        painter.setTransform(QTransform(a.x(), a.y(), b.x(), b.y(), 0, 0), True)
        painter.drawEllipse(QPointF(), 1, 1)
        painter.restore()

    @staticmethod
    def _faces(x, y, z):
        # Грани в порядке осей X, Y, Z.
        return (
            QPolygonF([x + z + y, x - z + y, x - z - y, x + z - y]),
            QPolygonF([y - x - z, y + x - z, y + x + z, y - x + z]),
            QPolygonF([z - x + y, z + x + y, z + x - y, z - x - y]),
        )

    @staticmethod
    def _flat_outline(axes):
        # При нулевом определителе проекция может быть шестиугольником,
        # отрезком или точкой. Обходим рёбра по углу, без внутренних швов.
        edges = [-p if p.y() < 0 or (p.y() == 0 and p.x() < 0) else p for p in axes]
        edges.sort(key=lambda p: atan2(p.y(), p.x()))
        start = -sum(edges, QPointF())
        points = [start]
        for edge in edges + [-p for p in edges]:
            points.append(points[-1] + edge * 2)
        return QPolygonF(points)

    def _draw_box(self, painter, axes):
        if self.flat:
            faces = (self._flat_outline(axes),)
            colors = (AXIS_COLORS[self.flat_axis],)
        else:
            faces = self._faces(*(v * sign for v, sign in zip(axes, self.visible_sides)))
            colors = AXIS_COLORS
        outline = self._color("#29343b")
        painter.setPen(QPen(outline, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        vertices = {}
        for face, color in zip(faces, colors):
            painter.setBrush(QColor(color))
            painter.drawPolygon(face)
            for point in face:
                vertices[point.toTuple()] = point
        painter.setBrush(Qt.white)
        for point in vertices.values():
            painter.drawEllipse(point, 4, 4)

    def _draw_reference(self, painter, x, y, z):
        right, top, front = self._faces(x, y, z)
        # Обходим каждое видимое ребро один раз, чтобы штрихи не накладывались.
        path = QPainterPath()
        path.addPolygon(QPolygonF([top[0], top[1], right[2], front[2], front[3], top[3], top[0]]))
        path.addPolygon(QPolygonF([top[3], top[2], top[1]]))
        path.moveTo(top[2])
        path.lineTo(front[2])
        painter.setBrush(Qt.NoBrush)
        # Светлая подложка сохраняет контраст штрихов на тёмных гранях.
        dash = min(5.5, x.x() * 0.45)
        for color, width in ((QColor(255, 255, 255, 145), 3), (self._color("#42574a"), 1.6)):
            pen = QPen(color, width, Qt.DashLine, Qt.FlatCap, Qt.RoundJoin)
            pen.setDashPattern([dash / width, dash / width])
            painter.setPen(pen)
            painter.drawPath(path)

    def _draw_axes(self, painter, axes):
        font = QFont(["Inter 18pt", "Inter", "Segoe UI"])
        font.setPixelSize(18)
        font.setBold(True)
        painter.setFont(font)
        labels = []
        for name, axis, fallback, color in zip("XYZ", axes, (_X, _Y, _Z), AXIS_COLORS):
            direction = QLineF(QPointF(), fallback if axis.isNull() else axis).unitVector().p2()
            length = min((self.width() / 2 - 38) / max(abs(direction.x()), 0.001),
                         (self.height() / 2 - 33) / max(abs(direction.y()), 0.001))
            tip = direction * length
            base = tip - direction * 12
            side = QPointF(-direction.y(), direction.x()) * 7
            # Светлый контур отделяет стрелку от грани того же цвета.
            arrow = QPainterPath(axis)
            arrow.lineTo(tip)
            arrow.moveTo(base + side)
            arrow.lineTo(tip)
            arrow.lineTo(base - side)
            painter.setBrush(Qt.white)
            for ink, width in ((QColor(255, 255, 255, 230), 5.2), (QColor(color), 2.8)):
                painter.setPen(QPen(ink, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.strokePath(arrow, painter.pen())
                painter.drawEllipse(axis, 5, 5)
            # При совпадении проекций оставляем стрелки вдоль истинного
            # направления, а буквы разводим вдоль ближайшего края виджета.
            origin = tip + direction * 20
            step = QPointF(0, 24) if abs(tip.x()) > self.width() / 2 - 40 else QPointF(24, 0)
            for offset in (0, -1, 1, -2, 2):
                label = origin + step * offset
                if (abs(label.x()) < self.width() / 2 - 10 and abs(label.y()) < self.height() / 2 - 10
                        and all(QLineF(label, previous).length() >= 22 for previous in labels)):
                    break
            labels.append(label)
            painter.drawText(QRectF(label.x() - 12, label.y() - 12, 24, 24), Qt.AlignCenter, name)


@dataclass(frozen=True, slots=True)
class Component:
    """Снимок компонента. Здесь нет ссылок на изменяемое дерево редактора."""

    name: str
    body: str
    position: tuple
    matrix: tuple
    color: str

    @property
    def key(self):
        return self.body, self.position, self.name


def _numbers(values, count):
    try:
        result = tuple(float(v) for v in values)
        if len(result) == count and all(isfinite(n) and abs(n) <= 1e9 for n in result):
            return result
    except ValueError:
        pass
    return None


def iter_vehicle_components(root):
    """Берём только компоненты транспорта, не записи логики с теми же тегами."""
    bodies = root.findall("./bodies/body")
    for body in bodies or [root]:
        body_id = body.get("unique_id", "")
        elements = body.findall("components/c") if bodies else body.findall("./c") + body.findall("./o")
        for c in elements:
            obj = c.find("o")
            if obj is None:
                obj = c
            yield c, obj, body_id


def _components(root, selected):
    blocks = []
    current = None
    for c, obj, body_id in iter_vehicle_components(root):
        vp = obj.find("vp")
        if vp is None:
            vp = c.find("vp")
        coords = vp.attrib if vp is not None else {}
        position = _numbers((coords.get(axis, "0") for axis in "xyz"), 3)
        matrix = IDENTITY
        rotation = c.get("r") or obj.get("r")
        if rotation:
            values = _numbers(rotation.split(","), 9)
            if values is None:
                continue
            matrix = tuple(values[i:i+3] for i in (0, 3, 6))
        if position is None:
            continue
        if selected is c or selected is obj:
            current = len(blocks)
        # У старых файлов цвет записан как RRGGBBAA, у новых — RRGGBB.
        raw = obj.get("bc", "")
        color = raw[:6] if len(raw) == 8 else raw.zfill(6)
        if not raw or not re.fullmatch("[0-9a-fA-F]{6}", color):
            color = "A8B9C1" if c.get("d") else "C4CFD2"
        blocks.append(Component(c.get("d") or obj.get("d") or "object", body_id,
                                position, matrix, "#" + color))
    return blocks, current


class VehicleView(QWidget):
    """Ортографическая блочная модель из координат vp и преобразований r."""

    picked = Signal(int)
    ARROW_SPACE = 60
    ARROW_COLOR = "#404B50"

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("visVehicle")
        self.blocks = []
        self.selected = -1
        self.isolated = False
        self._projected = []
        self._press = None
        self.setCursor(Qt.OpenHandCursor)
        self.reset_camera()

    def reset_camera(self):
        self.azimuth, self.elevation = radians(56), radians(24)
        self.zoom = 1.0
        self.pan = QPointF()
        self.update()

    def set_scene(self, blocks):
        self.blocks = blocks
        self._projected.clear()
        if blocks:
            bounds = []
            for axis in range(3):
                lo, hi = float("inf"), -float("inf")
                for block in blocks:
                    center = block.position[axis]
                    half = sum(map(abs, block.matrix[axis])) / 2
                    # Несколько вырожденных осей длиной до 10⁶ не должны
                    # уменьшать всю модель до точки. Матрицу не меняем.
                    if half > 100:
                        half = 0.5
                    lo, hi = min(lo, center - half), max(hi, center + half)
                bounds.append((lo, hi))
            self.center = tuple((lo + hi) / 2 for lo, hi in bounds)
            self.extent = tuple(max(1, hi - lo) for lo, hi in bounds)
        self.update()

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            self._press = self._last = event.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        delta = event.position() - self._last
        self._last = event.position()
        if event.buttons() & Qt.RightButton:
            self.pan += delta
        else:
            self.azimuth -= delta.x() * 0.01
            self.elevation = max(-1.54, min(1.54, self.elevation + delta.y() * 0.01))
        self.update()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.OpenHandCursor)
        if (self._press is not None and event.button() == Qt.LeftButton and not self.isolated
                and (event.position() - self._press).manhattanLength() < 4):
            for index, x, y, faces in reversed(self._projected):
                point = event.position() - QPointF(x, y)
                if any(face.containsPoint(point, Qt.OddEvenFill) for face, _ in faces):
                    self.picked.emit(index)
                    break
        self._press = None
        self.update()

    def mouseDoubleClickEvent(self, event):
        self._press = None
        self.reset_camera()

    def _scene_center(self):
        return QPointF(self.width() / 2, (self.height() - self.ARROW_SPACE) / 2)

    def wheelEvent(self, event):
        zoom = min(32.0, max(0.1, self.zoom * 1.16 ** (event.angleDelta().y() / 120)))
        target = event.position() - self._scene_center()
        self.pan = target - (target - self.pan) * (zoom / self.zoom)
        self.zoom = zoom
        self.update()
        event.accept()

    @staticmethod
    def _shape(matrix, basis, camera):
        columns = [QVector3D(*column) for column in zip(*matrix)]
        axes = [sum((direction * n for direction, n in zip(basis, column)), QPointF()) / 2
                for column in zip(*matrix)]
        normals = [QVector3D.crossProduct(columns[i - 2], columns[i - 1]) for i in range(3)]
        determinant = QVector3D.dotProduct(columns[0], normals[0])
        if determinant == 0:
            return [(CubeView._flat_outline(axes), 0.8)]
        signs = [-1 if QVector3D.dotProduct(n, camera) * determinant < 0 else 1 for n in normals]
        light = QVector3D(-0.25, 0.85, 0.42)
        faces = CubeView._faces(*(v * sign for v, sign in zip(axes, signs)))
        result = []
        for face, normal, sign in zip(faces, normals, signs):
            normal.normalize()
            facing = sign if determinant > 0 else -sign
            brightness = 0.82 + 0.32 * facing * QVector3D.dotProduct(normal, light)
            result.append((face, brightness))
        return result

    def _projection(self):
        a, b = self.azimuth, self.elevation
        camera = QVector3D(sin(a) * cos(b), sin(b), cos(a) * cos(b))
        directions = (QPointF(cos(a), sin(a) * sin(b)), QPointF(0, -cos(b)),
                      QPointF(-sin(a), cos(a) * sin(b)))
        if self.isolated:
            selected = self.blocks[self.selected]
            center = selected.position
            extent = tuple(sum(map(abs, row)) for row in selected.matrix)
        else:
            center, extent = self.center, self.extent
        arrow = self._floor_arrow(directions, extent)
        bounds = arrow.boundingRect()
        width = max(sum(abs(v.x()) * s for v, s in zip(directions, extent)),
                    2 * max(abs(bounds.left()), abs(bounds.right())))
        height = sum(abs(v.y()) * s for v, s in zip(directions, extent))
        below = self.height() - self._scene_center().y() - 16
        unit = self.zoom * min(max(1, self.width() - 52) / max(width, 1),
                               max(1, self.height() - self.ARROW_SPACE - 52) / max(height, 1),
                               max(1, below) / max(bounds.bottom(), 0.5))
        basis = [v * unit for v in directions]
        screen_center = self._scene_center() + self.pan
        origin = screen_center - sum((p * n for p, n in zip(basis, center)), QPointF())
        arrow = QTransform.fromScale(unit, unit).map(arrow).translated(screen_center)
        return origin, basis, camera, unit, arrow

    def paintEvent(self, event):
        if not self.blocks or self.selected < 0:
            return
        origin, basis, camera, unit, arrow = self._projection()
        dx, dy, dz = basis
        cx, cy, cz = camera.toTuple()

        def depth(i):
            x, y, z = self.blocks[i].position
            return cx * x + cy * y + cz * z

        order = [self.selected] if self.isolated else sorted(range(len(self.blocks)), key=depth)
        shapes = {}
        colors = {}
        sprites = {}
        moving = self._press is not None and len(order) > 3500
        width, height = self.width(), self.height()
        ox, oy = origin.toTuple()
        xx, xy = dx.toTuple()
        zx, zy = dz.toTuple()
        yy = dy.y()
        self._projected.clear()
        with QPainter(self) as painter:
            # Стрелка лежит ниже всех блоков. Сверху её может закрывать сама модель.
            if camera.y() >= 0:
                self._draw_forward(painter, arrow)
            painter.setRenderHint(QPainter.Antialiasing, unit >= 6)
            painter.setPen(QPen(QColor(35, 44, 49, 100), min(1.3, unit / 16),
                                Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) if unit > 4 else Qt.NoPen)
            for i in order:
                block = self.blocks[i]
                x, y, z = block.position
                px = ox + xx * x + zx * z
                py = oy + xy * x + yy * y + zy * z
                if block.matrix not in shapes:
                    faces = self._shape(block.matrix, basis, camera)
                    bounds = [poly.boundingRect() for poly, _ in faces]
                    margin = max(max(r.width(), r.height()) for r in bounds)
                    shapes[block.matrix] = faces, margin
                faces, margin = shapes[block.matrix]
                if not (-margin <= px <= width + margin and -margin <= py <= height + margin):
                    continue
                self._projected.append((i, px, py, faces))
                # В больших моделях при вращении тысячи блоков имеют одни
                # и те же матрицу и цвет. Рисуем каждый вариант один раз за кадр.
                if moving and margin < 24:
                    key = block.matrix, block.color
                    if key not in sprites:
                        radius = int(margin) + 2
                        image = QPixmap(radius * 2, radius * 2)
                        image.fill(Qt.transparent)
                        with QPainter(image) as tile:
                            tile.setRenderHints(painter.renderHints())
                            tile.setPen(painter.pen())
                            tile.translate(radius, radius)
                            self._paint_block(tile, block, faces, colors)
                        sprites[key] = image, radius
                    image, radius = sprites[key]
                    painter.drawPixmap(round(px) - radius, round(py) - radius, image)
                    continue
                painter.translate(px, py)
                self._paint_block(painter, block, faces, colors)
                painter.translate(-px, -py)
            painter.setRenderHint(QPainter.Antialiasing)
            if not self.isolated:
                self._draw_selection(painter)
            if camera.y() < 0:
                self._draw_forward(painter, arrow)
            self._draw_compass(painter, basis, unit)

    def _forward(self):
        # Перед транспорта — +Z. У блока направление локальной +Z задаёт
        # третий столбец матрицы, включая поворот, отражение и сдвиг.
        if self.isolated:
            matrix = self.blocks[self.selected].matrix
            return QVector3D(*(row[2] for row in matrix)).normalized()
        return QVector3D(0, 0, 1)

    def _floor_arrow(self, directions, extent):
        """Проекция плоской стрелки на уровне ниже модели, до масштаба камеры."""
        dx, dy, dz = directions
        span = max(1, *extent)
        across = min(extent[0], extent[2])
        # Размер и отступ задаются в единицах модели, независимо от камеры.
        length = 0.28 * span + 0.12 * across
        gap = 0.12 * span + 0.38 * across
        anchor = -dy * (extent[1] / 2 + gap)
        forward = self._forward()
        heading = QVector3D(forward.x(), 0, forward.z()).normalized()
        path = QPainterPath()
        if heading.isNull():
            # Вертикальная или нулевая ось не задаёт курса в плоскости XZ.
            side, along = dx, dz
            path.addEllipse(QPointF(), 0.21, 0.21)
            path.addEllipse(QPointF(), 0.16, 0.16)
        else:
            along = dx * heading.x() + dz * heading.z()
            side = dx * heading.z() - dz * heading.x()
            path.addPolygon(QPolygonF([
                QPointF(-0.10, -0.5), QPointF(0.10, -0.5), QPointF(0.10, 0.10),
                QPointF(0.29, 0.10), QPointF(0, 0.5), QPointF(-0.29, 0.10),
                QPointF(-0.10, 0.10),
            ]))
            path.closeSubpath()
        plane = QTransform(side.x(), side.y(), along.x(), along.y(), anchor.x(), anchor.y())
        return plane.map(QTransform.fromScale(length, length).map(path))

    def _draw_forward(self, painter, arrow):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(self.ARROW_COLOR), 1))
        painter.setBrush(QColor(self.ARROW_COLOR))
        painter.drawPath(arrow)
        painter.restore()

    def _paint_block(self, painter, block, faces, colors):
        for axis, (poly, shade) in enumerate(faces):
            if self.isolated:
                brush = QColor(AXIS_COLORS[axis])
            else:
                key = block.color, shade
                if key not in colors:
                    rgb = QColor(block.color).getRgb()[:3]
                    colors[key] = QColor(*(min(255, int(c * shade)) for c in rgb))
                brush = colors[key]
            painter.setBrush(brush)
            painter.drawPolygon(poly)

    def _draw_selection(self, painter):
        for i, x, y, faces in self._projected:
            if i != self.selected:
                continue
            painter.save()
            painter.translate(x, y)
            painter.setBrush(QColor(42, 217, 143, 125))
            painter.setPen(QPen(QColor("#115439"), 1.7))
            for poly, _ in faces:
                painter.drawPolygon(poly)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#F9FFFC"), 3.6))
            painter.drawEllipse(QPointF(), 9, 9)
            painter.setPen(QPen(QColor("#148553"), 2))
            painter.drawEllipse(QPointF(), 9, 9)
            painter.restore()
            break

    def _draw_compass(self, painter, basis, unit):
        painter.save()
        painter.translate(47, self.height() - 44)
        font = QFont(["Inter 18pt", "Inter", "Segoe UI"])
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        for label, direction, color in zip("XYZ", basis, AXIS_COLORS):
            painter.setPen(QPen(QColor(color), 2.4, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(), direction * (25 / unit))
            point = direction * (35 / unit)
            painter.drawText(QRectF(point.x() - 11, point.y() - 12, 22, 24), Qt.AlignCenter, label)
        painter.restore()
