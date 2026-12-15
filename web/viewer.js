// Claude Fleet 3D viewer: renders a MuJoCo scene from static geometry + streamed 6-DoF body poses.
// Shared by the live console (index.html) and the replay page (replay.html).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';

/* ------------------------------------------------------------------ procedural textures */
function canvasTex(w, h, draw, repeat = 1, color = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(repeat, repeat);
  if (color) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
const rnd = seed => { let s = seed; return () => (s = (s * 16807) % 2147483647) / 2147483647; };
function woodTex(base = [150, 104, 66], seed = 7, planks = 5) {
  return canvasTex(1024, 1024, (g, w, h) => {
    const r = rnd(seed);
    g.fillStyle = `rgb(${base})`; g.fillRect(0, 0, w, h);
    const pw = w / planks;
    for (let p = 0; p < planks; p++) {
      const tone = (r() - .5) * 26;
      g.fillStyle = `rgb(${base.map(c => c + tone)})`; g.fillRect(p * pw, 0, pw, h);
      for (let i = 0; i < 70; i++) {
        const x = p * pw + r() * pw;
        g.strokeStyle = `rgba(${r() > .5 ? '60,35,15' : '255,230,200'},${.03 + r() * .08})`;
        g.lineWidth = .5 + r() * 2.5; g.beginPath(); g.moveTo(x, 0);
        for (let y = 0; y <= h; y += 32) g.lineTo(x + Math.sin(y / 90 + i) * 4 * r(), y);
        g.stroke();
      }
      g.fillStyle = 'rgba(30,18,8,.35)'; g.fillRect(p * pw, 0, 2, h);
    }
  });
}
function stoneTex() {
  return canvasTex(1024, 1024, (g, w, h) => {
    const r = rnd(3);
    g.fillStyle = '#d9d5cc'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 9000; i++) { g.fillStyle = `rgba(${r() > .5 ? '90,85,80' : '255,255,250'},${r() * .12})`; g.fillRect(r() * w, r() * h, 1 + r() * 3, 1 + r() * 3); }
    for (let i = 0; i < 14; i++) {
      g.strokeStyle = `rgba(120,115,108,${.08 + r() * .12})`; g.lineWidth = .6 + r() * 1.5;
      g.beginPath(); let x = r() * w, y = r() * h; g.moveTo(x, y);
      for (let k = 0; k < 30; k++) { x += (r() - .3) * 40; y += (r() - .5) * 40; g.lineTo(x, y); }
      g.stroke();
    }
  });
}
function darkTex() {
  return canvasTex(512, 512, (g, w, h) => {
    const r = rnd(11);
    g.fillStyle = '#2e2c2a'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 6000; i++) { g.fillStyle = `rgba(255,255,255,${r() * .035})`; g.fillRect(r() * w, r() * h, 1, 1); }
  });
}
function steelTex() {
  return canvasTex(1024, 1024, (g, w, h) => {
    const r = rnd(17);
    g.fillStyle = '#9ea2a6'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 900; i++) { const y = r() * h; g.fillStyle = `rgba(${r() > .5 ? '255,255,255' : '40,40,40'},${r() * .06})`; g.fillRect(0, y, w, 1 + r() * 2); }
    g.fillStyle = 'rgba(40,40,40,.12)';
    for (let i = 0; i < 40; i++) g.fillRect(r() * w, r() * h, 3, 3);
  });
}
function floorTex() {
  return canvasTex(1024, 1024, (g, w, h) => {
    const r = rnd(5);
    g.fillStyle = '#8d8a84'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 20000; i++) { g.fillStyle = `rgba(${r() > .5 ? '40,40,40' : '255,255,255'},${r() * .06})`; g.fillRect(r() * w, r() * h, 2, 2); }
    g.strokeStyle = 'rgba(40,40,38,.35)'; g.lineWidth = 2;
    for (let i = 0; i <= 4; i++) { g.beginPath(); g.moveTo(i * w / 4, 0); g.lineTo(i * w / 4, h); g.stroke(); g.beginPath(); g.moveTo(0, i * h / 4); g.lineTo(w, i * h / 4); g.stroke(); }
  }, 6);
}
function cardboardTex() {
  return canvasTex(512, 512, (g, w, h) => {
    const r = rnd(23);
    g.fillStyle = '#b48a5c'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 4000; i++) { g.fillStyle = `rgba(${r() > .5 ? '90,60,30' : '230,200,160'},${r() * .1})`; g.fillRect(r() * w, r() * h, 2 + r() * 4, 1); }
    g.fillStyle = 'rgba(210,190,150,.8)'; g.fillRect(w * .43, 0, w * .14, h);  // packing tape
    g.strokeStyle = 'rgba(60,40,20,.55)'; g.lineWidth = 3; g.strokeRect(w * .1, h * .62, w * .26, h * .22);
    g.fillStyle = 'rgba(60,40,20,.6)'; g.font = 'bold 34px sans-serif'; g.fillText('THIS', w * .13, h * .72); g.fillText('SIDE', w * .13, h * .8);
  });
}
function canLabel() {
  return canvasTex(512, 256, (g, w, h) => {
    const grd = g.createLinearGradient(0, 0, 0, h);
    grd.addColorStop(0, '#b3261e'); grd.addColorStop(1, '#8e1c16');
    g.fillStyle = grd; g.fillRect(0, 0, w, h);
    g.fillStyle = '#fff'; g.font = 'italic 700 86px Georgia'; g.textBaseline = 'middle';
    g.fillText('fizz', 40, h / 2); g.fillText('fizz', 300, h / 2);
    g.fillStyle = 'rgba(255,255,255,.85)'; g.fillRect(0, 26, w, 6); g.fillRect(0, h - 32, w, 6);
  });
}
function bumpNoise() {
  return canvasTex(256, 256, (g, w, h) => {
    const r = rnd(31); g.fillStyle = '#808080'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 5000; i++) { const v = 100 + r() * 60 | 0; g.fillStyle = `rgb(${v},${v},${v})`; g.fillRect(r() * w, r() * h, 2, 2); }
  }, 2, false);
}

