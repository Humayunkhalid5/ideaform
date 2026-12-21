/*
 * The liquid that runs down the assistant bust: one WebGL2 fragment shader over one picture.
 *
 * The picture's own alpha is the mask (every pixel is multiplied by it), so the liquid can never
 * leave the silhouette. The surface shape is estimated from the picture too: blurred alpha gives
 * a dome, blurred brightness gives relief. Any transparent portrait therefore works unchanged.
 */

const VERTEX = `#version 300 es
in vec2 a;
void main() { gl_Position = vec4(a, 0.0, 1.0); }`;

const FRAGMENT = `#version 300 es
precision highp float;
uniform sampler2D uImage;
uniform vec2 uSize;    // canvas pixels
uniform vec2 uTilt;    // -1..1, towards the pointer
uniform float uTime;   // flow time in seconds (runs faster while the figure is busy)
uniform float uBusy;   // 0..1 extra shimmer
uniform vec3 uWarm;
uniform vec3 uCool;
out vec4 color;

const float LOOP = 7.0; // seconds for one sheet to run from crown to chest

// integer hash: exact, so neighbouring cells always agree and no lattice lines show
float hash(vec2 p) {
  uvec2 q = uvec2(ivec2(p)) * uvec2(1597334673u, 3812015801u);
  return float((q.x ^ q.y) * 1597334673u >> 8) / 16777215.0;
}
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
float light(vec2 uv, float lod) { return dot(textureLod(uImage, uv, lod).rgb, vec3(0.333)); }

// How thick the coat is at uv: two sheets, half a loop apart. Each has a heavy rounded lip at
// its leading edge, which hangs in drips, and thins out behind it.
float coat(vec2 uv, float relief) {
  float x = uv.x + 0.030 * (noise(uv * vec2(5.0, 4.0) + vec2(0.0, -uTime * 0.25)) - 0.5);
  float total = 0.0;
  for (int k = 0; k < 2; k++) {
    float id = float(k) * 17.0;
    float phase = fract(uTime / LOOP + float(k) * 0.5);
    float front = mix(-0.18, 1.52, phase);
    front -= 0.5 * (uv.x - 0.5); // on a slant: a level edge under the nose reads as a moustache
    float hang = smoothstep(0.02, 0.35, phase);
    front += hang * (0.20 * pow(noise(vec2(x * 9.0 + id, 3.0)), 2.2) + 0.06 * pow(noise(vec2(x * 27.0 + id, 9.0)), 3.0) - 0.07);
    front += 0.012 * sin(x * 21.0 + uTime * 1.3 + id) + (relief - 0.5) * 0.04;
    front -= 0.16 * pow(abs(uv.x - 0.5) * 2.0, 2.0);
    float d = front - uv.y;
    float lip = smoothstep(0.0, 0.020, d) * exp(-max(d, 0.0) * 17.0);
    float film = smoothstep(0.0, 0.03, d) * exp(-max(d, 0.0) * 2.6) * (1.0 - smoothstep(0.80, 1.0, phase));
    float ripple = noise(vec2(x * 13.0, uv.y * 9.0 - uTime * (0.9 + 0.2 * float(k))));
    total += lip * 0.85 + film * (0.26 + 0.26 * ripple);
  }
  return total;
}

void main() {
  vec2 uv = vec2(gl_FragCoord.x, uSize.y - gl_FragCoord.y) / uSize;

  // turn the head: the middle of the face moves furthest, the chest and the canvas edges not at
  // all. A smooth curve rather than the picture's own depth, so the outline stays clean.
  float turn = exp(-pow((uv.x - 0.5) / 0.24, 2.0)) * (1.0 - smoothstep(0.35, 0.85, uv.y));
  uv -= uTilt * vec2(0.026, 0.012) * turn;

  vec4 base = texture(uImage, uv);
  if (base.a < 0.004) { color = vec4(0.0); return; }

  // surface of the figure
  vec2 e = vec2(0.006, 0.0);
  float relief = light(uv, 3.0);
  vec2 slope = vec2(light(uv + e.xy, 2.5) - light(uv - e.xy, 2.5), light(uv + e.yx, 2.5) - light(uv - e.yx, 2.5));
  float wide = 0.05;
  vec2 round_ = vec2(textureLod(uImage, uv - vec2(wide, 0), 5.0).a - textureLod(uImage, uv + vec2(wide, 0), 5.0).a,
                     textureLod(uImage, uv - vec2(0, wide), 5.0).a - textureLod(uImage, uv + vec2(0, wide), 5.0).a);

  // surface of the liquid
  vec2 h = vec2(0.0028, 0.0);
  float t0 = coat(uv, relief);
  vec2 g = vec2(coat(uv + h.xy, relief) - t0, coat(uv + h.yx, relief) - t0) / h.x;
  float wet = smoothstep(0.015, 0.11, t0);
  vec3 n = normalize(vec3(-g * 0.075 - round_ * 1.1 - slope * 0.9 + uTilt * vec2(0.10, 0.06), 1.0));

  // the figure seen through it, bent, plus the shade the lip throws just below itself
  vec3 below = base.rgb / base.a;
  float shade = smoothstep(0.02, 0.30, coat(uv - vec2(0.004, 0.016), relief)) * (1.0 - wet);
  below *= 1.0 - 0.42 * shade;
  vec4 bent = texture(uImage, uv - n.xy * t0 * 0.030);
  vec3 through = bent.a > 0.5 ? bent.rgb / bent.a : below;

  // chrome-glass: a studio with a soft box above, a strip on each side and a dark floor
  float up = -n.y * 0.5 + 0.5, side = abs(n.x);
  vec3 studio = mix(vec3(0.07, 0.12, 0.15), vec3(0.93, 0.97, 0.97), smoothstep(0.34, 0.80, up));
  studio += 0.55 * smoothstep(0.42, 0.56, side) * smoothstep(0.92, 0.70, side);
  float fresnel = 0.10 + 0.90 * pow(1.0 - n.z, 1.35);
  float hue = 0.5 + 0.5 * sin(n.x * 2.4 + uv.y * 7.0 + t0 * 4.0 - uTime * (0.5 + uBusy));
  vec3 sheen = mix(uWarm, uCool, smoothstep(0.0, 1.0, hue));
  vec3 liquid = mix(through * mix(vec3(1.0), sheen, 0.24), studio * mix(vec3(1.0), sheen, 0.38), clamp(fresnel + t0 * 0.16, 0.0, 0.86));

  vec3 key = normalize(vec3(-0.42, -0.62, 0.72)), rim = normalize(vec3(0.66, -0.30, 0.62));
  float gloss = pow(max(dot(n, key), 0.0), 70.0) + 0.55 * pow(max(dot(n, rim), 0.0), 46.0);
  liquid += gloss * (0.9 + 0.5 * uBusy);
  liquid += sheen * uBusy * 0.20 * pow(noise(vec2(uv.x * 10.0, uv.y * 7.0 - uTime * 1.6)), 3.0);

  color = vec4(mix(below, liquid, wet), 1.0) * base.a;
}`;

