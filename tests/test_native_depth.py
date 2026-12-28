"""Прямые вызовы экспортов depth_buffer.c. Для замеров используется отдельная сборка."""

import ctypes as ct
import os
from unittest import TestCase, SkipTest
from unittest.mock import patch

from common import ROOT
from rendering import depth_buffer as depth


def doubles(*values):
    return (ct.c_double * len(values))(*values)


def polygons(*faces):
    data = [len(faces)]
    for face in faces:
        data.append(len(face))
        for point in face:
            data.extend(point)
    return doubles(*data)


class NativeDepthTest(TestCase):
    @classmethod
    def setUpClass(cls):
        root = os.environ.get("SWXML_NATIVE_TEST_ROOT")
        if root:
            with patch.object(depth, "resource_path", return_value=root):
                cls.lib = depth._load_accelerator()
        else:
            cls.lib = depth._accelerator
        if cls.lib is None:
            if root or (os.name == "nt" and (ROOT / "assets/native/depth_win64.dll").exists()):
                raise RuntimeError("Не удалось загрузить библиотеку глубины")
            raise SkipTest("Для этой платформы нет библиотеки глубины. Запустите tests/measure_coverage.py")

    def test_projection(self):
        """Проекция отсекает блоки за границами, учитывает запас и сортирует по центру детали"""
        view = doubles(10, 8, 5, 4, 1, 0, 0, 1, 0, 0, 1, 0)
        source = doubles(
            0, 0, 7, 0, 0, 2, 0,
            -6, 0, 4, 0, 0, -1, 1,
            0, 4, -8, 0, 0, 2, 0,
            -6, 0, 0, 0, 0, 0, 0,
            6, 0, 0, 0, 0, 0, 0,
            0, -5, 0, 0, 0, 0, 0,
            0, 5, 0, 0, 0, 0, 0,
            5, -4, 0, 0, 0, 9, 0,
        )
        out = (ct.c_double * 48)()
        used = self.lib.project_blocks(8, source, view, doubles(0, 1), out)
        self.assertEqual(used, 4)
        self.assertEqual(out[:24], [
            1, -1, 4, 4, 1, -1,
            0, 5, 4, 7, 0, 2,
            2, 5, 8, -8, 0, 2,
            7, 10, 0, 0, 0, 9,
        ])
        self.assertEqual(self.lib.project_blocks(0, source, view, doubles(0, 1), out), 0)

    def test_pack(self):
        """Упаковка пропускает отключённую геометрию и сохраняет порядок и смещения остальных блоков"""
        src = doubles(9, 2, 3, -1, 1, 0, 6, 2, 1, 9, 0, 1, 2, 3, 2, 1, 2, 4)
        out = doubles(*([99] * 15))
        used = self.lib.pack_instances(3, src, doubles(-1, 15, 0), out)
        self.assertEqual(used, 2)
        self.assertEqual(out[:10], [9, 2, 3, -1, 15, 2, 3, 2, 1, 0])
        self.assertEqual(out[10:], [99] * 5)

    def raster(self, width, height, shapes, instances, blocks):
        pixels = width * height
        z = doubles(*([-1e100] * pixels))
        ids = (ct.c_uint32 * pixels)(*([depth._EMPTY] * pixels))
        flags = (ct.c_uint8 * blocks)()
        expected_z, expected_ids, expected_flags = list(z), list(ids), list(flags)
        self.lib.raster(width, height, shapes, instances, len(instances) // 5, z, ids, flags)
        depth._software(width, height, shapes, instances, expected_z, expected_ids, expected_flags)
        self.assertEqual(list(ids), expected_ids)
        self.assertEqual(list(flags), expected_flags)
        for actual, expected in zip(z, expected_z):
            self.assertAlmostEqual(actual, expected)
        return [tag - depth._EMPTY for tag in ids], list(flags)

    def test_intersections(self):
        """У пересекающихся граней видны обе половины независимо от порядка отрисовки"""
        a = polygons([(0, 0, 0), (4, 0, 4), (4, 2, 4), (0, 2, 0)])
        b = polygons([(0, 2, 4), (4, 2, 0), (4, 0, 0), (0, 0, 4)])
        first, second = (0, 0, 0, 0, 0), (1, 0, 0, 0, len(a))
        for near, far in ((first, second), (second, first)):
            with self.subTest(first=near[0]):
                ids, flags = self.raster(4, 2, doubles(*a, *b), doubles(*near, *far), 2)
                self.assertEqual(ids, [2, 2, 1, 1] * 2)
                self.assertEqual(flags[near[0]], depth.SAMPLED | depth.VISIBLE)
                self.assertEqual(flags[far[0]], depth.SAMPLED | depth.CLIPPED | depth.VISIBLE)

    def test_clipping(self):
        """Обрезка граней сохраняет фон и различает скрытый блок, видимый блок и блок за экраном"""
        shape = polygons([(-4, -3, 1), (2, -3, 1), (2, 9, 1), (-4, 9, 1)],
                         [(2, 0, 0), (2, 1, 0), (2, 3, 0)])
        instances = doubles(0, 0, 0, 2, 0, 1, 0, 0, 0, 0, 2, 12, 10, 0, 0)
        ids, flags = self.raster(3, 3, shape, instances, 3)
        self.assertEqual(ids, [1, 1, 0] * 3)
        self.assertEqual(flags, [depth.SAMPLED | depth.VISIBLE, depth.SAMPLED | depth.CLIPPED, 0])

    def test_coplanar(self):
        """При почти равной глубине действует допуск, задняя грань того же блока не скрывает его"""
        face = [(0, 0, 1), (2, 0, 1), (2, 2, 1), (0, 2, 1)]
        shape = polygons(face, [(x, y, 0) for x, y, _ in face])
        for delta, winner in ((0, 2), (-1e-8, 2), (-1e-5, 1)):
            with self.subTest(delta=delta):
                ids, flags = self.raster(2, 2, shape, doubles(0, 0, 0, 0, 0, 1, 0, 0, delta, 0), 2)
                self.assertEqual(ids, [winner] * 4)
                self.assertFalse(flags[winner - 1] & depth.CLIPPED)

    def test_face_colors(self):
        """В каждом пикселе сохраняются цвет и глубина ближайшей грани, включая прозрачность"""
        shape = polygons([(0, 0, 0), (3, 0, 3), (3, 2, 3), (0, 2, 0)],
                         [(-2, 2, 1), (5, 2, 1), (5, -1, 1), (-2, -1, 1)])
        colors = (ct.c_uint32 * 2)(0xFF123456, 0x88776655)
        z = doubles(*([-1e100] * 6))
        pixels = (ct.c_uint32 * 6)()
        self.lib.raster_colors(3, 2, shape, colors, z, pixels)
        self.assertEqual(list(z), [1, 1.5, 2.5] * 2)
        self.assertEqual(list(pixels), [colors[1], colors[0], colors[0]] * 2)

    def test_visible_ids(self):
        """Подсчёт 24-битных номеров исключает фон, повторы и номера вне диапазона"""
        rgba = bytes([0, 0, 0, 255, 1, 0, 0, 255, 1, 0, 0, 0, 0, 1, 0, 255,
                      0, 0, 1, 255, 1, 0, 1, 255])
        count = self.lib.count_visible_ids
        self.assertEqual(count(rgba, 6, 65536), 3)
        self.assertEqual(count(rgba, 6, 0), 0)
        self.assertEqual(count(rgba, 0, 1), 0)
        self.assertEqual(count(None, 0, 0), -1)
        self.assertEqual(count(rgba, 6, 0x1000000), -1)
        if os.environ.get("SWXML_NATIVE_TEST_ROOT"):
            with self.subTest(reason="Нехватка памяти и повторная попытка"):
                fail = self.lib.fail_next_allocation
                fail.argtypes = []
                fail.restype = None
                fail()
                self.assertEqual(count(rgba, 6, 65536), -1)
                self.assertEqual(count(rgba, 6, 65536), 3)


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
