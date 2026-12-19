"""Проверка всех игровых XML без перезаписи. Для проверки GPU запустите с --vulkan."""

import argparse
from collections import Counter
from math import ceil, isfinite, radians
import os
import sys
from xml.etree.ElementTree import ParseError, fromstring

if "--vulkan" in sys.argv and os.name == "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from common import ROOT, app, mainwindow
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtCore import QPointF
from rendering.block_geometry import BASIC_BLOCKS, BLOCK_MESHES, PIPES, SEATS, WHEELS_3X3
from rendering.depth_buffer import _vertices
from rendering.vehicle_view import VehicleView
from rendering.scene import _prepare_scene, _display_matrix
from rendering.projection import _mesh_faces


def check_shapes(scene, projection, seen):
    _, basis, camera, _, _ = projection
    for mesh, matrix in scene.instances.shapes:
        if mesh is None or (mesh, matrix) in seen:
            continue
        seen.add((mesh, matrix))
        for direction in (camera, -camera):
            faces = _mesh_faces(mesh, _display_matrix(matrix), basis, direction)
            assert faces
            for poly, _, _ in faces:
                assert poly.size() and len(poly.depths) == poly.size()
                assert all(isfinite(x) for point in poly for x in point.toTuple())
                assert all(isfinite(z) for z in poly.depths)


def surface_depth(view, index, pt, projection):
    """Независимая интерполяция глубины в проверяемом пикселе."""
    if index is None:
        return None
    origin, basis, camera, _, _ = projection
    b = view.blocks[index]
    p = pt - origin - sum((s*v for s, v in zip(b.position, basis)), QPointF())
    z = sum(s*v for s, v in zip(b.position, camera.toTuple()))
    values = []
    for poly, _, _ in view._shape(_display_matrix(b.matrix), basis, camera, b.mesh):
        vertices = _vertices(poly)
        for j in range(1, len(vertices)-1):
            x, y, d = vertices[0]
            a, c, e = vertices[j]
            u, v, w = vertices[j+1]
            den = (a-x)*(v-y) - (u-x)*(c-y)
            if abs(den) < 1e-9:
                continue
            s = ((p.x()-x)*(v-y) - (p.y()-y)*(u-x))/den
            t = ((p.y()-y)*(a-x) - (p.x()-x)*(c-y))/den
            if min(s, t, 1-s-t) >= -1e-5:
                values.append(z+d+s*(e-d)+t*(w-d))
    return max(values, default=None)


