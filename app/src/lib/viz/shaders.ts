// Shared song palette and motion, followed by feedback and a dithered screen pass.
import { FIREWORKS, LIGHTS, PARTY_HEAD, TIDE, TUNNEL } from "./party";

export const VERT = `#version 300 es
void main() {
  vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
  gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}`;

const HEAD = `#version 300 es
precision highp float;
uniform vec2 uRes;
uniform float uTime, uBass, uMid, uHigh, uBeat, uPhase, uBar, uSection;
uniform float uWave, uThick, uGlow, uContrast, uLayers, uBars, uBarW;
uniform float uRotation, uSeed, uStars, uShimmer;
uniform float uWeave, uPetals, uRipple, uHit, uHitAge, uForce;
uniform float uB[24];
uniform vec3 uC1, uC2, uC3, uC4, uC5;
uniform vec2 uDriftOffset;
out vec4 o;
const float TAU = 6.28318530718;
${PARTY_HEAD}
// Delayed spring travelling along the material. The camera stays fixed.
float swell(float distanceFromKick) {
  float age = max(0.0, uHitAge - 0.14 * distanceFromKick);
  return uForce * smoothstep(0.0, 0.046, age) * sin(27.0 * age)
    * exp(-6.8 * age) * (1.0 - smoothstep(0.19, 0.26, uHitAge));
}
float band(float x) {
  float f = clamp(x, 0.0, 1.0) * 23.0;
  int i = int(floor(f));
  return mix(uB[i], uB[min(i + 1, 23)], smoothstep(0.0, 1.0, fract(f)));
}
float h11(float n) { return fract(sin(n * 127.1) * 43758.5453); }
vec2 h22(vec2 p) { p = vec2(dot(p, vec2(127.1, 311.7)), dot(p, vec2(269.5, 183.3))); return fract(sin(p) * 43758.5453); }
float vn(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  float a = h11(i.x + i.y * 57.0), b = h11(i.x + 1.0 + i.y * 57.0), c = h11(i.x + (i.y + 1.0) * 57.0), d = h11(i.x + 1.0 + (i.y + 1.0) * 57.0);
  return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
vec3 tone(float k, float v) {
  vec3 c = mix(uC1, uC4, smoothstep(0.03, 0.22, k));
  c = mix(c, uC2, smoothstep(0.22, 0.46, k));
  c = mix(c, uC5, smoothstep(0.64, 0.83, k));
  return mix(c, uC3, smoothstep(0.83, 1.0, k)) * v;
}
vec4 finishScene(vec3 light) {
  float lift = 0.84 + 0.32 * uSection;
  vec3 c = max(light, vec3(0.0));
  vec3 night = vec3(0.014, 0.016, 0.022) + 0.034 * uC4;
  return vec4(night + c * lift * mix(vec3(1.0), clamp(c * 3.0, 0.0, 1.6), uContrast - 1.0), 1.0);
}
vec3 sky(vec2 p) {
  vec3 light = vec3(0.0);
  for (int l = 0; l < 2; l++) {
    float z = float(l), scale = 20.0 + z * 17.0;
    vec2 q = p * scale + uDriftOffset * (0.18 + z * 0.32) + vec2(0.7, -0.5) * uSeed;
    vec2 id = floor(q);
    vec2 r = h22(id + z * 9.0);
    float tw = 0.65 + 0.35 * sin(uShimmer * (1.3 + 2.1 * r.x) + r.y * TAU);
    float d = length(fract(q) - 0.5 - (r - 0.5) * 0.66);
    float size = max(scale * 1.15 / uRes.y, (0.024 + 0.045 * r.x) / (1.0 + 0.22 * z));
    float star = 1.0 - smoothstep(0.0, size, d);
    float visible = smoothstep(r.y - 0.045, r.y + 0.045, uStars);
    light += mix(uC2, uC3, r.x) * visible * tw * (star + 0.1 * exp(-d * 23.0));
  }
  return light * (0.3 + 0.33 * uHigh + 0.16 * uBar) * uGlow;
}
`;

/** Silk: layered translucent ribbons that flow like the PlayStation menu waves. The middle of the
 *  screen carries the bass and the edges carry the highs, so the spectrum shapes the silk. */