const lin = c => Math.pow(c, 2.2);
const colorOf = ([r, g, b]) => new THREE.Color().setRGB(lin(r), lin(g), lin(b), THREE.LinearSRGBColorSpace);
function b64(str, Type) { const bin = atob(str); const u8 = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i); return new Type(u8.buffer); }

// angle-thresholded normal smoothing for meshes (STL/OBJ from Menagerie)
function mergeSmooth(geo, angle = 35) {
  const pos = geo.attributes.position, nor = geo.attributes.normal;
  const cos = Math.cos(angle * Math.PI / 180);
  const map = new Map(); const key = i => `${pos.getX(i).toFixed(5)},${pos.getY(i).toFixed(5)},${pos.getZ(i).toFixed(5)}`;
  for (let i = 0; i < pos.count; i++) { const k = key(i); (map.get(k) || map.set(k, []).get(k)).push(i); }
  const out = new Float32Array(nor.count * 3);
  const a = new THREE.Vector3(), b = new THREE.Vector3(), acc = new THREE.Vector3();
  for (const idx of map.values()) for (const i of idx) {
    a.fromBufferAttribute(nor, i); acc.set(0, 0, 0);
    for (const j of idx) { b.fromBufferAttribute(nor, j); if (a.dot(b) > cos) acc.add(b); }
    acc.normalize(); out.set([acc.x, acc.y, acc.z], i * 3);
  }
  geo.setAttribute('normal', new THREE.BufferAttribute(out, 3));
  return geo;
}

const VIEWS = {
  sort: { pos: [1.55, -1.05, 0.95], look: [0.38, 0.08, 0.08] },
  bins: { pos: [1.55, -1.1, 1.05], look: [0.42, 0.0, 0.05] },
  kitchen: { pos: [1.6, -1.0, 1.0], look: [0.42, 0.02, 0.1] },
  workshop: { pos: [1.5, -1.15, 0.95], look: [0.48, 0.0, 0.08] },
  desk: { pos: [0.78, -0.55, 0.48], look: [0.17, 0.03, 0.05] },
};
const z2y = ([x, y, z]) => new THREE.Vector3(x, z, -y);

