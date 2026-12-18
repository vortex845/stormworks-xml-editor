"""Внеэкранный QRhiWidget. Глубина, модель и карта выбора рисуются Vulkan."""

from array import array
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from struct import pack
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor, QImage, QRhi, QRhiBuffer, QRhiDepthStencilClearValue, QRhiGraphicsPipeline,
    QRhiShaderResourceBinding, QRhiShaderStage, QRhiVertexInputAttribute,
    QRhiVertexInputBinding, QRhiVertexInputLayout, QRhiViewport, QShader, QVector3D,
)
from PySide6.QtWidgets import QRhiWidget

from block_geometry import BlockMesh, GLASS, Material, OUTER_RIM


def _cube():
    faces = []
    for axis in range(3):
        for sign in (1, -1):
            corners = []
            for u, v in ((-1,-1), (1,-1), (1,1), (-1,1)):
                point = [0, 0, 0]
                point[axis] = sign / 2
                point[(axis+1)%3] = u / 2
                point[(axis+2)%3] = v * sign / 2
                corners.append(tuple(point))
            faces.append((axis, corners))
    return BlockMesh.from_polygons(faces)


_CUBE = _cube()
_DOT = BlockMesh.from_polygons([(4, [(x, y, 0) for x, y in
    ((-3, -1), (-1, -3), (1, -3), (3, -1), (3, 1), (1, 3), (-1, 3), (-3, 1))])])
_LINE = BlockMesh.from_polygons([(5, [(0, -.5, 0), (1, -.5, 0), (1, .5, 0), (0, .5, 0)])])
_VERTEX_BYTES = 13 * 4
_INSTANCE_BYTES = 19 * 4


@lru_cache(maxsize=1024)
def _rgb(color):
    return QColor(color).getRgbF()[:3]


def _geometry(mesh, glass, vertices):
    for kind, ids in mesh.faces:
        if (kind == GLASS) != glass:
            continue
        points = [QVector3D(*mesh.vertices[i]) for i in ids]
        normal = QVector3D.normal(points[0], points[1], points[2]).toTuple()
        if isinstance(kind, Material):
            material = (*_rgb(kind.value), 1)
        elif mesh is _DOT or mesh is _LINE:
            material = (0, 0, 0, kind)
        else:
            material = (0, 0, 0, 3 if glass else 2 if kind == OUTER_RIM else 0)
        # У внутренних диагоналей веера отключаем обводку.
        for j in range(1, len(ids)-1):
            for k, idx in enumerate((0, j, j+1)):
                edges = (k == 0, k == 1 or j+2 < len(ids), k == 2 or j != 1)
                vertices.extend((*points[idx].toTuple(), *normal, *material, *edges))


@lru_cache(maxsize=1024)
def _instance_shape(mesh, matrix):
    # Схлопнутый XML-блок не даёт треугольников. Сохраняем возможность
    # выбрать его по маркеру тех же экранных размеров, что и в DepthBuffer.
    zero = (0, 0, 0)
    axis = next((v for v in matrix if any(v)), None)
    if axis is None:
        return _DOT, zero, matrix
    k = max(range(3), key=lambda i: abs(axis[i]))
    if any(v[i]*axis[k] != v[k]*axis[i] for v in matrix for i in range(3)):
        return mesh, zero, matrix
    points = [tuple(sum(a*b for a, b in zip(p, row)) for row in zip(*matrix)) for p in mesh.vertices]
    a, b = min(points), max(points)
    return _LINE, a, (tuple(y-x for x, y in zip(a, b)), zero, zero)


class GpuScene:
    """Одна сетка на тип блока, один набор атрибутов на экземпляр."""

    def __init__(self, blocks, display_matrix):
        groups = defaultdict(list)
        for i, b in enumerate(blocks):
            mesh, delta, axes = _instance_shape(b.mesh or _CUBE, display_matrix(b.matrix))
            groups[mesh].append((i, delta, axes))
        vertices, instances = array("f"), array("f")
        self.draws = []
        for mesh, indices in groups.items():
            offset = len(instances) * 4
            for i, delta, (a, c, d) in indices:
                b = blocks[i]
                origin = tuple(x+y for x, y in zip(b.position, delta))
                instances.extend((*origin, i+1, *a, *c, *d, *_rgb(b.color), *_rgb(b.rim_color or b.color)))
            for glass in (False, True):
                first = len(vertices) * 4
                _geometry(mesh, glass, vertices)
                count = (len(vertices)*4-first)//_VERTEX_BYTES
                if count:
                    self.draws.append((glass, first, offset, count, len(indices)))
        self.draws.sort(key=lambda item: item[0])
        self.vertices, self.instances = vertices.tobytes(), instances.tobytes()


