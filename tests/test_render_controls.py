"""Регрессии ориентации компонентов, глубины сцены и горячих клавиш."""

from math import pi
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from common import RESOURCES, ROOT, TEXTS, VEHICLE, WindowTestCase, app
from PySide6.QtCore import QPointF, Qt, qInstallMessageHandler
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPalette, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from rendering import depth_buffer
from rendering.block_geometry import BLOCK_MESHES, GLASS, block_mesh
from core.keybindings import DEFAULT_KEYS
from core.preferences import EditorPreferences
from rendering.projection import AXIS_COLORS, FACE_COLORS
from rendering.scene import _prepare_scene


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

    def test_wedge_default_across_vehicles(self):
        """Скосы AW101 и Horos III без матрицы повёрнуты правильно, заданная матрица сохраняется"""
        expected = ((0, 0, -1), (0, 1, 0), (1, 0, 0))
        for name, positions in (("Agusta Westland AW101", [(-5, 9, 59), (-5, 9, 50)]),
                                ("Horos III", [(-1, 4, 29)])):
            for suffix in ("", " save"):
                with self.subTest(vehicle=name+suffix):
                    root = ET.parse(ROOT / "tests" / "vehicles" / (name+suffix+".xml")).getroot()
                    scene = _prepare_scene(root)
                    for position in positions:
                        i = next(i for i, b in enumerate(scene.blocks)
                                 if b.name == "02_wedge" and b.position == position)
                        self.assertEqual(scene.blocks[i].matrix, expected)
                        self.assertIsNone(scene.components[i].find("o").get("r"))
        source = '<vehicle><c d="02_wedge"><o r="1,0,0,0,1,0,0,0,1"/></c></vehicle>'
        self.assertEqual(_prepare_scene(ET.fromstring(source)).blocks[0].matrix[0], (1, 0, 0))

    def test_horos_side_windows_mirror_around_local_x(self):
        """Боковые окна Horos III отражаются по X даже при одинаковых матрицах"""
        for name in ("Horos III.xml", "Horos III save.xml"):
            with self.subTest(vehicle=name):
                scene = _prepare_scene(ET.parse(ROOT / "tests" / "vehicles" / name).getroot())
                pair = {b.position[0]: b for b in scene.blocks
                        if b.name == "window_1x1" and b.position[1:] == (3, 37)}
                self.assertEqual(pair[-2].matrix, pair[2].matrix)
                self.assertEqual(pair[-2].depth_position, (-1.62, 3, 37))
                self.assertEqual(pair[2].depth_position, (1.62, 3, 37))
                left, right = pair[-2].mesh, pair[2].mesh
                self.assertEqual(right.vertices, tuple((-x, y, z) for x, y, z in left.vertices))
                self.assertEqual(right.faces, tuple((m, ids[::-1]) for m, ids in left.faces))

    def test_view_settings_and_speed(self):
        """Настройки редактора кода, камеры, графики и счётчиков сохраняются"""
        def edit(dialog):
            self.assertEqual(dialog.tabs.tabText(dialog.tabs.count()-1), dialog.texts["diagnostics"])
            self.assertEqual(dialog.chk_diagnostics.text(), dialog.texts["show_stats"])
            dialog.combo_renderer.setCurrentIndex(dialog.combo_renderer.findData("cpu"))
            dialog.combo_quality.setCurrentIndex(dialog.combo_quality.findData("fast"))
            self.assertEqual(dialog.combo_quality.currentText(), "Производительность")
            dialog.wasd_speed.setValue(200)
            dialog.code_font.setValue(22)
            dialog.chk_wrap_objects.setChecked(False)
            dialog.chk_fps.setChecked(False)
            dialog.chk_diagnostics.setChecked(True)
            dialog.findChild(QPushButton, "btnSaveSettings").click()
        self.use_settings(edit)
        saved = EditorPreferences.load(self.settings)
        self.assertEqual((saved.quality, self.view.quality), ("fast", "fast"))
        self.assertEqual((saved.wasd_speed, saved.code_font, saved.wrap_objects), (200, 22, False))
        v = self.view
        self.assertEqual((v.renderer, v.show_fps, v.diagnostics), ("cpu", False, True))
        self.assertEqual((v.wasd_speed, v.sensitivity), (2, 1))
        self.assertEqual(self.w.code_editor.editor.font().pixelSize(), 22)
        self.show_scene(CROSS)
        v.grab()
        self.assertIsNotNone(v._depth)
        self.assertGreater(v.frame_ms, 0)
        self.assertGreater(v.cache_bytes(), 0)
        v._controls.add("forward")
        v._last_tick = 0
        before = v.zoom
        v._advance_camera()
        self.assertAlmostEqual(v.zoom/before, 3**0.2)

    def test_gpu_locks_quality_and_preserves_cpu_choice(self):
        """Автовыбор и Vulkan фиксируют высокое качество до возврата на CPU."""
        def edit(dialog):
            renderer, quality = dialog.combo_renderer, dialog.combo_quality
            renderer.setCurrentIndex(renderer.findData("cpu"))
            self.assertTrue(quality.isEnabled())
            quality.setCurrentIndex(quality.findData("fast"))
            for mode in ("auto", "vulkan"):
                renderer.setCurrentIndex(renderer.findData(mode))
                self.assertFalse(quality.isEnabled())
                self.assertEqual(quality.currentData(), "high")
                self.assertEqual(dialog.quality_hint.text(), dialog.texts["quality_hint_gpu"])
                self.assertEqual(dialog.get_preferences().quality, "fast")
            dialog.reset_view.click()
            dialog.accept()

        def reopen(dialog):
            renderer, quality = dialog.combo_renderer, dialog.combo_quality
            self.assertFalse(quality.isEnabled())
            self.assertEqual(quality.currentData(), "high")
            renderer.setCurrentIndex(renderer.findData("cpu"))
            self.assertTrue(quality.isEnabled())
            self.assertEqual(quality.currentData(), "fast")
            self.assertEqual(dialog.quality_hint.text(), dialog.texts["quality_hint_fast"])
            dialog.reset_view.click()
            self.assertEqual(quality.currentData(), "auto")
            dialog.reject()

        with patch("rendering.vehicle_view.QGuiApplication.platformName", return_value="windows"):
            self.use_settings(edit)
            self.assertEqual(EditorPreferences.load(self.settings).quality, "fast")
            self.use_settings(reopen)

    def test_cpu_quality_in_motion_and_at_rest(self):
        """CPU сохраняет три варианта сглаживания и контуров при движении и остановке."""
        self.show_scene(CROSS)
        v = self.view
        v.set_options(EditorPreferences(renderer="cpu"))
        target = QImage(v.size(), QImage.Format_ARGB32_Premultiplied)
        with patch.object(v, "FAST_VIEW_THRESHOLD", 1):
            for mode, moving, stationary in (("auto", False, True), ("fast", False, False), ("high", True, True)):
                v.configure(mode, 100)
                for motion, expected in ((True, moving), (False, stationary)):
                    with self.subTest(mode=mode, moving=motion), QPainter(target) as painter:
                        v._draw_model(painter, v._projection(), moving=motion)
                        self.assertEqual(painter.testRenderHint(QPainter.Antialiasing), expected)
                        self.assertEqual(painter.pen().style(), Qt.SolidLine if expected else Qt.NoPen)

    def test_stats_fields_in_all_languages(self):
        """Отдельно от FPS выводятся время кадра, способ отрисовки и объём кеша."""
        v = self.view
        v.show_fps = False
        v.diagnostics = True
        v.frame_ms = 12.5
        image = QImage(580, 80, QImage.Format_ARGB32_Premultiplied)
        with QPainter(image) as painter:
            for lang, texts in TEXTS.items():
                with self.subTest(lang=lang):
                    v.stats_format = texts["stats_line"]
                    spy = Mock(wraps=painter)
                    v._draw_stats(spy, 0, False)
                    spy.drawText.assert_called_once()
                    line = spy.drawText.call_args.args[-1]
                    self.assertEqual(line, v.stats_format.format("12.5", "CPU", "0.00"))
                    self.assertEqual(len(line.split(" · ")), 3)
        self.assertEqual(TEXTS["ru"]["show_stats"], "Показывать время кадра, способ отрисовки и объём кеша")

    def test_gpu_stats_skip_picking_and_cache_only_at_rest(self):
        """Статистика Vulkan не запрашивает карту выбора при движении и в покое."""
        self.show_scene(CROSS)
        v = self.view
        v.diagnostics = True
        gpu = Mock(scene=None)
        gpu.draw.return_value = QImage(v.size(), QImage.Format_ARGB32_Premultiplied)
        gpu.draw.return_value.fill(Qt.transparent)
        gpu.pick.return_value = 1
        with (patch.object(v, "_gpu", gpu), patch.object(v, "_gpu_scene", object()),
              patch.object(v, "use_vulkan", return_value=True)):
            for mode in ("auto", "fast", "high"):
                with self.subTest(mode=mode), patch.object(v, "_simplified", wraps=v._simplified) as simplify:
                    v.configure(mode, 100)
                    v.reset_camera()
                    v.clear_frame_cache()
                    gpu.reset_mock()
                    v.grab()
                    for _ in range(4):
                        v.azimuth += 0.02
                        v._camera_moved()
                        v.grab()
                        self.assertIsNone(v._frame)
                        self.assertTrue(v._gpu_live)
                    v._quality_timer.stop()
                    v.grab()
                    self.assertIsNotNone(v._frame)
                    simplify.assert_not_called()
                    frame = v._frame
                    for enabled in (False, True):
                        v.set_options(EditorPreferences(diagnostics=enabled, renderer=v.renderer))
                        v.grab()
                        self.assertIs(v._frame, frame)
                    gpu.count_visible.assert_not_called()
                    gpu.id_image.assert_not_called()
                    gpu.pick.assert_not_called()
                    point = QPointF(v.rect().center())
                    self.assertEqual(v._hit_test(point), 1)
                    gpu.pick.assert_called_once_with(point)

    def test_visible_ids_ignore_background_and_repeated_pixels(self):
        """Номера 1, 257 и 65537 различаются в RGB. Фон и повторы не добавляют объектов."""
        image = QImage(7, 1, QImage.Format_RGBA8888)
        image.fill(Qt.transparent)
        for i, value in enumerate((1, 257, 1, 65537, 257, 65537)):
            image.setPixelColor(i, 0, QColor(value & 255, (value >> 8) & 255, value >> 16))
        before = image.copy()
        for backend in (depth_buffer._accelerator, None):
            with patch.object(depth_buffer, "_accelerator", backend):
                self.assertEqual(depth_buffer.count_visible_ids(image, 65537), 3)
                self.assertEqual(depth_buffer.count_visible_ids(image, 257), 2)
                self.assertEqual(depth_buffer.count_visible_ids(image, 0), 0)
                self.assertEqual(depth_buffer.count_visible_ids(QImage(), 1), 0)
                self.assertEqual(image, before)

    def test_vulkan_failure_uses_cpu(self):
        """При сбое Vulkan уже первый кадр использует качество CPU, выбор в настройках доступен."""
        self.show_scene(CROSS)
        v = self.view
        v.configure("fast", 100)
        v.clear_frame_cache()
        with patch("rendering.vehicle_view.QGuiApplication.platformName", return_value="windows"), \
                patch.object(v, "_simplified", wraps=v._simplified) as simplify, \
                patch("rendering.vulkan_view.VulkanView", side_effect=RuntimeError("no device")), \
                patch("rendering.vehicle_view.logging.exception"):
            v.grab()
            simplify.assert_called_once_with(False)
            self.assertTrue(v._simplified(False))
            self.assertFalse(v.use_vulkan())
            self.use_settings(lambda dialog: self.assertTrue(dialog.combo_quality.isEnabled()))
        self.assertTrue(v._gpu_failed)
        self.assertFalse(v._gpu_live)
        self.assertIsNotNone(v._depth)
        self.assertIn(v._hit_test(v._projection()[0]), (0, 1))

    def test_batch_depth_matches_python(self):
        """Групповая проекция сохраняет перекрытие блоков и выбор мышью"""
        self.show_scene(CROSS)
        v = self.view
        v.grab()
        initial = v._depth.ids
        with patch.object(depth_buffer, "_accelerator", None):
            v.clear_frame_cache()
            v.grab()
            self.assertFalse(v._depth.native)
            self.assertEqual(initial, v._depth.ids)

    def test_end_on_line_uses_nearest_endpoint(self):
        """Взгляд вдоль сжатого блока показывает маркер на глубине ближнего конца."""
        self.show_scene(b'<vehicle><c><o r="0,0,0,0,0,0,0,0,8"/></c><c><o/></c></vehicle>')
        view = self.view
        for angle in (0, pi):
            view.azimuth, view.elevation = angle, 0
            view.grab()
            origin = view._projection()[0]
            self.assertEqual(view._hit_test(origin), 0)
            self.assertEqual(view._hit_test(origin + QPointF(5, 0)), 1)

    def test_material_depth_crossing_inside_one_component(self):
        """Два материала одного блока пересекаются. Цвет не зависит от порядка рисования."""
        points = [QPointF(x, y) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        first, second = QPolygonF(points), QPolygonF(points)
        first.depths, second.depths = (-1, 1, 1, -1), (1, -1, -1, 1)
        faces = [(first, QColor("red")), (second, QColor("blue"))]
        for backend in (depth_buffer._accelerator, None):
            for order in (faces, faces[::-1]):
                for ratio in (1, 1.5, 2):
                    image = QImage(int(64*ratio), int(48*ratio), QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(ratio)
                    image.fill(0)
                    with patch.object(depth_buffer, "_accelerator", backend), QPainter(image) as painter:
                        painter.setRenderHint(QPainter.Antialiasing)
                        painter.translate(28, 22)
                        depth_buffer.draw_materials(painter, order, 16)
                    self.assertEqual(image.pixelColor(int(17*ratio), int(22*ratio)), QColor("blue"))
                    self.assertEqual(image.pixelColor(int(39*ratio), int(22*ratio)), QColor("red"))
                    self.assertEqual(image.pixelColor(1, 1).alpha(), 0)

    def test_all_mesh_reflections_match_local_axes(self):
        """При всех отражениях блока координаты, грани и фокус камеры согласованы"""
        def signature(mesh, signs):
            polygons = []
            for kind, indices in mesh.faces:
                points = [tuple(round(value * sign, 7) for value, sign in zip(mesh.vertices[i], signs))
                          for i in indices]
                if signs[0] * signs[1] * signs[2] < 0:
                    points.reverse()
                first = points.index(min(points))
                points = sorted(points) if kind == GLASS else points[first:] + points[:first]
                polygons.append((str(kind), points))
            return sorted(polygons)

        for name, original in BLOCK_MESHES.items():
            for mask in range(8):
                with self.subTest(name=name, mask=mask):
                    signs = tuple(-1 if mask & bit else 1 for bit in (1, 2, 4))
                    reflected = block_mesh(name, str(mask))
                    self.assertEqual(signature(original, signs), signature(reflected, (1, 1, 1)))
                    if original.preview:
                        self.assertEqual(signature(original.preview, signs),
                                         signature(reflected.preview, (1, 1, 1)))
                    if original.sort_center:
                        self.assertEqual(reflected.sort_center,
                                         tuple(a*b for a, b in zip(original.sort_center, signs)))

    def test_wheel_default_and_mirror_without_writing_matrix(self):
        """Колёса без заданной матрицы направлены в противоположные стороны по оси X"""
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
        """При правке второго колеса первое не меняется, лишняя матрица в XML не появляется"""
        data = (b'<vehicle><c d="wheel"><o wheel_size="1"/></c>'
                b'<c d="wheel_advanced_3" wheel_size="2"><o wheel_size="9" '
                b'stiffness_factor="0.123456789" damping_factor="0.25"/></c></vehicle>')
        path = self.show_scene(data)
        w, vis = self.w, self.w.visualization
        vis._pick(1)
        vis.mode_button.click()
        self.assertEqual([e.text() for e in vis.wheel_edits], ["2", "0.123456789", "0.25"])
        self.assertEqual(w.visCube.dimensions, (2.1875, 4.125, 4.125))
        w.visWheelSizeEdit.setText("2,5")
        self.assertEqual(w.visCube.dimensions, (2.28125, 4.6875, 4.6875))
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
        self.assertEqual(self.view.blocks[1].mesh.grid_size, (4.6875, 2.28125, 4.6875))

    def test_wheel_preview_matches_five_sizes_and_resets(self):
        """Пять размеров шины меняют ширину и диаметр без смещения центра и крепления"""
        data = WHEELS.replace(b'<o sc="1">', b'<o sc="1" wheel_size="1">')
        path = self.show_scene(data)
        vis, cube = self.w.visualization, self.w.visCube
        vis._pick(1)
        vis.mode_button.click()
        for size, pixels in (("1", 240), ("1.25", 262), ("1.5", 284), ("1.75", 307), ("2", 330)):
            with self.subTest(size=size):
                self.w.visWheelSizeEdit.setText(size)
                width, height, depth = cube.dimensions
                # Полная ширина вместе с опорой. Центр колеса расположен на 1,5 от её края.
                self.assertEqual(width, 1.5 + height / 6)
                self.assertEqual(height, depth)
                self.assertAlmostEqual(height * 80, pixels, delta=1.1)
                xml = data.replace(b'wheel_size="1"', f'wheel_size="{size}"'.encode())
                scene = _prepare_scene(ET.fromstring(xml))
                for block, center in zip(scene.blocks, (-5, 5)):
                    self.assertEqual(block.depth_position, (center, 0, -6))
                    for mesh in (block.mesh, block.mesh.preview):
                        bounds = mesh.bounds(block.matrix)
                        self.assertEqual(bounds[1:], ((-height/2, height/2), (-depth/2, depth/2)))
                        outer = 1 + height / 6
                        self.assertEqual(bounds[0], (-outer, 0.5) if center < 0 else (-0.5, outer))
                self.assertEqual(self.view.blocks[1].mesh.grid_size, (3, 2, 3))
        self.assertFalse(cube.mesh_reference.isEmpty())
        self.w.btnVisRestore.click()
        self.assertEqual(cube.dimensions, (2, 3, 3))
        self.assertIsNone(cube.mesh_reference)
        self.assertEqual(path.read_bytes(), data)

    def test_enlarged_tire_pick_and_invalid_size_fallback(self):
        """Выступающая часть шины доступна для выбора, а ошибка ввода возвращает штатный диаметр"""
        source = b'<vehicle><c d="wheel_advanced_3"><o wheel_size="%s"/></c></vehicle>'
        self.show_scene(source % b'1')
        view = self.view
        for size, hit in ((b'1', None), (b'2', 0), (b'NaN', None), (b'1e500', None), (b'-1', None)):
            with self.subTest(size=size):
                view.set_scene(_prepare_scene(ET.fromstring(source % size)))
                view.selected = 0
                view.azimuth, view.elevation = pi / 2, 0
                view.grab()
                origin, (_, dy, _), _, _, _ = view._projection()
                self.assertEqual(view._hit_test(origin + dy * 1.8), hit)

    def test_suspension_wheel_size_and_orientation(self):
        """На трёх моделях шины с подвеской имеют заданный диаметр и направлены наружу"""
        for name, size in (("arctic truck", 2.4), ("new truck", 3), ("Ripsaw EV3 F4 Trailer", 2)):
            with self.subTest(vehicle=name):
                scene = _prepare_scene(ET.parse(ROOT / "tests" / "vehicles" / f"{name}.xml").getroot())
                pair = {b.position[0]: b for b in scene.blocks if b.name == "wheel_advanced_3_sus"}
                for x in (-2, 2):
                    wheel = pair[x]
                    self.assertEqual(wheel.depth_position[0], x * 2)
                    self.assertAlmostEqual(wheel.mesh.grid_size[0], 3 + (size - 1) * 1.125)

    def test_implicit_pyramids_match_vehicle_symmetry(self):
        """Скосы без матрицы в AW101 и plane body учитывают отражение"""
        for name, kind, x, y, z, length in (
                ("Agusta Westland AW101", "03_pyramid", 3, 9, 19, 1),
                ("Agusta Westland AW101", "06_pyramid_2", 3, 11, 34, 2),
                ("plane body", "09_pyramid_4", 7, 9, -49, 4)):
            with self.subTest(vehicle=name, kind=kind):
                root = ET.parse(ROOT / "tests" / "vehicles" / f"{name}.xml").getroot()
                scene = _prepare_scene(root)
                for sign in (-1, 1):
                    block = next(b for b in scene.blocks if b.name == kind and b.position == (sign*x, y, z))
                    self.assertEqual(block.mesh.bounds(block.matrix)[1], (-0.5, length - 0.5))
                    tip = next(v for v in block.mesh.vertices if v[2] == 0.5 - length)
                    world = tuple(sum(a*b for a, b in zip(tip, axis)) for axis in zip(*block.matrix))
                    self.assertEqual(world, (-sign * 0.5, length - 0.5, 0.5))

    def test_inverse_pyramids_join_matching_triangles_with_implicit_rotation(self):
        """Стыки совпадают в мировых координатах на блоках без r, включая зеркальный борт AW101."""
        def surface(block, coordinate, limit):
            return {tuple(p + sum(a*b for a, b in zip(vertex, axis))
                          for p, axis in zip(block.position, zip(*block.matrix)))
                    for vertex in block.mesh.vertices if vertex[coordinate] == limit}

        for vehicle, inv, other, length, position, adjacent in (
            ("Agusta Westland AW101", "04_invpyramid", "03_pyramid", 1, (-3, 8, 19), (-3, 9, 19)),
            ("Agusta Westland AW101", "04_invpyramid", "03_pyramid", 1, (3, 8, 19), (3, 9, 19)),
            ("Agusta Westland AW101", "07_invpyramid_2", "06_pyramid_2", 2, (3, 11, 35), (3, 11, 34)),
            ("korable", "10_invpyramid_4", "09_pyramid_4", 4, (-5, 19, 13), (-5, 19, 12)),
        ):
            with self.subTest(vehicle=vehicle, position=position):
                root = ET.parse(ROOT / "tests" / "vehicles" / f"{vehicle}.xml").getroot()
                scene = _prepare_scene(root)
                a = next(b for b in scene.blocks if b.name == inv and b.position == position)
                b = next(b for b in scene.blocks if b.name == other and b.position == adjacent)
                self.assertEqual(a.mesh.bounds(a.matrix)[1], (-0.5, length-0.5))
                # Короткие блоки стыкуются торцами, длинные — продольными гранями.
                axis = 2 if length == 1 else 0
                points = surface(a, axis, -0.5)
                self.assertEqual(len(points), 2 * length + 1)
                self.assertEqual(points, surface(b, axis, 0.5))

    def test_wheel_fields_and_matrix_saved_together(self):
        """Матрица и параметры колеса в 3D сохраняются одной операцией с одной резервной копией"""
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
        """Камера останавливается при вводе текста и смене вкладки"""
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
        """Настройки выявляют повтор клавиш, а главная страница отображает сохранённые сочетания"""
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
