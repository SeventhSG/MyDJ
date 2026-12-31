// The party scenes: moving waves of bass, a stage light show, a tunnel and a skyline under fireworks.
// uTrail is the bass of the last two seconds, so a kick can be seen leaving and travelling: what is
// drawn at a distance is exactly what the speakers played that long ago.

export const PARTY_HEAD = `
uniform float uTrail[64];
uniform float uTrailAt, uBeatClock, uDrop, uDropAge, uBuild, uShow;
uniform vec4 uShell[8];
uniform vec3 uShellC[8];
// The bass s seconds ago.
float trail(float s) {
  float f = s * 32.0 + 1.0 - uTrailAt;
  f = f < 1.0 ? s * 32.0 / max(uTrailAt, 0.03) : f;
  f = clamp(f, 0.0, 62.0);
  int i = int(f);
  float k = fract(f);
  return mix(uTrail[i], uTrail[i + 1], k * k * (3.0 - 2.0 * k));
}
// The song's colours as a wheel, so a light show has contrast even when a song's own range is narrow.
vec3 pal(float k) {
  k = fract(k) * 4.0;
  vec3 a = k < 1.0 ? uC2 : k < 2.0 ? uC1 : k < 3.0 ? uC5 : uC4, b = k < 1.0 ? uC1 : k < 2.0 ? uC5 : k < 3.0 ? uC4 : uC2;
  return mix(a, b, smoothstep(0.15, 0.85, fract(k)));
}
`;

/** Tide: a sea of light. Each kick rises at the horizon and rolls in towards you. */
export const TIDE = `
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  float asp = uRes.x / uRes.y, px = 1.0 / uRes.y, now = trail(0.0);
  vec2 p = vec2((uv.x - 0.5) * asp, uv.y);
  const float H = 0.60;
  vec3 col = mix(tone(0.5, 0.17), tone(0.1, 0.05), smoothstep(H, 1.0, uv.y)) + sky(vec2(p.x, uv.y)) * smoothstep(H, H + 0.16, uv.y);
  // A moon low over the water, lit from one side; it swells a little with the bass.
  vec2 m = p - vec2(0.24 * asp * (uSeed - 0.5), 0.765);
  float mr = 0.088 + 0.010 * now + 0.02 * uDrop, md = length(m) - mr;
  float day = smoothstep(-0.9, 0.7, dot(m / mr, vec2(0.62, 0.55)));
  float seas = 0.82 + 0.18 * vn(m * 26.0 + 3.0) + 0.12 * vn(m * 60.0);
  col += mix(uC3, vec3(1.0), 0.45) * (1.0 - smoothstep(-px, px, md)) * day * seas * 0.86;
  col += pal(0.1) * exp(-max(md, 0.0) * 8.0) * (0.13 + 0.26 * now + 0.5 * uDrop);
  col += tone(0.6, 1.0) * exp(-abs(uv.y - H) * 34.0) * (0.12 + 0.3 * trail(0.05));
  vec3 lit = vec3(0.0);
  for (int i = 0; i < 30; i++) {
    float z = (float(i) - 2.5) / 27.0, near = 1.0 - z;
    float s = mix(0.13, 1.0, near * near);
    float X = p.x / s * 0.62, ax = abs(X);
    float w = trail(0.06 + near * 1.05 + ax * 0.09);
    float shape = 0.62 + 0.38 * cos(X * 2.3 + 0.9 * sin(uTime * 0.2 + z * 3.0));
    float h = s * ((0.27 + 0.10 * uDrop) * w * shape * exp(-0.22 * ax * ax)
      + 0.055 * band(ax * 0.42) * (0.7 + 0.3 * sin(X * 11.0 + z * 57.0 + uTime * 0.7) * sin(X * 6.3 - z * 23.0))
      + 0.026 * uWave * sin(X * 1.9 + uTime * 0.55 + z * 13.0) + 0.012 * sin(X * 5.0 - uTime * 0.9 + z * 31.0));
    float d = uv.y - (H - 0.012 - 0.70 * pow(near, 1.9) + h);
    float thick = max(1.25 * px, 0.0021 * s);
    if (d > 0.11 * s) continue;            // too far above this row to catch any of its light
    vec3 c = pal(0.30 + 0.30 * z + 0.26 * w);
    float under = (p.x - 0.24 * asp * (uSeed - 0.5)) / (0.05 + 0.20 * near), glint = exp(-under * under);
    c = mix(c, uC3, 0.45 * glint * (0.65 + 0.35 * sin(X * 23.0 + uTime * 2.0 + z * 91.0)));
    float hot = 0.24 + 1.25 * w + 0.35 * uDrop + 0.35 * glint;
    if (d < 0.0) {
      // Under this crest: its own body hides everything behind it.
      vec3 body = c * (0.035 + 0.5 * w * exp(d / (0.055 * s)) + 0.10 * exp(d / (0.018 * s)));
      col = body * mix(0.55, 1.0, near) + mix(c, uC3, 0.35 * w) * hot * exp(-d * d / (thick * thick)) * uGlow;
      lit *= 0.7;
      break;
    }
    lit += mix(c, uC3, 0.4 * w) * hot * uGlow * (exp(-d * d / (thick * thick)) + 0.13 * exp(-d / (0.012 * s)));
  }
  o = finishScene(col + lit);
}`;