export class Viewer {
  constructor(container, { hdrUrl = null } = {}) {
    this.container = container;
    this.tex = {};
    this.rig = null;
    this.buffer = [];          // live pose frames: {t, p}
    this.delay = 80;           // ms of interpolation buffer for live streams
    this.showGrip = true;
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    r.setPixelRatio(Math.min(devicePixelRatio, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.toneMappingExposure = 1.0;
    r.shadowMap.enabled = true;
    r.shadowMap.type = THREE.PCFSoftShadowMap;
    container.prepend(r.domElement);

    const scene = this.scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(r);
    scene.environment = pmrem.fromScene(new RoomEnvironment(r), 0.04).texture;
    scene.environmentIntensity = 0.45;
    const useEnv = hdr => {
      hdr.mapping = THREE.EquirectangularReflectionMapping;
      scene.environment = pmrem.fromEquirectangular(hdr).texture;
      scene.environmentIntensity = 0.55;
      scene.environmentRotation = new THREE.Euler(0, 1.2, 0);
      hdr.dispose();
    };
    if (hdrUrl && /\.png$/.test(hdrUrl)) {
      // RGBE bytes packed into an RGB PNG (artifact hosts don't serve .hdr); first 6 bytes = width, height
      fetch(hdrUrl).then(r => r.blob()).then(b => createImageBitmap(b, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' })).then(bmp => {
        const c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
        const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(bmp, 0, 0);
        const px = g.getImageData(0, 0, c.width, c.height).data;
        const bytes = new Uint8Array(px.length / 4 * 3);
        for (let i = 0, j = 0; i < px.length; i += 4) { bytes[j++] = px[i]; bytes[j++] = px[i + 1]; bytes[j++] = px[i + 2]; }
        const w = (bytes[0] << 16) | (bytes[1] << 8) | bytes[2], h = (bytes[3] << 16) | (bytes[4] << 8) | bytes[5];
        const out = new Float32Array(w * h * 4);
        for (let i = 0; i < w * h; i++) {
          const k = 6 + i * 4, e = bytes[k + 3], f = e ? Math.pow(2, e - 136) : 0;
          out[i * 4] = bytes[k] * f; out[i * 4 + 1] = bytes[k + 1] * f; out[i * 4 + 2] = bytes[k + 2] * f; out[i * 4 + 3] = 1;
        }
        const t = new THREE.DataTexture(out, w, h, THREE.RGBAFormat, THREE.FloatType);
        t.flipY = true; t.colorSpace = THREE.LinearSRGBColorSpace; t.needsUpdate = true;
        useEnv(t);
      }).catch(() => {});
    } else if (hdrUrl) new RGBELoader().load(hdrUrl, useEnv, undefined, () => {});
    // studio backdrop
    const bgMat = new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, fog: false,
      uniforms: { top: { value: new THREE.Color('#2a2927') }, bot: { value: new THREE.Color('#77746e') } },
      vertexShader: 'varying vec3 vp; void main(){ vp = normalize(position); gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.); }',
      fragmentShader: 'uniform vec3 top; uniform vec3 bot; varying vec3 vp; void main(){ float h = smoothstep(-0.05, 0.6, vp.y); gl_FragColor = vec4(mix(bot, top, h), 1.); }'
    });
    scene.add(new THREE.Mesh(new THREE.SphereGeometry(40, 32, 16), bgMat));
    scene.fog = new THREE.Fog(0x77746e, 5, 22);

    this.camera = new THREE.PerspectiveCamera(38, 1, 0.02, 100);
    this.controls = new OrbitControls(this.camera, r.domElement);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.controls.minDistance = 0.25; this.controls.maxDistance = 6;

    scene.add(new THREE.HemisphereLight(0xfff6ea, 0x3a342c, 0.45));
    const key = this.key = new THREE.DirectionalLight(0xfff1e0, 2.8);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.bias = -0.0002; key.shadow.normalBias = 0.01; key.shadow.radius = 3;
    scene.add(key, key.target);
    this.fill = new THREE.DirectionalLight(0xdce8ff, 0.5);
    scene.add(this.fill);
    this.world = new THREE.Group();
    this.world.rotation.x = -Math.PI / 2; // MuJoCo z-up -> three y-up
    scene.add(this.world);

    // gripper camera (picture-in-picture)
    this.gripCam = new THREE.PerspectiveCamera(70, 4 / 3, 0.01, 10);
    // top-down safety view (picture-in-picture): orthographic, robot at the bottom, sees the fence outline layer
    this.birdCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 20);
    this.birdCam.layers.enable(2);
    this.showBird = true;


