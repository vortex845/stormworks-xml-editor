#version 440
layout(location=0) flat in vec4 face;
layout(location=1) in vec3 distanceToEdge;
layout(location=2) flat in vec3 info;
layout(location=3) in vec2 cell;
layout(location=4) flat in vec3 tile;
layout(binding=1) uniform sampler2D signs;
layout(location=0) out vec4 color;
void main() {
    if (info.z < 0.0) {
        uint id = uint(info.x);
        color = vec4(vec3(id & 255u, (id >> 8u) & 255u, id >> 16u) / 255.0, 1.0);
        return;
    }
    // Line width is constant for the entire pass. Skip derivatives without outlines.
    float edge = 0.0;
    if (info.z > 0.0) {
        vec3 d = distanceToEdge / max(fwidth(distanceToEdge), vec3(0.00001));
        edge = 1.0 - smoothstep(0.0, max(0.01,info.z), min(d.x,min(d.y,d.z)));
    }
    vec3 rgb = face.rgb;
    if (tile.x >= 0.0) {
        // The very last texel belongs to this tile even at a shared edge.
        ivec2 texel = ivec2(tile.xy) + ivec2(clamp(cell, vec2(0.0), vec2(tile.z - 1.0)));
        rgb = texelFetch(signs, texel, 0).rgb;
    } else if (face.a < 1.0) {
        float shine = smoothstep(0.82,1.0,sin((gl_FragCoord.x+gl_FragCoord.y*1.3)*0.065));
        rgb = mix(vec3(0.48,0.79,0.95),vec3(1),shine*0.7);
    } else if (info.z > 0.0) {
        rgb = mix(rgb, vec3(0.13,0.17,0.19), edge*0.45);
    }
    if (info.y > 0.5) {
        rgb = mix(rgb,vec3(0.16,0.85,0.56),0.55);
    }
    color = vec4(rgb * face.a, face.a);
}
