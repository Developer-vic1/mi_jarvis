shader_type canvas_item;
render_mode blend_add;

uniform vec4 tint : source_color = vec4(0.0, 0.9, 1.0, 1.0);
uniform float intensity : hint_range(0.0, 2.0) = 0.65;
uniform float scan_speed : hint_range(0.0, 4.0) = 0.8;
uniform float line_density : hint_range(20.0, 220.0) = 96.0;

void fragment() {
    vec2 uv = UV;
    float vignette = smoothstep(0.78, 0.10, distance(uv, vec2(0.5)));
    float scan = 0.55 + 0.45 * sin((uv.y + TIME * scan_speed) * line_density);
    float radial = smoothstep(0.58, 0.0, distance(uv, vec2(0.5)));
    COLOR = vec4(tint.rgb, tint.a * intensity * vignette * radial * scan * 0.18);
}
