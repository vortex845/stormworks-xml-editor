"""Проверка всех игровых XML без перезаписи. Для проверки GPU запустите с --vulkan."""

import argparse
from collections import Counter
from math import isfinite, radians
import os
import sys
from xml.etree.ElementTree import ParseError

if "--vulkan" in sys.argv and os.name == "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from common import ROOT, app, mainwindow
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtCore import QPointF
from block_geometry import BLOCK_MESHES
from depth_buffer import _vertices
from visualization import VehicleView, _prepare_scene, _mesh_faces, _display_matrix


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


def audit(folder, vulkan):
    files = sorted(folder.glob("*.xml"))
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
        from vulkan_view import VulkanView
        gpu = VulkanView()
    try:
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
                    if block.mesh:
                        counts[block.name] += 1
                        names.add(block.name)
                        obj = element.find("o")
                        if not element.get("r") and (obj is None or not obj.get("r")):
                            defaults[block.name] += 1
                    elif block.name != "object":
                        unsupported[block.name] += 1
                models.update(names)
                blocks += len(scene.blocks)
                for angle, elevation in ((56, 24), (219, -18)):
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
    for name in BLOCK_MESHES:
        print(f"{name} · files {models[name]}, instances {counts[name]}, implicit r {defaults[name]}")
    print("Fallback cube", len(unsupported), unsupported.most_common(5))
    print("Interior samples", compared, "equal-depth ties", ties, "mismatches", differ)
    print("Invalid XML", invalid)
    print("Empty", skipped, "errors", errors)
    return bool(errors or differ or not rendered)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vulkan", action="store_true", help="Сравнить видимые поверхности CPU и Vulkan")
    args = parser.parse_args()
    sys.exit(audit(ROOT / "tests" / "vehicles", args.vulkan))
