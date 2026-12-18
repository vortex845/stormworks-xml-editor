"""Блочная модель транспорта, редактирование его компонентов и пробный куб."""

from dataclasses import dataclass
from collections import deque
from itertools import permutations
from math import atan2, ceil, cos, isfinite, radians, sin, sqrt
from os.path import basename
import re
import time
import logging

from PySide6.QtCore import (
    QEvent, QLineF, QObject, QPointF, QRectF, QSignalBlocker, QSortFilterProxyModel,
    QStringListModel, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QGradient, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient, QTransform, QVector3D, qGray,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListView, QPushButton, QToolButton, QVBoxLayout, QWidget,
)
from block_geometry import DEFAULT_ROTATIONS, GLASS, OUTER_RIM, BlockMesh, Material, block_mesh, default_rotation
from preferences import EditorPreferences
from depth_buffer import CLIPPED, SAMPLED, VISIBLE, DepthBuffer, SceneInstances


IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
# X, Y, Z. Насыщенные подписи и стрелки читаются на светлых гранях обеих тем.
AXIS_COLORS = ("#a83d30", "#156b48", "#235d98")
FACE_COLORS = ("#f18a76", "#99dfb0", "#7ab5f2")


def _convex_outline(points):
    """Контур сплющенного блока без внутренних рёбер, вплоть до точки."""
    coords = sorted({point.toTuple() for point in points})
    if len(coords) <= 2:
        return QPolygonF([QPointF(*p) for p in coords])

    def chain(sequence):
        result = []
        for x, y in sequence:
            while len(result) >= 2:
                ax, ay = result[-2]
                bx, by = result[-1]
                if (bx - ax) * (y - ay) > (by - ay) * (x - ax):
                    break
                result.pop()
            result.append((x, y))
        return result[:-1]

    return QPolygonF([QPointF(*p) for p in chain(coords) + chain(reversed(coords))])


def _glass_brush(incidence):
    """Полупрозрачное стекло с отражением, которое усиливается под острым углом."""
    reflection = (1 - min(1.0, abs(incidence))) ** 2
    shine = int(60 * reflection)
    gradient = QLinearGradient(0, 0, 0.86, 1)
    gradient.setCoordinateMode(QGradient.ObjectBoundingMode)
    gradient.setColorAt(0, QColor(124, 197, 231, 122 + shine))
    gradient.setColorAt(0.27, QColor(163, 221, 246, 82 + shine))
    band = 0.36 + 0.14 * reflection
    gradient.setColorAt(band, QColor(240, 252, 255, 152 + shine))
    gradient.setColorAt(band + 0.025, QColor(197, 235, 252, 92 + shine))
    gradient.setColorAt(band + 0.065, QColor(229, 249, 255, 124 + shine))
    gradient.setColorAt(band + 0.08, QColor(107, 183, 218, 70 + shine))
    gradient.setColorAt(1, QColor(49, 117, 160, 116 + shine))
    return QBrush(gradient)


def _draw_glass(painter, poly, brush):
    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(brush)
    painter.drawPolygon(poly)
    painter.restore()