def material_samples(projected, width, height):
    """Независимо определяем цвет ближайшей грани в центре и четырёх частях пикселя."""
    _, ox, oy, faces = projected
    samples = {}
    offsets = ((0.5, 0.5), (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75))
    step = 5
    for poly, color, material in faces:
        points = _vertices(poly)
        x, y, z = points[0]
        for b, c in zip(points[1:], points[2:]):
            bx, by, bz = b[0]-x, b[1]-y, b[2]-z
            cx, cy, cz = c[0]-x, c[1]-y, c[2]-z
            det = bx*cy - by*cx
            if abs(det) < 1e-9:
                continue
            left = max(0, int(ox + min(x, b[0], c[0])) // step * step)
            top = max(0, int(oy + min(y, b[1], c[1])) // step * step)
            right = min(width, ceil(ox + max(x, b[0], c[0])))
            bottom = min(height, ceil(oy + max(y, b[1], c[1])))
            for py in range(top, bottom, step):
                for px in range(left, right, step):
                    for k, (dx, dy) in enumerate(offsets):
                        u, v = px+dx-ox-x, py+dy-oy-y
                        s, t = (u*cy-v*cx)/det, (bx*v-by*u)/det
                        if min(s, t, 1-s-t) < 0:
                            continue
                        layers = samples.setdefault((px, py), [None] * 5)
                        depth = z + s*bz + t*cz
                        if layers[k] is None or depth + 1e-7 >= layers[k][0]:
                            layers[k] = depth, material, color
    for (x, y), layers in samples.items():
        if all(layers) and all(layer[1:] == layers[0][1:] for layer in layers[1:]):
            yield x, y, layers[0][1], layers[0][2]


def check_materials(gpu):
    """Карта номеров объектов не различает виток, рычаг и шину одного колеса."""
    view = VehicleView(None)
    view.resize(360, 300)
    view.renderer = "cpu"
    view.isolated = True
    target = QImage(view.size(), QImage.Format_ARGB32_Premultiplied)
    checked = Counter()
    errors = 0
    for name in WHEELS_3X3 + PIPES + SEATS + ("01_block_weight", "door_panel_straight"):
        for mask in range(8):
            size = (1, 1.25, 1.5, 2)[mask % 4]
            xml = f'<vehicle><c d="{name}" t="{mask}"><o wheel_size="{size}"/></c></vehicle>'
            scene = _prepare_scene(fromstring(xml), gpu=gpu is not None)
            view.set_scene(scene)
            for angle, elevation in ((-25, 25), (145, -20), (5, 75), (45, 26)):
                view.selected = 0
                view.azimuth, view.elevation = radians(angle), radians(elevation)
                view.zoom = 1.28
                projection = view._projection()
                target.fill(0)
                with QPainter(target) as painter:
                    view._draw_model(painter, projection, moving=False)
                images = [("CPU", target)]
                if gpu is not None:
                    view.selected = -1  # Отключаем зелёную подсветку при сверке исходного цвета.
                    images.append(("Vulkan", gpu.draw(scene.gpu, view, projection, False)))
                for x, y, kind, expected in material_samples(view._projected[0], view.width(), view.height()):
                    checked[kind.name] += 1
                    for engine, image in images:
                        px = int((x+0.5)*image.width()/view.width())
                        py = int((y+0.5)*image.height()/view.height())
                        actual = image.pixelColor(px, py)
                        if max(abs(a-b) for a, b in zip(expected.getRgb(), actual.getRgb())) > 4:
                            if errors < 8:
                                print("COLOR", engine, name, mask, angle, x, y, kind.name,
                                      expected.name(), actual.name())
                            errors += 1
    print("Material samples", sum(checked.values()), dict(checked), "mismatches", errors)
    assert checked["COIL"] and checked["DAMPER"] and checked["ARM"]
    assert checked["PIPE"] and checked["PIPE_RIM"] and checked["PIPE_OPENING"]
    assert checked["UPHOLSTERY"] and checked["HARNESS"] and checked["GRIP"]
    assert checked["BLOCK_PAINT"] and checked["WEIGHT_MARK"] and checked["DOOR_SEAL"]
    return errors


def check_signs(gpu):
    """Проверяем центр каждой ячейки двух разных рисунков при всех отражениях."""
    view = VehicleView(None)
    view.resize(360, 300)
    view.renderer = "cpu"
    target = QImage(view.size(), QImage.Format_ARGB32_Premultiplied)
    patterns = [[f"{i*3:02x}{255-i:02x}{i:02x}" for i in range(81)],
                ["x" if i % 2 == 0 else "141414" for i in range(81)]]
    checked = 0
    for mask in range(8):
        xml = "".join(f'<c d="{name}" t="{mask}"><o r="1,0,0,0,1,0,0,0,1" '
                      f'gc="{",".join(patterns[j])}"><vp x="{2*j-1}"/></o></c>'
                      for j, name in enumerate(("sign_na", "sign")))
        scene = _prepare_scene(fromstring(f"<vehicle>{xml}</vehicle>"), gpu=gpu is not None)
        view.set_scene(scene)
        view.selected = -1
        sx, sy, sz = (-1 if mask & bit else 1 for bit in (1, 2, 4))
        view.azimuth, view.elevation = radians(13), radians(55 * sy)
        view.zoom = 76 / view._projection()[3]
        projection = view._projection()
        origin, (dx, dy, dz), *_ = projection
        target.fill(0)
        with QPainter(target) as painter:
            view._draw_model(painter, projection, moving=True)
        images = [target]
        if gpu is not None:
            images.append(gpu.draw(scene.gpu, view, projection, False))
        for j, cells in enumerate(patterns):
            center = origin + dx * (2*j-1) + dy * (sy/2)
            for i, cell in enumerate(cells):
                pos = center + dx * (sx*(i%9-4)/9) + dz * (sz*(i//9-4)/9)
                expected = 0xffffff if cell == "x" else int(cell, 16)
                for image in images:
                    x = int(pos.x() * image.width() / view.width())
                    y = int(pos.y() * image.height() / view.height())
                    assert image.pixel(x, y) == 0xff000000 | expected, (mask, j, i, x, y)
                assert view._hit_test(pos) == j
                if gpu is not None:
                    assert gpu.pick(pos) == j
                checked += 1
    print("Sign cells", checked)


def audit(folder, vulkan, extended=False):
    files = sorted(folder.glob("*.xml"))
    angles = [(56, 24), (219, -18)]
    if extended:
        angles.extend(((0, 0), (90, 0), (180, 0), (270, 0), (15, 82), (195, -82)))
    view = VehicleView(None)
    view.resize(360, 300)
    view.renderer = "cpu"
    target = QPixmap(view.size())
    seen = set()
    counts, models, defaults, unsupported = Counter(), Counter(), Counter(), Counter()
    errors, skipped, invalid = [], [], []
    rendered = compared = differ = ties = blocks = 0
    gpu = None
    if vulkan:
        from rendering.vulkan_view import VulkanView
        gpu = VulkanView()
    try:
        check_signs(gpu)
        color_errors = check_materials(gpu)
        for number, path in enumerate(files, 1):
            try:
                vehicle = mainwindow.MainWindow._prepare_vehicle(path.read_bytes())
                scene = _prepare_scene(vehicle.root, gpu=vulkan)
                if not scene.blocks:
                    skipped.append(path.name)
                    continue
                view.set_scene(scene)
                view.selected = 0
                view.reset_camera()
                names = set()
                for i, (block, element) in enumerate(zip(scene.blocks, scene.components, strict=True)):
                    assert scene.rows[element] == i
                    names.add(block.name)
                    if block.mesh:
                        counts[block.name] += 1
                        obj = element.find("o")
                        if not element.get("r") and (obj is None or not obj.get("r")):
                            defaults[block.name] += 1
                    elif block.name not in BASIC_BLOCKS:
                        unsupported[block.name] += 1
                    else:
                        counts[block.name] += 1
                models.update(names)
                blocks += len(scene.blocks)
                for angle, elevation in angles:
                    view.azimuth, view.elevation = radians(angle), radians(elevation)
                    projection = view._projection()
                    check_shapes(scene, projection, seen)
                    target.fill()
                    with QPainter(target) as painter:
                        view._draw_model(painter, projection, moving=False)
                    assert view._projected
                    if gpu:
                        image = gpu.draw(scene.gpu, view, projection, False)
                        assert not image.isNull()
                        ids = gpu.id_image()
                        assert not ids.isNull()
                        # Только внутренние пиксели. На общей границе округление двух растеризаторов различается.
                        for y in range(6, view.height()-6, 5):
                            for x in range(6, view.width()-6, 5):
                                pt = QPointF(x+0.5, y+0.5)
                                index = view._depth.pick(pt) if view._depth else None
                                if index is None:
                                    continue
                                if not all(view._depth.pick(pt+QPointF(a,b)) == index
                                           for a,b in ((1,0),(-1,0),(0,1),(0,-1))):
                                    continue
                                compared += 1
                                other = gpu.pick(pt)
                                if other != index:
                                    a = surface_depth(view, index, pt, projection)
                                    b = surface_depth(view, other, pt, projection)
                                    if a is not None and b is not None and abs(a-b) < 1e-4:
                                        ties += 1
                                    else:
                                        print("DIFF", path.name, angle, x, y, index, other, a, b)
                                        differ += 1
                    rendered += 1
                print(f"[{number}/{len(files)}] OK {path.name} · {len(scene.blocks)}", flush=True)
            except ParseError as exc:
                invalid.append((path.name, str(exc)))
            except Exception as exc:
                errors.append((path.name, repr(exc)))
                print(f"[{number}/{len(files)}] FAIL {path.name} · {exc!r}", flush=True)
    finally:
        if gpu:
            gpu.releaseResources()
            gpu.close()
    print(f"XML {len(files)}, blocks {blocks}, views {rendered}, unique mesh/matrix {len(seen)}")
    print("Standard cubes", sum(counts[name] for name in BASIC_BLOCKS))
    for name in BLOCK_MESHES:
        print(f"{name} · files {models[name]}, instances {counts[name]}, implicit r {defaults[name]}")
    print(f"Без специальной геометрии: {len(unsupported)} типов. Первые 20 по числу экземпляров")
    print(" №  Имя XML                                  Блоков   Файлов")
    for rank, (name, count) in enumerate(unsupported.most_common(20), 1):
        print(f"{rank:2}  {name:40} {count:6} {models[name]:8}")
    print("Interior samples", compared, "equal-depth ties", ties, "mismatches", differ)
    print("Invalid XML", invalid)
    print("Empty", skipped, "errors", errors)
    return bool(errors or differ or color_errors or not rendered)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vulkan", action="store_true", help="Сравнить видимые поверхности CPU и Vulkan")
    parser.add_argument("--extended", action="store_true", help="Проверить восемь ракурсов каждого файла")
    args = parser.parse_args()
    sys.exit(audit(ROOT / "tests" / "vehicles", args.vulkan, args.extended))
