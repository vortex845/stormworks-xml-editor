"""Снимок компонентов XML и подготовка сцены."""

from dataclasses import dataclass
from math import isfinite
import re
import time
import logging
from PySide6.QtGui import QImage

from rendering.block_geometry import (
    BASIC_BLOCKS, DEFAULT_ROTATIONS, PIPES, SEATS, SIGNS, SIGN_SIZE, BlockMesh, Material, block_mesh,
    default_rotation,
)
from rendering.depth_buffer import SceneInstances
from rendering.projection import IDENTITY


@dataclass(frozen=True, slots=True)
class Component:
    """Снимок компонента. Здесь нет ссылок на изменяемое дерево редактора."""

    name: str
    body: str
    position: tuple
    matrix: tuple
    color: str
    depth_position: tuple
    mesh: BlockMesh | None = None
    rim_color: str | None = None
    sign_image: QImage | None = None

    @property
    def key(self):
        return self.body, self.position, self.name


def _numbers(values, count):
    try:
        result = tuple(float(v) for v in values)
        if len(result) == count and all(isfinite(n) and abs(n) <= 1e9 for n in result):
            return result
    except ValueError:
        pass
    return None


def _component_object(component):
    obj = component.find("o")
    return component if obj is None else obj


def iter_vehicle_components(root):
    """Берём только компоненты транспорта, не записи логики с теми же тегами."""
    bodies = root.findall("./bodies/body")
    for body in bodies or [root]:
        body_id = body.get("unique_id", "")
        elements = body.findall("components/c") if bodies else body.findall("./c") + body.findall("./o")
        for c in elements:
            yield c, _component_object(c), body_id


@dataclass(frozen=True, slots=True)
class Scene:
    blocks: list
    names: list
    rows: dict
    components: list
    instances: SceneInstances
    center: tuple
    extent: tuple
    gpu: object = None
    sign_bytes: int = 0


def _xml_color(raw, default):
    # У старых файлов цвет записан как RRGGBBAA, у новых — RRGGBB.
    color = raw[:6] if len(raw) == 8 else raw.zfill(6)
    return "#" + color if raw and re.fullmatch("[0-9a-fA-F]{6}", color) else default


def _legacy_sign_grid(obj):
    """В старых XML цвет каждой ячейки задан отдельным элементом cc0 … cc80."""
    cells = [None] * (SIGN_SIZE * SIGN_SIZE)
    for cell in obj:
        if not cell.tag.startswith("cc") or not cell.tag[2:].isdigit():
            continue
        try:
            index = int(cell.tag[2:])
            if index >= len(cells) or cells[index] is not None:
                return None
            cells[index] = bytes(int(cell.attrib[k]) for k in "rgb").hex()
        except (KeyError, ValueError, OverflowError):
            return None
    return ",".join(cells) if all(cells) else None


def _sign_image(raw):
    """Статическая раскраска gc. В игре x обозначает белый, пустая ячейка — чёрный."""
    cells = raw.split(",", SIGN_SIZE * SIGN_SIZE)
    if len(cells) != SIGN_SIZE * SIGN_SIZE:
        return None
    pixels = []
    for value in cells:
        value = value.strip()
        if value in ("x", "X"):
            value = "ffffff"
        elif len(value) == 8:
            value = value[:6]
        elif len(value) > 6:
            return None
        pixels.append(value.zfill(6) + "ff")
    try:
        data = bytes.fromhex("".join(pixels))
    except ValueError:
        return None
    if len(data) != 4 * SIGN_SIZE * SIGN_SIZE:
        return None
    return QImage(data, SIGN_SIZE, SIGN_SIZE, 4 * SIGN_SIZE, QImage.Format_RGBA8888).copy()


def _display_matrix(matrix):
    # Технические матрицы не должны перекрывать всю модель.
    return IDENTITY if any(sum(map(abs, axis)) > 200 for axis in zip(*matrix)) else matrix


def _gpu_scene(blocks):
    try:
        from rendering.vulkan_view import GpuScene
        return GpuScene(blocks, _display_matrix)
    except Exception:
        logging.exception("Cannot prepare Vulkan buffers, using CPU")
        return None


