// WebGL2 renderer for the visualizer: scene pass into a texture, post pass (with the previous
// frame fed back in for trails), then a blit to the screen. Plain WebGL, no library.

import { BLIT, POST, SCENES, VERT } from "./shaders";
import { params, type Frame } from "./signal";
import { STREAMERS, type Burst, WILLOW, WORDS } from "./bursts";
import { FIRE_FRAG, FIRE_VERT, GHOSTS, PAPER_FRAG, PAPER_VERT, wordPoints } from "./particles";

// Rate controls are integrated in Signal before upload.
const uniforms = params.filter(k => !["speed", "punch", "spin", "twinkle", "drift", "impact"].includes(k))
  .map(k => [k, "u" + k[0].toUpperCase() + k.slice(1)] as const);

type Prog = { p: WebGLProgram; u: Map<string, WebGLUniformLocation | null>; ok: boolean; shaders: WebGLShader[] };
/** The most pixels drawn inside, about 1080p. The music engine shares this graphics card. */
const MOST = 1920 * 1200;
const GOLD: [number, number, number] = [1, 0.78, 0.36], WHITE: [number, number, number] = [0.96, 0.97, 1];
// Midnight has every colour, whatever the song's are.
const FEAST = [GOLD, [0.36, 1, 0.55], [0.3, 0.62, 1], [1, 0.36, 0.78], WHITE, [0.66, 0.42, 1], [0.25, 0.95, 0.95]];
const moves = { smooth: 0, trails: 1, blur: 2, glitch: 3, impact: 4 };

export class Renderer {
  private gl!: WebGL2RenderingContext;
  private scenes: (Prog | undefined)[] = [];
  private fire?: Prog;
  private paper?: Prog;
  private words?: { tex: WebGLTexture; year: number };
  private parallel: { COMPLETION_STATUS_KHR: number } | null = null;
  private shown = 0;
  private shells = new Float32Array(32);
  private shellC = new Float32Array(24);
  private paperC = new Float32Array(21);
  /** Draw fewer sparks and paper (light visuals). */
  sparse = false;
  private post!: Prog;
  private blit!: Prog;
  private scene!: { tex: WebGLTexture; fbo: WebGLFramebuffer };
  private fb: { tex: WebGLTexture; fbo: WebGLFramebuffer }[] = [];
  private flip = 0;
  private warm = 0;
  private w = 0;
  private h = 0;
  private first = 1;
  private floatTargets = false;
  private previous = -1;
  private dissolve = 0;
  private fade = 0;
  private lost = false;
  /** Which scene to draw (an index into SCENES). */
  sceneIndex = 0;
  /** Internal resolution as a share of the canvas's own pixel size. */
  quality = 1;
  failed = "";

  /** `lazy` compiles the scenes in the background: opening the visuals never holds the page up. */
  constructor(private canvas: HTMLCanvasElement, private lazy = false) {
    canvas.addEventListener("webglcontextlost", this.onLost);
    canvas.addEventListener("webglcontextrestored", this.onRestored);
    this.init();
  }

  private onLost = (e: Event) => { e.preventDefault(); this.lost = true; };
  private onRestored = () => { this.lost = false; this.init(); };

  private compile(gl: WebGL2RenderingContext, type: number, src: string): WebGLShader {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    return s;
  }

  private program(frag: string, vert = VERT): Prog {
    const gl = this.gl;
    const p = gl.createProgram()!;
    const shaders = [this.compile(gl, gl.VERTEX_SHADER, vert), this.compile(gl, gl.FRAGMENT_SHADER, frag)];
    for (const s of shaders) gl.attachShader(p, s);
    gl.linkProgram(p);
    return { p, u: new Map(), ok: false, shaders };
  }

