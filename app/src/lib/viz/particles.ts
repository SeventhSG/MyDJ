// The shaders for confetti and fireworks. Every piece is placed by the vertex shader from its number
// and the age of its burst: no buffers, no simulation, nothing to upload but a few values per burst.

/** Fireworks: each spark is a ribbon of GHOSTS segments along the path it has just flown. */
export const GHOSTS = 6;

export const FIRE_VERT = `#version 300 es
precision highp float;
uniform highp sampler2D uPoints;
uniform vec4 uO;
uniform float uAge, uKind, uPower, uAsp, uPx, uMirror, uTime;
uniform vec3 uCa, uCb;
out vec2 vq;
out vec3 vc;
const float TAU = 6.28318530718;
vec4 h4(float n) { return fract(sin(vec4(n, n + 1.7, n + 3.1, n + 5.9) * vec4(127.1, 269.5, 113.5, 71.7)) * 43758.5453); }
vec2 at(vec4 h, float t, int id) {
  float a = TAU * h.x, z = h.y * 2.0 - 1.0, k = 1.9, v = 1.2, g = 0.16;
  vec3 d = vec3(sqrt(1.0 - z * z) * vec2(cos(a), sin(a)), z);
  if (uKind > 14.5) {
    vec2 p = texelFetch(uPoints, ivec2(id % 64, id / 64), 0).xy * min(1.0, uAsp / 1.55);
    float fall = max(0.0, t - 4.4 - 0.9 * h.z);
    return p * (1.0 - exp(-4.6 * t)) + vec2(0.05 * (h.w - 0.5) * fall, -0.34 * fall * fall)
      + 0.0035 * vec2(sin(t * 5.0 + TAU * h.x), cos(t * 4.0 + TAU * h.y));
  }
  if (uKind > 13.5) {
    // Palm: a few heavy arms that droop.
    a = TAU * (floor(h.x * 9.0) + 0.5) / 9.0 + uO.w;
    d = vec3(cos(a), sin(a), 0.0) + 0.05 * vec3(h.y - 0.5, h.w - 0.5, 0.0);
    v = 1.25 * (0.35 + 0.65 * h.z); k = 1.7; g = 0.26;
  } else if (uKind > 12.5) {
    v = 1.05 * (0.55 + 0.45 * h.z); k = 1.6; g = 0.13;
  } else if (uKind > 11.5) {
    v = 0.92 * (0.8 + 0.2 * h.z); k = 1.15; g = 0.36;
  } else if (uKind > 10.5) {
    if (h.w < 0.7) {
      vec2 e = vec2(cos(a), sin(a) * (0.35 + 0.4 * fract(uO.w * 0.37)));
      float r = uO.w * 2.1;
      d = vec3(mat2(cos(r), sin(r), -sin(r), cos(r)) * e, 0.0); v = 1.35;
    } else v = 0.5;
  } else v = 1.2 * (0.86 + 0.14 * h.z);
  float e = (1.0 - exp(-k * t)) / k;
  return uPower * d.xy * v * e * (1.0 + 0.2 * d.z) - vec2(0.0, g * (t - e));
}
void main() {
  int id = gl_InstanceID / ${GHOSTS}, g = gl_InstanceID % ${GHOSTS};
  vec4 h = h4(float(id) + uO.w * 17.0);
  float t = uAge, words = step(14.5, uKind);
  vec2 a, b;
  float light;
  vec3 c;
  gl_Position = vec4(2.0, 2.0, 0.0, 1.0);
  vq = vec2(0.0); vc = vec3(0.0);
  if (t < 0.0) {
    // The rocket on its way up.
    if (gl_InstanceID > 34 || words > 0.5) return;
    float s = t - float(gl_InstanceID) * 0.011;
    float u = clamp(1.0 + s / 0.75, 0.0, 1.0), w = clamp(1.0 + (s - 0.013) / 0.75, 0.0, 1.0);
    if (u <= 0.0) return;
    a = uO.xy + vec2(0.012 * sin(u * 21.0 + uO.w), 0.0); b = a;
    a.y = mix(-1.1, uO.y, 1.0 - (1.0 - u) * (1.0 - u));
    b.y = mix(-1.1, uO.y, 1.0 - (1.0 - w) * (1.0 - w));
    light = 0.75 * (1.0 - float(gl_InstanceID) / 35.0) * (1.0 - 0.6 * u);
    c = vec3(1.0, 0.82, 0.52);
  } else {
    float willow = step(11.5, uKind) * step(uKind, 12.5), crackle = step(12.5, uKind) * step(uKind, 13.5), palm = step(13.5, uKind) * (1.0 - words);
    float life = 1.9 + 0.7 * h.y + 1.2 * willow + 0.6 * palm + 0.7 * crackle + 4.4 * words;
    float gap = 0.026 + 0.03 * willow + 0.02 * palm;
    float s = t - float(g) * gap;
    if (s <= 0.0 || t > life) return;
    a = uO.xy + at(h, s, id);
    b = uO.xy + at(h, max(0.0, s - gap), id);
    float fade = 1.0 - smoothstep(0.45, 1.0, t / life);
    light = fade * pow(1.0 - float(g) / ${GHOSTS}.0, 1.6) * (0.75 + 1.7 * exp(-5.0 * t));
    float twinkle = fract(sin(float(id) * 91.7 + floor(uTime * 17.0) * 3.3) * 4375.85);
    light *= mix(1.0, step(0.52, twinkle) * 2.1, crackle * smoothstep(0.7, 1.1, t));
    light *= mix(1.0, (0.72 + 0.5 * twinkle) * mix(1.0, 0.62, words), words + 0.6 * willow * smoothstep(1.2, 2.0, t));
    c = mix(uCa, uCb, smoothstep(0.35, 0.75, t / life) * (1.0 - words));
    c = mix(c, mix(uCa, uCb, step(0.5, h.w)), words * 0.8);
    c = mix(vec3(1.0, 0.97, 0.9), c, smoothstep(0.02, 0.32, t));
    c = mix(c, vec3(1.0, 0.72, 0.32), 0.75 * max(willow, palm) * smoothstep(0.1, 0.5, t));
  }
  if (uMirror > -2.0) {
    // The same light in the water: upside down, squeezed, shaken and dim.
    a.y = uMirror - (a.y - uMirror) * 0.62; b.y = uMirror - (b.y - uMirror) * 0.62;
    float shake = 0.011 * sin(a.y * 70.0 + uTime * 3.1);
    a.x += shake; b.x += shake;
    light *= 0.26 * step(a.y, uMirror);
  }
  float width = max(1.35 * uPx, 0.0034 + 0.0016 * words);
  vec2 along = a - b;
  float len = length(along);
  along = len > 1e-5 ? along / len : vec2(0.0, 1.0);
  vec2 side = vec2(-along.y, along.x);
  vec2 q = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2.0 - 1.0;
  float reach = 2.6 * width;
  vec2 p = (q.y > 0.0 ? a : b) + along * q.y * reach + side * q.x * reach;
  // x: across the spark, y: past its end; both in widths.
  vq = vec2(q.x * 2.6, q.y * (0.5 * len / width + 2.6));
  vc = c * light;
  gl_Position = vec4(p.x / uAsp, p.y, 0.0, 1.0);
}`;

