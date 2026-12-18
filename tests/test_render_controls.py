"""Регрессии ориентации компонентов, глубины сцены и горячих клавиш."""

from math import pi
from unittest.mock import patch
from xml.etree import ElementTree as ET

from common import RESOURCES, TEXTS, VEHICLE, WindowTestCase, app
from PySide6.QtCore import QPointF, Qt, qInstallMessageHandler
from PySide6.QtGui import QKeySequence, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

import depth_buffer
from keybindings import DEFAULT_KEYS
from preferences import EditorPreferences
from visualization import AXIS_COLORS, FACE_COLORS, _prepare_scene


WHEELS = (b'<vehicle><c d="wheel_advanced_3"><o sc="1"><vp x="-4" z="-6"/></o></c>'
          b'<c d="wheel_advanced_3" t="2"><o sc="1"><vp x="4" z="-6"/></o></c></vehicle>')
CROSS = (b'<vehicle><c d="red"><o bc="FF0000" r="4,0,4,0,2,0,0,0,1"/></c>'
         b'<c d="blue"><o bc="0000FF" r="4,0,-4,0,2,0,0,0,1"/></c></vehicle>')


class RenderControlsTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.w.show()
        app.processEvents()
        self.view = self.w.visualization.viewer

    def show_scene(self, data):
        path = self.open_vehicle(data)
        self.w.btnVis.click()
        self.wait_tasks()
        return path

    def test_wheel_default_and_mirror_without_writing_matrix(self):
        """Колёса из ebanina без r должны смотреть в противоположные стороны по X."""
        path = self.open_vehicle(WHEELS, target="wheel_advanced_3")
        self.assertEqual([e.text() for e in self.w.matrix_edits], "0,0,-1,-1,0,0,0,1,0".split(","))
        self.w.btnVis.click()
        self.wait_tasks()
        self.assertEqual([b.depth_position for b in self.view.blocks], [(-5, 0, -6), (5, 0, -6)])
        self.w.visualization.mode_button.click()
        self.assertEqual(self.w.visCube.dimensions, (2, 3, 3))
        self.assertTrue(self.w.visWheelPanel.isVisible())
        self.assertFalse(any(edit.isEnabled() for edit in self.w.visualization.wheel_edits))
        self.assertFalse(self.w.visualization.modified)
        self.assertEqual(path.read_bytes(), WHEELS)

    def test_wheel_fields_follow_3d_selection_and_preserve_implicit_matrix(self):
        """В 3D выбираем второе колесо без r, правки первого и лишний r недопустимы."""
        data = (b'<vehicle><c d="wheel"><o wheel_size="1"/></c>'
                b'<c d="wheel_advanced_3" wheel_size="2"><o wheel_size="9" '
                b'stiffness_factor="0.123456789" damping_factor="0.25"/></c></vehicle>')
        path = self.show_scene(data)
        w, vis = self.w, self.w.visualization
        vis._pick(1)
        vis.mode_button.click()
        self.assertEqual([e.text() for e in vis.wheel_edits], ["2", "0.123456789", "0.25"])
        w.visWheelSizeEdit.setText("2,5")
        w.visWheelDampingEdit.clear()
        self.assertTrue(vis.modified)
        self.assertTrue(w.wheelSizeEdit.isReadOnly())
        self.assertEqual(path.read_bytes(), data)
        QTest.keyClick(w.visWheelSizeEdit, Qt.Key_S, Qt.ControlModifier)
        self.wait_tasks()
        expected = data.replace(b'wheel_size="2"', b'wheel_size="2.5"').replace(b' damping_factor="0.25"', b'')
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(self.backups(), ["bak1"])
        self.assertFalse(vis.modified)
        self.assertTrue(vis.file_mode)
        self.assertFalse(w.visWheelPanel.isVisible())

    def test_wheel_fields_and_matrix_saved_together(self):
        """Правки формы 3D сохраняются одной операцией с одним бэкапом."""
        path = self.open_vehicle(VEHICLE, target="wheel")
        w, vis = self.w, self.w.visualization
        w.btnVis.click()
        self.wait_tasks()
        vis.mode_button.click()
        self.assertEqual([e.isEnabled() for e in vis.wheel_edits], [True, True, False])
        w.visWheelStiffnessEdit.setText("0,75")
        w.visSliderX.setValue(3)
        w.btnVisSave.click()
        self.wait_tasks()
        expected = VEHICLE.replace(b'r="1,0', b'r="3,0', 1).replace(b'factor="0.5"', b'factor="0.75"')
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(w.wheelStiffnessEdit.text(), "0.75")
        self.assertEqual(self.backups(), ["bak1"])
        self.assertEqual((self.folder / "ship.xml.bak1").read_bytes(), VEHICLE)

    def test_invalid_wheel_and_reset_in_3d(self):
        """Ошибка оставляет черновик, отмена возвращает матрицу и параметры."""
        path = self.show_scene(VEHICLE)
        w, vis = self.w, self.w.visualization
        vis._pick(0)
        vis.mode_button.click()
        w.visWheelSizeEdit.setText("abc")
        w.visSliderX.setValue(2)
        w.visSliderScroll.verticalScrollBar().setValue(9999)
        with self.assertLogs(level="ERROR"):
            w.btnVisSave.click()
        self.assertIn(self.texts["param_wheel_size"], self.messages[-1])
        self.assertEqual(w.visWheelSizeEdit.property("invalid"), "true")
        self.assertFalse(w.visWheelSizeEdit.visibleRegion().isEmpty())
        self.assertTrue(vis.modified)
        w.btnVisRestore.click()
        self.assertEqual(w.visWheelSizeEdit.text(), "2")
        self.assertEqual(w.visWheelSizeEdit.property("invalid"), "false")
        self.assertEqual(w.visSliderX.value(), 1)
        self.assertFalse(vis.modified)
        self.assertFalse(w.btnVisSave.isEnabled())
        self.assertFalse(w.wheelSizeEdit.isReadOnly())
        vis.mode_button.click()
        vis._pick(1)
        vis.mode_button.click()
        self.assertFalse(w.visWheelPanel.isVisible())
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])

    def test_wheel_palette_and_translations(self):
        """Оси и поля совпадают в двух темах, перевод не сбрасывает черновик."""
        self.open_vehicle(target="wheel")
        w, vis = self.w, self.w.visualization
        w.btnVis.click()
        self.wait_tasks()
        vis.mode_button.click()
        w.visWheelSizeEdit.setText("1.25")
        for theme in ("white", "gradient"):
            w.current_bg = theme
            w.apply_theme()
            app.processEvents()
            for axis, color in zip("XYZ", AXIS_COLORS):
                label = getattr(w, "visAxis" + axis)
                self.assertEqual(label.palette().color(QPalette.WindowText).name(), color)
            for left, right in zip(w.wheel_edits, vis.wheel_edits):
                for role in (QPalette.Base, QPalette.Text):
                    self.assertEqual(left.palette().color(role), right.palette().color(role))
            for role in (QPalette.Button, QPalette.ButtonText):
                self.assertEqual(w.btnHomeOpen.palette().color(role), w.btnVisSave.palette().color(role))
        for texts in TEXTS.values():
            vis.translate(texts)
            self.assertEqual(w.visWheelSizeLabel.text(), texts["param_wheel_size"])
            self.assertEqual(w.visWheelSizeEdit.text(), "1.25")
            self.assertTrue(vis.modified)
        vis.reset_matrix()

    def test_svg_paths_and_home_palette(self):
        """Все SVG читаются Qt без повреждённых контуров, цвета осей общие."""
        warnings = []
        previous = qInstallMessageHandler(lambda _t, _c, text: warnings.append(text))
        try:
            for path in (RESOURCES / "assets").rglob("*.svg"):
                with self.subTest(icon=path.name):
                    warnings.clear()
                    self.assertTrue(QSvgRenderer(str(path)).isValid())
                    self.assertFalse(warnings, warnings)
        finally:
            qInstallMessageHandler(previous)
        preview = (RESOURCES / "assets/images/home-cube.svg").read_text(encoding="utf-8").lower()
        for color in FACE_COLORS:
            self.assertIn(color, preview)

    def test_coast_guard_corner_uses_local_reflection_before_rotation(self):
        """Высокая стенка скоса (7, 16, 6) соприкасается с кубом при X=6."""
        data = ('<vehicle><c d="02_wedge" t="4"><o r="0,-1,0,0,0,-1,1,0,0">'
                '<vp x="7" y="16" z="6"/></o></c></vehicle>')
        for flags, wall in (("4", 6.5), ("0", 7.5)):
            b = _prepare_scene(ET.fromstring(data.replace('t="4"', f't="{flags}"'))).blocks[0]
            vertices = [tuple(p + sum(u * v for u, v in zip(vertex, axis))
                              for p, axis in zip(b.position, zip(*b.matrix))) for vertex in b.mesh.vertices]
            self.assertEqual(sum(x == wall for x, y, z in vertices), 4)
            self.assertEqual(sum(z == 6.5 for x, y, z in vertices), 4)

    def test_crossing_faces_pixel_depth_clicks_and_selection(self):
        """У двух пересекающихся блоков с одинаковым центром видны разные половины."""
        self.show_scene(CROSS)
        v = self.view
        for angle, mode, native in ((0, "high", True), (pi, "fast", True), (0, "auto", False)):
            with self.subTest(angle=angle, mode=mode), patch.object(
                    depth_buffer, "_accelerator", depth_buffer._accelerator if native else None):
                v.configure(mode, 100)
                v.azimuth, v.elevation = angle, 0
                v.clear_frame_cache()
                v.grab()
                image = v._frame.image.toImage()
                origin, (dx, _, _), _, _, _ = v._projection()
                for x in (1, -1):
                    p = origin + dx * x
                    expected = int((x < 0) != (angle == pi))
                    pixel = image.pixelColor((p * v.devicePixelRatioF()).toPoint())
                    self.assertEqual(pixel.red() > pixel.blue(), expected == 0)
                    self.w.visualization._pick(1 - expected)
                    selected = v.grab().toImage().pixelColor((p * v.devicePixelRatioF()).toPoint())
                    self.assertEqual(selected.green(), 0)
                    QTest.mouseClick(v, Qt.LeftButton, pos=p.toPoint())
                    self.assertEqual(v.selected, expected)

    def test_camera_navigation_stops_in_search_and_on_tab_change(self):
        """Остановка камеры при вводе текста и смене вкладки"""
        self.show_scene(CROSS)
        v = self.view
        v.setFocus()
        QTest.keyClick(v, Qt.Key_W)
        self.assertGreater(v.zoom, 1)
        QTest.keyClick(v, Qt.Key_D)
        self.assertLess(v.pan.x(), 0)
        QTest.keyClick(v, Qt.Key_E)
        self.assertGreater(v.pan.y(), 0)
        QTest.keyClick(v, Qt.Key_F)
        self.assertIsNotNone(v.pivot)
        QTest.keyClick(v, Qt.Key_R)
        self.assertEqual((v.pan, v.zoom, v.pivot), (QPointF(), 1, None))
        search = self.w.visualization.search
        search.setFocus()
        QTest.keyClicks(search, "wasdqe")
        self.assertEqual(search.text(), "wasdqe")
        self.assertEqual((v.pan, v.zoom), (QPointF(), 1))
        v.setFocus()
        QTest.keyPress(v, Qt.Key_A)
        self.assertTrue(v._motion.isActive())
        self.w.btnHome.click()
        self.assertFalse(v._motion.isActive())
        QTest.keyRelease(self.w, Qt.Key_A)

    def test_bindings_conflicts_save_cancel_reset_and_home(self):
        """Конфликты сочетаний, сохранение, отмена, сброс и главная страница"""
        def edit(dialog):
            dialog.tabs.setCurrentIndex(3)
            dialog.show()
            save = dialog.findChild(QPushButton, "btnSaveSettings")
            field = dialog.bindings["save"]
            QTest.keySequence(field, QKeySequence("Ctrl+O"))
            self.assertFalse(save.isEnabled())
            QTest.keySequence(field, QKeySequence("Ctrl+Shift+L"))
            self.assertTrue(save.isEnabled())
            QTest.keyClick(dialog.bindings["forward"], Qt.Key_T)
            QTest.keyClick(dialog.bindings["view"], Qt.Key_F6)
            save.click()
        self.use_settings(edit)
        w = self.w
        self.assertEqual(w.findChild(QLabel, "saveKeyBadge").text(), "Ctrl+Shift+L")
        self.assertIn("Ctrl+Shift+L", w.findChild(QLabel, "saveStepText").text())
        self.assertEqual(EditorPreferences.load(self.settings).keys["view"], "F6")
        w.keyGroup.click()
        self.assertEqual(w.findChild(QLabel, "forwardKeyBadge").text(), "T")
        self.open_vehicle(CROSS)
        QTest.keyClick(w, Qt.Key_F6)
        self.wait_tasks()
        self.assertIs(w.mainTabs.currentWidget(), w.visTab)
        v = self.view
        QTest.keyClick(v, Qt.Key_W)
        self.assertEqual(v.zoom, 1)
        QTest.keyClick(v, Qt.Key_T)
        self.assertGreater(v.zoom, 1)
        self.use_settings(lambda d: (d.reset_keys.click(), d.reject()))
        self.assertEqual(w.preferences.keys["view"], "F6")
        self.use_settings(lambda d: (d.reset_keys.click(), d.accept()))
        self.assertEqual(w.preferences.keys, DEFAULT_KEYS)


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
