"""Глубина граней для ортографического просмотра, подсветки и выбора мышью."""

from array import array
from ctypes import CDLL, byref, c_int, c_size_t, c_uint8, c_uint32, c_void_p
from math import ceil, hypot
from pathlib import Path
from struct import iter_unpack
import sys

from core.resources import resource_path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBitmap, QColor, QImage, QPainter, QRegion, qRgb

from rendering.block_geometry import GLASS


_EMPTY = 0xff000000
SAMPLED, CLIPPED, VISIBLE = 1, 2, 4


def _load_accelerator():
    root = Path(resource_path("."))
    name = "depth_win64.dll" if sys.platform == "win32" else "libdepth.so"
    try:
        library = CDLL(str(root / "assets" / "native" / name))
        function = library.raster
    except (OSError, AttributeError):
        return None
    function.argtypes = [c_int, c_int, c_void_p, c_void_p, c_int, c_void_p, c_void_p, c_void_p]
    function.restype = None
    if hasattr(library, "raster_colors"):
        library.raster_colors.argtypes = [c_int, c_int] + [c_void_p] * 4
        library.raster_colors.restype = None
    if hasattr(library, "count_visible_ids"):
        library.count_visible_ids.argtypes = [c_void_p, c_size_t, c_uint32]
        library.count_visible_ids.restype = c_int
    for name, count in (("project_blocks", 4), ("pack_instances", 3)):
        method = getattr(library, name, None)
        if method is not None:
            method.argtypes = [c_int] + [c_void_p] * count
            method.restype = c_int
    return library


_accelerator = _load_accelerator()


def count_visible_ids(image, blocks):
    """Число разных номеров в карте выбора Vulkan без копии массива пикселей."""
    if image.isNull() or not blocks:
        return 0
    if image.format() != QImage.Format_RGBA8888 or image.bytesPerLine() != image.width() * 4:
        raise ValueError("Expected a tightly packed RGBA8888 picking image")
    native = getattr(_accelerator, "count_visible_ids", None)
    if native:
        start = c_uint8.from_buffer(image.bits())
        total = native(byref(start), image.width() * image.height(), blocks)
        if total >= 0:
            return total
    colors = set(image.constBits().cast("I"))
    if sys.byteorder == "little":
        return sum(0 < (color & 0xffffff) <= blocks for color in colors)
    return sum(0 < int.from_bytes(color.to_bytes(4, "big")[:3], "little") <= blocks for color in colors)


class SceneInstances:
    """Неизменяемая часть сцены. Номер экземпляра равен строке объекта в 3D."""

    def __init__(self, blocks):
        self.data = array("d")
        shapes = {}
        self.groups = []
        for block in blocks:
            key = block.mesh, block.matrix
            group = shapes.setdefault(key, len(shapes))
            self.groups.append(group)
            self.data.extend((*block.position, *block.depth_position, group))
        self.shapes = list(shapes)

    def project(self, size, projection, shapes, selected=None):
        origin, (dx, dy, dz), camera, _, _ = projection
        width, height = size
        ox, oy = origin.toTuple()
        xx, xy = dx.toTuple()
        zx, zy = dz.toTuple()
        yy = dy.y()
        cx, cy, cz = camera.toTuple()
        count = len(self.groups)
        if selected is None and getattr(_accelerator, "project_blocks", None):
            view = array("d", (width, height, ox, oy, xx, zx, xy, yy, cx, cy, cz, zy))
            margins = array("d", (s[1] for s in shapes))
            result = array("d", [0]) * (6 * count)
            used = _accelerator.project_blocks(count, self.data.buffer_info()[0], view.buffer_info()[0],
                                                margins.buffer_info()[0], result.buffer_info()[0])
            records = iter_unpack("6d", memoryview(result)[:used*6])
            return [(int(i), x, y, shapes[int(g)][0]) for i, x, y, _, g, _ in records], result

        records = []
        for i in range(count) if selected is None else (selected,):
            x, y, z, a, b, c, _ = self.data[7*i:7*i+7]
            px, py = ox + xx*x + zx*z, oy + xy*x + yy*y + zy*z
            faces, margin = shapes[self.groups[i]]
            if -margin <= px <= width + margin and -margin <= py <= height + margin:
                records.append((a*cx + b*cy + c*cz, i, px, py, faces))
        records.sort(key=lambda item: item[0])
        return [record[1:] for record in records], None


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