  /** Whether a program can be drawn with. While the driver still works on it: false, unless `wait`. */
  private ready(pr: Prog, wait = !this.lazy): boolean {
    if (pr.ok) return true;
    const gl = this.gl;
    if (!wait && this.parallel && !gl.getProgramParameter(pr.p, this.parallel.COMPLETION_STATUS_KHR)) return false;
    if (!gl.getProgramParameter(pr.p, gl.LINK_STATUS)) {
      throw new Error(pr.shaders.map((s) => gl.getShaderInfoLog(s) ?? "").join(" ").trim() || gl.getProgramInfoLog(pr.p) || "link failed");
    }
    for (const s of pr.shaders) gl.deleteShader(s);
    pr.shaders = [];
    return (pr.ok = true);
  }

  private sceneProg(i: number): Prog {
    return (this.scenes[i] ??= this.program(SCENES[i].src));
  }

  private loc(pr: Prog, name: string) {
    let l = pr.u.get(name);
    if (l === undefined) { l = this.gl.getUniformLocation(pr.p, name); pr.u.set(name, l); }
    return l;
  }

  private target(): { tex: WebGLTexture; fbo: WebGLFramebuffer } {
    const gl = this.gl;
    const tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texStorage2D(gl.TEXTURE_2D, 1, this.floatTargets ? gl.RGBA16F : gl.RGBA8, this.w, this.h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const fbo = gl.createFramebuffer()!;
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
      this.free({ tex, fbo });
      throw new Error("Could not allocate visual buffers");
    }
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    return { tex, fbo };
  }

  private free(t?: { tex: WebGLTexture; fbo: WebGLFramebuffer }) {
    if (!t) return;
    this.gl.deleteTexture(t.tex);
    this.gl.deleteFramebuffer(t.fbo);
  }

  private init() {
    const gl = this.canvas.getContext("webgl2", { antialias: false, alpha: false, depth: false, stencil: false, powerPreference: "high-performance" });
    if (!gl) { this.failed = "This graphics driver does not offer WebGL 2, which the visuals need."; return; }
    this.gl = gl;
    this.floatTargets = !!gl.getExtension("EXT_color_buffer_float");
    this.parallel = gl.getExtension("KHR_parallel_shader_compile");
    this.scenes = [];
    this.words = undefined;
    this.warm = this.shown = 0;
    try {
      this.post = this.program(POST);
      this.blit = this.program(BLIT);
      this.fire = this.program(FIRE_FRAG, FIRE_VERT);
      this.paper = this.program(PAPER_FRAG, PAPER_VERT);
      for (const pr of [this.post, this.blit, this.fire, this.paper]) this.ready(pr, true);
    } catch (e) {
      this.failed = `The visuals could not start: ${String(e).slice(0, 240)}`;
      return;
    }
    this.w = this.h = 0;
    this.scene = undefined as never;
    this.fb = [];
    this.first = 1;
  }

  private ensure(w: number, h: number) {
    if (w === this.w && h === this.h && this.scene) return;
    this.free(this.scene);
    this.fb.forEach((f) => this.free(f));
    this.w = w; this.h = h;
    this.scene = this.target();
    this.fb = [];
    for (let i = 0; i < 2; i++) this.fb.push(this.target());
    this.first = 1;
  }

  /** Match the canvas to its box on screen. Returns true when the size changed. */
  resize(cssW: number, cssH: number, dpr: number): boolean {
    const k = Math.min(dpr, Math.sqrt(MOST / Math.max(1, cssW * cssH))) * this.quality;
    const w = Math.max(2, Math.round(cssW * k)), h = Math.max(2, Math.round(cssH * k));
    if (this.canvas.width === w && this.canvas.height === h) return false;
    this.canvas.width = w; this.canvas.height = h;
    return true;
  }

  private tri() { this.gl.drawArrays(this.gl.TRIANGLES, 0, 3); }