def _draw_material(painter, poly, color):
    # Обводка в тон закрывает светлые швы между соседними гранями при сглаживании.
    painter.setPen(QPen(color, 0.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(color)
    painter.drawPolygon(poly)


def _silhouette(faces):
    """Общий контур для подсветки и сравнения сложных непрозрачных деталей."""
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)
    for poly, _, _ in faces:
        path.addPolygon(poly)
        path.closeSubpath()
    return path.simplified()


def _face_axis(axis):
    """В режиме цветов осей обе стороны обода относятся к локальной X."""
    return 0 if axis == OUTER_RIM else axis


def _projected_outline(points, depths, axis):
    front = {}
    for p, z in zip(points, depths):
        front[p.toTuple()] = max(front.get(p.toTuple(), -float("inf")), z)
    poly = _convex_outline(points)
    poly.depths = tuple(front[p.toTuple()] for p in poly)
    return [(poly, 0.8, axis)]


def _mesh_faces(mesh, matrix, basis, camera):
    """Общие видимые грани для просмотра, выбора мышью и редактирования."""
    x, y, z = (QVector3D(*row) for row in matrix)
    vertices = [x * u + y * v + z * w for u, v, w in mesh.vertices]
    dx, dy, dz = basis
    points = [dx * p.x() + dy * p.y() + dz * p.z() for p in vertices]
    depths = [QVector3D.dotProduct(p, camera) for p in vertices]

    def polygon(indices):
        poly = QPolygonF([points[i] for i in indices])
        poly.depths = tuple(depths[i] for i in indices)
        return poly
    determinant = QVector3D.dotProduct(x, QVector3D.crossProduct(y, z))
    if determinant == 0 and mesh.convex:
        return _projected_outline(points, depths, 1)

    light = QVector3D(-0.25, 0.85, 0.42)
    faces = []
    colors = {}
    surfaces = mesh.faces
    if mesh.layer_axis is not None:
        # При взгляде со стороны крепления оно должно перекрывать диск.
        axes = x, y, z
        i = mesh.layer_axis
        normal = QVector3D.crossProduct(axes[i - 2], axes[i - 1])
        if QVector3D.dotProduct(normal, camera) * determinant < 0:
            surfaces = mesh.reverse_faces
    for axis, indices in surfaces:
        a, b, c = (vertices[i] for i in indices[:3])
        normal = QVector3D.crossProduct(b - a, c - a)
        if axis == GLASS:
            # Одна плоскость для обоих направлений взгляда. Прозрачность
            # влияет только на отрисовку, мышь проверяет весь полигон.
            incidence = QVector3D.dotProduct(normal.normalized(), camera)
            if abs(incidence) > 1e-7:
                brush = _glass_brush(incidence)
                faces.append((polygon(indices), brush, GLASS))
            continue
        if determinant < 0:
            normal = -normal
        if QVector3D.dotProduct(normal, camera) <= 0:
            continue
        shade = 0.82 + 0.32 * QVector3D.dotProduct(normal.normalized(), light)
        if isinstance(axis, Material):
            key = axis, round(shade, 2)
            if key not in colors:
                rgb = QColor(axis.value).getRgb()[:3]
                colors[key] = QColor(*(min(255, int(c * shade)) for c in rgb))
            shade = colors[key]
        faces.append((polygon(indices), shade, axis))
    # В очень тонких деталях координаты вершин могут совпасть после округления.
    return faces or _projected_outline(points, depths, 1)


def _visible_faces(faces):
    """Убираем закрытые ближними гранями участки перед наложением подсветки."""
    covered = QPainterPath()
    covered.setFillRule(Qt.WindingFill)
    visible = []
    for poly, shade, axis in reversed(faces):
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        for part in path.subtracted(covered).toSubpathPolygons():
            if part.isClosed():
                part.removeLast()
            if part.size() >= 3:
                visible.append((part, shade, axis))
        covered.addPath(path)
    return visible[::-1] or faces


def _projection_axes(azimuth, elevation):
    """Единый базис для модели, компаса и куба. Ось X игры направлена влево."""
    sa, ca = sin(azimuth), cos(azimuth)
    sb, cb = sin(elevation), cos(elevation)
    return ((QPointF(-ca, -sa * sb), QPointF(0, -cb), QPointF(-sa, ca * sb)),
            QVector3D(-sa * cb, sb, ca * cb))


def _slider_axes(matrix):
    """Сопоставляем мировым X, Y, Z три разных локальных ребра из строк r."""
    lengths = [sqrt(sum(v * v for v in edge)) or 1 for edge in matrix]

    def alignment(order):
        return sum(abs(matrix[i][axis]) / lengths[i] for axis, i in enumerate(order))

    # Выбираем один из шести вариантов на всё время редактирования. Даже
    # после прохода через ноль ползунок управляет той же ячейкой XML.
    return max(permutations(range(3)), key=alignment)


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
        self._target = None
        self._components = []
        self.wheel_edits = [ui.visWheelSizeEdit, ui.visWheelStiffnessEdit, ui.visWheelDampingEdit]
        self.wheel_labels = [ui.visWheelSizeLabel, ui.visWheelStiffnessLabel, ui.visWheelDampingLabel]
        self.wheel_elements = []
        self.loaded_values = {}
        ui.visWheelPanel.hide()
        for edit in self.wheel_edits:
            edit.setProperty("role", "wheel")
            edit.textChanged.connect(lambda _text, field=edit: self._wheel_changed(field))
        self.modified = False
        self._preferences = EditorPreferences()
        self._coefficients = [value for row in IDENTITY for value in row]
        self._mapping = range(9)
        self._local_axes = (0, 1, 2)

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
            slider.valueChanged.connect(
                lambda value, i=row * 3 + col: self._slider_changed(i, value))

        for label in self.dimensions:
            label.setProperty("role", "number")
        ui.visSliderContent.setAutoFillBackground(False)
        ui.visSliderScroll.viewport().setAutoFillBackground(False)
        ui.visSliderScroll.verticalScrollBar().setSingleStep(15)
        ui.btnVis.clicked.connect(lambda: ui._show_tab(ui.visTab))
        ui.btnVisRestore.clicked.connect(self._restore)
        ui.btnVisSave.clicked.connect(self.save)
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
        self._scene_rows = {}
        self._last_editor_selection = None
        self._loaded_path = None
        self._saved_camera = None
        self._from_editor = False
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
        self.mode_button.clicked.connect(self._toggle_editing)
        for button in (self.isolate_button, self.mode_button):
            button.setCursor(Qt.PointingHandCursor)
            ui.visValuesLayout.insertWidget(ui.visValuesLayout.indexOf(ui.btnVisRestore), button)
            button.hide()
        ui.visTitle.setTextFormat(Qt.PlainText)
        ui.visOriginal.setTextFormat(Qt.PlainText)

    def clear_file(self):
        self._from_editor = False
        self._end_edit()
        self._components = []
        self._loaded_path = None
        self._last_editor_selection = None
        self._file_dirty = False
        self._scene_rows = {}
        self.viewer.set_scene(None)
        self.viewer.isolated = False
        self.viewer.selected = -1
        self.names.setStringList([])
        self.search.clear()
        self._set_file_mode(False)

    def file_changed(self):
        self._end_edit()
        self.mode_button.setEnabled(False)
        self._file_dirty = True
        if self.ui.mainTabs.currentWidget() is self.ui.visTab:
            self.refresh()

    def show_from_editor(self):
        """При прямом переходе из формы возвращаемся к выбранному в ней объекту."""
        self.ui._show_tab(self.ui.visTab, from_editor=True)
        self._from_editor = self._file_dirty
        if self.viewer.blocks and not self._file_dirty and not self.modified:
            self._set_file_mode(True)
            row = self._scene_rows.get(self.ui.current_object_element)
            if row is not None:
                self._pick(row)

    def refresh(self):
        ui = self.ui
        if not ui.current_tree or ui.tasks.busy("scene"):
            return
        if self.modified:
            return
        if self._target is not None and (ui._has_field_edits() or ui.code_editor.modified
                                         or ui.current_object_element is not self._last_editor_selection):
            self._set_file_mode(True)
        if self._file_dirty:
            ui.tasks.start("scene", _prepare_scene, ui.current_tree.getroot(), self.viewer.use_vulkan(),
                           success=self._install_scene, failure=self._scene_failed)
        elif ui.current_object_element is not self._last_editor_selection:
            self._last_editor_selection = ui.current_object_element
            if self.viewer.blocks:
                self._pick(self._scene_rows.get(ui.current_object_element, 0))

    def _scene_failed(self, error):
        self.clear_file()
        self._file_dirty = True
        self.ui._task_error(error)

    def _install_scene(self, scene):
        if not scene.blocks:
            self.clear_file()
            return
        ui = self.ui
        new_file = ui.current_file_path != self._loaded_path
        selected = ui.current_object_element
        self._scene_rows = scene.rows
        self._components = scene.components
        self.mode_button.setEnabled(True)
        row = scene.rows.get(selected, 0)
        # При обновлении файла из игры сохраняем локальный выбор и камеру.
        previous = self.viewer.selected
        if not new_file and previous >= 0 and not self._from_editor:
            old_key = self.viewer.blocks[previous].key
            if previous < len(scene.blocks) and scene.blocks[previous].key == old_key:
                row = previous
            else:
                row = next((i for i, b in enumerate(scene.blocks) if b.key == old_key), row)
        self._from_editor = False
        self._loaded_path = ui.current_file_path
        self._last_editor_selection = selected
        self._file_dirty = False
        self.viewer.set_scene(scene)
        with QSignalBlocker(self.objects.selectionModel()):
            self.names.setStringList(scene.names)
        if new_file:
            self.viewer.isolated = False
            self.viewer.reset_camera()
        self._pick(row)
        self._set_file_mode(True)

    def _toggle_editing(self):
        if self._file_dirty or not self.viewer.blocks:
            return
        if not self.file_mode:
            if self.confirm_discard():
                self._set_file_mode(True)
            return
        ui = self.ui
        if not (ui.preview_only or ui.code_editor.modified or ui._has_field_edits()):
            block = self.viewer.blocks[self.viewer.selected]
            component = self._components[self.viewer.selected]
            obj = _component_object(component)
            self._target = component if component.get("r") else obj
            self.wheel_elements, values = ui.load_wheel_fields(component, self.wheel_edits, obj)
            self.loaded_values = {edit: (edit.text(), value)
                                  for edit, value in zip(self.wheel_edits, values)}
            ui.visWheelPanel.setVisible(block.name == "wheel" or block.name.startswith("wheel_")
                                        or any(owner is not None for owner in self.wheel_elements))
            raw = self._target.get("r") or default_rotation(block.name)
            self._original = raw.split(",")
            self._load_sliders(block.matrix)
        self._set_file_mode(False)

    def _load_sliders(self, matrix):
        self._highlight(None)
        if self._target is not None:
            self._edited = self._original.copy()
            axes = _slider_axes(matrix)
            # Ползунки сгруппированы по мировым осям, строки XML — по локальным.
            self._mapping = [3 * local + row for row in range(3) for local in axes]
            self._local_axes = tuple(axes.index(i) for i in range(3))
        else:
            self._mapping = range(9)
            self._local_axes = (0, 1, 2)
        raw = [value for row in matrix for value in row]
        self._coefficients = [raw[index] for index in self._mapping]
        for (row, col), (slider, _) in self.values.items():
            index = self._mapping[3 * row + col]
            cell = self.ui.visMatrixGrid.itemAtPosition(*divmod(index, 3)).widget()
            self.cells[slider] = cell
            cell.setProperty("role", "factor" if row == col else "number")
            cell.style().polish(cell)
        self._configure_sliders()
        self.ui.visSliderScroll.verticalScrollBar().setValue(0)

    def _configure_sliders(self):
        prefs = self._preferences
        lower = prefs.slider_min * prefs.divisions
        upper = prefs.slider_max * prefs.divisions
        for (row, col), (slider, _) in self.values.items():
            # Расширяем отдельную дорожку до исходного значения. Точные числа
            # хранятся отдельно, поэтому смена шага не округляет черновик.
            tick = round(self._coefficients[3 * row + col] * prefs.divisions)
            tick = max(-2_000_000_000, min(2_000_000_000, tick))
            with QSignalBlocker(slider):
                slider.setRange(min(lower, tick), max(upper, tick))
                slider.setValue(tick)

    def _slider_changed(self, index, tick):
        value = tick / self._preferences.divisions
        if value.is_integer():
            value = int(value)
        self._coefficients[index] = value
        if self._target is not None:
            index = self._mapping[index]
            original = self._original[index]
            self._edited[index] = original if value == float(original) else str(value)
        self._update_preview()

    def _wheel_changed(self, edit):
        self.ui._mark_invalid(edit, False)
        self._update_modified()

    def _update_modified(self):
        self._set_modified(self._target is not None and (
            self._edited != self._original or
            any(edit.text() != shown for edit, (shown, _) in self.loaded_values.items())))

    def _set_modified(self, modified):
        self.ui.btnVisSave.setEnabled(modified)
        self.ui.btnVisRestore.setEnabled(self._target is None or modified)
        if self.modified != modified:
            self.modified = modified
            self.ui.update_edit_locks()
            if not modified:
                self.ui._resume_deferred_reload()

    def _end_edit(self):
        if self._target is not None:
            self._target = None
            self.ui.visWheelPanel.hide()
            self.wheel_elements = []
            self.loaded_values.clear()
            self._set_modified(False)
            self._load_sliders(IDENTITY)

    def confirm_discard(self):
        return not self.modified or self.ui._ask(
            self.texts["vis_confirm"], self.texts["code_discard"],
            self.texts["tip_discard"], destructive=True)

    def save(self):
        if self.modified and not self._file_dirty:
            matrix = ",".join(self._edited) if self._edited != self._original else None
            self.ui.save_component_changes(self._target, matrix)

    def _set_file_mode(self, enabled):
        ui = self.ui
        self.file_mode = enabled and bool(self.viewer.blocks)
        if self.file_mode:
            self._end_edit()
        self._highlight(None)
        for widget in (self.viewer, self.panel, self.isolate_button):
            widget.setVisible(self.file_mode)
        for widget in (ui.visCube, ui.visSliderScroll, ui.visLegendLine):
            widget.setVisible(not self.file_mode)
        # До первого кадра отдаём видимой модели всё место скрытого куба.
        # Иначе Qt сначала рисует транспорт на половину высоты, затем заново.
        ui.visViewportLayout.activate()
        ui.visSliderScroll.setEnabled(not self.file_mode)
        self.mode_button.setVisible(bool(self.viewer.blocks))
        ui.btnVisSave.setVisible(not self.file_mode)
        ui.btnVisRestore.setVisible(not self.file_mode or not ui.preview_only)
        ui.visTitle.setToolTip(self._loaded_path if self.viewer.blocks else "")
        self.translate(self.texts)
        if not self.file_mode and self._target is None:
            self._update_preview()

    def _toggle_isolation(self):
        view = self.viewer
        if view.isolated:
            view.azimuth, view.elevation, view.zoom, view.pan, view.pivot = self._saved_camera
        else:
            self._saved_camera = view.azimuth, view.elevation, view.zoom, view.pan, view.pivot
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
        self.ui._set_object_summary(self.summary, view.selected + 1, len(view.blocks))
        self.isolate_button.setText(texts["vis_all" if view.isolated else "vis_isolate"])
        self.isolate_button.setToolTip(texts["tip_vis_all" if view.isolated else "tip_vis_isolate"])
        axes = _slider_axes(block.matrix)
        for (row, col), (slider, _) in self.values.items():
            value = block.matrix[row][col]
            cell = self.cells[slider]
            exact = f"{value:.0f}" if isinstance(value, int) or value.is_integer() else str(value)
            cell.setText(exact if cell.fontMetrics().horizontalAdvance(exact) <= 84 else f"{value:.4g}")
            control, _ = self.values[col, axes.index(row)]
            cell.setToolTip(f"{control.accessibleName()} = {exact}")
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
        editing = self._target is not None
        for (row, col), (slider, label) in self.values.items():
            index = 3 * row + col
            value = self._coefficients[index]
            matrix[row][col] = value
            cell = self.cells[slider]
            shown = f"{value:g}"
            cell.setText(shown if cell.fontMetrics().horizontalAdvance(shown) <= 84 else f"{value:.3g}")
            if editing:
                cell.setToolTip(f"{slider.accessibleName()} = {self._edited[self._mapping[index]]}")
            label.setText(f"{shown}×" if row == col else shown)
            minus, plus = self.steps[slider]
            minus.setEnabled(slider.value() > slider.minimum())
            plus.setEnabled(slider.value() < slider.maximum())

        self._update_modified()
        block = self.viewer.blocks[self.viewer.selected] if editing else None
        self.ui.visCube.set_matrix(tuple(map(tuple, matrix)), block, self._local_axes)
        for axis, label, size in zip("XYZ", self.dimensions, self.ui.visCube.dimensions):
            label.setText(f"{axis}  ·  {size:g}")

    def _restore(self):
        if self.file_mode:
            self.ui.restore_backup()
        else:
            self.reset_matrix()

    def reset_matrix(self):
        for edit, (shown, _) in self.loaded_values.items():
            with QSignalBlocker(edit):
                edit.setText(shown)
            self.ui._mark_invalid(edit, False)
        self._load_sliders(self.viewer.blocks[self.viewer.selected].matrix
                           if self._target is not None else IDENTITY)
        self._update_preview()

    def apply_theme(self, monochrome):
        self.ui.visCube.monochrome = monochrome
        self.ui.visCube.update()

    def apply_preferences(self, preferences):
        old = self._preferences
        self._preferences = preferences
        self.viewer.wasd_speed = preferences.wasd_speed / 100
        self.viewer.set_options(preferences)
        self.viewer.configure(preferences.quality, preferences.sensitivity)
        if (old.slider_min, old.slider_max, old.divisions) != (
                preferences.slider_min, preferences.slider_max, preferences.divisions):
            self._configure_sliders()
            self.translate(self.texts)
            if not self.file_mode and self._target is None:
                self._update_preview()

    def translate(self, texts):
        self.texts = texts
        self.viewer.stats_format = texts["stats_line"]
        self.viewer.caption = self.ui.visOriginal
        ui = self.ui
        ui.btnVis.setToolTip(texts["tip_visualization"])
        ui.visTitle.setText(texts["vis_title"])
        ui.visBadge.setText(texts["vis_badge"])
        ui.visOriginal.setText(texts["vis_original"] + "  1 × 1 × 1")
        ui.visMatrixTitle.setText(texts["matrix_text"])
        ui.visScaleTitle.setText(texts["vis_scale"])
        ui.visShearTitle.setText(texts["vis_shear"])
        ui.visWheelParametersTitle.setText(texts["addsettings_text"])
        for label, edit, key in zip(self.wheel_labels, self.wheel_edits,
                                    ("param_wheel_size", "param_stiffness", "param_damping")):
            label.setText(texts[key])
            edit.setAccessibleName(texts[key])
        ui.btnVisSave.setText(texts["savematrix_btn"])
        ui.btnVisSave.setToolTip(texts["tip_vis_preview"])
        ui.btnVisRestore.setText(texts["vis_reset"])
        ui.btnVisRestore.setToolTip(texts["tip_vis_reset"])
        self.search.setPlaceholderText(texts["search_objects_placeholder"])
        self.isolate_button.setToolTip(texts["tip_vis_isolate"])
        if self.file_mode:
            caption, tip = "vis_manual", "tip_vis_manual"
        elif self.viewer.isolated:
            caption, tip = "vis_object", "tip_vis_isolate"
        else:
            caption, tip = "vis_file", "tip_vis_file"
        self.mode_button.setText(texts[caption])
        self.mode_button.setToolTip(texts[tip])
        for (row, col), (slider, _) in self.values.items():
            name = "XYZ"[row] if row == col else f"{'XYZ'[col]} → {'XYZ'[row]}"
            title = texts["vis_scale" if row == col else "vis_shear"]
            slider.setAccessibleName(f"{title} {name}")
            for button, key in zip(self.steps[slider], ("tip_step_down", "tip_step_up")):
                tip = texts[key].format(f"{1 / self._preferences.divisions:g}")
                button.setToolTip(tip)
                button.setAccessibleName(f"{name} · {tip}")
            self.cells[slider].setToolTip(f"{title}  {name}")
        if self.file_mode:
            ui.btnVisRestore.setText(texts["restore_backup_btn"])
            ui.btnVisRestore.setToolTip(texts["tip_restore"])
            ui.visTitle.setText(ui.visTitle.fontMetrics().elidedText(
                basename(self._loaded_path), Qt.ElideMiddle, 363))
            ui.visBadge.setText(texts["vis_read_only" if ui.preview_only else "vis_badge"])
            ui.visOriginal.setText(texts["vis_controls"])
            self._show_component()
        elif self._target is not None:
            block = self.viewer.blocks[self.viewer.selected]
            ui.visTitle.setText(ui.visTitle.fontMetrics().elidedText(block.name, Qt.ElideMiddle, 330))
            ui.visBadge.setText(texts["vis_manual"])
            info = texts["vis_count"].format(self.viewer.selected + 1, len(self.viewer.blocks))
            caption = info + "  ·  " + basename(self._loaded_path)
            ui.visOriginal.setText(ui.visOriginal.fontMetrics().elidedText(caption, Qt.ElideMiddle, 465))
            ui.btnVisSave.setToolTip(texts["tip_save"])
            ui.btnVisRestore.setText(texts["code_discard"])
            ui.btnVisRestore.setToolTip(texts["tip_discard"])
            self._update_preview()
        elif self.viewer.blocks:
            reason = ("tip_vis_read_only" if ui.preview_only else
                      "tip_code_pending" if ui.code_editor.modified else "code_read_only")
            ui.visOriginal.setText(texts[reason])
            ui.btnVisSave.setToolTip(texts[reason])


# Ортографическая проекция. Камера находится на 26° выше плоскости XZ,
# ровно между осями X и Z. Все три оси используют один масштаб.
_ELEVATION = radians(26)
(_X, _Y, _Z), _CAMERA = _projection_axes(radians(45), _ELEVATION)


class CubeView(QWidget):
    """Пробный куб или геометрия выбранного блока с текущей матрицей."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.monochrome = False
        self.set_matrix(IDENTITY)

    def set_matrix(self, matrix, block=None, local_axes=(0, 1, 2)):
        self.matrix = matrix
        # Столбцы M — новые направления единичных рёбер при v' = M v.
        columns = [QVector3D(*column) for column in zip(*matrix)]
        self.edges = tuple(_X * v.x() + _Y * v.y() + _Z * v.z() for v in columns)
        # Габариты по мировым осям от минимальной до максимальной координаты.
        self.dimensions = tuple(sum(map(abs, row)) for row in matrix)
        self.floor_y = -self.dimensions[1] / 2
        self.mesh_faces = None
        self.mesh_reference = None
        self.mesh_offset = QPointF()
        if block is not None and block.mesh is not None:
            # Ползунки переставлены по мировым осям. Для несимметричных
            # деталей восстанавливаем исходный порядок локальных осей r.
            rows = tuple(zip(*matrix))
            raw = tuple(rows[i] for i in local_axes)
            bounds = block.mesh.bounds(raw)
            # Центр камеры может не совпадать с vp. Координаты вершин и
            # исходного контура остаются привязаны к одной и той же ячейке.
            self.mesh_offset = -sum((direction * ((lo + hi) / 2)
                                     for direction, (lo, hi) in zip((_X, _Y, _Z), bounds)), QPointF())
            spans = block.mesh.grid_size
            self.edges = tuple(edge * spans[local_axes.index(i)] for i, edge in enumerate(self.edges))
            self.dimensions = tuple(hi - lo for lo, hi in bounds)
            self.floor_y = -self.dimensions[1] / 2
            faces = _mesh_faces(block.mesh, raw, (_X, _Y, _Z), _CAMERA)
            if not block.mesh.convex and block.mesh.layer_axis is None:
                faces = _visible_faces(faces)
            self.mesh_faces = [(poly, shade if isinstance(shade, (QColor, QBrush))
                                else FACE_COLORS[local_axes[_face_axis(axis)]])
                               for poly, shade, axis in faces]
            if raw != block.matrix:
                self.mesh_reference = self._mesh_outline(block.mesh, block.matrix)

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
        width = max(2 * abs(_X.x()), sum(abs(p.x()) for p in self.edges))
        height = max(2 * abs(_X.y()) - _Y.y(), sum(abs(p.y()) for p in self.edges))
        if self.mesh_reference is not None:
            bounds = self.mesh_reference.boundingRect().translated(self.mesh_offset)
            width = max(width, 2 * abs(bounds.left()), 2 * abs(bounds.right()))
            height = max(height, 2 * abs(bounds.top()), 2 * abs(bounds.bottom()))
        return min(max(1, self.height() * 0.32), max(1, self.width() - 132) / width,
                   max(1, self.height() - 112) / height)

    def paintEvent(self, event):
        unit = self._unit_size()
        axes = [edge * (unit / 2) for edge in self.edges]
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            self._draw_floor(painter, unit)
            painter.save()
            painter.translate(self.mesh_offset * unit)
            self._draw_block(painter, axes, unit)
            if self.mesh_reference is not None:
                self._draw_dashes(painter, QTransform.fromScale(unit, unit).map(self.mesh_reference), unit)
            elif self.mesh_faces is None and (self.dimensions != (1, 1, 1) or self.flat):
                self._draw_reference(painter, unit)
            painter.restore()
            self._draw_axes(painter, axes)

    def _draw_floor(self, painter, unit):
        painter.save()
        painter.translate(_Y * (self.floor_y * unit))
        # Сетка привязана к единице модели. При отдалении убираем мелкие деления.
        step = unit / 4 if unit >= 120 else unit / 2 if unit >= 60 else max(8, unit)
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
        a = _X * (self.dimensions[0] * unit * 0.59 + 28)
        b = _Z * (self.dimensions[2] * unit * 0.59 + 28)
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

    def _draw_block(self, painter, axes, unit):
        if self.mesh_faces is not None:
            scale = QTransform.fromScale(unit, unit)
            faces = [scale.map(poly) for poly, _ in self.mesh_faces]
            colors = [color for _, color in self.mesh_faces]
        elif self.flat:
            faces = (self._flat_outline(axes),)
            colors = (FACE_COLORS[self.flat_axis],)
        else:
            faces = self._faces(*(v * sign for v, sign in zip(axes, self.visible_sides)))
            colors = FACE_COLORS
        outline = self._color("#29343b")
        painter.setPen(QPen(outline, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        vertices = {}
        for face, color in zip(faces, colors):
            if isinstance(color, QColor):
                _draw_material(painter, face, color)
                continue
            if isinstance(color, QBrush):
                _draw_glass(painter, face, color)
                continue
            painter.setBrush(QColor(color))
            painter.drawPolygon(face)
            for point in face:
                vertices[point.toTuple()] = point
        painter.setBrush(Qt.white)
        for point in vertices.values():
            painter.drawEllipse(point, 4, 4)

    @staticmethod
    def _mesh_outline(mesh, matrix):
        """Видимые рёбра блока до правок. Общие рёбра штрихуем один раз."""
        path = QPainterPath()
        seen = set()
        faces = _mesh_faces(mesh, matrix, (_X, _Y, _Z), _CAMERA)
        if mesh.layer_axis is not None:
            return _silhouette(faces)
        if not mesh.convex:
            faces = _visible_faces(faces)
        for poly, _, axis in faces:
            if axis == GLASS:
                continue
            for i, point in enumerate(poly):
                previous = poly[(i - 1) % poly.size()]
                key = frozenset((previous.toTuple(), point.toTuple()))
                if key not in seen:
                    path.moveTo(previous)
                    path.lineTo(point)
                    seen.add(key)
        return path

    def _draw_reference(self, painter, unit):
        right, top, front = self._faces(*(v * (unit / 2) for v in (-_X, _Y, _Z)))
        # Обходим каждое видимое ребро один раз, чтобы штрихи не накладывались.
        path = QPainterPath()
        path.addPolygon(QPolygonF([top[0], top[1], right[2], front[2], front[3], top[3], top[0]]))
        path.addPolygon(QPolygonF([top[3], top[2], top[1]]))
        path.moveTo(top[2])
        path.lineTo(front[2])
        self._draw_dashes(painter, path, unit)

    def _draw_dashes(self, painter, path, unit):
        painter.setBrush(Qt.NoBrush)
        # Светлая подложка сохраняет контраст штрихов на тёмных гранях.
        dash = max(1, min(5.5, unit * 0.16))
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
    depth_position: tuple
    mesh: BlockMesh | None = None
    rim_color: str | None = None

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


def _component_object(component):
    obj = component.find("o")
    return component if obj is None else obj


def iter_vehicle_components(root):
    """Берём только компоненты транспорта, не записи логики с теми же тегами."""
    bodies = root.findall("./bodies/body")
    for body in bodies or [root]:
        body_id = body.get("unique_id", "")
        elements = body.findall("components/c") if bodies else body.findall("./c") + body.findall("./o")
        for c in elements:
            yield c, _component_object(c), body_id


@dataclass(frozen=True, slots=True)
class Scene:
    blocks: list
    names: list
    rows: dict
    components: list
    instances: SceneInstances
    center: tuple
    extent: tuple
    gpu: object = None


def _xml_color(raw, default):
    # У старых файлов цвет записан как RRGGBBAA, у новых — RRGGBB.
    color = raw[:6] if len(raw) == 8 else raw.zfill(6)
    return "#" + color if raw and re.fullmatch("[0-9a-fA-F]{6}", color) else default


def _display_matrix(matrix):
    # Технические матрицы не должны перекрывать всю модель.
    return IDENTITY if any(sum(map(abs, axis)) > 200 for axis in zip(*matrix)) else matrix


def _gpu_scene(blocks):
    try:
        from vulkan_view import GpuScene
        return GpuScene(blocks, _display_matrix)
    except Exception:
        logging.exception("Cannot prepare Vulkan buffers, using CPU")
        return None


def _prepare_scene(root, gpu=False):
    """Преобразования и габариты вычисляются один раз для каждой версии XML."""
    blocks = []
    rows = {}
    components = []
    for index, (c, obj, body_id) in enumerate(iter_vehicle_components(root), 1):
        if index % 2048 == 0:
            # Уступаем GIL интерфейсу для анимации и переключения вкладок.
            time.sleep(0.001)
        vp = obj.find("vp")
        if vp is None:
            vp = c.find("vp")
        coords = vp.attrib if vp is not None else {}
        position = _numbers((coords.get(axis, "0") for axis in "xyz"), 3)
        name = c.get("d") or obj.get("d") or "object"
        matrix = IDENTITY
        rotation = c.get("r") or obj.get("r")
        if not rotation and name in DEFAULT_ROTATIONS:
            rotation = default_rotation(name)
        if rotation:
            values = _numbers(rotation.split(","), 9)
            if values is None:
                continue
            matrix = tuple(values[i:i+3] for i in (0, 3, 6))
        if position is None:
            continue
        rows[c] = rows[obj] = len(blocks)
        components.append(c)
        color = _xml_color(obj.get("bc", ""), "#A8B9C1" if c.get("d") else "#C4CFD2")
        mesh = block_mesh(name, c.get("t"))
        depth_position, rim_color = position, None
        if mesh is not None and mesh.sort_center is not None:
            # Стекло и шина смещены относительно vp. Учитываем это при сортировке.
            depth_position = tuple(p + sum(a * b for a, b in zip(mesh.sort_center, axis))
                                   for p, axis in zip(position, zip(*_display_matrix(matrix))))
            # Берём только однозначный общий цвет четырёх сторон наружной рамки.
            if obj.get("sc", "").startswith("4,"):
                sides = obj.get("sc").split(",")[1:]
                if len(sides) == 4 and len(set(sides)) == 1:
                    rim_color = _xml_color(sides[0], None)
        blocks.append(Component(name, body_id, position, matrix, color, depth_position, mesh, rim_color))
    bounds = []
    if blocks:
        mesh_bounds = {}
        for axis in range(3):
            lo, hi = float("inf"), -float("inf")
            for block in blocks:
                center = block.position[axis]
                if block.mesh is None:
                    half = sum(abs(edge[axis]) for edge in block.matrix) / 2
                    low, high = -half, half
                else:
                    key = block.mesh, block.matrix
                    if key not in mesh_bounds:
                        mesh_bounds[key] = block.mesh.bounds(block.matrix)
                    low, high = mesh_bounds[key][axis]
                # Технические матрицы не должны уменьшать всю модель до точки.
                if high - low > 200:
                    low, high = -0.5, 0.5
                lo, hi = min(lo, center + low), max(hi, center + high)
            bounds.append((lo, hi))
    return Scene(blocks, [b.name for b in blocks], rows, components, SceneInstances(blocks),
                 tuple((lo + hi) / 2 for lo, hi in bounds),
                 tuple(max(1, hi - lo) for lo, hi in bounds), _gpu_scene(blocks) if gpu and blocks else None)


@dataclass(slots=True)
class _VehicleFrame:
    key: tuple
    image: QPixmap
    projection: tuple


class VehicleView(QWidget):
    """Ортографическая блочная модель из координат vp и преобразований r."""

    picked = Signal(int)
    ARROW_SPACE = 60
    ARROW_COLOR = "#404B50"
    FAST_VIEW_THRESHOLD = 1000
    QUALITY_DELAY_MS = 125

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("visVehicle")
        self.blocks = []
        self.selected = -1
        self.isolated = False
        self._frame = None
        self._projected = []
        self._depth = None
        self.renderer = "auto"
        self._gpu = self._gpu_scene = None
        self._gpu_live = self._gpu_failed = False
        self.show_fps, self.diagnostics = True, False
        self.stats_format = "{} ms · {} · {} · {} MiB"
        self.caption = None
        self._times = deque(maxlen=240)
        self._idle = QTimer(self, singleShot=True, interval=1000)
        self._idle.timeout.connect(self._idle_fps)
        self.fps = self.frame_ms = self.visible_blocks = 0
        self._stats_time = 0
        self._press = None
        self._controls = set()
        self._motion = QTimer(self)
        self._motion.setTimerType(Qt.PreciseTimer)
        self._motion.setInterval(16)
        self._motion.timeout.connect(self._advance_camera)
        self.setFocusPolicy(Qt.ClickFocus)
        self._quality_timer = QTimer(self)
        self._quality_timer.setSingleShot(True)
        self._quality_timer.setTimerType(Qt.PreciseTimer)
        self._quality_timer.setInterval(self.QUALITY_DELAY_MS)
        self._quality_timer.timeout.connect(self.update)
        self.quality = "auto"
        self.sensitivity = 1.0
        self.wasd_speed = 1.0
        self.setCursor(Qt.OpenHandCursor)
        self.reset_camera()

    def use_vulkan(self):
        return (self.renderer != "cpu" and not self._gpu_failed
                and QGuiApplication.platformName() in ("windows", "xcb", "wayland"))

    def release_gpu(self):
        if self._gpu is not None:
            self._gpu.releaseResources()
            self._gpu.close()
            self._gpu.deleteLater()
        self._gpu = self._gpu_scene = None
        self._gpu_live = False

    def set_options(self, preferences):
        if self.renderer != preferences.renderer:
            self.release_gpu()
            self.renderer = preferences.renderer
            self._gpu_failed = False
            self.clear_frame_cache()
        self.show_fps = preferences.show_fps
        self.diagnostics = preferences.diagnostics
        self._stats_time = 0
        self.update()

    def configure(self, quality, sensitivity):
        self.sensitivity = sensitivity / 100
        if quality != self.quality:
            self.quality = quality
            self._quality_timer.stop()
            self.clear_frame_cache()
            self.update()

    def _camera_moved(self):
        if self.quality == "auto" and not self.isolated and len(self.blocks) >= self.FAST_VIEW_THRESHOLD:
            self._quality_timer.start()
        self.update()

    def hideEvent(self, event):
        self.stop_controls()
        self._quality_timer.stop()
        self._press = None
        self.setCursor(Qt.OpenHandCursor)
        super().hideEvent(event)

    def reset_camera(self):
        self._times.clear()
        self.fps = 0
        self.stop_controls()
        self.pivot = None
        self._quality_timer.stop()
        self.azimuth, self.elevation = radians(56), radians(24)
        self.zoom = 1.0
        self.pan = QPointF()
        self.update()

    def press_control(self, action):
        if not self.blocks:
            return
        if action == "reset":
            self.reset_camera()
            return
        if action == "focus":
            i = self._hit_test(QPointF(self.mapFromGlobal(QCursor.pos()))) if not self.isolated else None
            block = self.blocks[i if i is not None else self.selected]
            self.pivot = block.depth_position if not self.isolated else None
            self.pan = QPointF()
            self._camera_moved()
            return
        self._controls.add(action)
        if not self._motion.isActive() and action != "boost":
            self._last_tick = time.monotonic() - 0.016
            self._advance_camera()
            self._motion.start()

    def release_control(self, action):
        self._controls.discard(action)
        if not self._controls.difference({"boost"}):
            self._motion.stop()

    def stop_controls(self):
        self._controls.clear()
        self._motion.stop()

    def _advance_camera(self):
        now = time.monotonic()
        dt = min(now - self._last_tick, 0.1)
        self._last_tick = now
        held = self._controls
        dx = ("left" in held) - ("right" in held)
        dy = ("up" in held) - ("down" in held)
        forward = ("forward" in held) - ("back" in held)
        speed = dt * self.wasd_speed * (3 if "boost" in held else 1)
        # В ортографической проекции приближение вдоль луча меняет масштаб.
        zoom = min(32.0, max(0.1, self.zoom * 3 ** (speed * forward)))
        self.pan = self.pan * (zoom / self.zoom) + QPointF(dx, dy) * (
            speed * self.height() * 0.75 / max(1, sqrt(dx * dx + dy * dy)))
        self.zoom = zoom
        self._camera_moved()

    def clear_frame_cache(self):
        self._frame = None
        self._depth = None
        if self._gpu is not None:
            self._gpu.ids = None

    def set_scene(self, scene):
        self._quality_timer.stop()
        self.clear_frame_cache()
        self.blocks = scene.blocks if scene else []
        self.instances = scene.instances if scene else None
        self._gpu_live = False
        self._gpu_scene = scene.gpu if scene and self.use_vulkan() else None
        if not scene:
            self.release_gpu()
        self._times.clear()
        self.fps = 0
        self._stats_time = self.visible_blocks = 0
        self._projected.clear()
        if scene:
            self.center, self.extent = scene.center, scene.extent
        self.update()

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
            self.setFocus()
            self._press = self._last = event.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        delta = (event.position() - self._last) * self.sensitivity
        if delta.isNull():
            return
        self._last = event.position()
        if event.buttons() & Qt.MiddleButton or (event.buttons() & Qt.LeftButton
                                                  and event.modifiers() & Qt.AltModifier):
            self.pan += delta
        else:
            azimuth = self.azimuth - delta.x() * 0.01
            elevation = max(-1.54, min(1.54, self.elevation + delta.y() * 0.01))
            if event.buttons() & Qt.RightButton:
                # Свободный обзор с места камеры. Вращение ЛКМ сохраняет центр орбиты.
                _, basis, before, unit, _ = self._projection()
                _, after = _projection_axes(azimuth, elevation)
                center, size = self._view_bounds()
                distance = max(1, *size) / self.zoom
                shift = ((before - after) * distance).toTuple()
                self.pivot = tuple(c + offset - QPointF.dotProduct(self.pan, axis) / unit**2
                                   for c, offset, axis in zip(self.pivot or center, shift, basis))
                self.pan = QPointF()
            self.azimuth, self.elevation = azimuth, elevation
        self._camera_moved()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.OpenHandCursor)
        if (self._press is not None and event.button() == Qt.LeftButton and not self.isolated
                and (event.position() - self._press).manhattanLength() < 4):
            index = self._hit_test(event.position())
            if index is not None:
                self.picked.emit(index)
        self._press = None

    def _hit_test(self, pos):
        if self._gpu_live:
            try:
                return self._gpu.pick(pos)
            except Exception:
                self._fallback()
                self.update()
                return None
        if self._depth is not None:
            hit = self._depth.pick(pos)
            if hit is not None:
                return hit
        for index, x, y, faces in reversed(self._projected):
            if self._depth is not None and self._depth.flags[index] & SAMPLED:
                continue
            point = pos - QPointF(x, y)
            if (any(face.containsPoint(point, Qt.OddEvenFill) for face, _, _ in faces)
                    or (len(faces) == 1 and point.manhattanLength() <= 4
                        and (self.blocks[index].mesh is None or faces[0][0].size() <= 2))):
                return index
        return None

    def mouseDoubleClickEvent(self, event):
        self._press = None
        self.reset_camera()

    def _scene_center(self):
        height = self.height() if self.isolated else self.height() - self.ARROW_SPACE
        return QPointF(self.width() / 2, height / 2)

    def wheelEvent(self, event):
        turns = event.angleDelta().y() / 120 * self.sensitivity
        zoom = min(32.0, max(0.1, self.zoom * 1.16 ** turns))
        event.accept()
        if zoom == self.zoom:
            return
        target = event.position() - self._scene_center()
        self.pan = target - (target - self.pan) * (zoom / self.zoom)
        self.zoom = zoom
        self._camera_moved()

    @staticmethod
    def _shape(matrix, basis, camera, mesh=None):
        if mesh is not None:
            return _mesh_faces(mesh, matrix, basis, camera)
        # В XML каждая тройка r — вектор ребра в мировых координатах.
        edges = [QVector3D(*edge) for edge in matrix]
        axes = [sum((direction * n for direction, n in zip(basis, edge)), QPointF()) / 2
                for edge in matrix]
        normals = [QVector3D.crossProduct(edges[i - 2], edges[i - 1]) for i in range(3)]
        determinant = QVector3D.dotProduct(edges[0], normals[0])
        depths = [QVector3D.dotProduct(edge, camera) / 2 for edge in edges]
        if determinant == 0:
            points, values = [], []
            for bits in range(8):
                signs = [1 if bits & (1 << i) else -1 for i in range(3)]
                points.append(sum((p * s for p, s in zip(axes, signs)), QPointF()))
                values.append(sum(d * s for d, s in zip(depths, signs)))
            return _projected_outline(points, values, 0)
        signs = [-1 if QVector3D.dotProduct(n, camera) * determinant < 0 else 1 for n in normals]
        light = QVector3D(-0.25, 0.85, 0.42)
        faces = CubeView._faces(*(v * sign for v, sign in zip(axes, signs)))
        a, b, c = (d * sign for d, sign in zip(depths, signs))
        # Тот же порядок вершин, что и в CubeView._faces.
        faces[0].depths = (a+b+c, a+b-c, a-b-c, a-b+c)
        faces[1].depths = (b-a-c, b+a-c, b+a+c, b-a+c)
        faces[2].depths = (c-a+b, c+a+b, c+a-b, c-a-b)
        result = []
        for axis, (face, normal, sign) in enumerate(zip(faces, normals, signs)):
            normal.normalize()
            facing = sign if determinant > 0 else -sign
            brightness = 0.82 + 0.32 * facing * QVector3D.dotProduct(normal, light)
            result.append((face, brightness, axis))
        return result

    def _view_bounds(self):
        if not self.isolated:
            return self.center, self.extent
        block = self.blocks[self.selected]
        if block.mesh is None:
            return block.position, tuple(sum(map(abs, axis)) for axis in zip(*block.matrix))
        bounds = block.mesh.bounds(block.matrix)
        center = tuple(p + (lo + hi) / 2 for p, (lo, hi) in zip(block.position, bounds))
        return center, tuple(hi - lo for lo, hi in bounds)

    def _projection(self):
        directions, camera = _projection_axes(self.azimuth, self.elevation)
        center, dimensions = self._view_bounds()
        extent = self._zone_extent(dimensions)
        arrow = QPainterPath() if self.isolated else self._floor_arrow(directions, extent)
        bounds = arrow.boundingRect()
        width = max(sum(abs(v.x()) * s for v, s in zip(directions, extent)),
                    2 * max(abs(bounds.left()), abs(bounds.right())))
        height = sum(abs(v.y()) * s for v, s in zip(directions, extent))
        below = self.height() - self._scene_center().y() - 16
        unit = self.zoom * min(max(1, self.width() - 52) / max(width, 1),
                               max(1, 2 * self._scene_center().y() - 52) / max(height, 1),
                               max(1, below) / max(bounds.bottom(), 0.5))
        basis = [v * unit for v in directions]
        screen_center = self._model_center(basis)
        origin = screen_center - sum((p * n for p, n in zip(basis, center)), QPointF())
        arrow = QTransform.fromScale(unit, unit).map(arrow).translated(screen_center)
        return origin, basis, camera, unit, arrow

    def _model_center(self, basis):
        center = self._scene_center() + self.pan
        if self.pivot is not None:
            for axis, world, pivot in zip(basis, self._view_bounds()[0], self.pivot):
                center += axis * (world - pivot)
        return center

    def _zone_extent(self, dimensions=None):
        # Постоянный в координатах модели куб с небольшим запасом по краям.
        if dimensions is None:
            _, dimensions = self._view_bounds()
        return (1.08 * max(1, *dimensions),) * 3

    def _draw_zone(self, painter, basis, camera):
        half = self._zone_extent()[0] / 2
        center = self._model_center(basis)
        # Три ребра у дальней вершины светлее. Зона не участвует в выборе мышью.
        axes = [v * (half if n >= 0 else -half) for v, n in zip(basis, camera.toTuple())]
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        for back, alpha in ((True, 72), (False, 150)):
            pen = QPen(QColor(66, 82, 88, alpha), 1.2, Qt.DashLine, Qt.FlatCap)
            pen.setDashPattern([5, 4])
            painter.setPen(pen)
            for i, axis in enumerate(axes):
                for a, b in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    if (a == b == -1) == back:
                        middle = center + axes[i - 1] * a + axes[i - 2] * b
                        painter.drawLine(middle - axis, middle + axis)
        painter.restore()

    def _stationary_frame(self):
        # У всей модели выбор меняет только подсветку, в изоляции — саму геометрию.
        scale = self.devicePixelRatioF()
        key = (self.width(), self.height(), scale, self.azimuth, self.elevation,
               self.zoom, self.pan.x(), self.pan.y(), self.pivot, self.isolated,
               self.selected if self.isolated or self.use_vulkan() else None)
        if self._frame is None or self._frame.key != key:
            image = QPixmap(ceil(self.width() * scale), ceil(self.height() * scale))
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            projection = self._projection()
            with QPainter(image) as layer:
                self._draw_model(layer, projection, moving=self.quality == "fast" and not self.isolated)
            self._frame = _VehicleFrame(key, image, projection)
        return self._frame

    def paintEvent(self, event):
        if not self.blocks or self.selected < 0:
            return
        started = time.perf_counter()
        old_frame = self._frame
        with QPainter(self) as painter:
            if self._quality_timer.isActive() and not self.isolated:
                # Быстрый кадр рисуем напрямую. Он заменяет и геометрию для выбора мышью.
                self.clear_frame_cache()
                projection = self._projection()
                self._draw_model(painter, projection, moving=True)
            else:
                frame = self._stationary_frame()
                painter.drawPixmap(0, 0, frame.image)
                projection = frame.projection

            _, basis, camera, unit, arrow = projection
            painter.setRenderHint(QPainter.Antialiasing)
            if not self.isolated and not self._gpu_live:
                self._draw_selection(painter)
            if not self.isolated and camera.y() < 0:
                self._draw_forward(painter, arrow)
            self._draw_compass(painter, basis, unit)
            fresh = self._frame is None or old_frame is not self._frame
            self._draw_stats(painter, started, fresh)

    def _fallback(self):
        logging.exception("Vulkan renderer unavailable, using CPU")
        self._gpu_failed = True
        self.release_gpu()
        self.clear_frame_cache()

    def cache_bytes(self):
        """Размер хранимого кадра, карт выбора и копий буферов в памяти приложения."""
        total = 0
        if self._frame:
            pix = self._frame.image
            total += pix.width() * pix.height() * pix.depth() // 8
        if self._depth:
            total += sum(a.itemsize * len(a) for a in (
                self._depth.ids, self._depth.flags, self._depth.glass, self._depth.glass_flags) if a is not None)
        if self._gpu is not None and self._gpu.scene:
            total += self._gpu.cache_bytes()
        return total

    def _idle_fps(self):
        self._times.clear()
        self.fps = 0
        if self.show_fps or self.diagnostics:
            self.update()

    def _draw_stats(self, painter, started, fresh):
        now = time.perf_counter()
        if fresh:
            self.frame_ms = (now - started) * 1000
            self._times.append(now)
            self._idle.start()
            while len(self._times) > 1 and now - self._times[0] > 1:
                self._times.popleft()
            elapsed = now - self._times[0]
            if elapsed >= 0.2:
                self.fps = round((len(self._times)-1) / elapsed)
        lines = [f"{self.fps} FPS"] if self.show_fps else []
        if self.diagnostics:
            method = "Vulkan" if self._gpu_live else (
                ("CPU / C" if self._depth.native else "CPU / Python") if self._depth else "CPU / —")
            if self._gpu_live and (now - self._stats_time >= 0.4 or not self._quality_timer.isActive()):
                try:
                    self.visible_blocks = self._gpu.count_visible()
                    self._stats_time = now
                except Exception:
                    self._fallback()
                    self.update()
                    return
            lines.append(self.stats_format.format(f"{self.frame_ms:.1f}", self.visible_blocks, method,
                                                  f"{self.cache_bytes()/1048576:.2f}"))
        if not lines:
            return
        painter.save()
        if self.caption:
            painter.setFont(self.caption.font())
            painter.setPen(self.caption.palette().windowText().color())
        metrics = painter.fontMetrics()
        width = min(self.width()-20, max(metrics.horizontalAdvance(s) for s in lines)+16)
        painter.setBrush(QColor(255, 255, 255, 215))
        ink = painter.pen()
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(8, 7, width, metrics.height()*len(lines)+8), 6, 6)
        painter.setPen(ink)
        for i, line in enumerate(lines):
            painter.drawText(16, 11 + metrics.ascent() + metrics.height()*i, line)
        painter.restore()

    def _draw_model(self, painter, projection, *, moving):
        origin, basis, camera, unit, arrow = projection
        shapes = [None] * len(self.instances.shapes)
        colors = {}
        sprites = {}
        large_model = not self.isolated and len(self.blocks) > 3500
        width, height = self.width(), self.height()
        self._draw_zone(painter, basis, camera)
        # Стрелка лежит ниже всех блоков. Сверху её может закрывать сама модель.
        if not self.isolated and camera.y() >= 0:
            self._draw_forward(painter, arrow)
        self._gpu_live = False
        if not self.isolated and self.use_vulkan():
            try:
                from vulkan_view import VulkanView
                if self._gpu is None:
                    self._gpu = VulkanView()
                if self._gpu_scene is None:
                    self._gpu_scene = _gpu_scene(self.blocks)
                if self._gpu_scene is None:
                    raise RuntimeError("Missing GPU scene")
                frame = self._gpu.draw(self._gpu_scene, self, projection, moving)
                painter.drawImage(self.rect(), frame)
                self._gpu_live = True
                self._depth = None
                return
            except Exception:
                self._fallback()
        # В быстром режиме убираем обводку и сглаживание граней.
        # Геометрия для выбора мышью и подсветка объекта остаются точными.
        detailed = self.quality == "high" or self.isolated
        painter.setRenderHint(QPainter.Antialiasing, detailed or (not moving and unit >= 6))
        # Толстые линии замедляют отрисовку тысяч граней. Учитываем масштаб экрана.
        outline = min(1.0 / self.devicePixelRatioF(), unit / 16)
        painter.setPen(QPen(QColor(35, 44, 49, 100), outline,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                       if detailed or (not moving and unit > 4) else Qt.NoPen)
        groups = self.instances.groups
        indices = (groups[self.selected],) if self.isolated else range(len(shapes))
        for group in indices:
            mesh, matrix = self.instances.shapes[group]
            display = matrix if self.isolated else _display_matrix(matrix)
            if moving and mesh is not None and mesh.preview is not None:
                span = max(sum(abs(v) * s for v, s in zip(axis, mesh.grid_size))
                           for axis in zip(*display))
                if span * unit * self.devicePixelRatioF() < 16:
                    mesh = mesh.preview
            faces = self._shape(display, basis, camera, mesh)
            if self.isolated:
                # Переставляем цвета согласно ползункам, сохраняя ориентацию скоса.
                axes = _slider_axes(matrix)
                faces = [(poly, shade, axis if isinstance(shade, (QColor, QBrush))
                          else axes.index(_face_axis(axis)))
                         for poly, shade, axis in faces]
            bounds = [poly.boundingRect() for poly, _, _ in faces]
            # Для длинного скоса vp находится у края. Ни одна грань
            # по отдельности не охватывает весь блок при отсечении и кешировании.
            margin = max(max(abs(r.left()), abs(r.right()), abs(r.top()), abs(r.bottom()))
                         for r in bounds)
            shapes[group] = faces, margin

        self._projected, records = self.instances.project(
            (width, height), projection, shapes, self.selected if self.isolated else None)
        self._depth = (DepthBuffer(width, height, self.blocks, self._projected, camera, shapes, records)
                       if not self.isolated and len(self._projected) > 1 else None)
        self.visible_blocks = self._depth.visible if self._depth else len(self._projected)
        panes = []
        for i, px, py, faces in self._projected:
            block = self.blocks[i]
            shape_key = groups[i]
            margin = shapes[shape_key][1]
            clip = None
            if self._depth is not None:
                if faces[0][2] == GLASS:
                    panes.append((i, px, py, margin, faces[0]))
                    faces = faces[1:]
                    if not faces:
                        continue
                flags = self._depth.flags[i]
                if flags & SAMPLED and not flags & VISIBLE:
                    continue
                if flags & CLIPPED:
                    clip = self._depth.region(i, px, py, margin)
                    painter.save()
                    painter.setClipRegion(clip, Qt.IntersectClip)
            if len(faces) == 1 and margin < 1:
                # Полностью нулевая матрица иначе исчезает даже в изоляции.
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(self.ARROW_COLOR))
                painter.drawEllipse(QPointF(px, py), 3, 3)
                painter.restore()
            # Для детализированных колёс кеш выгоден и на небольшом транспорте.
            # Рисуем повторяющуюся форму один раз за кадр, геометрия выбора остаётся.
            elif moving and margin < 24 and (large_model or len(faces) > 16):
                key = shape_key, block.color, block.rim_color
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
            else:
                painter.translate(px, py)
                self._paint_block(painter, block, faces, colors)
                painter.translate(-px, -py)
            if clip is not None:
                painter.restore()
        for i, px, py, margin, (poly, brush, _) in panes:
            painter.save()
            painter.setClipRegion(self._depth.region(i, px, py, margin, glass=True), Qt.IntersectClip)
            painter.translate(px, py)
            _draw_glass(painter, poly, brush)
            painter.restore()

    @staticmethod
    def _floor_arrow(directions, extent):
        """Плоская стрелка направления транспорта (+Z) под общей моделью."""
        dx, dy, dz = directions
        span = max(1, *extent)
        across = min(extent[0], extent[2])
        # Размер и отступ задаются в единицах модели, независимо от камеры.
        length = 0.28 * span + 0.12 * across
        gap = 0.12 * span + 0.38 * across
        anchor = -dy * (extent[1] / 2 + gap)
        path = QPainterPath()
        path.addPolygon(QPolygonF([
            QPointF(-0.10, -0.5), QPointF(0.10, -0.5), QPointF(0.10, 0.10),
            QPointF(0.29, 0.10), QPointF(0, 0.5), QPointF(-0.29, 0.10),
            QPointF(-0.10, 0.10),
        ]))
        path.closeSubpath()
        plane = QTransform(dx.x(), dx.y(), dz.x(), dz.y(), anchor.x(), anchor.y())
        return plane.map(QTransform.fromScale(length, length).map(path))

    def _draw_forward(self, painter, arrow):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(self.ARROW_COLOR), 1))
        painter.setBrush(QColor(self.ARROW_COLOR))
        painter.drawPath(arrow)
        painter.restore()

    def _paint_block(self, painter, block, faces, colors):
        if isinstance(faces[0][1], QColor):
            painter.save()
            if painter.testRenderHint(QPainter.Antialiasing):
                for poly, color, _ in faces:
                    _draw_material(painter, poly, color)
            else:
                painter.setPen(Qt.NoPen)
                for poly, color, _ in faces:
                    painter.setBrush(color)
                    painter.drawPolygon(poly)
            painter.restore()
            return
        for poly, shade, axis in faces:
            if axis == GLASS:
                _draw_glass(painter, poly, shade)
                continue
            if self.isolated:
                brush = QColor(FACE_COLORS[axis])
            else:
                color = block.rim_color if axis == OUTER_RIM and block.rim_color else block.color
                key = color, shade
                if key not in colors:
                    rgb = QColor(color).getRgb()[:3]
                    colors[key] = QColor(*(min(255, int(c * shade)) for c in rgb))
                brush = colors[key]
            painter.setBrush(brush)
            painter.drawPolygon(poly)

    def _draw_selection(self, painter):
        for i, x, y, faces in self._projected:
            if i != self.selected:
                continue
            painter.save()
            if self._depth is not None and self._depth.flags[i] & SAMPLED:
                margin = max(max(abs(p.x()), abs(p.y())) for poly, _, _ in faces for p in poly)
                painter.setClipRegion(self._depth.region(i, x, y, margin), Qt.IntersectClip)
            painter.translate(x, y)
            painter.setBrush(QColor(42, 217, 143, 125))
            painter.setPen(QPen(QColor("#115439"), 1.7))
            mesh = self.blocks[i].mesh
            if mesh is not None and mesh.layer_axis is not None:
                painter.drawPath(_silhouette(faces))
                painter.restore()
                break
            if mesh is not None and not mesh.convex:
                faces = _visible_faces(faces)
            for poly, _, axis in faces:
                if axis != GLASS:
                    painter.drawPolygon(poly)
            if mesh is None or mesh.convex:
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