const SILK = `
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  float asp = uRes.x / uRes.y;
  float t = uTime;
  vec3 col = mix(uC4 * 0.04, uC2 * 0.14, smoothstep(0.0, 1.0, uv.y * 0.8 + 0.1 * sin(uv.x * 2.0 + t * 0.2)));
  col += tone(0.5, 0.20) * exp(-length((uv - vec2(0.5, 0.18)) * vec2(1.0, 1.6)) * 2.4) * (0.55 + 0.6 * uBass);
  col += sky(vec2(uv.x * asp, uv.y));
  float x = abs(uv.x - 0.5) * 1.7;
  float spec = (band(x - 0.035) + band(x) + band(x + 0.035)) / 3.0;
  float aa = 1.25 / uRes.y;
  float loom = (uv.x - 0.5) * (4.0 + 5.0 * uRipple) - t * 0.34 + uSeed * TAU;
  for (int i = 0; i < 9; i++) {
    float fi = float(i);
    float weight = smoothstep(fi, fi + 1.0, uLayers);
    if (weight <= 0.0) break;
    float k = fi / (uLayers - 1.0);
    float react = band(0.04 + k * 0.7);
    float ph = fi * 1.84 + uSeed * (1.6 + k);
    float amp = uWave * (0.067 + 0.027 * sin(ph) + 0.044 * react + 0.007 * uBeat);
    float arc = uv.x * (2.9 + 0.29 * fi) + t * (0.29 + 0.042 * fi) + ph;
    float fold = uv.x * (5.6 - 0.18 * fi) - t * (0.24 + 0.024 * fi) + ph * 1.65;
    float y = 0.265 + k * 0.43 + amp * (sin(arc) + 0.62 * sin(fold))
              + 0.038 * spec * (1.0 - x) * (1.0 - k * 0.6);
    // At high weave the strands cross in a common waist and fan apart again.
    float braid = 0.5 + 0.095 * sin(loom) + (k - 0.5) * 0.49 * cos(loom + k * 1.4)
      + amp * 0.48 * sin(fold + 1.5 * k);
    y = mix(y, braid, 0.86 * uWeave);
    float wave = swell(x + 0.26 * k);
    y += wave * (0.17 * (k - 0.5) + 0.082 * sin(loom + k * 4.0));
    // Each kick leaves the middle and runs out along the ribbons, spreading them as it passes.
    float gone = 0.07 + 0.72 * x + 0.05 * k;
    float kick = 0.2 * (trail(gone - 0.06) + trail(gone + 0.06)) + 0.3 * (trail(gone - 0.025) + trail(gone + 0.025));
    y += kick * uWave * (0.115 * (k - 0.42) + 0.030 * sin(fi * 2.4 + loom)) * (1.0 - 0.45 * x);
    float w = uThick * (0.052 + 0.034 * cos(arc - fold) + 0.018 * react);
    float d = uv.y - y;
    float edge = abs(d);
    float silk = exp(-edge / (w * (d < 0.0 ? 1.0 : 0.27)));
    float rim = 1.0 - smoothstep(0.0, max(aa, 0.00155 * uThick), edge);
    float threads = d * (4.0 + uRipple * 3.0) / w;
    float thread = (1.0 - smoothstep(0.0, 0.24, abs(fract(threads) - 0.5)))
      * (1.0 - smoothstep(0.12, 0.52, fwidth(threads))) * exp(-abs(d) / w);
    vec3 c = tone(k + 0.106 * sin(arc + t * 0.12), 1.0);
    float sheen = 0.57 + 0.25 * cos(fold) + 0.18 * react + 0.24 * abs(wave) + 0.42 * kick + 0.3 * uDrop;
    col *= 1.0 - 0.23 * weight * silk;
    col += weight * sheen * (c * (0.43 * silk + 0.16 * thread)
      + mix(c, uC3, 0.24) * uGlow * (0.4 * rim + 0.28 * exp(-edge * 135.0)) * (0.84 + 0.16 * uBeat));
  }
  o = finishScene(col);
}`;

/** Halo: a ring of bars around a breathing core, the spectrum mirrored left and right, with a
 *  shock ring leaving on every beat. */
