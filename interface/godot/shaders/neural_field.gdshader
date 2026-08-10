shader_type canvas_item;
render_mode blend_add;

uniform vec4 primary : source_color = vec4(0.0, 0.55, 1.0, 1.0);
uniform vec4 secondary : source_color = vec4(0.0, 0.9, 1.0, 1.0);
uniform float energy : hint_range(0.0, 1.0) = 0.35;
uniform float distortion : hint_range(0.0, 1.0) = 0.18;

void fragment() {
    vec2 uv = UV - vec2(0.5);
    float r = length(uv);
    float a = atan(uv.y, uv.x);
    float waves = sin(a * 9.0 + TIME * (1.3 + energy * 2.2)) * distortion;
    float ring = smoothstep(0.018, 0.0, abs(r - (0.26 + waves * 0.018 + energy * 0.04)));
    float ring2 = smoothstep(0.014, 0.0, abs(r - (0.41 - waves * 0.014)));
    vec3 c = mix(primary.rgb, secondary.rgb, ring2);
    COLOR = vec4(c, (ring + ring2 * 0.65) * (0.22 + energy * 0.55));
}