export interface LiquidFrame {
  time: number;
  busy: number;
  tiltX: number;
  tiltY: number;
}

export interface Liquid {
  setImage(image: HTMLImageElement): void;
  draw(frame: LiquidFrame): void;
  dispose(): void;
}

type RGB = [number, number, number];

/** Returns null when WebGL2 is not available; the caller then keeps the plain picture. */
export function createLiquid(canvas: HTMLCanvasElement, warm: RGB, cool: RGB): Liquid | null {
  const gl = canvas.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false });
  if (!gl || gl.isContextLost()) return null;

  const program = gl.createProgram();
  const shaders = [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ].map(([type, source]) => {
    const shader = gl.createShader(type as number)!;
    gl.shaderSource(shader, source as string);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    return shader;
  });
  gl.linkProgram(program);
  shaders.forEach((shader) => gl.deleteShader(shader));
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.error("Liquid shader failed to build", gl.getProgramInfoLog(program));
    gl.deleteProgram(program);
    return null;
  }
  gl.useProgram(program);

  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const corner = gl.getAttribLocation(program, "a");
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);

  const at = (name: string) => gl.getUniformLocation(program, name);
  const uSize = at("uSize");
  const uTilt = at("uTilt");
  const uTime = at("uTime");
  const uBusy = at("uBusy");
  gl.uniform3fv(at("uWarm"), warm);
  gl.uniform3fv(at("uCool"), cool);

  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  let ready = false;

  return {
    setImage(image) {
      // a fixed working width keeps the blur levels, and so the look, the same for any picture;
      // the 2px margin keeps the edge of the texture transparent
      const width = 1024;
      const height = Math.round((width * image.naturalHeight) / image.naturalWidth);
      const flat = document.createElement("canvas");
      flat.width = width;
      flat.height = height;
      const ctx = flat.getContext("2d");
      if (!ctx) return;
      ctx.drawImage(image, 2, 2, width - 4, height - 2);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, flat);
      gl.generateMipmap(gl.TEXTURE_2D);
      ready = true;
    },
    draw({ time, busy, tiltX, tiltY }) {
      if (!ready) return;
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(uSize, canvas.width, canvas.height);
      gl.uniform2f(uTilt, tiltX, tiltY);
      gl.uniform1f(uTime, time);
      gl.uniform1f(uBusy, busy);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    },
    dispose() {
      gl.deleteTexture(texture);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
    },
  };
}