const HALO = `
void main() {
  float span = min(uRes.x, uRes.y);
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / span;
  float r = length(p);
  float a = atan(p.y, p.x) / TAU + 0.25 + uRotation;
  vec3 col = tone(0.0, 0.05) + tone(0.5, 0.20) * exp(-r * 2.3) * (0.55 + 0.5 * uBass);
  col += sky(p) * smoothstep(0.22, 0.6, r) * 0.45;
  float N = uBars;
  float seg = (fract(a) - 0.5) * N;
  float m = abs(floor(seg) + 0.5) * 2.0 / N;
  float v = band(m * 0.96);
  float angle = a * TAU;
  float flower = mix(sin(3.0 * angle + uTime * 0.31), cos(5.0 * angle - uTime * 0.23), uRipple);
  float lace = sin(8.0 * angle + uTime * 0.49 + 1.4 * flower);
  float form = uPetals * (0.038 * flower + 0.012 * lace * (0.35 + uMid));
  float rebound = swell(abs(fract(a) * 2.0 - 1.0));
  float r0 = 0.20 + 0.016 * uBass + 0.008 * uBeat + form + 0.015 * uHit
    + 0.033 * rebound * cos(4.0 * angle + uTime);
  float len = 0.012 + (0.218 - 0.028 * uPetals) * pow(v, 1.25);
  float tOff = (fract(seg) - 0.5) * TAU * max(r, 0.001) / N;
  float rr = r - r0;
  vec2 q = vec2(tOff, rr - clamp(rr, 0.0, len));
  float w = uBarW;
  float d = length(q) - w;
  float aa = 0.95 / span;
  float bar = 1.0 - smoothstep(-aa, aa, d);
  float glow = exp(-max(d, 0.0) * 55.0);
  vec3 bc = tone(clamp(m * 1.1, 0.0, 1.0), 1.0);
  vec3 tips = mix(bc, uC5, smoothstep(0.65, 1.0, rr / len) * (0.3 + 0.5 * v));
  col += mix(tips, vec3(1.0), 0.12) * bar * (0.6 + 0.4 * v);
  col += bc * glow * uGlow * 0.145 * (0.4 + v);
  // Core: a soft lens with a bright rim.
  float inner = clamp(r / r0, 0.0, 1.0);
  // A second fine contour turns inside the core, independent of the meter.
  float orbit = r - 0.142 + form * 0.54 - (0.006 + 0.013 * uRipple) * sin(2.0 * angle - uTime * 0.43);
  float filament = exp(-abs(orbit) / max(aa, 0.0014));
  col += uC3 * (filament * 0.28 + exp(-abs(orbit) * 70.0) * 0.09) * (0.42 + uMid);
  col += tone(0.7, 1.0) * (1.0 - smoothstep(-aa, aa, rr)) * (pow(inner, 3.0) * (0.34 + 0.5 * uBass) + 0.05 + 0.03 * sin(uTime * 0.5));
  col += tone(0.2, 1.0) * (1.0 - smoothstep(-aa, aa, rr)) * exp(-length(p - vec2(-0.05, 0.06)) * 22.0) * 0.14;
  col += mix(tone(0.3, 1.0), vec3(1.0), 0.5) * exp(-abs(r - (r0 - 0.012)) / max(aa, 0.0035)) * (0.62 + 0.25 * uBeat) * uGlow;
  // Echo ring and the shock leaving on the beat.
  col += tone(0.5, 1.0) * exp(-abs(r - (0.39 + form * 0.75 + 0.02 * uMid)) * 110.0) * 0.11;
  for (int i = 0; i < 3; i++) {
    float fi = float(i), out_ = 0.44 + 0.095 * fi, kick = trail(0.10 + 0.13 * fi + 0.10 * abs(sin(angle * 2.0 + fi)));
    float dd = abs(r - out_ - 0.050 * kick * (0.6 + 0.4 * cos((4.0 + 2.0 * fi) * angle + uTime * 0.4)) - 0.05 * uDrop);
    col += tone(0.35 + 0.28 * fi, 1.0) * (0.05 + 0.95 * kick * kick + 0.5 * uDrop) * uGlow * (0.55 * (1.0 - smoothstep(0.0, max(2.0 * aa, 0.0022), dd)) + 0.20 * exp(-dd * 70.0)) * (1.0 - 0.2 * fi);
  }
  float sr = r0 + 0.03 + 0.33 * uPhase;
  col += tone(0.6, 1.0) * exp(-abs(r - sr) * 90.0) * (1.0 - uPhase) * (1.0 - uPhase) * 0.34 * uBeat;
  // A far ring of dots turning slowly the other way.
  float da = fract(a * 120.0 - uTime * 0.02) - 0.5;
  float dr = exp(-abs(r - 0.62) * 90.0);
  col += tone(0.9, 1.0) * (1.0 - smoothstep(0.0, 0.18, abs(da))) * dr * 0.2 * (0.4 + uHigh);
  o = finishScene(col);
}`;

