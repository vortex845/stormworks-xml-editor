/* Optional accelerator for depth_buffer.py. Coordinates are in logical pixels.
   Each instance references one shared record of convex projected polygons. */
#include <stdint.h>
#include <math.h>
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

static int edge(double x, int size) {
    return x < 0.5 ? 0 : x >= size + 0.5 ? size : (int)ceil(x - 0.5);
}

EXPORT void raster(int w, int h, const double *shapes, const double *instances,
                   int count, double *depth, uint32_t *ids, uint8_t *flags) {
    for (int k = 0; k < count; ++k) {
        const double *inst = instances + 5 * k;
        int index = (int)inst[0];
        uint32_t id = 0xff000001u + index;
        double ox = inst[1], oy = inst[2], oz = inst[3];
        const double *p = shapes + (int)inst[4];
        int polygons = (int)*p++;
        for (int f = 0; f < polygons; ++f) {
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
                    flags[index] |= 1;
                    if (z + 1e-7 >= depth[offset]) {
                        depth[offset] = z;
                        ids[offset] = id;
                    } else if (ids[offset] != id) {
                        flags[index] |= 2;
                    }
                }
            }
        }
    }
    for (int i = 0; i < w * h; ++i)
        if (ids[i] != 0xff000000u) flags[ids[i] - 0xff000001u] |= 4;
}
