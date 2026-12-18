#version 440
layout(location=0) in vec3 vertex;
layout(location=1) in vec3 normal;
layout(location=2) in vec4 material;
layout(location=3) in vec3 edges;
layout(location=4) in vec4 originId;
layout(location=5) in vec3 axisX;
layout(location=6) in vec3 axisY;
layout(location=7) in vec3 axisZ;
layout(location=8) in vec3 paint;
layout(location=9) in vec3 rim;
layout(std140,binding=0) uniform Camera {
    vec4 sx;
    vec4 sy;
    vec4 depth;
    vec4 options;
};
layout(location=0) flat out vec4 face;
layout(location=1) out vec3 distanceToEdge;
layout(location=2) flat out vec3 info;

void main() {
    mat3 model = mat3(axisX, axisY, axisZ);
    vec4 point = vec4(originId.xyz + model * vertex, 1.0);
    gl_Position = vec4(dot(sx,point), dot(sy,point), dot(depth,point), 1.0);
    if (material.w == 4.0) {
        gl_Position.xy += vertex.xy * options.zw;
    } else if (material.w == 5.0) {
        vec2 line = vec2(dot(sx.xyz,axisX),dot(sy.xyz,axisX)) / options.zw;
        gl_Position.xy += vec2(-line.y, line.x) * vertex.y * options.zw / max(length(line), 1e-8);
    }
    // Cofactors preserve the geometric normal under shear and negative scales.
    mat3 cof = mat3(cross(axisY,axisZ),cross(axisZ,axisX),cross(axisX,axisY));
    vec3 n = cof * normal;
    n /= max(length(n), 1e-12);
    if (dot(axisX,cof[0]) < 0.0) n = -n;
    vec3 base = material.w == 1.0 ? material.rgb : material.w == 2.0 ? rim : paint;
    float light = 0.82 + 0.32 * dot(n,vec3(-0.25,0.85,0.42));
    face = vec4(base * light, material.w == 3.0 ? 0.38 : 1.0);
    distanceToEdge = edges;
    info = vec3(originId.w, options.x == originId.w ? 1.0 : 0.0, options.y);
}