/** Lights: a stage with moving heads, laser fans and a crowd. Every lamp is lit by its own part of
 *  the spectrum, the heads turn with the bar, the lasers narrow in a build and burst open on the drop. */
export const LIGHTS = `
float cone(vec2 p, float a, float w) {
  vec2 dir = vec2(sin(a), cos(a));
  float l = dot(p, dir), c = dot(p, vec2(dir.y, -dir.x)), s = w * (0.10 + max(l, 0.0));
  return smoothstep(0.0, 0.03, l) * exp(-c * c / (s * s)) / (1.0 + 1.5 * l);
}
// A fan of thin beams from one point, count n over the angle spread.
float fan(vec2 p, float a, float spread, float n) {
  float r = length(p), t = (atan(p.x, p.y) - a) / max(spread, 0.02) + 0.5;
  if (t < 0.0 || t > 1.0) return 0.0;
  float off = abs(fract(t * n) - 0.5) / n * spread * r;
  float w = max(1.1 / uRes.y, 0.0011);
  return (exp(-off * off / (w * w)) + 0.10 * exp(-off * 190.0)) * smoothstep(0.0, 0.05, r) / (1.0 + 0.55 * r);
}
float crowd(vec2 p, float n, float seed, float jump) {
  float x = p.x * n + seed * 7.0, id = floor(x), f = fract(x) - 0.5;
  float r = h11(id + seed * 31.0), q = h11(id * 3.7 + seed);
  float y = (p.y - (0.012 + 0.030 * r) - jump * (0.5 + 0.5 * q)) * n;
  f -= 0.10 * (r - 0.5);
  float head = length(vec2(f, (y - 0.47) * 0.86)) - 0.145;
  float slope = 0.17 * smoothstep(0.12, 0.40, abs(f));
  float body = max(abs(f) - 0.37, y - 0.27 + slope);
  float d = min(head, min(body, max(abs(f) - 0.06, y - 0.40)));
  if (q > 0.45 - 0.3 * uDrop) {
    // Hands up, swaying with the bar.
    float side = r > 0.5 ? 1.0 : -1.0, sway = 0.10 * sin(uBeatClock * 1.5708 + id * 1.7), high = 0.62 + 0.34 * q;
    for (int i = 0; i < 2; i++) {
      if (i == 1 && r > 0.35 && r < 0.75) break;
      vec2 a = vec2(f - side * (0.33 - 0.05 * y) - sway * max(0.0, y - 0.2), y - 0.15);
      float u = clamp(a.y / high, 0.0, 1.0);
      d = min(d, length(a - vec2(0.0, u * high)) - mix(0.052, 0.034, u));
      d = min(d, length((a - vec2(0.0, high + 0.05)) * vec2(1.0, 0.7)) - 0.046);
      side = -side;
    }
  }
  return d / n;
}
void main() {
  float asp = uRes.x / uRes.y;
  vec2 uv = gl_FragCoord.xy / uRes, p = vec2((uv.x - 0.5) * asp, uv.y);
  float now = trail(0.0), px = 1.0 / uRes.y, bar = uBeatClock * 0.25;
  float smoke = 0.55 + 0.6 * vn(p * 2.6 + vec2(uTime * 0.16, -uTime * 0.07)) * (0.6 + 0.8 * vn(p * 6.0 - uTime * 0.11));
  vec3 col = tone(0.1, 0.045) + tone(0.55, 0.16) * exp(-length((p - vec2(0.0, 0.28)) * vec2(0.8, 1.7)) * 2.6) * (0.4 + 0.9 * now);
  // Four programmes, sixteen beats each, crossfaded.
  float prog = bar * 0.25 + uSeed * 4.0, a0 = mod(floor(prog), 4.0), mixer = smoothstep(0.86, 1.0, fract(prog));
  float open = 1.0 - 0.86 * uBuild + 0.55 * uDrop;
  vec3 light = vec3(0.0);
  for (int i = 0; i < 9; i++) {
    float k = float(i) / 8.0, s = k * 2.0 - 1.0, w0 = 0.0, w1 = 0.0;
    float turn = TAU * bar * 0.5;
    for (int j = 0; j < 2; j++) {
      float m = mod(a0 + float(j), 4.0), v;
      if (m < 0.5) v = 0.62 * sin(turn + s * 2.4);
      else if (m < 1.5) v = -s * 0.95 * cos(turn * 0.5);
      else if (m < 2.5) v = 0.55 * sin(turn) * (mod(float(i), 2.0) * 2.0 - 1.0);
      else v = s * 0.7 + 0.28 * sin(turn * 2.0 + k * TAU);
      if (j == 0) w0 = v; else w1 = v;
    }
    float aim = mix(w0, w1, mixer) * open - s * 0.55 * uBuild;
    float level = band(0.02 + abs(s) * 0.62);
    level = 0.10 + 1.05 * level * level + 0.55 * uDrop;
    vec3 c = mix(pal(0.12 + 0.62 * abs(s) + 0.25 * floor(prog)), uC3, 0.55 * uDrop + 0.2 * uBuild);
    vec2 head = vec2(s * asp * 0.46, 0.985);
    vec2 q = p - head;
    light += c * level * (0.95 * cone(vec2(q.x, -q.y), aim, 0.052) + 0.35 * cone(vec2(q.x, -q.y), aim, 0.16));
    light += mix(c, vec3(1.0), 0.6) * level * (exp(-dot(q, q) * 5200.0) + 0.10 * exp(-length(q) * 26.0));
    if ((i & 1) == 0) {
      vec2 g = p - vec2(s * asp * 0.40, 0.10);
      light += pal(0.55 + 0.4 * k) * (0.06 + 0.9 * now * now + 0.6 * uDrop) * cone(g, -aim * 0.6 - s * 0.22 * open, 0.040);
    }
  }
  float wide = (0.35 + 0.75 * uHigh + 0.35 * uMid) * open, sweep = 0.34 * sin(TAU * bar * 0.25);
  float laser = 0.18 + 1.1 * uHigh * uHigh + 0.7 * uDrop + 0.5 * uBuild;
  light += pal(0.62) * laser * (fan(p - vec2(-asp * 0.5, 0.20), 0.95 + sweep, wide, 11.0) + fan(p - vec2(asp * 0.5, 0.20), -0.95 + sweep * -1.0, wide, 11.0));
  light += mix(uC3, pal(0.35), 0.4) * laser * 0.8 * fan(p - vec2(0.0, 0.15), sweep, wide * 1.7, 15.0) * smoothstep(0.35, 0.8, uSection + uDrop);
  col += light * smoke * uGlow;
  // Haze over the stage, then the crowd in front of it, jumping with the bass.
  col += tone(0.6, 1.0) * exp(-abs(uv.y - 0.16) * 13.0) * (0.10 + 0.32 * now) * smoke;
  float back = crowd(p - vec2(0.0, 0.062), 19.0, 0.31, 0.012 * now), front = crowd(p, 12.0, 0.77, 0.020 * trail(0.03));
  vec3 rim = (light * 0.10 + tone(0.6, 0.22) * (0.25 + now)) ;
  col = mix(col, col * 0.16 + rim * 0.35, 1.0 - smoothstep(-px, px, back));
  col += rim * exp(-abs(back) * 260.0) * 0.8;
  col = mix(col, vec3(0.010, 0.011, 0.015) + rim * 0.05, 1.0 - smoothstep(-px, px, front));
  col += rim * exp(-abs(front) * 330.0) * 0.55 * step(0.0, front);
  o = finishScene(col);
}`;