export const FIRE_FRAG = `#version 300 es
precision highp float;
in vec2 vq;
in vec3 vc;
out vec4 o;
void main() {
  float d = vq.x * vq.x;
  o = vec4(vc * (exp(-1.7 * d) + 0.12 * exp(-0.5 * d)) * smoothstep(0.0, 0.5, 2.6 - abs(vq.x)), 1.0);
}`;

/** Confetti: paper that tumbles, catches the light and floats down once the air has slowed it. */
export const PAPER_VERT = `#version 300 es
precision highp float;
uniform vec4 uO;
uniform float uAge, uKind, uPower, uAsp, uPx, uSpread;
uniform vec3 uC[7];
flat out int vShape;
flat out vec3 vc;
out vec2 vq;
out float va, vs;
const float TAU = 6.28318530718;
vec4 h4(float n) { return fract(sin(vec4(n, n + 1.7, n + 3.1, n + 5.9) * vec4(127.1, 269.5, 113.5, 71.7)) * 43758.5453); }
vec2 fly(vec4 h, float t) {
  float dust = step(4.5, uKind), ribbon = step(1.5, uKind) * step(uKind, 2.5);
  float a = uO.z + (h.x - 0.5) * uSpread;
  float k = 1.35 + 1.3 * h.z + 1.6 * dust, v = uPower * (2.0 + 3.1 * h.y) * mix(1.0, 0.72, dust);
  float e = (1.0 - exp(-k * t)) / k;
  float fall = mix(0.24 + 0.26 * h.w, 0.05 + 0.05 * h.w, dust) + 0.06 * ribbon;
  float drift = 1.0 - exp(-1.2 * t);
  return uO.xy + vec2(sin(a), cos(a)) * v * e - vec2(0.0, fall * (t - e) * 1.25)
    + drift * vec2(0.05 * sin(t * (1.4 + 1.8 * h.y) + TAU * h.w) + 0.025 * sin(t * 3.7 + TAU * h.x), 0.018 * cos(t * 4.0 + TAU * h.z));
}
void main() {
  float id = float(gl_InstanceID);
  vec4 h = h4(id + uO.w * 13.0), j = h4(id * 1.31 + uO.w * 7.0 + 400.0);
  gl_Position = vec4(2.0, 2.0, 0.0, 1.0);
  vShape = 0; vq = vec2(0.0); va = 0.0; vs = 0.0; vc = uC[int(j.x * 6.999)];
  float t = uAge;
  if (uKind > 1.5 && uKind < 2.5) {
    // A streamer: a paper ribbon uncoiling behind its head.
    int seg = gl_VertexID >> 1;
    float u = float(seg) / 23.0, side = float(gl_VertexID & 1) * 2.0 - 1.0;
    float s = max(0.0, t - u * (0.10 + 0.16 * min(t, 2.5)));
    vec2 p = fly(h, s), q = fly(h, s + 0.03);
    vec2 dir = normalize(q - p + vec2(1e-5, 1e-4));
    float curl = u * (16.0 + 9.0 * j.y) - t * 5.0 + TAU * j.z;
    vec2 n = vec2(-dir.y, dir.x);
    p += (n * cos(curl) + dir * sin(curl) * 0.7) * 0.026 * smoothstep(0.0, 0.3, t) * (0.4 + u);
    p += n * side * max(0.0052 * (0.35 + 0.65 * abs(sin(curl))), 0.8 * uPx);
    p.y += 0.004 * side;
    vShape = 9; vq = vec2(side, 0.0);
    vs = 0.55 + 0.6 * abs(sin(curl + 0.6));
    va = 1.0 - smoothstep(6.0, 8.0, t);
    gl_Position = vec4(p.x / uAsp, p.y, 0.0, 1.0);
    return;
  }
  vec2 p;
  float near = 0.65 + 0.85 * h.w * h.w, size = 0.0125 * near;
  va = 1.0 - smoothstep(6.4, 8.0, t);
  if (uKind > 2.5 && uKind < 3.5) {
    // Rain: falls from above the picture, over and over, thinner while it starts and stops.
    float v = 0.22 + 0.24 * near * h.y + 0.1 * near, tt = t * v - h.x * 2.4;
    if (tt < 0.0 || j.w > uPower) return;
    p = vec2((h.z * 2.0 - 1.0) * uAsp + 0.07 * sin(t * (0.9 + h.y) + TAU * h.w), 1.1 - mod(tt, 2.4));
    va = 1.0;
  } else p = fly(h, t);
  float tumble = t * (5.0 + 8.0 * j.y) * (0.55 + 0.45 * exp(-0.6 * t)) + TAU * j.z;
  float spin = TAU * j.w + t * (h.x - 0.5) * 4.0;
  float turn = cos(tumble);
  vec2 q = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2.0 - 1.0;
  vq = q;
  vec2 box = vec2(size * (0.85 + 0.7 * j.y), size);
  vs = 0.62 + 0.42 * abs(turn);
  int pick = int(h.y * 97.0) % 4;
  vShape = pick < 2 ? 0 : pick;                 // paper, paper, dot, triangle
  if (uKind > 0.5 && uKind < 1.5) {
    // Foil: small mirrors that flash when they face the light.
    vShape = 0; box = vec2(size * 0.72);
    vc = mix(vc, h.x < 0.5 ? vec3(1.0, 0.84, 0.46) : vec3(0.88, 0.93, 1.0), 0.8);
    vs = 0.5 + 0.3 * abs(turn) + 1.5 * pow(abs(turn), 14.0);
  } else if (uKind > 3.5 && uKind < 4.5) {
    vShape = pick == 0 ? 5 : 4; box = vec2(size * 1.35); // stars, and now and then a heart
  } else if (uKind > 4.5) {
    vShape = 6; box = vec2(max(size * 0.62, 2.0 * uPx));
    vc = mix(vc, vec3(1.0, 0.93, 0.76), 0.6);
    vs = 0.35 + 1.4 * pow(0.5 + 0.5 * sin(t * (6.0 + 9.0 * j.y) + TAU * j.x), 6.0);
    va = 1.0 - smoothstep(2.0 + 3.0 * j.z, 3.5 + 3.5 * j.z, t);
    turn = 1.0; spin = 0.0;
  }
  q *= box * vec2(1.0, max(0.12, abs(turn)));
  q = mat2(cos(spin), sin(spin), -sin(spin), cos(spin)) * q;
  p += q;
  gl_Position = vec4(p.x / uAsp, p.y, 0.0, 1.0);
}`;

