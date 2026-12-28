/* Optional accelerator for depth_buffer.py. Coordinates are in logical pixels.
   Each instance references one shared record of convex projected polygons. */
#include <stdint.h>
#include <math.h>
#include <stdlib.h>
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

static int edge(double x, int size) {
    return x < 0.5 ? 0 : x >= size + 0.5 ? size : (int)ceil(x - 0.5);
}

/* Source: world xyz, sort centre xyz, shape index. A separate sort key
   keeps the glass/wheel centre independent of the vp used for depth. */
typedef struct { double id, x, y, z, shape, order; } Projected;

static int compare_depth(const void *a, const void *b) {
    const Projected *p = a, *q = b;
    if (p->order < q->order) return -1;
    if (p->order > q->order) return 1;
    return (p->id > q->id) - (p->id < q->id);
}

EXPORT int project_blocks(int count, const double *source, const double *view,
                          const double *margin, Projected *out) {
    int used = 0;
    const double *c = view + 8;
    for (int i = 0; i < count; ++i, source += 7) {
        int shape = (int)source[6];
        double m = margin[shape];
        double px = view[2] + view[4]*source[0] + view[5]*source[2];
        double py = view[3] + view[6]*source[0] + view[7]*source[1] + view[11]*source[2];
        if (px < -m || px > view[0]+m || py < -m || py > view[1]+m) continue;
        double z = c[0]*source[0] + c[1]*source[1] + c[2]*source[2];
        double order = c[0]*source[3] + c[1]*source[4] + c[2]*source[5];
        out[used++] = (Projected){i, px, py, z, shape, order};
    }
    qsort(out, used, sizeof(*out), compare_depth);
    return used;
}

EXPORT int pack_instances(int count, const Projected *data, const double *offsets, double *out) {
    int used = 0;
    for (int i = 0; i < count; ++i) {
        const Projected *p = data+i;
        double start = offsets[(int)p->shape];
        if (start < 0) continue;
        *out++ = p->id;
        *out++ = p->x;
        *out++ = p->y;
        *out++ = p->z;
        *out++ = start;
        ++used;
    }
    return used;
}

/* The scene stores component IDs. A single mesh stores the winning face's ARGB. */
static void raster_impl(int w, int h, const double *shapes, const double *instances,
                        int count, double *depth, uint32_t *ids, uint8_t *flags,
                        const uint32_t *colors) {
    for (int k = 0; k < count; ++k) {
        const double *inst = instances + 5 * k;
        int index = (int)inst[0];
        uint32_t id = 0xff000001u + index;
        double ox = inst[1], oy = inst[2], oz = inst[3];
        const double *p = shapes + (int)inst[4];
        int polygons = (int)*p++;
        for (int f = 0; f < polygons; ++f) {
            uint32_t value = colors ? colors[f] : id;
            int n = (int)*p++;
            const double *v = p;
            p += 3 * n;
            double ymin = v[1], ymax = v[1];
            for (int i = 1; i < n; ++i) {
                double y = v[i * 3 + 1];
                if (y < ymin) ymin = y;
                if (y > ymax) ymax = y;
            }
            int stop = edge(ymax + oy, h);
            for (int row = edge(ymin + oy, h); row < stop; ++row) {
                double y = row + 0.5 - oy;
                double left = 1e100, right = -1e100, zl = 0, zr = 0;
                const double *a = v + 3 * (n - 1);
                for (const double *b = v; b < p; a = b, b += 3) {
                    if ((a[1] > y) == (b[1] > y)) continue;
                    double t = (y - a[1]) / (b[1] - a[1]);
                    double x = a[0] + t * (b[0] - a[0]);
                    double z = a[2] + t * (b[2] - a[2]);
                    if (x < left) { left = x; zl = z; }
                    if (x > right) { right = x; zr = z; }
                }
                if (right <= left) continue;
                int start = edge(ox + left, w), end = edge(ox + right, w);
                double dz = (zr - zl) / (right - left);
                double z = oz + zl + (start + 0.5 - ox - left) * dz;
                for (int x = start; x < end; ++x, z += dz) {
                    int offset = row * w + x;
                    if (flags) flags[index] |= 1;
                    if (z + 1e-7 >= depth[offset]) {
                        depth[offset] = z;
                        ids[offset] = value;
                    } else if (flags && ids[offset] != id) {
                        flags[index] |= 2;
                    }
                }
            }
        }
    }
}

EXPORT void raster(int w, int h, const double *shapes, const double *instances,
                   int count, double *depth, uint32_t *ids, uint8_t *flags) {
    raster_impl(w, h, shapes, instances, count, depth, ids, flags, NULL);
    for (int i = 0; i < w * h; ++i)
        if (ids[i] != 0xff000000u) flags[ids[i] - 0xff000001u] |= 4;
}

EXPORT void raster_colors(int w, int h, const double *shape, const uint32_t *colors,
                          double *depth, uint32_t *pixels) {
    const double origin[5] = {0};
    raster_impl(w, h, shape, origin, 1, depth, pixels, NULL, colors);
}

/* Vulkan picking stores index + 1 in RGB. Zero is the background. */
EXPORT int count_visible_ids(const uint8_t *rgba, size_t pixels, uint32_t blocks) {
    if (!rgba || blocks > 0xffffffu) return -1;
    uint8_t *seen = calloc((size_t)blocks + 1, sizeof(*seen));
    if (!seen) return -1;
    int total = 0;
    for (size_t i = 0; i < pixels; ++i, rgba += 4) {
        uint32_t id = rgba[0] | (rgba[1] << 8) | (rgba[2] << 16);
        if (id && id <= blocks && !seen[id]) {
            seen[id] = 1;
            ++total;
        }
    }
    free(seen);
    return total;
}
