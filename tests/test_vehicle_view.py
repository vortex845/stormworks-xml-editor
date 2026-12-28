"""Просмотр транспорта и явное сохранение изменений из редактора 3D."""

from math import ceil, pi
from unittest.mock import patch
from xml.etree import ElementTree as ET

from common import WindowTestCase, app
from audit_render import check_signs, material_samples
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QBrush, QImage, QPainter, QPalette, QWheelEvent
from PySide6.QtTest import QTest

from rendering.block_geometry import (
    BLOCK_MESHES, GLASS, OUTER_RIM, SIGN_FACE, Material, block_mesh, inverse_pyramid, pyramid, wedge, window_frame,
)
from rendering.projection import IDENTITY
from rendering.scene import _prepare_scene

SAMPLE = b"""<vehicle data_version="3"><bodies>
<body unique_id="12"><components>
    <c><o sc="6"><vp z="-5"/></o></c>
    <c d="seat"><o r="0,0,-22,-1,0,0,0,1,0" bc="AABBCC">
        <vp x="2" y="3"/><logic_slots><slot><c d="nested"/></slot></logic_slots>
    </o></c>
</components></body>
<body unique_id="20"><components>
    <c d="window"><o/><vp x="-6"/></c>
</components></body></bodies></vehicle>"""

WEDGE = (b'<?xml version="1.0" encoding="UTF-8"?><vehicle data_version="3" bodies_id="2">'
         b'<authors/><bodies><body unique_id="2"><components>'
         b'<c d="02_wedge"><o r="-1,0,0,0,1,0,0,0,-1" sc="5"><vp y="1"/></o></c>'
         b'</components></body></bodies><logic_node_links/></vehicle>')

WINDOW = WEDGE.replace(b'02_wedge', b'window_1x1').replace(
    b'-1,0,0,0,1,0,0,0,-1" sc="5"', b'0,0,1,0,-1,0,1,0,0" sc="4"')

WHEEL = (b'<?xml version="1.0" encoding="UTF-8"?><vehicle data_version="3" bodies_id="668">'
         b'<authors/><bodies><body unique_id="668"><components>'
         b'<c d="wheel_advanced_3"><o r="0,0,-1,-1,0,0,0,1,0" sc="1"><vp x="-1"/>'
         b'<logic_slots><slot/><slot/><slot/></logic_slots></o></c>'
         b'</components></body></bodies><logic_node_links/></vehicle>')


class VehicleViewTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.vis = self.w.visualization
        self.view = self.vis.viewer
        self.w.show()
        app.processEvents()

    def test_edit_summary_is_permanent_and_follows_xml_order_across_tabs(self):
        """Счётчик в редакторе и в 3D следует порядку объектов в XML"""
        w = self.w
        summary = w.objectSummaryLabel
        self.assertEqual(summary.text(), "Объект 0 из 0")
        path = self.open_vehicle(SAMPLE)
        self.assertEqual(summary.text(), "Объект 0 из 3")
        self.select(w.objectList, "seat")
        self.assertEqual(summary.text(), "Объект 2 из 3")
        w.btnVis.click()
        self.wait_tasks()
        self.assertEqual(summary.text(), self.vis.summary.text())
        self.assertNotIn("ID", self.vis.summary.toolTip())
        w.btnEdit.click()
        w.current_lang = "en"
        w.apply_language()
        w.filter_objects("seat")
        self.assertEqual(summary.text(), "Object 2 of 3")
        w.filter_objects("")
        self.select(w.objectList, "window")
        self.assertEqual(summary.text(), "Object 3 of 3")
        self.assertNotIn("ID", summary.toolTip())
        path.write_bytes(SAMPLE.replace(b'<c d="window">', b'<c d="door"><o/></c><c d="window">'))
        w._sync_selected_file()
        self.wait_tasks()
        self.assertEqual(summary.text(), "Object 4 of 4")
        w.objectList.clearSelection()
        self.assertEqual(summary.text(), "Object 0 of 4")
        self.open_vehicle(b'<v><c d="seat"/></v>', name="other.xml", target="seat")
        self.assertEqual(summary.text(), "Object 1 of 1")
        w.clear_folder_selection()
        self.assertEqual(summary.text(), "Object 0 of 0")
        self.open_vehicle(b"<v/>", name="empty.xml")
        self.assertEqual(summary.text(), "Object 0 of 0")

    def test_components_and_manual_sliders_are_independent(self):
        """Ручная настройка куба не меняет модель транспорта"""
        w = self.w
        path = self.open_vehicle(SAMPLE, target="seat")
        w.matrixRow1Col1Edit.setText("9")
        w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        self.assertTrue(self.vis.file_mode)
        self.assertTrue(w.visSliderScroll.isHidden())
        self.assertTrue(w.btnVisSave.isHidden())
        self.assertEqual(len(self.view.blocks), 3)
        self.assertEqual(self.view.selected, 1)
        self.assertEqual(self.view.blocks[0].matrix, IDENTITY)
        self.assertEqual(self.view.blocks[0].position, (0, 0, -5))
        self.assertEqual(self.view.blocks[1].position, (2, 3, 0))
        self.assertEqual(self.view.blocks[1].matrix[0], (0, 0, -22))
        self.assertEqual(self.vis.cells[w.visSliderXZ].text(), "-22")
        self.assertEqual(self.view.blocks[2].body, "20")
        self.vis.isolate_button.click()
        self.assertTrue(self.view.isolated)
        QTest.keyClick(w, Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(self.vis.search.hasFocus())
        self.vis.search.setText("window")
        self.vis.objects.setCurrentIndex(self.vis.matches.index(0, 0))
        self.assertEqual(self.view.selected, 2)
        self.assertEqual(w.visCoordinateX.text(), "X  ·  -6")
        self.vis.mode_button.click()
        self.assertFalse(self.vis.file_mode)
        self.assertEqual(w.visAxisXY.text(), "Y→X")
        self.assertIn("Y → X", w.visSliderXY.accessibleName())
        self.vis.steps[w.visSliderXY][1].click()
        self.assertEqual(w.visCube.matrix[0], (1, 1, 0))
        self.vis.mode_button.click()
        self.assertEqual(self.vis.cells[w.visSliderXY].text(), "0")
        QTest.keyClick(w, Qt.Key_S, Qt.ControlModifier)
        self.assertEqual(self.matrix()[0], "9")
        self.assertEqual(w.objectList.currentItem().text(), "seat")
        self.assertEqual(w.current_data, SAMPLE)
        self.assertEqual(path.read_bytes(), SAMPLE)
        self.assertEqual(self.backups(), [])

    def test_first_frame_uses_final_viewport_size(self):
        """Первый кадр занимает всю область просмотра"""
        self.open_vehicle(SAMPLE)
        sizes = []
        draw = self.view._draw_model

        def record_size(*args, **kwargs):
            sizes.append(self.view.size())
            draw(*args, **kwargs)

        with patch.object(self.view, "_draw_model", record_size):
            self.w.btnEditVis.click()
            self.wait_tasks()
            app.processEvents()
            self.view.repaint()
        self.assertEqual(sizes, [self.view.size()])

    def test_frame_reused_for_repaints_selection_and_picking(self):
        """Выбор объекта использует уже отрисованный кадр"""
        self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        view.clear_frame_cache()
        with patch.object(view, "_draw_model", wraps=view._draw_model) as render:
            initial = view.grab().toImage()
            self.assertEqual(view.grab().toImage(), initial)
            self.assertEqual(render.call_count, 1)
            _, x, y, _ = next(point for point in view._projected if point[0] == 2)
            QTest.mouseClick(view, Qt.LeftButton, pos=QPoint(round(x), round(y)))
            self.assertEqual(view.selected, 2)
            selected = view.grab().toImage()
            self.assertNotEqual(selected, initial)
            self.vis._pick(1)
            self.assertEqual(view.grab().toImage(), initial)
            self.assertEqual(render.call_count, 1)
            self.vis.isolate_button.click()
            isolated = view.grab().toImage()
            self.vis._pick(2)
            self.assertNotEqual(view.grab().toImage(), isolated)
            self.assertEqual(render.call_count, 3)

    def test_frame_follows_camera_viewport_and_cache_cleanup(self):
        """Движение камеры обновляет кадр и область выбора"""
        path = self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        initial = view.grab().toImage()
        with patch.object(view, "_projection", wraps=view._projection) as project:
            def check_update():
                project.reset_mock()
                current = view.grab().toImage()
                self.assertEqual(view.grab().toImage(), current)
                project.assert_called_once()
                return current

            view.azimuth += 0.2
            check_update()
            view.elevation *= -1
            check_update()
            view.pan += QPointF(12, 8)
            check_update()
            view.zoom = 1.5
            check_update()
            view.reset_camera()
            self.assertEqual(check_update(), initial)
            view.resize(view.width() - 10, view.height() - 15)
            self.assertNotEqual(check_update().size(), initial.size())

        view.zoom = 2
        zoomed = view.grab().toImage()
        frame = view._frame
        self.w.clear_cache()
        self.assertEqual(view.grab().toImage(), zoomed)
        self.assertIsNot(view._frame, frame)
        self.assertEqual(view.zoom, 2)
        self.assertEqual(view.selected, 1)
        self.assertEqual(path.read_bytes(), SAMPLE)
        self.w.btnEdit.click()
        self.w.clear_cache()
        self.assertIsNone(view._frame)

    def test_zoom_limits_outlines_to_one_physical_pixel(self):
        """При увеличении модели толщина контура остаётся равной одному пикселю"""
        self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        self.vis.isolate_button.click()
        self.view.zoom = 4
        widths = []

        def record_pen(painter, block, faces, colors):
            widths.append(painter.pen().widthF())

        with patch.object(self.view, "_paint_block", side_effect=record_pen):
            for scale in (1.0, 1.5, 2.0):
                with patch.object(self.view, "devicePixelRatioF", return_value=scale):
                    widths.clear()
                    self.view.repaint()
                    self.assertTrue(widths)
                    self.assertAlmostEqual(max(widths) * scale, 1.0)
                    image = self.view._frame.image
                    self.assertEqual(image.devicePixelRatio(), scale)
                    self.assertEqual(image.width(), ceil(self.view.width() * scale))
                    self.assertEqual(image.height(), ceil(self.view.height() * scale))

    def test_camera_quality_returns_after_drag_pan_and_zoom(self):
        """После остановки камеры восстанавливается детализация"""
        self.open_vehicle(SAMPLE)
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        start = view.rect().center()
        end = start + QPoint(20, 10)
        styles = []

        def capture(painter, *args):
            styles.append((painter.testRenderHint(QPainter.Antialiasing), painter.pen().style()))

        def wheel():
            event = QWheelEvent(QPointF(start), QPointF(view.mapToGlobal(start)),
                                QPoint(), QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                                Qt.ScrollUpdate, False)
            app.sendEvent(view, event)

        # Маленькая модель тоже рисуется напрямую, но сохраняет детализацию.
        with patch.object(view, "_paint_block", capture):
            wheel()
            view.repaint()
            self.assertEqual(styles[-1], (True, Qt.SolidLine))
            self.assertIsNone(view._frame)
        view.reset_camera()
        with patch.object(view, "FAST_VIEW_THRESHOLD", 1), patch.object(view, "_paint_block", capture):
            QTest.mouseClick(view, Qt.LeftButton, pos=start)
            self.assertFalse(view._quality_timer.isActive())
            for button in (Qt.LeftButton, Qt.RightButton):
                QTest.mousePress(view, button, pos=start)
                QTest.mouseMove(view, end)
                QTest.mouseRelease(view, button, pos=end)
                self.assertTrue(view._quality_timer.isActive())
                view.repaint()
                self.assertEqual(styles[-1], (False, Qt.NoPen))
                self.assertIsNone(view._frame)
                view.reset_camera()
                self.assertFalse(view._quality_timer.isActive())
            wheel()
            self.assertTrue(view._quality_timer.isActive())
            QTest.qWait(view.QUALITY_DELAY_MS + 60)
            self.assertFalse(view._quality_timer.isActive())
            self.assertEqual(styles[-1], (True, Qt.SolidLine))
            self.assertIsNotNone(view._frame)
            wheel()
            self.w.btnEdit.click()
            self.assertFalse(view._quality_timer.isActive())

    def test_rotation_picking_and_live_reload(self):
        """После поворота камеры и обновления XML можно выбрать нужный объект"""
        path = self.open_vehicle(SAMPLE)
        self.w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        view = self.view
        start = view.rect().center()
        angle = view.azimuth
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        QTest.mouseMove(view, start + QPoint(40, 20))
        QTest.mouseRelease(view, Qt.LeftButton, pos=start + QPoint(40, 20))
        self.assertNotEqual(view.azimuth, angle)
        self.vis._pick(1)
        view.grab()
        _, x, y, _ = next(point for point in view._projected if point[0] == 2)
        QTest.mouseClick(view, Qt.LeftButton, pos=QPoint(round(x), round(y)))
        self.assertEqual(view.selected, 2)
        before = view.azimuth
        old_image = view.grab().toImage()
        changed = SAMPLE.replace(b'<o/>', b'<o r="1,0,0,0,2,0,0,0,1"/>')
        path.write_bytes(changed)
        for _ in range(100):
            if self.w.current_data == changed:
                break
            QTest.qWait(20)
        self.assertEqual(self.w.current_data, changed)
        self.assertFalse(self.w.loadingPanel.isVisible())
        self.wait_tasks()
        self.assertEqual(self.vis.cells[self.w.visSliderY].text(), "2")
        self.assertEqual(view.azimuth, before)
        self.assertNotEqual(view.grab().toImage(), old_image)
        self.assertEqual(self.backups(), [])
        self.w.clear_folder_selection()
        self.assertFalse(view.blocks)
        self.assertIsNone(view._frame)
        self.assertFalse(self.vis.file_mode)
        self.assertFalse(self.w.visSliderScroll.isHidden())

    def test_wedge_in_scene_isolation_and_editing(self):
        """Скошенный блок сохраняет форму во всех режимах просмотра"""
        path = self.open_vehicle(WEDGE, target="02_wedge")
        w, vis, view = self.w, self.vis, self.view
        w.btnVis.click()
        self.wait_tasks()
        self.assertEqual(view.center, (0, 1, 0))
        self.assertEqual(view.extent, (1, 1, 1))
        for isolated in (False, True):
            if isolated:
                vis.isolate_button.click()
            view.grab()
            faces = view._projected[0][3]
            self.assertEqual(sorted(poly.size() for poly, _, _ in faces), [3, 4])
            # При данной матрице скос поднимается к -Z, справа видна боковина.
            side = next(poly for poly, _, _ in faces if poly.size() == 3)
            self.assertGreater(min(p.x() for p in side), -view._projection()[3] / 4)
            self.assertAlmostEqual(min(side, key=lambda p: p.y()).x(), side.boundingRect().right())

        vis.mode_button.click()
        self.assertEqual(sorted(poly.size() for poly, _ in w.visCube.mesh_faces), [3, 4])
        self.assertIsNone(w.visCube.mesh_reference)
        w.visSliderZ.setValue(-3)
        self.assertEqual(w.visCube.dimensions, (1, 1, 3))
        self.assertFalse(w.visCube.mesh_reference.isEmpty())
        self.assertEqual(path.read_bytes(), WEDGE)
        w.btnVisSave.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), WEDGE.replace(b',0,-1"', b',0,-3"'))
        self.assertEqual(view.extent, (1, 1, 3))
        w.btnVisRestore.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), WEDGE)
        self.assertEqual(view.extent, (1, 1, 1))

    def test_wedge_and_cube_share_matrix_but_not_silhouette_or_picking(self):
        """Контур выбора различает куб и скошенный блок"""
        cube = b'<c><o r="-1,0,0,0,1,0,0,0,-1" sc="6"><vp y="1" z="2"/></o></c>'
        self.open_vehicle(WEDGE.replace(b'</components>', cube + b'</components>'))
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        self.vis._pick(1)
        view.azimuth, view.elevation = pi / 2, 0
        view.grab()
        projected = {i: (x, y, faces) for i, x, y, faces in view._projected}
        x, y, wedge_faces = projected[0]
        self.assertTrue(any(poly.size() == 3 for poly, _, _ in wedge_faces))
        self.assertTrue(all(poly.size() == 4 for poly, _, _ in projected[1][2]))
        delta = view._projection()[3] / 4
        QTest.mouseClick(view, Qt.LeftButton, pos=QPoint(round(x - delta), round(y - delta)))
        self.assertEqual(view.selected, 1)
        QTest.mouseClick(view, Qt.LeftButton, pos=QPoint(round(x + delta), round(y + delta)))
        self.assertEqual(view.selected, 0)

    def test_wedge_keeps_local_axes_when_rotated_reflected_and_flattened(self):
        """Поворот, отражение и сжатие скоса учитывают его локальные оси"""
        data = WEDGE.replace(b'-1,0,0,0,1,0,0,0,-1', b'0,0,1,0,1,0,1,0,0')
        path = self.open_vehicle(data)
        self.w.btnVis.click()
        self.wait_tasks()
        self.vis.isolate_button.click()
        self.view.azimuth, self.view.elevation = pi / 4, 26 * pi / 180
        self.view.grab()
        unit = self.view._projection()[3]
        expected = [poly for poly, _, _ in self.view._projected[0][3]]
        self.vis.mode_button.click()
        cube = self.w.visCube
        self.assertEqual(len(cube.mesh_faces), len(expected))
        for (actual, _), poly in zip(cube.mesh_faces, expected):
            self.assertEqual(actual.size(), poly.size())
            for p, q in zip(actual, poly):
                self.assertAlmostEqual(p.x() * unit, q.x())
                self.assertAlmostEqual(p.y() * unit, q.y())
        # При сжатии вдоль локальной X остаётся треугольник, а не прямоугольник.
        self.w.visSliderZ.setValue(0)
        self.assertEqual(cube.dimensions, (1, 1, 0))
        self.assertEqual([poly.size() for poly, _ in cube.mesh_faces], [3])
        self.w.btnVisRestore.click()
        self.assertEqual(path.read_bytes(), data)
        self.w.clear_folder_selection()
        self.assertIsNone(cube.mesh_faces)

    def test_long_wedges_keep_anchor_in_high_cell(self):
        """Длинный скос привязан к ячейке у высокого торца"""
        for name, length in (("05_wedge_2", 2), ("08_wedge_4", 4)):
            with self.subTest(name=name):
                data = WEDGE.replace(b"02_wedge", name.encode()).replace(
                    b'sc="5"', f'sc="{4 * length + 1}"'.encode())
                path = self.open_vehicle(data, name=name + ".xml", target=name)
                w, vis, view = self.w, self.vis, self.view
                w.btnVis.click()
                self.wait_tasks()
                block = view.blocks[0]
                self.assertEqual(block.position, (0, 1, 0))
                self.assertEqual(block.mesh.bounds(block.matrix)[2], (-0.5, length - 0.5))
                self.assertEqual(len(block.mesh.faces), 4 * length + 1)
                self.assertEqual(view.center, (0, 1, (length - 1) / 2))
                self.assertEqual(view.extent, (1, 1, length))
                # Сечения вдоль скоса идут через одну ячейку, без внутренних стенок.
                for i in range(length + 1):
                    z = 0.5 - i
                    self.assertEqual(max(v[1] for v in block.mesh.vertices if v[2] == z),
                                     0.5 - i / length)
                vis.isolate_button.click()
                self.assertEqual(view._view_bounds(), (view.center, view.extent))
                view.grab()
                _, x, y, faces = view._projected[0]
                self.assertEqual(len(faces), 2 * length)
                self.assertGreater(x, view._scene_center().x())
                for poly, _, _ in faces:
                    self.assertTrue(view.rect().contains(poly.translated(x, y).boundingRect().toAlignedRect()))
                vis.mode_button.click()
                self.assertEqual(w.visCube.dimensions, (1, 1, length))
                w.visSliderZ.setValue(-2)
                self.assertEqual(w.visCube.dimensions, (1, 1, 2 * length))
                self.assertEqual(path.read_bytes(), data)
                w.btnVisSave.click()
                self.wait_tasks()
                self.assertEqual(path.read_bytes(), data.replace(b',0,-1"', b',0,-2"'))
                self.assertEqual(view.blocks[0].position, (0, 1, 0))
                self.assertEqual(view.center, (0, 1, length - 1))
                w.btnEdit.click()
                w.clear_folder_selection()

    def test_pyramids_in_vehicle_isolation_and_editor(self):
        """Треугольники из игровых XML, границы по ячейкам и выбор только внутри скоса"""
        for name, length, matrix in (("03_pyramid", 1, "0,0,-1,0,1,0,1,0,0"),
                                     ("06_pyramid_2", 2, "0,-1,0,-1,0,0,0,0,-1"),
                                     ("09_pyramid_4", 4, "0,-1,0,-1,0,0,0,0,-1")):
            with self.subTest(name=name):
                data = WEDGE.replace(b"02_wedge", name.encode()).replace(
                    b'-1,0,0,0,1,0,0,0,-1" sc="5"', f'{matrix}" sc="{3*length+1}"'.encode())
                path = self.open_vehicle(data, name=name + ".xml", target=name)
                self.w.btnVis.click()
                self.wait_tasks()
                view = self.view
                self.assertEqual(view.blocks[0].position, (0, 1, 0))
                self.assertEqual(view.center, (0, 1, (length-1)/2))
                self.assertEqual(view.extent, (1, 1, length))
                for isolated in (False, True):
                    if isolated:
                        self.vis.isolate_button.click()
                    view.azimuth, view.elevation = pi / 2, 0
                    view.grab()
                    origin, (_, dy, dz), _, _, _ = view._projection()
                    column = origin + dy + dz * (0.65 * length - 0.5)
                    self.assertEqual(view._hit_test(column - dy * 0.36), 0)
                    self.assertIsNone(view._hit_test(column + dy * 0.27))
                self.vis.mode_button.click()
                cube = self.w.visCube
                self.assertEqual(cube.dimensions, (1, 1, length))
                self.assertEqual(len(cube.mesh_faces), length)
                self.w.visSliderZ.setValue(-2)
                self.assertEqual(cube.dimensions, (1, 1, 2 * length))
                self.assertFalse(cube.mesh_reference.isEmpty())
                self.w.btnVisRestore.click()
                self.assertEqual(path.read_bytes(), data)
                self.w.btnEdit.click()
                self.w.clear_folder_selection()

    def test_pipe_ports_in_vehicle_isolation_and_editor(self):
        """Патрубки в игровых матрицах, свободные углы и тот же контур в редакторе."""
        for name, matrix, z, ports in (
            ("trans_straight", "0,0,-1,0,1,0,1,0,0", 1, {(0, -1), (0, 1)}),
            ("trans_angle", "0,1,0,0,0,-1,-1,0,0", 2, {(0, -1), (-1, 0)}),
            ("trans_t", "0,1,0,0,0,1,1,0,0", 2, {(0, -1), (0, 1), (-1, 0)}),
        ):
            with self.subTest(name=name):
                data = (f'<vehicle data_version="3" bodies_id="4"><authors/><bodies><body unique_id="4">'
                        f'<components><c d="{name}"><o r="{matrix}" sc="{len(ports)}"><vp z="{z}"/>'
                        '</o></c></components></body></bodies><logic_node_links/></vehicle>').encode()
                path = self.open_vehicle(data, name=name + ".xml", target=name)
                self.w.btnVis.click()
                self.wait_tasks()
                view = self.view
                mesh = view.blocks[0].mesh
                self.assertEqual(sum(m == Material.PIPE_OPENING for m, _ in mesh.faces), len(ports))
                edges = [(a, b) for _, face in mesh.faces for a, b in zip(face, face[1:] + face[:1])]
                self.assertCountEqual(edges, [(b, a) for a, b in edges])
                for isolated in (False, True):
                    if isolated:
                        self.vis.isolate_button.click()
                    view.azimuth, view.elevation = pi / 2, 0
                    view.grab()
                    origin, (_, dy, dz), _, _, _ = view._projection()
                    center = origin + dz * z
                    for y, d in ((0, -1), (0, 1), (-1, 0), (1, 0), (1, 1), (-1, -1)):
                        pt = center + dy * (y * 0.45) + dz * (d * 0.45)
                        self.assertEqual(view._hit_test(pt), 0 if (y, d) in ports else None)
                self.vis.mode_button.click()
                self.assertTrue(self.w.visCube.mesh_faces)
                self.w.visCube.grab()
                self.assertEqual(path.read_bytes(), data)
                self.w.btnEdit.click()
                self.w.clear_folder_selection()

    def test_pyramid_sections_and_mirrors(self):
        """У всех восьми отражений пирамиды замкнутый контур и один острый конец"""
        with self.assertRaises(ValueError):
            pyramid(0)
        for length, name in ((1, "03_pyramid"), (2, "06_pyramid_2"), (4, "09_pyramid_4")):
            for mask in range(8):
                with self.subTest(name=name, mask=mask):
                    mesh = block_mesh(name, str(mask))
                    sx, sy, sz = (-1 if mask & bit else 1 for bit in (1, 2, 4))
                    self.assertEqual(len(mesh.faces), 3 * length + 1)
                    self.assertEqual(len(mesh.vertices), 3 * length + 1)
                    for i in range(length + 1):
                        section = {(x*sx, y*sy) for x, y, z in mesh.vertices if z*sz == 0.5-length+i}
                        self.assertEqual(section, {(0.5, -0.5), (0.5-i/length, -0.5),
                                                   (0.5, -0.5+i/length)})
                    edges = [(ids[i-1], v) for _, ids in mesh.faces for i, v in enumerate(ids)]
                    self.assertCountEqual(edges, [(b, a) for a, b in edges])

    def test_stock_cube_paint_and_weight_marks(self):
        """Белый цвет без bc, явная окраска и шесть меток в плоскостях граней."""
        scene = _prepare_scene(ET.fromstring(
            '<vehicle><c><o sc="6"/></c><c d="01_block"><o/></c><c d="block"/>'
            '<c d="01_block_weight"><o r="1,0,0,0,1,0,0,0,1" sc="6"><vp y="1"/></o></c>'
            '<c d="door_panel_straight"><o/></c><c><o bc="0034FA"/></c>'
            '<c d="01_block"><o bc="141414FF"/></c><c d="01_block_weight"><o bc="455566"/></c>'
            '<c d="door_panel_straight"><o bc="ABCDEF"/></c></vehicle>'))
        self.assertEqual([b.color for b in scene.blocks],
                         ["#FFFFFF"] * 5 + ["#0034FA", "#141414", "#455566", "#ABCDEF"])
        self.assertEqual(scene.blocks[4].matrix, ((0, 0, 1), (-1, 0, 0), (0, -1, 0)))
        block = scene.blocks[3]
        self.assertEqual(block.position, (0, 1, 0))
        self.assertEqual(block.matrix, IDENTITY)
        mesh = block.mesh
        centers = []
        for material, indices in mesh.faces:
            if material == Material.WEIGHT_MARK:
                self.assertEqual(len(indices), 4)
                coords = zip(*(mesh.vertices[i] for i in indices))
                centers.append(tuple(sum(values) / 4 for values in coords))
        self.assertCountEqual(centers, [(x, 0, 0) for x in (-0.5, 0.5)] +
                              [(0, y, 0) for y in (-0.5, 0.5)] + [(0, 0, z) for z in (-0.5, 0.5)])
        for shape in (mesh, scene.blocks[4].mesh):
            self.assertEqual(shape.bounds(IDENTITY), ((-0.5, 0.5),) * 3)
            edges = [(ids[i-1], v) for _, ids in shape.faces for i, v in enumerate(ids)]
            self.assertCountEqual(edges, [(b, a) for a, b in edges])

    def test_door_panel_step_selection_and_preview(self):
        """Вырез пропускает щелчки. Предпросмотр растяжения панели не меняет файл."""
        data = (b'<vehicle data_version="3"><bodies><body unique_id="4"><components>'
                b'<c d="door_panel_straight"><o r="1,0,0,0,-1,0,0,0,-1" sc="6">'
                b'<vp y="2"/><logic_slots><slot/><slot/></logic_slots></o></c>'
                b'<c><o sc="6"><vp x="1" y="2"/></o></c></components></body></bodies></vehicle>')
        path = self.open_vehicle(data, target="door_panel_straight")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        view.renderer = "cpu"
        for isolated in (False, True):
            if isolated:
                self.vis.isolate_button.click()
            view.azimuth, view.elevation = pi / 2, 0
            view.grab()
            origin, (_, dy, dz), _, _, _ = view._projection()
            self.assertEqual(view._hit_test(origin + dy * 2.375 + dz * 0.25), None if isolated else 1)
            self.assertEqual(view._hit_test(origin + dy * 2.375 - dz * 0.25), 0)
            self.assertEqual(view._hit_test(origin + dy * 2.125 + dz * 0.25), 0)
        self.vis.mode_button.click()
        cube = self.w.visCube
        self.assertTrue(cube.mesh_faces)
        self.w.visSliderZ.setValue(-2)
        self.assertEqual(cube.dimensions, (1, 1, 2))
        self.assertFalse(cube.mesh_reference.isEmpty())
        cube.grab()
        self.w.btnVisRestore.click()
        self.assertEqual(path.read_bytes(), data)

    def test_sign_cells_and_selection_in_all_reflections(self):
        """Два разных знака, 81 ячейка у каждого, все восемь отражений и выбор на ходу."""
        check_signs(None)

    def test_sign_image_cache_and_legacy_colors(self):
        """Цвета gc разной длины, независимость от gca и безопасный пропуск повреждённых данных."""
        cells = ["x", "", "F0F0F", "59FF", "103", "112233FF"] + ["141414"] * 75
        raw = ",".join(cells)
        components = "".join(f'<c d="{name}"><o gc="{data}" gca="FF0000" bc="ABCD01"/></c>'
                             for name, data in (("sign_na", raw), ("sign", raw), ("sign_na", "123"),
                                                ("sign_na", raw.replace("103", "xyz")), ("other", raw)))
        scene = _prepare_scene(ET.fromstring(f"<vehicle>{components}</vehicle>"), gpu=True)
        a, b, c, d, e = scene.blocks
        self.assertIs(a.sign_image, b.sign_image)
        self.assertIs(a.mesh, b.mesh)
        self.assertEqual(a.matrix[1], (-1, 0, 0))
        self.assertEqual(scene.sign_bytes, 9 * 9 * 4)
        self.assertEqual(scene.gpu.atlas.size(), a.sign_image.size())
        self.assertEqual([a.sign_image.pixelColor(i, 0).name() for i in range(6)],
                         ["#ffffff", "#000000", "#0f0f0f", "#0059ff", "#000103", "#112233"])
        self.assertTrue(all(block.sign_image is None for block in (c, d, e)))

    def test_legacy_sign_numbered_cells(self):
        """Порядок cc0 … cc80 задан индексами, дополнительные ca не подменяют основной рисунок."""
        cells = "".join(f'<cc{i} r="{i}" g="2" b="255" a="255"/><ca{i} r="0" g="0" b="0"/>'
                        for i in reversed(range(81)))
        xml = f'<vehicle data_version="2"><c d="sign_na"><o>{cells}</o></c></vehicle>'
        image = _prepare_scene(ET.fromstring(xml)).blocks[0].sign_image
        for i in range(81):
            self.assertEqual(image.pixelColor(i%9, i//9).getRgb(), (i, 2, 255, 255))
        malformed = xml.replace('r="17"', 'r="300"')
        self.assertIsNone(_prepare_scene(ET.fromstring(malformed)).blocks[0].sign_image)

    def test_sign_grid_in_isolation_and_editor(self):
        """Шахматный знак из игры, рисунок только на +Y, сохранность XML при растяжении."""
        raw = ",".join("141414" if i % 2 else "x" for i in range(81))
        xml = (f'<vehicle><c d="sign_na"><o r="1,0,0,0,1,0,0,0,1" sc="6" gc="{raw}">'
               '<vp y="1"/><logic_slots><slot/></logic_slots></o></c></vehicle>').encode()
        path = self.open_vehicle(xml, target="sign_na")
        self.w.btnVis.click()
        self.wait_tasks()
        v = self.view
        self.vis.isolate_button.click()
        self.assertEqual(len(v.blocks[0].mesh.faces), 6)
        for angle in (-pi/4, pi/4):
            v.azimuth, v.elevation = pi/4, angle
            v.grab()
            self.assertEqual(sum(kind == SIGN_FACE for _, _, kind in v._projected[0][3]), int(angle > 0))
        origin, (dx, dy, _), *_ = v._projection()
        image = v._frame.image.toImage()
        for x, color in ((0, "#ffffff"), (1, "#141414")):
            p = origin + dy*1.5 + dx*(x/9)
            self.assertEqual(image.pixelColor((p * v.devicePixelRatioF()).toPoint()).name(), color)
        self.vis.mode_button.click()
        cube = self.w.visCube
        for scale in (1, -2):
            self.w.visSliderX.setValue(scale)
            cube.grab()
            textures = [color for _, color in cube.mesh_faces if isinstance(color, QImage)]
            self.assertEqual(textures, [v.blocks[0].sign_image])
            self.assertEqual(cube.dimensions, (abs(scale), 1, 1))
        self.w.btnVisRestore.click()
        self.assertEqual(path.read_bytes(), xml)

    def test_inverse_pyramid_sections_and_game_rotations(self):
        """Выпуклый блок со срезанным углом, привязкой к полному торцу и без перегородок."""
        with self.assertRaises(ValueError):
            inverse_pyramid(0)
        for name, length, rotation, count in (
            ("04_invpyramid", 1, "0,0,-1,0,1,0,1,0,0", 7),
            ("07_invpyramid_2", 2, "0,-1,0,-1,0,0,0,0,-1", 12),
            ("10_invpyramid_4", 4, "0,-1,0,-1,0,0,0,0,-1", 22),
        ):
            with self.subTest(name=name):
                xml = (f'<vehicle><c d="{name}"><o r="{rotation}" sc="{count}">'
                       '<vp y="1"/></o></c></vehicle>').encode()
                path = self.open_vehicle(xml, name=name+".xml", target=name)
                self.w.btnVis.click()
                self.wait_tasks()
                view = self.view
                mesh = view.blocks[0].mesh
                self.assertEqual(len(mesh.faces), count)
                self.assertEqual(view.extent, (1, 1, length))
                self.assertEqual(view.center, (0, 1, (length-1)/2))
                edges = [(ids[i-1], v) for _, ids in mesh.faces for i, v in enumerate(ids)]
                self.assertCountEqual(edges, [(b, a) for a, b in edges])
                for i in range(length+1):
                    section = {(x, y) for x, y, z in mesh.vertices if z == 0.5-length+i}
                    self.assertEqual(section, {(0.5, -0.5), (0.5, 0.5), (-0.5, -0.5),
                                               (0.5-i/length, 0.5), (-0.5, -0.5+i/length)})
                for isolated in (False, True):
                    if isolated:
                        self.vis.isolate_button.click()
                    view.azimuth, view.elevation = pi / 4, pi / 6
                    view.grab()
                    faces = view._projected[0][3]
                    self.assertEqual(sum(poly.size() >= 3 for poly, _, _ in faces), 3 * length + 1)
                self.vis.mode_button.click()
                self.assertEqual(self.w.visCube.dimensions, (1, 1, length))
                self.w.visSliderZ.setValue(-2)
                self.assertEqual(self.w.visCube.dimensions, (1, 1, 2*length))
                self.w.btnVisRestore.click()
                self.assertEqual(path.read_bytes(), xml)
                self.w.btnEdit.click()
                self.w.clear_folder_selection()

    def test_seat_controls_open_spaces_and_paint(self):
        """Сиденья с разными органами управления, окраской и свободными участками ячейки."""
        for name, depth, sc in (("seat_compact", 3, 7), ("seat_racing", 4, 14)):
            with self.subTest(name=name):
                xml = (f'<vehicle><c d="{name}"><o r="1,0,0,0,1,0,0,0,1" sc="{sc}" bc="C02020">'
                       '<vp y="1"/><logic_slots><slot/></logic_slots><trim_x_display text="0"/>'
                       '</o></c></vehicle>').encode()
                path = self.open_vehicle(xml, name=name+".xml", target=name)
                self.w.btnVis.click()
                self.wait_tasks()
                view = self.view
                self.assertEqual(view.extent, (3, 5, depth))
                self.assertEqual(view.center, (0, 3, (depth-3)/2))
                mesh = view.blocks[0].mesh
                self.assertLess(len(mesh.preview.faces), len(mesh.faces))
                self.assertEqual(mesh.bounds(IDENTITY), mesh.preview.bounds(IDENTITY))
                for isolated in (False, True):
                    if isolated:
                        self.vis.isolate_button.click()
                    view.azimuth, view.elevation = pi / 2, 0
                    view.grab()
                    origin, (_, dy, dz), _, _, _ = view._projection()
                    self.assertIsNone(view._hit_test(origin + dy*4.8 + dz))
                    self.assertEqual(view._hit_test(origin + dy*1.5 + dz*2), 0 if depth == 4 else None)
                    if depth == 3:
                        self.assertEqual(view._hit_test(origin + dy*2.5 + dz*1.16), 0)
                    headrest = origin + dy*5 - dz*1.19
                    self.assertEqual(view._hit_test(headrest), 0)
                    pixel = (headrest * view.devicePixelRatioF()).toPoint()
                    color = view._frame.image.toImage().pixelColor(pixel)
                    self.assertGreater(color.red(), 3 * color.green())
                self.vis.mode_button.click()
                self.assertEqual(self.w.visCube.dimensions, (3, 5, depth))
                self.w.visSliderX.setValue(-2)
                self.w.visCube.grab()
                self.assertEqual(self.w.visCube.dimensions, (6, 5, depth))
                self.w.btnVisRestore.click()
                self.assertEqual(path.read_bytes(), xml)
                self.w.btnEdit.click()
                self.w.clear_folder_selection()

    def test_rotated_long_wedge_tip_remains_pickable_with_anchor_offscreen(self):
        """Кончик скоса можно выбрать, даже когда его опорная ячейка за экраном"""
        data = WEDGE.replace(b"02_wedge", b"08_wedge_4").replace(b'sc="5"', b'sc="17"')
        data = data.replace(b"-1,0,0,0,1,0,0,0,-1", b"0,0,1,0,1,0,-1,0,0")
        data = data.replace(b"</components>", b'<c><o><vp y="2"/></o></c></components>')
        self.open_vehicle(data)
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        self.vis._pick(1)
        view.azimuth = view.elevation = 0
        view.zoom = 3
        origin, (dx, dy, _), _, _, _ = view._projection()
        tip = origin + dx * 2.8 + dy * 0.6
        view.pan = view._scene_center() - tip
        view.grab()
        _, x, _, _ = next(p for p in view._projected if p[0] == 0)
        self.assertGreater(x, view.width())
        QTest.mouseClick(view, Qt.LeftButton, pos=view._scene_center().toPoint())
        self.assertEqual(view.selected, 0)

    def test_glass_selects_window_instead_of_block_behind_it(self):
        """Щелчок по стеклу выбирает окно перед блоком"""
        data = WINDOW.replace(b"</components>", b'<c><o><vp y="1" z="-1"/></o></c></components>')
        path = self.open_vehicle(data, target="window_1x1")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        view.azimuth = view.elevation = 0
        view.grab()
        unit = view._projection()[3]
        center = view._scene_center()
        self.vis._pick(1)
        QTest.mouseClick(view, Qt.LeftButton, pos=center.toPoint())
        self.assertEqual(view.selected, 0)
        self.vis._pick(1)
        QTest.mouseClick(view, Qt.LeftButton, pos=(center + QPointF(0.47 * unit, 0)).toPoint())
        self.assertEqual(view.selected, 0)
        # При повороте на 180° блок оказывается перед стеклом.
        view.azimuth = pi
        view.grab()
        QTest.mouseClick(view, Qt.LeftButton, pos=center.toPoint())
        self.assertEqual(view.selected, 1)
        self.assertEqual(path.read_bytes(), data)

    def test_glass_is_translucent_on_both_sides_and_in_editor(self):
        """Через стекло видно объекты с обеих сторон окна"""
        path = self.open_vehicle(WINDOW, target="window_1x1")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        hits = []
        view.picked.connect(hits.append)
        for angle in (0, pi):
            view.azimuth, view.elevation = angle, 0
            view.grab()
            panes = [poly for poly, _, axis in view._projected[0][3] if axis == GLASS]
            self.assertEqual(len(panes), 1)
            self.assertTrue(panes[0].containsPoint(QPointF(), Qt.OddEvenFill))
            hits.clear()
            QTest.mouseClick(view, Qt.LeftButton, pos=view._scene_center().toPoint())
            self.assertEqual(hits, [0])
            self.vis.isolate_button.click()
            view.azimuth, view.elevation = angle, 0
            view.grab()
            center = (view._scene_center() * view.devicePixelRatioF()).toPoint()
            alpha = view._frame.image.toImage().pixelColor(center).alpha()
            self.assertGreater(alpha, 0)
            self.assertLess(alpha, 255)
            self.vis.isolate_button.click()
        self.vis.mode_button.click()
        self.assertEqual(self.w.visCube.dimensions, (1, 1, 1))
        for depth in (1, 0, -1):
            self.w.visSliderZ.setValue(depth)
            cube = self.w.visCube
            # У этого окна локальная X направлена по мировой Z.
            center = cube.edges[2] * -0.38
            self.assertTrue(any(isinstance(brush, QBrush) and poly.containsPoint(center, Qt.OddEvenFill)
                                for poly, brush in cube.mesh_faces))
        self.w.btnVisRestore.click()
        self.assertEqual(path.read_bytes(), WINDOW)

    def test_firetruck_windshield_is_on_the_outside_of_the_cab(self):
        """Кромка лобового стекла пожарной машины направлена наружу"""
        # Матрица лобового окна из firetruck.xml и плоская деталь за стеклом.
        data = (b'<vehicle><bodies><body unique_id="616"><components>'
                b'<c d="window_1x1"><o r="0,0,-2,0,-3,1,-11,0,0" bc="555555" '
                b'sc="4,D5393E,D5393E,D5393E,D5393E"><vp y="-6" z="3"/></o></c>'
                b'<c><o r="1,0,0,0,1,0,0,0,0"><vp y="-6" z="3"/></o></c>'
                b'</components></body></bodies></vehicle>')
        path = self.open_vehicle(data, target="window_1x1")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        block = view.blocks[0]
        self.assertEqual(block.position, (0, -6, 3))
        self.assertEqual(block.depth_position, (0, -6, 3.76))
        self.assertEqual((block.color, block.rim_color), ("#555555", "#D5393E"))
        view.azimuth, view.elevation = pi / 4, 0
        view.grab()
        faces = next(faces for i, _, _, faces in view._projected if i == 0)
        pane, = (poly for poly, _, axis in faces if axis == GLASS)
        dz = view._projection()[1][2]
        self.assertAlmostEqual(pane.boundingRect().center().x(), 0.76 * dz.x(), places=4)
        self.assertEqual(sum(axis == OUTER_RIM for _, _, axis in faces), 4)

        # Вид сбоку. Верхний край совпадает с крышей (Z=3,5), нижний с капотом (Z=4,5).
        view.azimuth = pi / 2
        view.grab()
        _, x, y, faces = next(item for item in view._projected if item[0] == 0)
        unit = view._projection()[3]
        for height, z in ((1.5, 3.5), (-1.5, 4.5)):
            outer_z = max(3 - p.x() / unit for poly, _, _ in faces for p in poly
                          if abs(p.y() / unit + height) < 1e-5)
            self.assertAlmostEqual(outer_z, z)

        for angle, expected in ((0, 0), (pi, 1)):
            self.vis._pick(1 - expected)
            view.azimuth = angle
            view.grab()
            QTest.mouseClick(view, Qt.LeftButton, pos=view._scene_center().toPoint())
            self.assertEqual(view.selected, expected)
        self.assertEqual(path.read_bytes(), data)

    def test_window_stretch_above_reference_cube(self):
        """Третье число r растягивает раму и смещает стекло от центра ячейки"""
        data = WINDOW.replace(b'<components>', b'<components><c><o r="1,0,0,0,1,0,0,0,1" sc="6"/></c>')
        path = self.open_vehicle(data, target="window_1x1")
        self.w.btnEditVis.click()
        self.wait_tasks()
        self.vis.mode_button.click()
        cube = self.w.visCube
        for size in range(1, 6):
            with self.subTest(size=size):
                self.w.visSliderZ.setValue(size)
                self.assertEqual(self.vis._edited[2], str(size))
                self.assertEqual(cube.dimensions, (1, 1, size))
                self.assertEqual(cube.cell_guide is not None, size > 1)
                self.assertAlmostEqual(cube.shadow_size[1], 0.24 * size)
                self.assertAlmostEqual((cube.shadow_offset + cube.edges[2] * 0.38).manhattanLength(), 0)
        self.w.btnVisRestore.click()
        self.vis.mode_button.click()
        view = self.view
        for size in range(1, 6):
            with self.subTest(size=size):
                root = ET.fromstring(data)
                root.find('.//c[@d="window_1x1"]/o').set("r", f"0,0,{size},0,-1,0,1,0,0")
                view.set_scene(_prepare_scene(root))
                view.selected = 1
                view.azimuth, view.elevation = pi / 2, 0
                view.grab()
                self.assertEqual(view.extent, (1, 2, size))
                window = view.blocks[1]
                self.assertAlmostEqual(window.depth_position[2], -0.38 * size)
                origin, (_, dy, dz), _, _, _ = view._projection()
                vp = origin + dy
                self.assertIsNone(view._hit_test(vp))
                self.assertEqual(view._hit_test(vp - dz * (0.38 * size)), 1)
                self.assertEqual(view._hit_test(origin), 0)
                faces = next(f for i, _, _, f in view._projected if i == 1)
                depths = [p.x() / dz.x() for poly, _, _ in faces for p in poly]
                self.assertAlmostEqual(min(depths), -0.50 * size, places=5)
                self.assertAlmostEqual(max(depths), -0.26 * size, places=5)
        self.assertEqual(path.read_bytes(), data)

    def test_geometry_factories_accept_new_sizes(self):
        """Генераторы скосов и окон принимают новые размеры и отклоняют недопустимые"""
        self.assertEqual(wedge(6).bounds(IDENTITY)[2], (-5.5, 0.5))
        self.assertEqual(window_frame(3, 2).grid_size, (1, 2, 3))
        self.assertEqual(BLOCK_MESHES["window_1x1"].grid_size, (1, 1, 1))
        with self.assertRaises(ValueError):
            wedge(0)
        with self.assertRaises(ValueError):
            window_frame(rim=0.5)

    def test_editing_return_label_matches_view(self):
        """Кнопка возврата из редактирования указывает на транспорт или отдельный объект"""
        self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        button = self.vis.mode_button
        for isolated, label, tip in ((False, "vis_file", "tip_vis_file"),
                                     (True, "vis_object", "tip_vis_isolate")):
            if isolated:
                self.vis.isolate_button.click()
            button.click()
            self.assertEqual(button.text(), self.texts[label])
            self.assertEqual(button.toolTip(), self.texts[tip])
            button.click()
            self.assertTrue(self.vis.file_mode)
            self.assertEqual(self.view.isolated, isolated)
            self.assertEqual(button.text(), self.texts["vis_manual"])

    def test_world_axis_sliders_and_restore_from_both_tabs(self):
        """Ползунки работают по мировым осям, отмена синхронизирует обе вкладки"""
        # monitor_hud_1 из firetruck.xml, без остальных 2077 блоков.
        original = (b'<vehicle><c d="monitor_hud_1"><o r="0,0,14,-3,0,0,0,-1,0">'
                    b'<vp x="4" y="-12" z="-22"/></o></c></vehicle>')
        path = self.open_vehicle(original, target="monitor_hud_1")
        w, vis, view = self.w, self.vis, self.view
        w.btnEditVis.click()
        self.wait_tasks()
        self.assertEqual(view.extent, (3, 1, 14))
        self.assertLess(view._projection()[1][0].x(), 0)
        vis.isolate_button.click()
        for restore_in_edit in (False, True):
            vis.mode_button.click()
            self.assertEqual(vis.mode_button.text(), self.texts["vis_object"])
            self.assertEqual(w.visCube.dimensions, (3, 1, 14))
            self.assertEqual([s.value() for s in vis.sliders[:3]], [-3, -1, 14])
            self.assertEqual(len(set(vis.cells.values())), 9)
            self.assertIs(vis.cells[w.visSliderZ], w.visMatrixR1C3)
            w.visSliderX.setValue(0)
            w.visSliderX.setValue(-5)
            w.visSliderY.setValue(-2)
            w.visSliderZ.setValue(9)
            self.assertEqual(w.visCube.dimensions, (5, 2, 9))
            self.assertEqual(w.visMatrixR2C1.text(), "-5")
            self.assertEqual(w.visMatrixR3C2.text(), "-2")
            self.assertTrue(w.btnVisSave.isEnabled())
            self.assertEqual(w.btnVisSave.palette().color(QPalette.Button).name(), "#49d07f")
            self.assertEqual(w.btnVisRestore.palette().color(QPalette.Button).name(), "#e1d7c7")
            w.btnVisRestore.click()
            self.assertEqual(w.visCube.dimensions, (3, 1, 14))
            self.assertFalse(w.btnVisSave.isEnabled())
            self.assertEqual(self.backups(), [])
            self.assertEqual(path.read_bytes(), original)

            w.visSliderZ.setValue(9)
            w.btnVisSave.click()
            self.wait_tasks()
            self.assertEqual(path.read_bytes(), original.replace(b",14,", b",9,"))
            self.assertEqual((self.folder / "ship.xml.bak1").read_bytes(), original)
            self.assertEqual(self.matrix()[2], "9")
            self.assertEqual(view.extent, (3, 1, 9))
            if restore_in_edit:
                w.btnEdit.click()
                w.btnRestoreBackup.click()
                self.wait_tasks()
                w.btnVis.click()
            else:
                self.assertTrue(w.btnVisRestore.isVisible())
                w.btnVisRestore.click()
            self.wait_tasks()
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(w.current_data, original)
            self.assertEqual(self.matrix()[2], "14")
            self.assertEqual(view.extent, (3, 1, 14))
            self.assertTrue(view.isolated)
            self.assertEqual(self.backups(), [])

    def test_isolated_component_uses_full_height_without_arrow_or_circle(self):
        """Отдельный объект расположен в центре кадра без стрелки направления"""
        path = self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        self.assertFalse(view._projection()[-1].isEmpty())
        self.vis.isolate_button.click()
        self.assertEqual(view._scene_center(), QPointF(view.width() / 2, view.height() / 2))
        with patch.object(view, "_draw_forward", wraps=view._draw_forward) as draw:
            for row in (1, 0):
                self.vis._pick(row)
                for elevation in (pi / 8, -pi / 8):
                    view.elevation = elevation
                    view.grab()
                    self.assertTrue(view._projection()[-1].isEmpty())
            draw.assert_not_called()
            self.vis.isolate_button.click()
            view.grab()
            draw.assert_called()
        self.assertEqual(path.read_bytes(), SAMPLE)

    def test_arrow_stays_on_fixed_plane_under_vehicle(self):
        """Стрелка направления остаётся под транспортом при повороте камеры"""
        self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        view.azimuth, view.elevation = pi / 2, pi / 6
        rect = view._projection()[-1].boundingRect()
        center = view._scene_center()
        self.assertGreater(rect.top(), center.y())
        view.pan = QPointF(42, -19)
        view.zoom = 1.5
        scaled = view._projection()[-1].boundingRect()
        self.assertAlmostEqual(scaled.width(), rect.width() * 1.5)
        self.assertAlmostEqual(scaled.height(), rect.height() * 1.5)
        expected = center + view.pan + (rect.center() - center) * 1.5
        self.assertAlmostEqual(scaled.center().x(), expected.x())
        self.assertAlmostEqual(scaled.center().y(), expected.y())
        # Строго сбоку горизонтальная плоскость видна с ребра.
        view.elevation = 0
        self.assertAlmostEqual(view._projection()[-1].boundingRect().height(), 0)

    def test_stock_wheel_dimensions_and_materials_in_both_views(self):
        """Шина, диск и крепление колеса имеют заданные размеры и материалы"""
        path = self.open_vehicle(WHEEL, target="wheel_advanced_3")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        wheel = view.blocks[0]
        self.assertEqual(wheel.position, (-1, 0, 0))
        self.assertEqual(wheel.depth_position, (-2, 0, 0))
        self.assertEqual(view.center, (-1.5, 0, 0))
        self.assertEqual(view.extent, (2, 3, 3))
        tire = [wheel.mesh.vertices[i] for material, face in wheel.mesh.faces
                if material in (Material.RUBBER, Material.TREAD) for i in face]
        self.assertEqual([(min(a), max(a)) for a in zip(*tire)],
                         [(-1.5, 1.5), (0.5, 1.5), (-1.5, 1.5)])
        self.vis.isolate_button.click()
        for angle, expected in ((pi / 2, Material.BOLT), (-pi / 2, Material.HUB)):
            view.azimuth, view.elevation = angle, 0
            view.grab()
            faces = view._projected[0][3]
            at_center = [m for poly, _, m in faces if poly.containsPoint(QPointF(), Qt.OddEvenFill)]
            self.assertEqual(at_center[-1], expected)
            if angle > 0:
                self.assertEqual(sum(m == Material.BOLT and p.size() == 6 for p, _, m in faces), 8)
        self.vis.mode_button.click()
        self.assertEqual(self.w.visCube.dimensions, (2, 3, 3))
        self.w.visSliderX.setValue(-2)
        self.assertEqual(self.w.visCube.dimensions, (4, 3, 3))
        self.assertFalse(self.w.visCube.mesh_reference.isEmpty())
        self.w.btnVisRestore.click()
        self.assertEqual(path.read_bytes(), WHEEL)

    def test_tire_scales_about_hub_with_fixed_mount(self):
        """Ширина шины пропорциональна диаметру, подвеска и опора не меняются"""
        for name, center in (("wheel_advanced_3", 1), ("wheel_advanced_3_sus", 2)):
            for flag in ("0", "2", "4", "6"):
                y = -center if int(flag) & 2 else center
                original = block_mesh(name, flag)
                for size in (0.5, 1, 1.25, 1.5, 1.75, 2, 4):
                    with self.subTest(wheel=name, flag=flag, size=size):
                        wheel = block_mesh(name, flag, str(size))
                        self.assertEqual(wheel.sort_center, (0, y, 0))
                        for mesh, base in ((wheel, original), (wheel.preview, original.preview)):
                            tire = [mesh.vertices[i] for m, face in mesh.faces
                                    if m in (Material.RUBBER, Material.TREAD) for i in face]
                            low, high = min(p[1] for p in tire), max(p[1] for p in tire)
                            self.assertEqual((low + high) / 2, y)
                            self.assertEqual(3 * (high - low), max(p[0] for p in tire) * 2)
                            self.assertEqual(high - low, 1 + (size - 1) * 0.375)
                            fixed = (Material.HUB, Material.ARM, Material.PIVOT, Material.DAMPER, Material.COIL)
                            for_mesh = [{m.vertices[i] for kind, face in m.faces
                                         if kind in fixed for i in face} for m in (mesh, base)]
                            self.assertTrue(for_mesh[0])
                            self.assertEqual(*for_mesh)

    def test_suspension_open_frame_and_coil(self):
        """Сквозное крепление, раздельные витки и стойка, пересчёт размера до сохранения"""
        data = b'<vehicle><c d="wheel_advanced_3_sus"><o wheel_size="1"/></c></vehicle>'
        path = self.open_vehicle(data, target="wheel_advanced_3_sus")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        self.assertEqual(view.extent, (3, 3, 3))
        view.azimuth = view.elevation = 0
        view.grab()
        origin, (dx, dy, _), _, _, _ = view._projection()
        self.assertIsNone(view._hit_test(origin))
        for where in (origin + dx * 0.42, origin - dx * 1.02 + dy * 1.37, origin - dx * 2):
            self.assertEqual(view._hit_test(where), 0)
        # Проверяем готовые пиксели, а не положение витков в списке граней.
        view.azimuth, view.elevation = -25*pi/180, 25*pi/180
        view.grab()
        image = view._frame.image.toImage()
        materials = set()
        for x, y, kind, expected in material_samples(view._projected[0], view.width(), view.height()):
            point = (QPointF(x+0.5, y+0.5) * view.devicePixelRatioF()).toPoint()
            actual = image.pixelColor(int((x+0.5)*view.devicePixelRatioF()),
                                      int((y+0.5)*view.devicePixelRatioF()))
            self.assertEqual(actual, expected, (kind, point))
            materials.add(kind)
        self.assertTrue({Material.ARM, Material.COIL, Material.DAMPER}.issubset(materials))
        self.vis.mode_button.click()
        self.w.visWheelSizeEdit.setText("2")
        self.assertEqual(self.w.visCube.dimensions, (3.1875, 4.125, 4.125))
        self.assertEqual(path.read_bytes(), data)

    def test_fast_wheel_loses_small_details_only_at_a_distance(self):
        """При приближении камеры становятся видны болты колеса"""
        self.open_vehicle(WHEEL, target="wheel_advanced_3")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        view.configure("fast", 100)
        view.azimuth, view.elevation = pi / 4, 0
        view.zoom = 0.02 / view.devicePixelRatioF()
        view.grab()
        far = view._projected[0][3]
        self.assertIn(Material.TREAD, {m for _, _, m in far})
        self.assertNotIn(Material.GROOVE, {m for _, _, m in far})
        view.zoom = 1
        view.grab()
        near = view._projected[0][3]
        self.assertIn(Material.GROOVE, {m for _, _, m in near})
        self.assertGreater(len(near), len(far))
        self.assertEqual(view.extent, (2, 3, 3))

    def test_mirrored_wheels_pick_tire_and_mount_but_not_empty_corners(self):
        """Щелчок выбирает зеркальные колёса только внутри их контура"""
        other = (b'<c d="wheel_advanced_3" t="2"><o r="0,0,-1,-1,0,0,0,1,0" sc="1">'
                 b'<vp x="1"/></o></c>')
        data = WHEEL.replace(b'</components>', other + b'</components>')
        path = self.open_vehicle(data, target="wheel_advanced_3")
        self.w.btnVis.click()
        self.wait_tasks()
        view = self.view
        self.assertEqual(view.extent, (5, 3, 3))
        self.assertEqual(view.blocks[1].depth_position, (2, 0, 0))
        self.assertEqual(view.blocks[0].matrix, view.blocks[1].matrix)
        hits = []
        view.picked.connect(hits.append)
        view.azimuth = view.elevation = 0
        view.grab()
        origin, (dx, dy, _), _, _, _ = view._projection()
        for x in (-2, 2, -1, 1):
            QTest.mouseClick(view, Qt.LeftButton, pos=(origin + dx * x).toPoint())
        self.assertEqual(hits, [0, 1, 0, 1])
        view.azimuth = pi / 2
        view.grab()
        origin, (_, dy, dz), _, _, _ = view._projection()
        hits.clear()
        QTest.mouseClick(view, Qt.LeftButton, pos=(origin + (dy + dz) * 1.3).toPoint())
        self.assertFalse(hits)
        QTest.mouseClick(view, Qt.LeftButton, pos=(origin + dy * 1.2).toPoint())
        self.assertEqual(hits, [0])
        self.assertEqual(path.read_bytes(), data)

    def test_old_transform_and_channels_are_view_only(self):
        """Старые матрицы и каналы доступны для просмотра без записи в XML"""
        old = SAMPLE.replace(b'data_version="3"', b'data_version="2"').replace(
            b'<components>', b'<local_transform 00="1" 33="1"/><components>').replace(
            b'<slot>', b'<slot><value 01="0" 32="0"/>')
        path = self.open_vehicle(old, target="seat")
        self.assertTrue(self.w.preview_only)
        self.assertFalse(self.w.btnSaveMatrix.isEnabled())
        self.assertTrue(self.w.matrixRow1Col1Edit.isReadOnly())
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertTrue(self.w.code_editor.editor.isReadOnly())
        self.assertIn('00="1"', self.w.code_editor.editor.toPlainText())
        self.w.btnVis.click()
        self.wait_tasks()
        self.assertEqual(len(self.view.blocks), 3)
        self.assertFalse(self.w._write_selected_xml(SAMPLE))
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(self.backups(), [])
        self.open_vehicle(SAMPLE, name="second.xml", target="seat")
        self.assertFalse(self.w.preview_only)
        self.assertTrue(self.w.btnSaveMatrix.isEnabled())
        self.assertFalse(self.w.matrixRow1Col1Edit.isReadOnly())


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