/** Aurora: curtains of light under a field of stars. Their height follows the low and mid bands. */
const AURORA = `
float fbm(vec2 p) {
  float s = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++) { s += a * vn(p); p = p * 2.03 + 11.7; a *= 0.5; }
  return s;
}
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  float asp = uRes.x / uRes.y;
  float t = uTime;
  vec3 col = mix(tone(0.0, 0.05), tone(0.6, 0.14), pow(1.0 - uv.y, 1.6));
  col += sky(vec2(uv.x * asp, uv.y));
  for (int i = 0; i < 4; i++) {
    float fi = float(i), k = fi / 3.0;
    float react = band(0.05 + k * 0.5);
    float x = uv.x * asp * (1.1 + 0.2 * fi) + 0.4 * uSeed;
    float wob = fbm(vec2(x * 0.8 + t * 0.07 * (1.0 + fi * 0.3), fi * 5.0 + t * 0.05));
    float top = 0.38 + 0.11 * fi + (wob - 0.5) * 0.55 + 0.085 * react + 0.012 * uBeat + 0.11 * trail(0.04 + abs(uv.x - 0.5) * 1.1 + 0.1 * k)
      + 0.094 * swell(abs(uv.x - 0.5) * 1.6 + k * 0.23);
    float curtain = exp(-abs(uv.y - top) * 4.3) * smoothstep(0.0, 0.15, uv.y);
    float bend = x + uWeave * (uv.y - top) * sin(3.0 * x + t * 0.24 + fi) * 0.38;
    float rays = 0.46 + 0.38 * vn(vec2(bend * 22.0 + fi * 3.0, t * 0.25 + fi))
      + 0.16 * vn(vec2(bend * 104.0, fi + t * 0.32));
    float fold = 0.6 + 0.4 * sin(x * 3.0 + wob * 6.0 + t * 0.3 + fi);
    float rim = exp(-abs(uv.y - top) * 28.0);
    col += tone(k + 0.16 * sin(bend * 3.0 + t * 0.24), 1.0) * curtain * rays * fold * (0.26 + 0.32 * react)
      + mix(tone(k, 1.0), uC3, 0.3) * rim * 0.17 * (0.5 + react) * uGlow;
  }
  col += tone(0.8, 0.5) * exp(-uv.y * 9.0) * (0.15 + 0.4 * uBass);
  o = finishScene(col);
}`;

