// WebGL2 renderer for the visualizer: scene pass into a texture, post pass (with the previous
// frame fed back in for trails), then a blit to the screen. Plain WebGL, no library.

import { BLIT, POST, SCENES, VERT } from "./shaders";
import { params, type Frame } from "./signal";

// Rate controls are integrated in Signal before upload.
const uniforms = params.filter(k => !["speed", "punch", "spin", "twinkle", "drift", "impact"].includes(k))
  .map(k => [k, "u" + k[0].toUpperCase() + k.slice(1)] as const);

type Prog = { p: WebGLProgram; u: Map<string, WebGLUniformLocation | null> };
const moves = { smooth: 0, trails: 1, blur: 2, glitch: 3, impact: 4 };

export class Renderer {
  private gl!: WebGL2RenderingContext;
  private scenes: Prog[] = [];
  private post!: Prog;
  private blit!: Prog;
  private scene!: { tex: WebGLTexture; fbo: WebGLFramebuffer };
  private fb: { tex: WebGLTexture; fbo: WebGLFramebuffer }[] = [];
  private flip = 0;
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

  constructor(private canvas: HTMLCanvasElement) {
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
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      const log = gl.getShaderInfoLog(s) ?? "";
      gl.deleteShader(s);
      throw new Error(log);
    }
    return s;
  }

  private program(frag: string): Prog {
    const gl = this.gl;
    const p = gl.createProgram()!;
    gl.attachShader(p, this.compile(gl, gl.VERTEX_SHADER, VERT));
    gl.attachShader(p, this.compile(gl, gl.FRAGMENT_SHADER, frag));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) ?? "link failed");
    return { p, u: new Map() };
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
    try {
      this.scenes = SCENES.map((s) => this.program(s.src));
      this.post = this.program(POST);
      this.blit = this.program(BLIT);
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
    const k = Math.min(dpr, 3840 / cssW, 2160 / cssH) * this.quality;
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

    // 1. The scene.
    const sc = this.scenes[this.sceneIndex % this.scenes.length];
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.scene.fbo);
    gl.viewport(0, 0, w, h);
    gl.useProgram(sc.p);
    const l2 = this.loc(sc, "uRes"); if (l2) gl.uniform2f(l2, w, h);
    const spectrum = SCENES[this.sceneIndex].id === "spectrum";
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
    this.tri();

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
    this.flip = 1 - this.flip;
  }

  dispose() {
    this.canvas.removeEventListener("webglcontextlost", this.onLost);
    this.canvas.removeEventListener("webglcontextrestored", this.onRestored);
    if (this.gl && !this.lost) {
      this.free(this.scene);
      this.fb.forEach((f) => this.free(f));
      this.scenes.forEach((s) => this.gl.deleteProgram(s.p));
      this.gl.deleteProgram(this.post?.p);
      this.gl.deleteProgram(this.blit?.p);
    }
    this.gl?.getExtension("WEBGL_lose_context")?.loseContext();
  }
}