def _prepare_scene(root, gpu=False):
    """Преобразования и габариты вычисляются один раз для каждой версии XML."""
    blocks = []
    rows = {}
    components = []
    images = {}
    for index, (c, obj, body_id) in enumerate(iter_vehicle_components(root), 1):
        if index % 2048 == 0:
            # Уступаем GIL интерфейсу для анимации и переключения вкладок.
            time.sleep(0.001)
        vp = obj.find("vp")
        if vp is None:
            vp = c.find("vp")
        coords = vp.attrib if vp is not None else {}
        position = _numbers((coords.get(axis, "0") for axis in "xyz"), 3)
        name = c.get("d") or obj.get("d") or "object"
        matrix = IDENTITY
        rotation = c.get("r") or obj.get("r")
        if not rotation and name in DEFAULT_ROTATIONS:
            rotation = default_rotation(name)
        if rotation:
            values = _numbers(rotation.split(","), 9)
            if values is None:
                continue
            matrix = tuple(values[i:i+3] for i in (0, 3, 6))
        if position is None:
            continue
        rows[c] = rows[obj] = len(blocks)
        components.append(c)
        image = None
        if name in BASIC_BLOCKS or name in ("01_block_weight", "door_panel_straight"):
            default_color = Material.BLOCK_PAINT.value
        elif name in SIGNS:
            default_color = "#DADDE5"
            raw = obj.get("gc") or c.get("gc") or _legacy_sign_grid(obj)
            if raw:
                if raw not in images:
                    images[raw] = _sign_image(raw)
                image = images[raw]
        elif name in PIPES:
            default_color = Material.PIPE.value
        elif name in SEATS:
            default_color = Material.UPHOLSTERY.value
        else:
            default_color = "#A8B9C1" if c.get("d") else "#C4CFD2"
        color = _xml_color(obj.get("bc") or c.get("bc", ""), default_color)
        mesh = block_mesh(name, c.get("t"), c.get("wheel_size", obj.get("wheel_size")))
        depth_position, rim_color = position, None
        if mesh is not None and mesh.sort_center is not None:
            # Стекло и шина смещены относительно vp. Учитываем это при сортировке.
            depth_position = tuple(p + sum(a * b for a, b in zip(mesh.sort_center, axis))
                                   for p, axis in zip(position, zip(*_display_matrix(matrix))))
            # Берём только однозначный общий цвет четырёх сторон наружной рамки.
            if obj.get("sc", "").startswith("4,"):
                sides = obj.get("sc").split(",")[1:]
                if len(sides) == 4 and len(set(sides)) == 1:
                    rim_color = _xml_color(sides[0], None)
        blocks.append(Component(name, body_id, position, matrix, color, depth_position, mesh, rim_color, image))
    bounds = []
    if blocks:
        mesh_bounds = {}
        for axis in range(3):
            lo, hi = float("inf"), -float("inf")
            for block in blocks:
                center = block.position[axis]
                if block.mesh is None:
                    half = sum(abs(edge[axis]) for edge in block.matrix) / 2
                    low, high = -half, half
                else:
                    key = block.mesh, block.matrix
                    if key not in mesh_bounds:
                        mesh_bounds[key] = block.mesh.bounds(block.matrix)
                    low, high = mesh_bounds[key][axis]
                # Технические матрицы не должны уменьшать всю модель до точки.
                if high - low > 200:
                    low, high = -0.5, 0.5
                lo, hi = min(lo, center + low), max(hi, center + high)
            bounds.append((lo, hi))
    sign_bytes = sum(image.sizeInBytes() for image in images.values() if image is not None)
    return Scene(blocks, [b.name for b in blocks], rows, components, SceneInstances(blocks),
                 tuple((lo + hi) / 2 for lo, hi in bounds),
                 tuple(max(1, hi - lo) for lo, hi in bounds), _gpu_scene(blocks) if gpu and blocks else None,
                 sign_bytes)