/** Fixed level scale. Only the light below the trace dances independently. */
const SPECTRUM = `
uniform vec4 uHistory[48];
float sampleDb(int i, int row) {
  i = clamp(i, 0, 23);
  if (row < 0) return uB[i];
  return uHistory[row * 6 + i / 4][i % 4];
}
// Cubic slopes flatten at peaks so an interpolated point cannot exceed the meter.
float slope(float a, float b) {
  return a * b <= 0.0 ? 0.0 : 2.0 * a * b / (a + b);
}
float trace(float bin, int row) {
  int i = int(floor(bin));
  float a = sampleDb(i - 1, row), b = sampleDb(i, row);
  float c = sampleDb(i + 1, row), d = sampleDb(i + 2, row);
  float t = fract(bin);
  float v = mix(b, c, t * t * (3.0 - 2.0 * t))
    + t * (1.0 - t) * mix(slope(b - a, c - b), -slope(c - b, d - c), t);
  return clamp((v + 90.0) / 102.0, 0.0, 1.0);
}
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  float x = (uv.x - 0.08) / 0.84;
  float bin = x * 24.0 - 0.5;
  float level = trace(bin, -1);
  float y = 0.28 + level * 0.52;
  float d = uv.y - y;
  float px = 1.0 / uRes.y;
  float aa = max(fwidth(d), px);
  float mask = smoothstep(-0.015, 0.015, x) * (1.0 - smoothstep(0.985, 1.015, x));
  float z = clamp(x, 0.0, 1.0);
  vec3 c = tone(z, 1.0);
  vec3 col = c * (0.024 + 0.05 * exp(-abs(d) * 5.0));
  col += sky(vec2(uv.x * uRes.x / uRes.y, uv.y)) * 0.25;
  // Divisions sit halfway between the filter centres of adjacent ranges.
  float divider = min(min(abs(bin - 1.5), abs(bin - 7.5)), min(abs(bin - 9.5), abs(bin - 15.5)));
  float grid = 1.0 - smoothstep(0.0, 1.4 * fwidth(bin), divider);
  col += uC3 * 0.17 * grid * smoothstep(0.24, 0.32, uv.y) * (1.0 - smoothstep(0.79, 0.86, uv.y));
  float dots = length(vec2((fract(bin + 0.5) - 0.5) * 0.035 * uRes.x / uRes.y, d));
  float bead = 1.0 - smoothstep(0.003, 0.003 + aa * 1.5, dots);
  float core = 1.0 - smoothstep(0.0007, 0.0007 + aa * 1.25, abs(d));
  float shine = exp(-abs(d) * 86.0);
  vec3 wake = vec3(0.0);
  for (int i = 0; i < 8; i++) {
    float k = float(i + 1) / 8.0;
    float past = trace((bin - 11.5) * (1.0 - k * 0.13) + 11.5, i);
    float wave = swell(z * 0.75 + k * 0.34);
    float delta = uv.y - (0.28 + past * (0.52 - k * (0.255 + 0.13 * wave)));
    float stroke = exp(-abs(delta) / max(0.0012, fwidth(delta)));
    wake += mix(c, uC1, k) * past * (1.0 - k * 0.9) * (0.65 * stroke + 0.10 * exp(-abs(delta) * 55.0));
  }
  col += mask * (wake + c * level * 0.38 * exp(-abs(d) * 16.0)
    + mix(c, uC3, 0.28) * uGlow * (0.50 * shine + 0.78 * core)
    + mix(uC3, vec3(1.0), 0.78) * bead);
  o = finishScene(col);
}`;

/** Orbit: narrow strands wind around a tilted, breathing star cluster. */
const ORBIT = `
void main() {
  float span = min(uRes.x * 0.90, uRes.y);
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / span;
  float t = uTime * 0.32;
  float r = length(p);
  vec3 col = sky(p) + uC4 * exp(-4.2 * r) * 0.24;
  float px = 1.15 / span;
  for (int i = 0; i < 8; i++) {
    float k = float(i) / 7.0;
    float tilt = (k - 0.5) * (1.0 + uWeave * 2.5) + 0.34 * sin(t + k) + uSeed * 2.0;
    vec2 v = mat2(cos(tilt), sin(tilt), -sin(tilt), cos(tilt)) * p;
    v.y *= 1.5 + 0.8 * cos(t * 0.7 + 4.0 * k);
    float a = atan(v.y, v.x);
    float phase = a + t * (1.0 + k) + k * TAU;
    float radius = 0.119 + 0.176 * k + band(k) * 0.073 + 0.029 * swell(k);
    radius += 0.025 * uWave * sin(3.0 * phase) + 0.011 * cos(5.0 * a - t);
    float d = abs(length(v) - radius);
    float aa = max(px, fwidth(d));
    float trail = pow(0.5 + 0.5 * cos(phase), 5.0);
    vec3 c = tone(k, 1.0);
    col += c * (0.31 + 0.66 * trail) * (exp(-d / aa) + 0.35 * exp(-d * 108.0));
    float star = length(vec2(d, radius * sin(phase)));
    col += mix(c, uC3, 0.6) * trail * uGlow * (exp(-star * 77.0) + exp(-star * 280.0));
  }
  col += uC5 * exp(-r * 18.0) * (0.35 + 0.38 * uBass) + uC3 * exp(-r * 94.0) * (0.6 + uBeat);
  o = finishScene(col);
}`;