def _software(w, h, shapes, instances, depth, ids, flags, colors=None):
    """Та же построчная растеризация без нативной библиотеки."""
    for k in range(0, len(instances), 5):
        index, ox, oy, oz, start = instances[k:k + 5]
        index, start = int(index), int(start)
        tag = _EMPTY + index + 1
        offset = start + 1
        for face in range(int(shapes[start])):
            value = colors[face] if colors is not None else tag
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
                    if flags is not None:
                        flags[index] |= SAMPLED
                    z = oz + zl + (x + 0.5 - ox - left) * step
                    if z + 1e-7 >= depth[pos]:
                        depth[pos], ids[pos] = z, value
                    elif flags is not None and ids[pos] != tag:
                        flags[index] |= CLIPPED
    if flags is None:
        return
    for tag in set(ids) - {_EMPTY}:
        flags[tag - _EMPTY - 1] |= VISIBLE


def draw_materials(painter, faces, scale=1.0, paint=None):
    """Рисует ближайший материал каждого пикселя в видимой части одной детали."""
    # Проекция уже учитывает камеру. В редакторе координаты ещё в единицах сетки.
    transform = painter.worldTransform()
    ox, oy = transform.dx(), transform.dy()
    bounds = QRectF()
    for poly, *_ in faces:
        bounds |= poly.boundingRect()
    target = QRectF(ox + scale * bounds.left(), oy + scale * bounds.top(),
                    scale * bounds.width(), scale * bounds.height())
    rect = target.intersected(QRectF(painter.window())).toAlignedRect()
    if rect.isEmpty():
        return

    native = getattr(_accelerator, "raster_colors", None)
    ratio = painter.device().devicePixelRatioF()
    aa = 2 if ratio < 2 and painter.testRenderHint(QPainter.Antialiasing) else 1
    width, height = ceil(rect.width() * ratio), ceil(rect.height() * ratio)
    w, h = width * aa, height * aa
    samples = ratio * aa
    dx, dy = (ox - rect.x()) * samples, (oy - rect.y()) * samples
    factor = scale * samples
    shape, colors = array("d", [len(faces)]), array("I")
    rgb = QColor(paint).getRgb()[:3] if paint else None
    for poly, color, *_ in faces:
        if rgb and hasattr(poly, "paint_shade"):
            colors.append(qRgb(*(min(255, int(c * poly.paint_shade)) for c in rgb)))
        else:
            colors.append(color.rgb())
        shape.append(poly.size())
        for p, z in zip(poly, poly.depths, strict=True):
            shape.extend((dx + factor * p.x(), dy + factor * p.y(), z))
    depth = array("d", [-float("inf")]) * (w * h)
    pixels = array("I", [0]) * (w * h)
    if native:
        native(w, h, shape.buffer_info()[0], colors.buffer_info()[0],
               depth.buffer_info()[0], pixels.buffer_info()[0])
    else:
        _software(w, h, shape, (0, 0, 0, 0, 0), depth, pixels, None, colors)
    image = QImage(pixels, w, h, 4 * w, QImage.Format_ARGB32_Premultiplied)
    if aa > 1:
        image = image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    image.setDevicePixelRatio(ratio)
    painter.drawImage(QPointF(rect.x() - ox, rect.y() - oy), image)


class DepthBuffer:
    """Координаты каждой формы храним один раз, для экземпляров достаточно смещения."""

    def __init__(self, width, height, blocks, projected, camera, variants, records):
        self.width, self.height = width, height
        size = width * height
        depth = array("d", [-float("inf")]) * size
        shapes = array("d")
        offsets = (array("d"), array("d"))
        groups = {}
        for group, (faces, _) in enumerate(variants):
            groups[id(faces)] = group
            for transparent, starts in enumerate(offsets):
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
                starts.append(offset if shapes[offset] else -1)

        def render(starts):
            instances = array("d")
            if records is not None and getattr(_accelerator, "pack_instances", None):
                instances = array("d", [0]) * (5 * len(projected))
                count = _accelerator.pack_instances(len(projected), records.buffer_info()[0],
                                                     starts.buffer_info()[0], instances.buffer_info()[0])
            else:
                cx, cy, cz = camera.toTuple()
                for i, x, y, faces in projected:
                    offset = starts[groups[id(faces)]]
                    if offset >= 0:
                        a, b, c = blocks[i].position
                        instances.extend((i, x, y, a*cx + b*cy + c*cz, offset))
                count = len(instances) // 5
            ids = array("I", [_EMPTY]) * size
            flags = array("B", [0]) * len(blocks)
            if _accelerator:
                _accelerator.raster(width, height, shapes.buffer_info()[0], instances.buffer_info()[0],
                                    count, depth.buffer_info()[0], ids.buffer_info()[0], flags.buffer_info()[0])
            else:
                _software(width, height, shapes, instances, depth, ids, flags)
            return ids, flags

        self.native = bool(_accelerator)
        self.ids, self.flags = render(offsets[0])
        # Стекло не стирает цвет деталей за ним, но участвует в выборе как обычная грань.
        self.glass, self.glass_flags = render(offsets[1]) if max(offsets[1]) >= 0 else (None, None)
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