    new ResizeObserver(() => this.resize()).observe(container);
    this.resize();
    this._tick = this._tick.bind(this);
    this.onFrame = null;
    requestAnimationFrame(this._tick);
  }


  resize() {
    const rc = this.container.getBoundingClientRect();
    const w = Math.max(1, rc.width), h = Math.max(1, rc.height);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
  }

  /* ---------------------------------------------------------------- materials */
  T(name, make) { return this.tex[name] ||= make(); }
  robotMaterial(rgba) {
    const [r, g, b, a] = rgba;
    const lum = .3 * r + .59 * g + .11 * b;
    const metallic = lum < .35 && lum > .05 && Math.abs(r - b) < .08;
    return new THREE.MeshPhysicalMaterial({
      color: colorOf(rgba), transparent: a < 1, opacity: a,
      roughness: lum > .7 ? .32 : (metallic ? .42 : .55), metalness: metallic ? .55 : .05,
      clearcoat: lum > .7 ? .6 : .15, clearcoatRoughness: .25,
    });
  }
  geomMaterial(g) {
    const n = g.name || '';
    if (g.kind === 'cabinet') {
      if (/handlebar|standoff/.test(n)) return new THREE.MeshPhysicalMaterial({ color: 0xc9ccd0, metalness: 1, roughness: .22 });
      if (/dfront/.test(n)) return new THREE.MeshPhysicalMaterial({ map: this.T('woodDark', () => woodTex([120, 80, 48], 41, 3)), roughness: .45, clearcoat: .35 });
      return new THREE.MeshPhysicalMaterial({ map: this.T('woodLight', () => woodTex([190, 150, 105], 13, 2)), roughness: .55, clearcoat: .2 });
    }
    return this.robotMaterial(g.rgba);
  }
  propMaterial(rgba, kind) {
    const col = colorOf(rgba);
    if (kind === 'sphere') return new THREE.MeshPhysicalMaterial({ color: col, roughness: .38, clearcoat: .7, clearcoatRoughness: .3, sheen: .3, bumpMap: this.T('bump', bumpNoise), bumpScale: .3 });
    if (kind === 'bin') return new THREE.MeshPhysicalMaterial({ color: col, roughness: .55, metalness: .1 });
    if (kind === 'plate') return new THREE.MeshPhysicalMaterial({ color: col, roughness: .12, clearcoat: 1, clearcoatRoughness: .05 });
    return new THREE.MeshPhysicalMaterial({ color: col, roughness: .45, clearcoat: .35, clearcoatRoughness: .4 });
  }

  propMesh(p) {
    const grp = new THREE.Group();
    const mat = this.propMaterial(p.rgba, p.kind);
    const add = (geo, m = mat) => { const o = new THREE.Mesh(geo, m); o.castShadow = o.receiveShadow = true; grp.add(o); return o; };
    if (p.kind === 'box') {
      const [x, y, z] = p.size;
      add(new RoundedBoxGeometry(2 * x, 2 * y, 2 * z, 3, Math.min(x, y, z) * .18));
    } else if (p.kind === 'crate') {
      const [x, y, z] = p.size;
      const m = new THREE.MeshStandardMaterial({ map: this.T('cardboard', cardboardTex), roughness: .9 });
      add(new RoundedBoxGeometry(2 * x, 2 * y, 2 * z, 2, .004), m);
    } else if (p.kind === 'zone') {
      const [x, y] = p.size;
      const fillM = new THREE.MeshStandardMaterial({ color: colorOf(p.rgba), transparent: true, opacity: .28, roughness: .8, depthWrite: false });
      const f = new THREE.Mesh(new THREE.PlaneGeometry(2 * x, 2 * y), fillM); f.position.z = .0008; f.receiveShadow = true; grp.add(f);
      const tape = new THREE.MeshStandardMaterial({ color: 0x3f9b54, roughness: .7 });
      for (const [sx, sy, w, h] of [[0, y, 2 * x, .012], [0, -y, 2 * x, .012], [x, 0, .012, 2 * y], [-x, 0, .012, 2 * y]]) {
        const t = new THREE.Mesh(new THREE.PlaneGeometry(w, h), tape); t.position.set(sx, sy, .001); t.receiveShadow = true; grp.add(t);
      }
    } else if (p.kind === 'sphere') {
      const r = p.size[0];
      const geo = new THREE.SphereGeometry(r, 48, 32);
      const pos = geo.attributes.position;
      for (let i = 0; i < pos.count; i++) { const z = pos.getY(i); pos.setY(i, z * (Math.abs(z) > r * .8 ? .92 : .97)); }
      geo.computeVertexNormals(); geo.rotateX(Math.PI / 2);
      add(geo);
      if (p.name === 'apple') {
        const stem = add(new THREE.CylinderGeometry(.0018, .0025, .018, 8), new THREE.MeshStandardMaterial({ color: 0x4a3420, roughness: .8 }));
        stem.rotation.x = Math.PI / 2; stem.position.z = r * .93;
        const leaf = add(new THREE.SphereGeometry(.009, 12, 8), new THREE.MeshStandardMaterial({ color: 0x3f7a2a, roughness: .6 }));
        leaf.scale.set(1.4, .5, .18); leaf.position.set(.007, 0, r * .98);
      }
    } else if (p.kind === 'cyl') {
      const [r, hh] = p.size;
      const body = new THREE.MeshPhysicalMaterial({ map: this.T('can', canLabel), roughness: .3, metalness: .6, clearcoat: .8 });
      const alu = new THREE.MeshPhysicalMaterial({ color: 0xcfd2d6, roughness: .25, metalness: 1 });
      const c = add(new THREE.CylinderGeometry(r, r, 2 * hh * .86, 48, 1, true), body); c.rotation.x = Math.PI / 2;
      const top = add(new THREE.CylinderGeometry(r * .9, r, hh * .14, 48), alu); top.rotation.x = Math.PI / 2; top.position.z = hh * .93;
      const bot = add(new THREE.CylinderGeometry(r, r * .9, hh * .14, 48), alu); bot.rotation.x = Math.PI / 2; bot.position.z = -hh * .93;
    } else if (p.kind === 'plate') {
      const [r, h] = p.size;
      const pts = [[0, 0], [r * .7, 0], [r * .74, h * .6], [r * .78, h * .9], [r * .98, h * 2.0], [r, h * 2.15], [r * .97, h * 2.2], [r * .75, h * 1.3], [r * .7, h * 1.05], [0, h * 1.05]].map(([x, y]) => new THREE.Vector2(x, y));
      const geo = new THREE.LatheGeometry(pts, 72); geo.rotateX(Math.PI / 2);
      add(geo);
    } else if (p.kind === 'bin') {
      const [hx, hy, h, w] = p.size;
      add(new RoundedBoxGeometry(2 * hx, 2 * hy, w, 2, w * .3)).position.z = w / 2;
      for (const s of [-1, 1]) {
        add(new RoundedBoxGeometry(w, 2 * hy, h, 2, w * .4)).position.set(s * (hx - w / 2), 0, h / 2);
        add(new RoundedBoxGeometry(2 * hx, w, h, 2, w * .4)).position.set(0, s * (hy - w / 2), h / 2);
      }
    } else return null;
    return grp;
  }

  geomMesh(g, model) {
    let geo;
    const s = g.size;
    switch (g.type) {
      case 6: geo = g.kind === 'cabinet' ? new RoundedBoxGeometry(2 * s[0], 2 * s[1], 2 * s[2], 2, Math.min(.002, ...s.map(v => v * .5))) : new THREE.BoxGeometry(2 * s[0], 2 * s[1], 2 * s[2]); break;
      case 5: geo = new THREE.CylinderGeometry(s[0], s[0], 2 * s[1], 40); geo.rotateX(Math.PI / 2); break;
      case 2: geo = new THREE.SphereGeometry(s[0], 32, 16); break;
      case 3: geo = new THREE.CapsuleGeometry(s[0], 2 * s[1], 8, 24); geo.rotateX(Math.PI / 2); break;
      case 4: geo = new THREE.SphereGeometry(1, 32, 16); geo.scale(s[0], s[1], s[2]); break;
      case 7: {
        const md = model.meshes[g.mesh];
        if (!md._geo) {
          let v, f;
          if (md.q) {  // quantized: uint16 over the mesh bbox
            const qv = b64(md.v, Uint16Array); v = new Float32Array(qv.length);
            for (let i = 0; i < qv.length; i++) v[i] = md.min[i % 3] + qv[i] * md.scale[i % 3];
            f = md.f16 ? new Uint32Array(b64(md.f, Uint16Array)) : b64(md.f, Uint32Array);
          } else { v = b64(md.v, Float32Array); f = b64(md.f, Uint32Array); }
          const bg = new THREE.BufferGeometry();
          bg.setAttribute('position', new THREE.BufferAttribute(v, 3));
          bg.setIndex(new THREE.BufferAttribute(f, 1));
          const ni = bg.toNonIndexed(); ni.computeVertexNormals();
          md._geo = mergeSmooth(ni);
        }
        geo = md._geo; break;
      }
      default: return null;
    }
    const mesh = new THREE.Mesh(geo, this.geomMaterial(g));
    mesh.position.fromArray(g.pos);
    mesh.quaternion.set(g.quat[1], g.quat[2], g.quat[3], g.quat[0]);
    mesh.castShadow = true; mesh.receiveShadow = true;
    return mesh;
  }

  /* ---------------------------------------------------------------- scene */
  load(model) {
    if (this.rig) this.world.remove(this.rig.root);
    const root = new THREE.Group();
    const bodies = model.bodies.map(() => { const o = new THREE.Group(); root.add(o); return o; });
    const propByName = Object.fromEntries(model.props.map(p => [p.name, p]));
    const t = model.table, [cx, cy, tz] = t.center, [hx, hy] = t.half;
    const tk = { kitchen: 'stone', desk: 'dark', workshop: 'steel' }[model.sceneId] || 'wood';
    const map = this.T(tk, { stone: stoneTex, dark: darkTex, steel: steelTex, wood: () => woodTex() }[tk]);
    const tmat = new THREE.MeshPhysicalMaterial({ map, roughness: { stone: .45, dark: .75, steel: .38, wood: .62 }[tk], metalness: tk === 'steel' ? .55 : 0, envMapIntensity: .6 });
    const top = new THREE.Mesh(new RoundedBoxGeometry(2 * hx, 2 * hy, .04, 3, .006), tmat);
    top.position.set(cx, cy, tz - .02); top.receiveShadow = top.castShadow = true; root.add(top);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.MeshStandardMaterial({ map: this.T('floor', floorTex), roughness: .85 }));
    floor.position.z = -0.75; floor.receiveShadow = true; root.add(floor);

    for (const g of model.geoms) {
      if (g.name === 'floor' || g.name === 'table_top') continue;
      if (g.prop && g.kind !== 'cabinet') continue;   // drawn below with nicer geometry
      const mesh = this.geomMesh(g, model);
      if (mesh) bodies[g.body].add(mesh);
    }
    for (const [i, b] of model.bodies.entries()) {
      const p = propByName[b.name];
      if (!p) continue;
      const pm = this.propMesh(p);
      if (pm) bodies[i].add(pm);
    }
    // gripper camera mount on the TCP body
    const mount = new THREE.Object3D();
    if (model.tcp) {
      const tq = new THREE.Quaternion(model.tcp.quat[1], model.tcp.quat[2], model.tcp.quat[3], model.tcp.quat[0]);
      const ap = new THREE.Vector3(...model.tcp.approach).applyQuaternion(tq);
      const side = model.tcp.approach[0] ? new THREE.Vector3(0, 0, 1).applyQuaternion(tq) : new THREE.Vector3(1, 0, 0).applyQuaternion(tq);
      const site = new THREE.Vector3(...model.tcp.pos);
      // wrist camera: mounted beside the hand (outside its mesh), looking down past the fingertips
      const so = model.robotKey === 'so101';
      const back = so ? .07 : model.robotKey === 'xarm7' ? .12 : .1;
      const out = so ? .045 : model.robotKey === 'xarm7' ? .075 : .065;
      const eye = site.clone().addScaledVector(ap, -back).addScaledVector(side, out);
      const look = site.clone().addScaledVector(ap, .05);
      const m = new THREE.Matrix4().lookAt(eye, look, side.clone().negate());
      mount.position.copy(eye); mount.quaternion.setFromRotationMatrix(m);
      bodies[model.tcp.body].add(mount);
    }
    const fence = model.fence ? this.buildFence(model, root) : null;
    this.world.add(root);
    this.rig = { root, bodies, model, propByName, mount, fence };
    this.buffer = [];
    this.frameCamera();
  }

  // Safety fence: a software boundary, drawn as a light curtain (glowing outline at table height,
  // faint walls that fade upward). A wall brightens as the arm approaches it and flashes red on a safety event.
  buildFence(model, root) {
    const f = model.fence, tz = model.table.center[2], H = 0.55;
    const grp = new THREE.Group();
    const sides = [  // name, from, to, outward normal (MuJoCo xy)
      ['back', [f.x0, f.y0], [f.x0, f.y1], [-1, 0]], ['front', [f.x1, f.y0], [f.x1, f.y1], [1, 0]],
      ['right', [f.x0, f.y0], [f.x1, f.y0], [0, -1]], ['left', [f.x0, f.y1], [f.x1, f.y1], [0, 1]],
    ];
    const wallVS = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }';
    const wallFS = `uniform vec3 color; uniform float intensity; varying vec2 vUv;
      void main(){ float fade = pow(1.0 - vUv.y, 2.2);
        float scan = 0.75 + 0.25 * step(0.5, fract(vUv.y * 40.0));
        gl_FragColor = vec4(color, fade * scan * intensity); }`;
    const walls = [];
    for (const [name, a, b, nrm] of sides) {
      const L = Math.hypot(b[0] - a[0], b[1] - a[1]), ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
      const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
      const mat = new THREE.ShaderMaterial({
        uniforms: { color: { value: new THREE.Color(0xe0a21a) }, intensity: { value: 0.4 } },
        vertexShader: wallVS, fragmentShader: wallFS, transparent: true, depthWrite: false, side: THREE.DoubleSide,
      });
      const g = new THREE.PlaneGeometry(L, H); g.rotateX(Math.PI / 2);
      const wall = new THREE.Mesh(g, mat); wall.position.set(mx, my, tz + H / 2); wall.rotation.z = ang; wall.renderOrder = 5;
      grp.add(wall);
      const lineM = new THREE.MeshBasicMaterial({ color: 0xf2b632, transparent: true, opacity: 0.95, depthWrite: false });
      const line = new THREE.Mesh(new THREE.BoxGeometry(L + .006, .007, .003), lineM);
      line.position.set(mx, my, tz + .001); line.rotation.z = ang; grp.add(line);
      walls.push({ name, nrm, mid: [mx, my], a, b, mat, lineM });
    }
    grp.traverse(o => { o.castShadow = o.receiveShadow = false; });
    root.add(grp);
    // dashed outline for the top-down view only (layer 2)
    const om = new THREE.MeshBasicMaterial({ color: 0xf2b632 });
    for (const [, a, b] of sides) {
      const L = Math.hypot(b[0] - a[0], b[1] - a[1]), ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
      const n = Math.max(2, Math.round(L / 0.05));
      for (let k = 0; k < n; k += 2) {
        const t0 = k / n, t1 = Math.min(1, (k + 1) / n);
        const d = new THREE.Mesh(new THREE.BoxGeometry(L * (t1 - t0), .014, .002), om);
        d.position.set(a[0] + (b[0] - a[0]) * (t0 + t1) / 2, a[1] + (b[1] - a[1]) * (t0 + t1) / 2, tz + .6);
        d.rotation.z = ang; d.layers.set(2); root.add(d);
      }
    }
    const robotBodies = model.bodies.map((bd, i) => bd.name.startsWith('r_') ? i : -1).filter(i => i >= 0);
    return { grp, walls, outlineM: om, bounds: f, robotBodies, flashUntil: 0 };
  }

  flashFence() { if (this.rig?.fence) this.rig.fence.flashUntil = performance.now() + 2500; }

  _updateFence() {
    const fe = this.rig?.fence; if (!fe) return;
    const now = performance.now();
    const flash = now < fe.flashUntil && Math.floor(now / 250) % 2 === 0;
    const amber = 0xe0a21a, red = 0xe5484d;
    fe.outlineM.color.setHex(flash ? red : amber);
    const cam = this.camera.position, cx = cam.x, cy = -cam.z;  // three -> MuJoCo xy
    const b = fe.bounds;
    for (const w of fe.walls) {
      // how close is the arm to this wall? (body origins, MuJoCo frame)
      let dmin = Infinity;
      for (const i of fe.robotBodies) {
        const p = this.rig.bodies[i].position;
        const d = w.nrm[0] ? (w.nrm[0] > 0 ? b.x1 - p.x : p.x - b.x0) : (w.nrm[1] > 0 ? b.y1 - p.y : p.y - b.y0);
        if (d < dmin) dmin = d;
      }
      const near = Math.max(0, Math.min(1, (0.25 - dmin) / 0.2));        // 0 when >25 cm away, 1 within 5 cm
      const facingCam = (cx - w.mid[0]) * w.nrm[0] + (cy - w.mid[1]) * w.nrm[1] > 0;  // wall between camera and robot
      const base = facingCam ? 0.1 : 0.38;
      w.mat.uniforms.intensity.value = flash ? 0.75 : base + near * 0.45;
      w.mat.uniforms.color.value.setHex(flash || near > 0.85 ? red : amber);
      w.lineM.color.setHex(flash || near > 0.85 ? red : amber);
      w.lineM.opacity = facingCam ? 0.5 : 0.9;
    }
  }

  frameCamera() {
    const model = this.rig.model;
    const v = VIEWS[model.sceneId] || VIEWS.sort;
    this.camera.position.copy(z2y(v.pos)); this.controls.target.copy(z2y(v.look)); this.controls.update();
    const small = model.sceneId === 'desk';
    const s = small ? .5 : 1;
    this.key.position.copy(z2y([.9 * s, -1.0 * s, 2.2 * s])); this.key.target.position.copy(z2y(v.look));
    this.fill.position.copy(z2y([-1, 1.2, 1]));
    const cam = this.key.shadow.camera, e = small ? .45 : .9;
    cam.left = -e; cam.right = e; cam.top = e; cam.bottom = -e; cam.near = .1; cam.far = 6; cam.updateProjectionMatrix();
  }

  /* ---------------------------------------------------------------- poses */
  setPoses(p) {
    const bodies = this.rig?.bodies; if (!bodies) return;
    for (let i = 0; i < bodies.length; i++) {
      const o = bodies[i], k = i * 7;
      o.position.set(p[k], p[k + 1], p[k + 2]);
      o.quaternion.set(p[k + 4], p[k + 5], p[k + 6], p[k + 3]);
    }
  }
  // interpolate between two pose arrays (lerp positions, nlerp/slerp quats)
  blend(a, b, f, out) {
    for (let k = 0; k < a.length; k += 7) {
      for (let j = 0; j < 3; j++) out[k + j] = a[k + j] + (b[k + j] - a[k + j]) * f;
      let dot = 0; for (let j = 3; j < 7; j++) dot += a[k + j] * b[k + j];
      const sg = dot < 0 ? -1 : 1; let n = 0;
      for (let j = 3; j < 7; j++) { out[k + j] = a[k + j] + (sg * b[k + j] - a[k + j]) * f; n += out[k + j] ** 2; }
      n = Math.sqrt(n) || 1; for (let j = 3; j < 7; j++) out[k + j] /= n;
    }
    return out;
  }
  pushLive(p) {  // live stream: buffer with arrival time, render slightly in the past
    const now = performance.now();
    this.buffer.push({ t: now, p: new Float32Array(p) });
    while (this.buffer.length > 2 && this.buffer[1].t < now - 1000) this.buffer.shift();
    if (this.buffer.length === 1) this.setPoses(p);
  }
  _sampleLive() {
    const buf = this.buffer; if (buf.length < 2) return;
    const t = performance.now() - this.delay;
    let i = buf.length - 1;
    while (i > 0 && buf[i - 1].t > t) i--;
    if (i === 0) return this.setPoses(buf[0].p);
    const a = buf[i - 1], b = buf[i];
    if (t >= b.t) return this.setPoses(b.p);
    const f = (t - a.t) / Math.max(1, b.t - a.t);
    this._tmp ||= new Float32Array(a.p.length);
    if (this._tmp.length !== a.p.length) this._tmp = new Float32Array(a.p.length);
    this.setPoses(this.blend(a.p, b.p, f, this._tmp));
  }

  // object name tags and the move_to target marker were removed; kept as no-ops for callers

  /* ---------------------------------------------------------------- loop */
  _tick() {
    requestAnimationFrame(this._tick);
    if (this.onFrame) this.onFrame();
    else this._sampleLive();
    this.controls.update();
    const r = this.renderer;
    r.render(this.scene, this.camera);
    this._updateFence();
    const size0 = r.getSize(new THREE.Vector2()), m0 = 12;
    let stackBottom = m0;
    if (this.showGrip && this.rig?.model.tcp) stackBottom += Math.round(Math.min(300, size0.x * .26) * .75) + 10;
    if (this.showBird && this.rig?.fence) {
      const fb = this.rig.fence.bounds, pad = .06;
      const wM = (fb.y1 - fb.y0) + 2 * pad, hM = (fb.x1 - fb.x0) + 2 * pad;     // screen x = MuJoCo -y, screen up = MuJoCo +x
      const w = Math.round(Math.min(300, size0.x * .26)), h = Math.round(w * hM / wM);
      const bc = this.birdCam, cxm = (fb.x0 + fb.x1) / 2, cym = (fb.y0 + fb.y1) / 2;
      bc.left = -wM / 2; bc.right = wM / 2; bc.top = hM / 2; bc.bottom = -hM / 2; bc.updateProjectionMatrix();
      bc.position.set(cxm, 3, -cym); bc.up.set(1, 0, 0); bc.lookAt(cxm, 0, -cym);
      const fg = this.scene.fog; this.scene.fog = null;
      const gv = this.rig.fence.grp.visible; this.rig.fence.grp.visible = false;
      r.setScissorTest(true);
      r.setViewport(size0.x - w - m0, stackBottom, w, h); r.setScissor(size0.x - w - m0, stackBottom, w, h);
      r.render(this.scene, bc);
      r.setScissorTest(false); r.setViewport(0, 0, size0.x, size0.y);
      this.rig.fence.grp.visible = gv; this.scene.fog = fg;
      this.birdBox = { right: m0, bottom: stackBottom, w, h };
    } else this.birdBox = null;
    if (this.showGrip && this.rig?.model.tcp) {
      const size = r.getSize(new THREE.Vector2());
      const w = Math.round(Math.min(300, size.x * .26)), h = Math.round(w * .75), m = 12;
      const gc = this.gripCam;
      this.rig.mount.updateWorldMatrix(true, false);
      this.rig.mount.matrixWorld.decompose(gc.position, gc.quaternion, new THREE.Vector3());
      gc.aspect = w / h; gc.updateProjectionMatrix();
      r.setScissorTest(true);
      r.setViewport(size.x - w - m, m, w, h); r.setScissor(size.x - w - m, m, w, h);
      r.render(this.scene, gc);
      r.setScissorTest(false); r.setViewport(0, 0, size.x, size.y);
      this.gripBox = { right: m, bottom: m, w, h };
    } else this.gripBox = null;
  }
}