export const SCENES = [
  { id: "silk", name: "Silk", src: HEAD + SILK },
  { id: "halo", name: "Halo", src: HEAD + HALO },
  { id: "aurora", name: "Aurora", src: HEAD + AURORA },
  { id: "spectrum", name: "Spectrum", src: HEAD + SPECTRUM },
  { id: "orbit", name: "Orbit", src: HEAD + ORBIT },
  { id: "tide", name: "Tide", src: HEAD + TIDE },
  { id: "lights", name: "Lights", src: HEAD + LIGHTS },
  { id: "tunnel", name: "Tunnel", src: HEAD + TUNNEL },
  { id: "fireworks", name: "Fireworks", src: HEAD + FIREWORKS },
] as const;

/** The transition effects. The previous finished frame comes back in slightly enlarged and faded
 *  (trails), the new scene is split into colour channels (aber), smeared outwards (blur) and
 *  sliced sideways (jit). */
export const POST = `#version 300 es
precision highp float;
uniform sampler2D uScene, uPrev;
uniform vec2 uRes;
uniform float uTime, uAber, uBlur, uJit, uTrail, uZoom, uDesat, uFirst, uHold;
uniform float uMove, uVariation, uProgress, uEnvelope, uDropAge, uDropPower;
uniform vec3 uLight;
out vec4 o;
float h11(float n) { return fract(sin(n * 127.1) * 43758.5453); }
mat2 turn(float a) { return mat2(cos(a), sin(a), -sin(a), cos(a)); }
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  vec2 c = uv - 0.5;
  float light = 0.0;
  vec2 prism = uv;
  float fold = 0.0;
  if (uEnvelope > 0.0) {
    vec2 aspect = vec2(uRes.x / uRes.y, 1.0);
    vec2 p = c * aspect;
    float r = length(p), t = uProgress, e = uEnvelope * uEnvelope;
    float aa = max(0.0016, 1.4 / uRes.y);
    float sweep = uv.x + 0.21 * c.y - mix(-0.2, 1.2, t);
    float front = r - t * length(aspect) * 0.51;
    if (uMove == 0.0) {
      // Blends: a travelling sheet of refracted light.
      float lens = exp(-24.0 * sweep * sweep);
      p.y += 0.033 * e * lens * sin(7.0 * p.y + t * 5.0);
      light = 0.09 * lens;
    } else if (uMove == 1.0) {
      // Echo: twist the picture, with concentric copies in its wake.
      p = turn(0.28 * e * exp(-2.2 * r)) * p;
      p *= 1.0 + 0.021 * e * sin(29.0 * front);
      light = 0.10 * exp(-22.0 * abs(front));
    } else if (uMove == 2.0) {
      float focus = exp(-46.0 * front * front);
      p *= 1.0 - 0.075 * focus * e;
      light = 0.13 * focus;
    } else if (uMove == 3.0) {
      // Scratches slide strips continuously instead of replacing random rows.
      float row = floor(uv.y * 26.0);
      p.x += uJit * 0.064 * sin(row * 1.7 + t * 15.0) * h11(row);
      light = 0.1 * exp(-46.0 * abs(sweep + 0.12 * sin(row)));
    } else {
      p *= 1.0 + 0.11 * e * exp(-18.0 * abs(front));
      light = 0.18 * exp(-abs(front) / (aa * 2.0)) + 0.09 * exp(-28.0 * abs(front));
    }

    // Occasional accents use the same timeline on both screens.
    if (uVariation == 1.0) {
      // Prism: six folding reflections, then back to the original projection.
      float a = atan(p.y, p.x) + 1.6 * t;
      float facet = abs(mod(a + 0.52359878, 1.04719755) - 0.52359878);
      vec2 mirror = r * vec2(cos(facet + t), sin(facet + t)) / aspect;
      prism = 1.0 - abs(mod(0.5 + mirror, 2.0) - 1.0);
      fold = e * e;
    } else if (uVariation == 2.0) {
      // Comets: staggered streaks fly out from the centre.
      float ray = (atan(p.y, p.x) + 3.14159265) * 19.098593;
      float id = floor(ray);
      float tail = (t * 1.5 - h11(id) * 0.65) - r;
      float width = abs(fract(ray) - 0.5) * r / 19.098593;
      light += 0.65 * exp(-width / aa) * exp(-max(tail, 0.0) * 8.0)
        * smoothstep(-0.015, 0.0, tail) * smoothstep(0.08, 0.28, r);
    } else if (uVariation == 3.0) {
      // Iris: two counter-rotating scalloped rims around an expanding portal.
      float a = atan(p.y, p.x);
      float rim = front + 0.05 * sin(6.0 * a + t * 5.0);
      float second = front + 0.05 * cos(6.0 * a - t * 5.0);
      float dist = min(abs(rim), abs(second));
      p = turn(0.46 * e * (1.0 - smoothstep(-0.08, 0.08, rim))) * p;
      light += 0.46 * exp(-dist / aa) + 0.12 * exp(-dist * 50.0);
    }
    c = p / aspect;
    light *= e;
  }
  if (uDropPower > 0.0) {
    // The drop: a pressure wave bends the picture on its way out, with light bursting behind it.
    vec2 aspect = vec2(uRes.x / uRes.y, 1.0), p = c * aspect;
    float r = length(p), front = r - 1.35 * (1.0 - exp(-1.9 * uDropAge)), e = uDropPower * exp(-2.3 * uDropAge);
    float ring = exp(-9.0 * abs(front));
    c = p * (1.0 - 0.15 * e * ring * clamp(front * 16.0, -1.0, 1.0)) / aspect;
    float ray = pow(0.5 + 0.5 * sin(atan(p.y, p.x) * 14.0 + 5.0 * h11(floor(uDropPower * 97.0))), 5.0)
      + pow(0.5 + 0.5 * sin(atan(p.y, p.x) * 23.0 - 1.4 * uDropAge), 9.0);
    light += e * (0.34 * exp(-60.0 * abs(front)) + 0.12 * ring + 0.20 * ray * exp(-1.8 * r) * smoothstep(0.0, 0.12, r));
  }
  vec2 u = 0.5 + c * (1.0 - uZoom);
  vec3 col;
  if (uBlur + uAber < 0.0006) {
    col = texture(uScene, u).rgb;
  } else {
    col = vec3(0.0);
    for (int k = 0; k < 6; k++) {
      float s = float(k) / 5.0;
      vec2 off = c * (uBlur * s);
      col.r += texture(uScene, u - off - c * uAber).r;
      col.g += texture(uScene, u - off).g;
      col.b += texture(uScene, u - off + c * uAber).b;
    }
    col /= 6.0;
  }
  if (fold > 0.0) col = mix(col, texture(uScene, prism).rgb, fold);
  col += uLight * light;
  float L = dot(col, vec3(0.299, 0.587, 0.114));
  col = mix(col, vec3(L), uDesat);
  vec2 pu = 0.5 + c * 0.9935;
  vec3 prev = texture(uPrev, pu).rgb * uTrail * (1.0 - uFirst);
  o = vec4(mix(max(col, prev), texture(uPrev, uv).rgb, uHold), 1.0);
}`;

/** The last pass: flash on an impact (capped and eased by the signal), vignette, grain, dither. */
export const BLIT = `#version 300 es
precision highp float;
uniform sampler2D uTex;
uniform vec2 uRes;
uniform float uTime, uFlash, uFade, uVig;
uniform vec3 uTint;
out vec4 o;
float h(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233)) + uTime * 0.37) * 43758.5453); }
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  vec3 col = texture(uTex, uv).rgb;
  col += uTint * uFlash * (0.7 + 0.3 * (1.0 - length(uv - 0.5)));
  float v = 1.0 - smoothstep(0.25, 1.05, length((uv - 0.5) * vec2(1.0, 0.85)) * (1.0 + uVig));
  col *= mix(0.55, 1.0, v);
  col = col / (1.0 + 0.18 * col);
  col = pow(col, vec3(0.94));
  col += (h(gl_FragCoord.xy) - 0.5) * (1.6 / 255.0);
  o = vec4(col * uFade, 1.0);
}`;
