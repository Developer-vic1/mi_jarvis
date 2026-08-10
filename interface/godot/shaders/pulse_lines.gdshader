shader_type canvas_item;
render_mode blend_add;

uniform vec4 pulse_color : source_color = vec4(1.0, 0.69, 0.0, 1.0);
uniform float speed : hint_range(0.0, 5.0) = 1.2;
uniform float intensity : hint_range(0.0, 2.0) = 0.8;

void fragment() {
    float wave = smoothstep(0.06, 0.0, abs(fract(UV.x * 2.0 - TIME * speed) - 0.5));
    COLOR = vec4(pulse_color.rgb, wave * pulse_color.a * intensity);
}
