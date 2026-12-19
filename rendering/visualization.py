"""Контроллер вкладки 3D и правок матрицы."""

from os.path import basename
from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QSortFilterProxyModel, QStringListModel, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListView, QPushButton, QToolButton, QVBoxLayout, QWidget,
)
from rendering.block_geometry import WHEELS_3X3, block_mesh, default_rotation
from core.preferences import EditorPreferences
from rendering.projection import IDENTITY, _slider_axes
from rendering.scene import _component_object, _prepare_scene
from rendering.vehicle_view import VehicleView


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
        if edit is self.ui.visWheelSizeEdit and self._target is not None:
            self._update_preview()
        else:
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
        preview = None
        if block is not None and block.name in WHEELS_3X3:
            field = self.ui.visWheelSizeEdit
            if field.text() != self.loaded_values[field][0]:
                component = self._components[self.viewer.selected]
                preview = block_mesh(block.name, component.get("t"), field.text())
        self.ui.visCube.set_matrix(tuple(map(tuple, matrix)), block, self._local_axes, preview)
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