/** Tunnel: gates of light leaving the middle, each as bright as the kick that sent it. */
export const TUNNEL = `
void main() {
  float span = min(uRes.x, uRes.y);
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / span;
  p -= 0.055 * vec2(sin(uTime * 0.31), cos(uTime * 0.23)) * (1.0 - uBuild);
  float r = max(length(p), 1e-4), a = atan(p.y, p.x), now = trail(0.0);
  float twist = uRotation * 3.0 + 0.35 * sin(uTime * 0.13) * log(r + 0.1);
  float ang = a + twist, side = TAU / (uSeed < 0.34 ? 6.0 : uSeed < 0.67 ? 8.0 : 4.0);
  float poly = r * cos(mod(ang, side) - 0.5 * side) / cos(0.5 * side) * 0.94;
  float rr = mix(poly, r, 0.25 + 0.5 * uRipple);
  float depth = log(rr), born = clamp((depth + 3.6) * 0.36, 0.0, 1.85);
  float v = trail(born), wall = band(abs(fract(ang / TAU + 0.25) * 2.0 - 1.0));
  float far = smoothstep(-3.7, -1.2, depth);
  float f = depth * 2.6 - uBeatClock * 0.5, id = floor(f), e = abs(fract(f) - 0.5);
  float w = 2.6 / (rr * span);
  vec3 c = pal(id * 0.17 + uSeed);
  vec3 col = tone(0.3, 0.05) + c * 0.05 * far * (0.4 + wall);
  float hot = 0.16 + 1.5 * v * v + 0.4 * uDrop;
  col += c * hot * far * uGlow * (1.0 - smoothstep(0.014 + w * 0.5, 0.014 + w * 1.7, e));
  col += c * hot * far * uGlow * 0.42 * exp(-e * 11.0);
  // Rails along the walls, lit by the spectrum around the ring.
  float n = 24.0, cell = abs(fract(ang * n / TAU) - 0.5), rw = n / (TAU * r * span);
  float dash = smoothstep(0.1, 0.3, abs(fract(depth * 5.0 - uBeatClock) - 0.5));
  col += mix(c, uC3, 0.4) * wall * wall * far * (1.0 - smoothstep(0.03 + rw * 0.4, 0.03 + rw * 1.8, cell)) * (0.25 + 0.75 * dash) * 0.75;
  col += mix(uC3, uC5, 0.35) * (exp(-r * (15.0 - 6.0 * now)) * (0.35 + 1.1 * now + uDrop) + 0.4 * exp(-r * 60.0));
  // Dust streaming past.
  float ray = floor(ang * 32.0), lane = h11(ray);
  float s = fract(depth * 0.55 - uBeatClock * (0.10 + 0.10 * lane) + lane * 7.0);
  col += uC3 * step(0.55, lane) * far * smoothstep(0.93, 1.0, s) * (1.0 - smoothstep(0.0, 0.5, abs(fract(ang * 32.0) - 0.5) * 2.0)) * (0.25 + 0.75 * uHigh);
  o = finishScene(col);
}`;

