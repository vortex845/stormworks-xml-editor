"""Глубина граней для ортографического просмотра, подсветки и выбора мышью."""

from array import array
from ctypes import CDLL, c_int, c_void_p
from math import ceil, hypot
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QBitmap, QImage, QRegion

from block_geometry import GLASS


_EMPTY = 0xff000000
SAMPLED, CLIPPED, VISIBLE = 1, 2, 4


def _load_accelerator():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    name = "depth_win64.dll" if sys.platform == "win32" else "libdepth.so"
    try:
        function = CDLL(str(root / "assets" / "native" / name)).raster
    except (OSError, AttributeError):
        return None
    function.argtypes = [c_int, c_int, c_void_p, c_void_p, c_int, c_void_p, c_void_p, c_void_p]
    function.restype = None
    return function


_accelerator = _load_accelerator()


def _vertices(poly):
    """Разворачиваем вырожденные грани до ширины отображаемой линии или точки."""
    points = [(p.x(), p.y(), z) for p, z in zip(poly, poly.depths, strict=True)]
    if len(points) == 2:
        (x, y, z), (u, v, w) = points
        length = hypot(u - x, v - y)
        if length > 0:
            dx, dy = (y - v) / (2 * length), (u - x) / (2 * length)
            return [(x - dx, y - dy, z), (u - dx, v - dy, w),
                    (u + dx, v + dy, w), (x + dx, y + dy, z)]
    if len(points) == 1:
        x, y, z = points[0]
        return [(x + a, y + b, z) for a, b in
                ((-3, -1), (-1, -3), (1, -3), (3, -1), (3, 1), (1, 3), (-1, 3), (-3, 1))]
    return points


def _software(w, h, shapes, instances, depth, ids, flags):
    """Та же построчная растеризация без нативной библиотеки."""
    for k in range(0, len(instances), 5):
        index, ox, oy, oz, start = instances[k:k + 5]
        index, start = int(index), int(start)
        tag = _EMPTY + index + 1
        offset = start + 1
        for _ in range(int(shapes[start])):
            count = int(shapes[offset])
            offset += 1
            points = [shapes[j:j + 3] for j in range(offset, offset + 3 * count, 3)]
            offset += 3 * count
            rows = [ceil(oy + v[1] - 0.5) for v in points]
            for y in range(max(0, min(rows)), min(h, max(rows))):
                line = y + 0.5 - oy
                hits = []
                a = points[-1]
                for b in points:
                    if (a[1] > line) != (b[1] > line):
                        t = (line - a[1]) / (b[1] - a[1])
                        hits.append((a[0] + t * (b[0] - a[0]), a[2] + t * (b[2] - a[2])))
                    a = b
                if len(hits) < 2:
                    continue
                (left, zl), (right, zr) = min(hits), max(hits)
                if right <= left:
                    continue
                step = (zr - zl) / (right - left)
                for x in range(max(0, ceil(ox + left - 0.5)), min(w, ceil(ox + right - 0.5))):
                    pos = y * w + x
                    flags[index] |= SAMPLED
                    z = oz + zl + (x + 0.5 - ox - left) * step
                    if z + 1e-7 >= depth[pos]:
                        depth[pos], ids[pos] = z, tag
                    elif ids[pos] != tag:
                        flags[index] |= CLIPPED
    for tag in set(ids) - {_EMPTY}:
        flags[tag - _EMPTY - 1] |= VISIBLE


class DepthBuffer:
    """Координаты каждой формы храним один раз, для экземпляров достаточно смещения."""

    def __init__(self, width, height, blocks, projected, camera):
        self.width, self.height = width, height
        size = width * height
        depth = array("d", [-float("inf")]) * size
        shapes, solid, glass = array("d"), array("d"), array("d")
        cache = {}
        cx, cy, cz = camera.toTuple()
        for i, x, y, faces in projected:
            key = id(faces)
            if key not in cache:
                offsets = []
                for transparent, target in ((False, solid), (True, glass)):
                    offset = len(shapes)
                    shapes.append(0)
                    for poly, _, material in faces:
                        if (material == GLASS) != transparent or not poly.size():
                            continue
                        points = _vertices(poly)
                        shapes[offset] += 1
                        shapes.append(len(points))
                        for point in points:
                            shapes.extend(point)
                    if shapes[offset]:
                        offsets.append((target, offset))
                cache[key] = offsets
            a, b, c = blocks[i].position
            z = a * cx + b * cy + c * cz
            for target, offset in cache[key]:
                target.extend((i, x, y, z, offset))

        def render(instances):
            ids = array("I", [_EMPTY]) * size
            flags = array("B", [0]) * len(blocks)
            if _accelerator:
                _accelerator(width, height, shapes.buffer_info()[0], instances.buffer_info()[0],
                             len(instances) // 5, depth.buffer_info()[0],
                             ids.buffer_info()[0], flags.buffer_info()[0])
            else:
                _software(width, height, shapes, instances, depth, ids, flags)
            return ids, flags

        self.ids, self.flags = render(solid)
        # Стекло не стирает цвет деталей за ним, но участвует в выборе как обычная грань.
        self.glass = render(glass)[0] if glass else None
        self._regions = {}

    def pick(self, point):
        x, y = int(point.x()), int(point.y())
        if not (0 <= x < self.width and 0 <= y < self.height):
            return None
        pos = y * self.width + x
        tag = self.glass[pos] if self.glass is not None else _EMPTY
        if tag == _EMPTY:
            tag = self.ids[pos]
        return tag - _EMPTY - 1 if tag != _EMPTY else None

    def region(self, index, x, y, margin, *, glass=False):
        """Строим маску лишь у пересечений, стекла и выбранной детали."""
        key = index, glass
        if key not in self._regions:
            pixels = self.glass if glass else self.ids
            image = QImage(pixels, self.width, self.height, 4 * self.width, QImage.Format_RGB32)
            margin = max(3, margin)
            x0, y0 = max(0, int(x - margin) - 1), max(0, int(y - margin) - 1)
            x1, y1 = min(self.width, ceil(x + margin) + 1), min(self.height, ceil(y + margin) + 1)
            tile = image.copy(x0, y0, x1 - x0, y1 - y0)
            mask = tile.createMaskFromColor(_EMPTY + index + 1, Qt.MaskOutColor)
            self._regions[key] = QRegion(QBitmap.fromImage(mask)).translated(x0, y0)
        return self._regions[key]
