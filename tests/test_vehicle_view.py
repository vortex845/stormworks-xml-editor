"""Просмотр транспорта в 3D работает с копией данных, без записи в XML."""

from math import pi

from common import WindowTestCase, app
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from visualization import IDENTITY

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


class VehicleViewTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.vis = self.w.visualization
        self.view = self.vis.viewer
        self.w.show()
        app.processEvents()

    def test_edit_summary_follows_xml_order_and_body_across_tabs(self):
        w = self.w
        path = self.open_vehicle(SAMPLE)
        summary = w.objectSummaryLabel
        self.assertEqual(summary.text(), "")
        self.select(w.objectList, "seat")
        self.assertEqual(summary.text(), "Объект 2 из 3   ·   ID 12")
        w.btnVis.click()
        self.assertEqual(summary.text(), self.vis.summary.text())
        w.btnEdit.click()
        w.current_lang = "en"
        w.apply_language()
        w.filter_objects("seat")
        self.assertEqual(summary.text(), "Object 2 of 3   ·   ID 12")
        w.filter_objects("")
        self.select(w.objectList, "window")
        self.assertEqual(summary.text(), "Object 3 of 3   ·   ID 20")
        path.write_bytes(SAMPLE.replace(b'unique_id="20"', b'unique_id="77"'))
        w._sync_selected_file()
        self.assertEqual(summary.text(), "Object 3 of 3   ·   ID 77")
        w.objectList.clearSelection()
        self.assertEqual(summary.text(), "")
        self.assertEqual(summary.toolTip(), "")
        self.open_vehicle(b'<v><c d="seat"/></v>', name="other.xml", target="seat")
        self.assertEqual(summary.text(), "Object 1 of 1")
        w.clear_folder_selection()
        self.assertEqual(summary.text(), "")

    def test_components_and_manual_sliders_are_independent(self):
        w = self.w
        path = self.open_vehicle(SAMPLE, target="seat")
        w.matrixRow1Col1Edit.setText("9")
        w.btnVis.click()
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

    def test_rotation_picking_and_live_reload(self):
        path = self.open_vehicle(SAMPLE)
        self.w.btnVis.click()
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
        changed = SAMPLE.replace(b'<o/>', b'<o r="1,0,0,0,2,0,0,0,1"/>')
        path.write_bytes(changed)
        for _ in range(100):
            if self.w.current_data == changed:
                break
            QTest.qWait(20)
        self.assertEqual(self.vis.cells[self.w.visSliderY].text(), "2")
        self.assertEqual(view.azimuth, before)
        self.assertEqual(self.backups(), [])
        self.w.clear_folder_selection()
        self.assertFalse(view.blocks)
        self.assertFalse(self.vis.file_mode)
        self.assertFalse(self.w.visSliderScroll.isHidden())

    def test_forward_arrow_uses_vehicle_or_local_block_axis(self):
        path = self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        app.processEvents()
        view = self.view
        self.assertEqual(view._forward().toTuple(), (0, 0, 1))
        self.vis.isolate_button.click()
        # У выбранного блока матрица переводит +Z в -22X.
        self.assertEqual(view._forward().toTuple(), (-1, 0, 0))
        self.vis._pick(0)
        self.assertEqual(view._forward().toTuple(), (0, 0, 1))
        # Для симметричного куба при повороте камеры на 180° меняется
        # направление стрелки под ним, хотя сами размеры не меняются.
        view.elevation = pi / 8
        view.azimuth = pi / 2
        area = view.rect().adjusted(115, view.height() - view.ARROW_SPACE, -115, 0)
        left = view.grab(area).toImage()
        view.azimuth = -view.azimuth
        self.assertNotEqual(view.grab(area).toImage(), left)
        self.assertEqual(path.read_bytes(), SAMPLE)

    def test_arrow_stays_on_fixed_plane_under_model_and_block(self):
        self.open_vehicle(SAMPLE, target="seat")
        self.w.btnVis.click()
        app.processEvents()
        view = self.view
        for isolated in (False, True):
            if isolated:
                self.vis.isolate_button.click()
            view.reset_camera()
            view.azimuth = pi / 2
            view.elevation = pi / 6
            arrow = view._projection()[-1]
            rect = arrow.boundingRect()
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

    def test_old_transform_and_channels_are_view_only(self):
        old = SAMPLE.replace(b'data_version="3"', b'data_version="2"').replace(
            b'<components>', b'<local_transform 00="1" 33="1"/><components>').replace(
            b'<slot>', b'<slot><value 01="0" 32="0"/>')
        path = self.open_vehicle(old, target="seat")
        self.assertTrue(self.w.preview_only)
        self.assertFalse(self.w.btnSaveMatrix.isEnabled())
        self.assertTrue(self.w.matrixRow1Col1Edit.isReadOnly())
        self.w.btnCode.click()
        self.assertTrue(self.w.code_editor.editor.isReadOnly())
        self.assertIn('00="1"', self.w.code_editor.editor.toPlainText())
        self.w.btnVis.click()
        self.assertEqual(len(self.view.blocks), 3)
        self.assertFalse(self.w._write_selected_xml(SAMPLE))
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(self.backups(), [])
        self.open_vehicle(SAMPLE, name="second.xml", target="seat")
        self.assertFalse(self.w.preview_only)
        self.assertTrue(self.w.btnSaveMatrix.isEnabled())
        self.assertFalse(self.w.matrixRow1Col1Edit.isReadOnly())