export const PAPER_FRAG = `#version 300 es
precision highp float;
flat in int vShape;
flat in vec3 vc;
in vec2 vq;
in float va, vs;
out vec4 o;
void main() {
  float d;
  if (vShape == 0) d = max(abs(vq.x), abs(vq.y)) - 0.94;
  else if (vShape == 2) d = length(vq) - 0.9;
  else if (vShape == 3) d = max(abs(vq.x) * 0.9 + vq.y * 0.52, -vq.y) - 0.5;
  else if (vShape == 4) {
    float a = atan(vq.x, vq.y), k = 1.25663706;
    a = abs(mod(a + 0.5 * k, k) - 0.5 * k);
    d = length(vq) * (cos(a) + 1.05 * sin(a)) - 0.72;
  } else if (vShape == 5) {
    vec2 q = vec2(abs(vq.x), vq.y * 1.05 + 0.15 - sqrt(abs(vq.x)) * 0.55);
    d = length(q) - 0.72;
  } else if (vShape == 6) d = 0.0;
  else d = abs(vq.x) - 0.96;
  float a = 1.0 - smoothstep(-0.5, 0.5, d / max(fwidth(d), 1e-4));
  if (vShape == 6) a = exp(-4.0 * dot(vq, vq)) * smoothstep(1.0, 0.7, length(vq));
  a *= va;
  if (a < 0.004) discard;
  o = vec4(min(vc * vs, vec3(1.4)) * a, vShape == 6 ? a * 0.2 : a);
}`;

const COLUMNS = 64;
/** Points spread evenly over a few characters, for the year in sparks. x and y in half heights. */
export function wordPoints(text: string, n = 1536): { data: Float32Array; w: number; h: number } {
  const data = new Float32Array(COLUMNS * Math.ceil(n / COLUMNS) * 4);
  const c = document.createElement("canvas");
  c.width = 640; c.height = 220;
  const g = c.getContext("2d", { willReadFrequently: true });
  if (g) {
    g.font = '700 200px "Sora Variable", system-ui, sans-serif';
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(text, 320, 116, 620);
    const px = g.getImageData(0, 0, 640, 220).data;
    const on: number[] = [];
    for (let i = 0; i < 640 * 220; i++) if (px[i * 4 + 3] > 128) on.push(i);
    for (let i = 0; i < n && on.length; i++) {
      const at = on[Math.floor(((i + Math.random()) / n) * on.length)];
      data[i * 4] = ((at % 640) - 320) / 185;
      data[i * 4 + 1] = (110 - Math.floor(at / 640)) / 185;
    }
  }
  return { data, w: COLUMNS, h: Math.ceil(n / COLUMNS) };
}