  draw(f: Frame, dt: number, reduce: boolean) {
    if (this.failed || this.lost || !this.gl) return;
    const gl = this.gl;
    const w = this.canvas.width, h = this.canvas.height;
    try {
      this.ensure(w, h);
    } catch {
      this.free(this.scene);
      this.scene = undefined as never;
      if (this.floatTargets) this.floatTargets = false;
      else if (this.quality > 0.45) this.quality = Math.max(0.45, this.quality - 0.2);
      else this.failed = "There is not enough graphics memory for visuals.";
      return;
    }
    const u1 = (p: Prog, n: string, v: number) => { const l = this.loc(p, n); if (l) gl.uniform1f(l, v); };

    // 1. The scene. Until the driver has it ready, the one before stays up.
    const want = this.sceneIndex % SCENES.length;
    let sc: Prog;
    try {
      if (this.ready(this.sceneProg(want), !this.lazy || !this.shown)) this.shown = want + 1;
      sc = this.sceneProg(this.shown - 1);
      // The rest are prepared one at a time while this one plays.
      if (this.lazy && this.warm < SCENES.length && this.ready(this.sceneProg(this.warm), false)) this.warm++;
    } catch (e) {
      this.failed = `The visuals could not start: ${String(e).slice(0, 240)}`;
      return;
    }
    const index = this.shown - 1;
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.scene.fbo);
    gl.viewport(0, 0, w, h);
    gl.useProgram(sc.p);
    const l2 = this.loc(sc, "uRes"); if (l2) gl.uniform2f(l2, w, h);
    const spectrum = SCENES[index].id === "spectrum";
    gl.uniform1fv(this.loc(sc, "uB[0]"), spectrum ? f.db : f.bands);
    if (spectrum) gl.uniform4fv(this.loc(sc, "uHistory[0]"), f.history);
    u1(sc, "uHit", reduce ? 0 : f.hit);
    u1(sc, "uHitAge", f.hitAge);
    u1(sc, "uForce", reduce ? 0 : f.force);
    u1(sc, "uTime", f.clock); u1(sc, "uBass", f.bass); u1(sc, "uMid", f.mid); u1(sc, "uHigh", f.high);
    u1(sc, "uBeat", f.beat); u1(sc, "uPhase", f.phase); u1(sc, "uBar", f.bar);
    const look = f.look;
    gl.uniform3fv(this.loc(sc, "uC1"), look.c1);
    gl.uniform3fv(this.loc(sc, "uC2"), look.c2);
    gl.uniform3fv(this.loc(sc, "uC3"), look.c3);
    gl.uniform3fv(this.loc(sc, "uC4"), look.c4);
    gl.uniform3fv(this.loc(sc, "uC5"), look.c5);
    for (const [k, name] of uniforms) u1(sc, name, look[k]);
    gl.uniform2f(this.loc(sc, "uDriftOffset"), f.driftX, f.driftY);
    u1(sc, "uRotation", f.rotation); u1(sc, "uShimmer", f.shimmer); u1(sc, "uSection", f.section);
    gl.uniform1fv(this.loc(sc, "uTrail[0]"), f.trail);
    u1(sc, "uTrailAt", f.trailAt); u1(sc, "uBeatClock", f.beatClock % 4096);
    u1(sc, "uDrop", Math.min(1.2, f.drop)); u1(sc, "uDropAge", f.dropAge); u1(sc, "uBuild", f.build); u1(sc, "uShow", f.show);
    const night = SCENES[index].id === "fireworks";
    const sparks = night || f.show >= 0 ? f.fireworks : [];
    if (night) {
      this.lightShells(sparks, f, w / h);
      gl.uniform4fv(this.loc(sc, "uShell[0]"), this.shells);
      gl.uniform3fv(this.loc(sc, "uShellC[0]"), this.shellC);
    }
    this.tri();
    if (sparks.length) this.drawFire(sparks, f, w / h, h, night);