/** Fireworks: a city at night. The windows are the equaliser, the water carries the bass, and the
 *  shells (drawn over this as sparks) light up the smoke, the towers and the bay. */
export const FIREWORKS = `
const float SHORE = -0.52;
vec3 city(vec2 p, float asp) {
  float up = p.y - SHORE;
  vec3 col = mix(tone(0.5, 0.15), tone(0.05, 0.035), smoothstep(-0.1, 1.2, up)) + sky(p * 0.5) * smoothstep(0.15, 0.7, up) * 0.8;
  float haze = 0.35 + 0.9 * vn(p * 1.9 + vec2(uTime * 0.05, 0.0));
  for (int i = 0; i < 8; i++) {
    vec4 s = uShell[i];
    if (s.z <= 0.0) continue;
    float d = length(p - s.xy);
    col += uShellC[i] * s.z * (0.26 * exp(-d * 2.6) * haze + 0.30 * exp(-d * 9.0));
  }
  col += tone(0.65, 1.0) * exp(-abs(up) * 9.0) * (0.10 + 0.22 * trail(0.02));
  for (int l = 0; l < 2; l++) {
    float n = l == 0 ? 11.0 : 7.0, x = p.x * n + float(l) * 3.7, id = floor(x), f = fract(x);
    float r = h11(id + float(l) * 57.0), q = h11(id * 1.9 + 9.0);
    float width = 0.72 + 0.28 * q, high = (l == 0 ? 0.20 + 0.36 * r * r : 0.09 + 0.20 * r) * (1.0 - 0.18 * abs(p.x) / asp);
    float roof = high + (q > 0.7 ? 0.035 * (1.0 - smoothstep(0.0, 0.05, abs(f - 0.5 * width))) : 0.0);
    if (up < 0.0 || up > roof || f > width) continue;
    float hit = 0.0;
    for (int i = 0; i < 8; i++) hit += uShell[i].z * exp(-length(p - uShell[i].xy) * 1.8);
    col = (l == 0 ? tone(0.2, 0.055) : tone(0.2, 0.03)) * (1.0 + 2.2 * hit);
    float level = band(abs(p.x) / asp * 0.92);
    vec2 g = vec2(f / width * (l == 0 ? 5.0 : 7.0), up * (l == 0 ? 46.0 : 40.0)), c = fract(g) - 0.5;
    float seen = 1.0 - smoothstep(0.24, 0.34, max(abs(c.x), abs(c.y) * 0.85));
    float lamp = h11(floor(g.x) + floor(g.y) * 13.0 + id * 71.0);
    float on = smoothstep(0.03, -0.02, up / high - level * 1.05);
    col += seen * (mix(pal(0.2 + 0.55 * up / high), uC3, 0.3) * on * (0.35 + 0.65 * lamp) * 0.85 + vec3(1.0, 0.78, 0.5) * step(0.8, lamp) * 0.16);
  }
  return col;
}
void main() {
  float asp = uRes.x / uRes.y;
  vec2 p = (gl_FragCoord.xy / uRes * 2.0 - 1.0) * vec2(asp, 1.0);
  vec3 col;
  if (p.y >= SHORE) col = city(p, asp);
  else {
    float deep = SHORE - p.y, w = trail(0.02 + 1.5 * deep);
    float amp = (0.004 + 0.030 * w) * (0.4 + 2.0 * deep);
    vec2 q = vec2(p.x + amp * sin(deep * 95.0 / (0.35 + deep) + uTime * 2.2 + 2.0 * vn(p * vec2(3.0, 9.0))), SHORE + deep * 1.45);
    col = city(q, asp) * (0.52 - 0.35 * deep) * mix(vec3(1.0), uC1 + 0.35, 0.35);
    float crest = pow(0.5 + 0.5 * sin(deep * 95.0 / (0.35 + deep) + uTime * 1.3 + 3.0 * vn(vec2(p.x * 2.4, deep * 14.0 - uTime * 0.4))), 9.0);
    col += tone(0.55 + 0.4 * w, 1.0) * crest * (0.03 + 0.5 * w * w);
  }
  o = finishScene(col);
}`;