class VulkanView(QRhiWidget):
    """Qt владеет устройством. Один кадр возвращается в компоновщик QWidget."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_DontShowOnScreen)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setApi(QRhiWidget.Api.Vulkan)
        self.failure = None
        self.renderFailed.connect(self._failed)
        self.resources = []
        self.scene = None
        self.upload = False
        self.camera = bytes(64)
        self.ids = None

    def _failed(self):
        self.failure = "Vulkan initialization failed"

    def _create(self, obj):
        if obj is None or not obj.create():
            raise RuntimeError("QRhi resource creation failed")
        self.resources.append(obj)
        return obj

    def releaseResources(self):
        for resource in reversed(self.resources):
            resource.destroy()
        self.resources.clear()
        self.ids = None

    def initialize(self, cb):
        try:
            self.releaseResources()
            self._build()
        except Exception as error:
            self.failure = str(error)

    def _build(self):
        rhi = self.rhi()
        self.device = rhi
        if rhi.backend() != QRhi.Implementation.Vulkan:
            raise RuntimeError("Vulkan backend unavailable")
        vertex = QRhiBuffer.UsageFlag.VertexBuffer
        self.vertices = self._create(rhi.newBuffer(QRhiBuffer.Type.Immutable, vertex, len(self.scene.vertices)))
        self.instances = self._create(rhi.newBuffer(QRhiBuffer.Type.Immutable, vertex, len(self.scene.instances)))
        self.uniforms = self._create(rhi.newBuffer(QRhiBuffer.Type.Dynamic, QRhiBuffer.UsageFlag.UniformBuffer, 64))
        self.bindings = rhi.newShaderResourceBindings()
        binding = QRhiShaderResourceBinding
        self.bindings.setBindings([binding.uniformBuffer(0, binding.StageFlag.VertexStage, self.uniforms)])
        self._create(self.bindings)
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(_VERTEX_BYTES),
                            QRhiVertexInputBinding(_INSTANCE_BYTES, QRhiVertexInputBinding.Classification.PerInstance)])
        attr = QRhiVertexInputAttribute
        attrs = []
        for slot, sizes in enumerate(((3, 3, 4, 3), (4, 3, 3, 3, 3, 3))):
            offset = 0
            for n in sizes:
                fmt = attr.Format.Float3 if n == 3 else attr.Format.Float4
                attrs.append(attr(slot, len(attrs), fmt, offset))
                offset += 4*n
        layout.setAttributes(attrs)
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets" / "shaders"
        stages = []
        for suffix, kind in (("vert", QRhiShaderStage.Type.Vertex), ("frag", QRhiShaderStage.Type.Fragment)):
            shader = QShader.fromSerialized((root / f"vehicle.{suffix}.qsb").read_bytes())
            if not shader.isValid():
                raise RuntimeError(f"Invalid shader {suffix}")
            stages.append(QRhiShaderStage(kind, shader))
        pipeline = rhi.newGraphicsPipeline()
        pipeline.setShaderStages(stages)
        pipeline.setVertexInputLayout(layout)
        pipeline.setShaderResourceBindings(self.bindings)
        pipeline.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        pipeline.setDepthTest(True)
        pipeline.setDepthWrite(True)
        pipeline.setDepthOp(QRhiGraphicsPipeline.CompareOp.LessOrEqual)
        blend = QRhiGraphicsPipeline.TargetBlend()
        blend.enable = True
        pipeline.setTargetBlends([blend])
        self.pipeline = self._create(pipeline)
        self.upload = True

    def render(self, cb):
        if self.failure:
            return
        started = False
        try:
            if not self.resources:
                self._build()
            if self.rhi() != self.device:
                raise RuntimeError("QRhi device changed")
            batch = self.rhi().nextResourceUpdateBatch()
            if self.upload:
                batch.uploadStaticBuffer(self.vertices, self.scene.vertices)
                batch.uploadStaticBuffer(self.instances, self.scene.instances)
                self.upload = False
            batch.updateDynamicBuffer(self.uniforms, 0, self.camera)
            target = self.renderTarget()
            size = target.pixelSize()
            cb.beginPass(target, QColor(0, 0, 0, 0), QRhiDepthStencilClearValue(1, 0), batch)
            started = True
            cb.setGraphicsPipeline(self.pipeline)
            cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
            cb.setShaderResources(self.bindings)
            for _, start, offset, count, instances in self.scene.draws:
                cb.setVertexInput(0, [(self.vertices, start), (self.instances, offset)])
                cb.draw(count, instances)
        except Exception as error:
            self.failure = str(error)
        finally:
            if started:
                cb.endPass()

    def _read(self):
        frame = self.grabFramebuffer()
        if self.failure or frame.isNull():
            raise RuntimeError(self.failure or "Empty Vulkan frame")
        return frame

    def draw(self, scene, view, projection, moving):
        if self.scene is not scene:
            if self.resources:
                self.releaseResources()
            self.scene = scene
        self.resize(view.size())
        origin, basis, camera, unit, _ = projection
        sx, sy = 2/view.width(), 2/view.height()
        scale = 0.45 / max(1, sum(view.extent))
        center = sum(a*b for a, b in zip(view.center, camera.toTuple()))
        edge = 0 if moving else min(1.25, unit / 12)
        self.camera = pack("16f", *(p.x()*sx for p in basis), origin.x()*sx-1,
                           *(p.y()*sy for p in basis), origin.y()*sy-1,
                           *(-v*scale for v in camera.toTuple()), 0.5+center*scale,
                           view.selected+1, edge, sx, sy)
        self.ids = None
        # Невидимое окно с собственным backing store удерживает одно устройство
        # между grabFramebuffer. Без show() Qt может заменять QRhi на каждом кадре.
        if not self.isVisible():
            self.show()
        if self.failure:
            raise RuntimeError(self.failure)
        return self._read()

    def id_image(self):
        if self.ids is None:
            previous = self.camera
            try:
                self.camera = previous[:48] + pack("2f", 0, -1) + previous[56:]
                self.ids = self._read().convertToFormat(QImage.Format_RGBA8888)
            finally:
                self.camera = previous
        return self.ids

    def pick(self, point):
        ids = self.id_image()
        x, y = int(point.x()*ids.width()/self.width()), int(point.y()*ids.height()/self.height())
        if ids.valid(x, y):
            r, g, b, _ = ids.pixelColor(x, y).getRgb()
            index = r + (g << 8) + (b << 16)
            if index:
                return index-1
        return None

    def count_visible(self):
        colors = set(self.id_image().constBits().cast("I"))
        colors.discard(0)
        return len(colors)

    def cache_bytes(self):
        size = len(self.scene.vertices) + len(self.scene.instances)
        return size + (self.ids.sizeInBytes() if self.ids is not None else 0)