    // 2. Transition effects, with last frame fed back for trails.
    const cur = this.fb[this.flip], prev = this.fb[1 - this.flip];
    gl.bindFramebuffer(gl.FRAMEBUFFER, cur.fbo);
    gl.useProgram(this.post.p);
    const P = this.post, fx = f.fx;
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.scene.tex);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, prev.tex);
    const ls = this.loc(P, "uScene"); if (ls) gl.uniform1i(ls, 0);
    const lp = this.loc(P, "uPrev"); if (lp) gl.uniform1i(lp, 1);
    const lr = this.loc(P, "uRes"); if (lr) gl.uniform2f(lr, w, h);
    u1(P, "uTime", f.clock);
    u1(P, "uMove", moves[f.family]);
    u1(P, "uVariation", f.variation);
    u1(P, "uProgress", Math.max(0, f.trP));
    u1(P, "uEnvelope", reduce || spectrum ? 0 : f.tr);
    gl.uniform3fv(this.loc(P, "uLight"), look.c3);
    u1(P, "uAber", spectrum ? 0 : fx.aber); u1(P, "uBlur", spectrum ? 0 : fx.blur); u1(P, "uJit", reduce ? 0 : fx.jit);
    u1(P, "uTrail", spectrum ? 0 : Math.pow(Math.min(0.96, fx.trail), dt * 60));
    u1(P, "uZoom", spectrum ? 0 : fx.zoom); u1(P, "uDesat", fx.desat);
    if (this.previous !== this.sceneIndex) this.dissolve = 0.52;
    this.previous = this.sceneIndex;
    this.dissolve = this.first || reduce ? 0 : Math.max(0, this.dissolve - dt);
    // Blend in the new scene progressively, reusing the last composite.
    u1(P, "uHold", this.dissolve ? Math.pow(this.dissolve / 0.52, dt * 12) : 0);
    u1(P, "uFirst", this.first);
    u1(P, "uDropAge", Math.max(0, f.dropAge)); u1(P, "uDropPower", spectrum || reduce || f.drop < 0.004 ? 0 : f.dropPower);
    this.tri();
    this.first = 0;

    // 3. To the screen: flash, vignette, grain, and a fade-in when the visuals open.
    this.fade = Math.min(1, this.fade + dt * 1.4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, w, h);
    gl.useProgram(this.blit.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, cur.tex);
    const lt = this.loc(this.blit, "uTex"); if (lt) gl.uniform1i(lt, 0);
    const lr2 = this.loc(this.blit, "uRes"); if (lr2) gl.uniform2f(lr2, w, h);
    u1(this.blit, "uTime", f.clock);
    u1(this.blit, "uFlash", fx.flash); u1(this.blit, "uFade", this.fade * this.fade * (3 - 2 * this.fade)); u1(this.blit, "uVig", 0.05);
    const lc = this.loc(this.blit, "uTint");
    gl.uniform3fv(lc, look.c3);
    this.tri();
    if (f.confetti.length) this.drawPaper(f.confetti, f, w / h, h);
    this.flip = 1 - this.flip;
  }

  /** A shell's two colours: the song's own, with gold and white among them. */
  private shellColours(b: Burst, f: Frame): [number[], number[]] {
    const l = f.look, all = f.show >= 0 ? FEAST : [l.c2, l.c5, l.c3, GOLD, l.c1, WHITE];
    if (b.kind === WORDS) return [GOLD, l.c3];
    const i = Math.floor(b.seed) % all.length;
    return [b.kind === WILLOW ? GOLD : all[i], all[(i + 1 + (Math.floor(b.seed / 7) % 3)) % all.length]];
  }

  /** The eight brightest shells, as lights for the scene. */
  private lightShells(bursts: Burst[], f: Frame, asp: number) {
    this.shells.fill(0);
    const lit = bursts.filter((b) => b.age >= 0).map((b) => ({ b, v: b.power * Math.exp(-1.7 * b.age) * (1 - Math.exp(-30 * b.age)) }))
      .sort((x, y) => y.v - x.v).slice(0, 8);
    lit.forEach(({ b, v }, i) => {
      this.shells.set([b.x * asp, b.y, v * (b.kind === WORDS ? 1.4 : 1), 0], i * 4);
      this.shellC.set(this.shellColours(b, f)[0], i * 3);
    });
  }

  private drawFire(bursts: Burst[], f: Frame, asp: number, h: number, mirror: boolean) {
    const gl = this.gl, p = this.fire!;
    gl.useProgram(p.p);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
    gl.activeTexture(gl.TEXTURE0);
    if (bursts.some((b) => b.kind === WORDS) && this.words?.year !== f.year) {
      if (this.words) gl.deleteTexture(this.words.tex);
      const { data, w: tw, h: th } = wordPoints(String(f.year || new Date().getFullYear()));
      const tex = gl.createTexture()!;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, tw, th, 0, gl.RGBA, gl.FLOAT, data);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      this.words = { tex, year: f.year };
    }
    gl.bindTexture(gl.TEXTURE_2D, this.words?.tex ?? null);
    gl.uniform1i(this.loc(p, "uPoints"), 0);
    gl.uniform1f(this.loc(p, "uAsp"), asp); gl.uniform1f(this.loc(p, "uPx"), 2 / h);
    gl.uniform1f(this.loc(p, "uTime"), f.clock % 1000);
    for (const b of bursts) {
      const [a, c] = this.shellColours(b, f);
      gl.uniform4f(this.loc(p, "uO"), b.x * asp, b.y, 0, b.seed);
      gl.uniform1f(this.loc(p, "uAge"), b.age); gl.uniform1f(this.loc(p, "uKind"), b.kind); gl.uniform1f(this.loc(p, "uPower"), b.power);
      gl.uniform3fv(this.loc(p, "uCa"), a); gl.uniform3fv(this.loc(p, "uCb"), c);
      const n = b.age < 0 ? 35 : Math.round(b.n * (this.sparse ? 0.55 : 1)) * GHOSTS;
      gl.uniform1f(this.loc(p, "uMirror"), -9);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
      if (mirror && b.age >= 0 && b.age < 2.4 && !this.sparse) {
        gl.uniform1f(this.loc(p, "uMirror"), -0.52);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
      }
    }
    gl.disable(gl.BLEND);
  }

  private drawPaper(bursts: Burst[], f: Frame, asp: number, h: number) {
    const gl = this.gl, p = this.paper!, l = f.look;
    (f.show >= 0 ? FEAST : [l.c1, l.c2, l.c3, l.c4, l.c5, GOLD, WHITE]).forEach((c, i) => this.paperC.set(c, i * 3));
    gl.useProgram(p.p);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniform1f(this.loc(p, "uAsp"), asp); gl.uniform1f(this.loc(p, "uPx"), 2 / h);
    gl.uniform3fv(this.loc(p, "uC[0]"), this.paperC);
    for (const b of bursts) {
      gl.uniform4f(this.loc(p, "uO"), b.x * asp, b.y, b.dir, b.seed);
      gl.uniform1f(this.loc(p, "uAge"), b.age); gl.uniform1f(this.loc(p, "uKind"), b.kind);
      gl.uniform1f(this.loc(p, "uPower"), b.power); gl.uniform1f(this.loc(p, "uSpread"), b.spread);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, b.kind === STREAMERS ? 48 : 4, Math.round(b.n * (this.sparse ? 0.5 : 1)));
    }
    gl.disable(gl.BLEND);
  }

  dispose() {
    this.canvas.removeEventListener("webglcontextlost", this.onLost);
    this.canvas.removeEventListener("webglcontextrestored", this.onRestored);
    if (this.gl && !this.lost) {
      this.free(this.scene);
      this.fb.forEach((f) => this.free(f));
      for (const s of [...this.scenes, this.fire, this.paper]) if (s) this.gl.deleteProgram(s.p);
      if (this.words) this.gl.deleteTexture(this.words.tex);
      this.gl.deleteProgram(this.post?.p);
      this.gl.deleteProgram(this.blit?.p);
    }
    this.gl?.getExtension("WEBGL_lose_context")?.loseContext();
  }
}
