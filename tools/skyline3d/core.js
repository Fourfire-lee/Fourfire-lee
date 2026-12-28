import * as THREE from 'three';
import { RoundedBoxGeometry } from './lib/addons/geometries/RoundedBoxGeometry.js';

export const THEMES = {
  green: {
    light: {
      bg: '#FFFFFF', l0: '#EBEDF0',
      levels: ['#9be9a8', '#40c463', '#30a14e', '#216e39'],
      label: '#57606A', labelStrong: '#1F2328', footer: '#8C959F',
      shadowOpacity: 0.17,
    },
    dark: {
      bg: '#0D1117', l0: '#1E2734',
      levels: ['#0e4429', '#006d32', '#26a641', '#39d353'],
      label: '#7D8590', labelStrong: '#E6EDF3', footer: '#6E7681',
      shadowOpacity: 0.50,
    },
  },
  ember: {
    light: {
      bg: '#FBF6EE', l0: '#EAE2D3',
      levels: ['#F7C48E', '#EE9250', '#DC5E2C', '#A82E16'],
      label: '#8A7258', labelStrong: '#2D241B', footer: '#A68D72',
      shadowOpacity: 0.19,
    },
    dark: {
      bg: '#0D1117', l0: '#2B2521',
      levels: ['#8C3B22', '#C45127', '#EA6E35', '#FFA25B'],
      label: '#A89682', labelStrong: '#F5E8DA', footer: '#7D6E5E',
      shadowOpacity: 0.50,
    },
  },
  tokyo: {
    light: {
      bg: '#FFFFFF', l0: '#E4E6F0',
      levels: ['#A9DEC2', '#5FC292', '#289A6C', '#136B49'],
      label: '#565F89', labelStrong: '#1A1B26', footer: '#7A81A8',
      shadowOpacity: 0.17,
    },
    dark: {
      bg: '#0D1117', l0: '#25273A',
      levels: ['#2E4B3C', '#3D6B4F', '#6BA368', '#9ECE6A'],
      label: '#7D87AD', labelStrong: '#C0CAF5', footer: '#565F89',
      shadowOpacity: 0.38,
    },
  },
};

const MONTH_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function shortMonth(iso) {
  const m = parseInt(iso.slice(5, 7), 10);
  return MONTH_EN[m - 1];
}

export function buildMonths(weeks, gridW, STEP) {
  // One label per month at the first week index where that month appears.
  // Multi-year charts add the year to the first label and every January.
  const seen = new Map();
  for (let w = 0; w < weeks.length; w++) {
    for (const d of weeks[w].days) {
      const ym = d.date.slice(0, 7);
      if (!seen.has(ym)) seen.set(ym, { date: d.date, w });
    }
  }
  const sorted = [...seen.values()].sort((a, b) => a.w - b.w);
  const out = [];
  for (let i = 0; i < sorted.length; i++) {
    const m = sorted[i];
    // Prefer the full upcoming month over a tiny 1-4 day tail stub of the previous month
    if (out.length > 0 && m.w - out[out.length - 1].w < 2) {
      out.pop();
    }
    const monthIdx = parseInt(m.date.slice(5, 7), 10) - 1;
    const yearShort = m.date.slice(2, 4);
    const withYear = out.length === 0 || monthIdx === 0;
    const label = withYear ? `${MONTH_EN[monthIdx]} '${yearShort}` : MONTH_EN[monthIdx];
    out.push({ label, w: m.w, x: m.w * STEP - gridW / 2 + STEP / 2 });
  }
  return out;
}

export async function createSkyline({ styleName, modeName, width, height, params, host, data }) {
  const theme = THEMES[styleName][modeName];
  const transparentBg = (params.alpha ?? 1) !== 0 && params.alpha !== '0';
  const fixedOrbit = (params.fixed ?? 0) === 1 || params.fixed === '1';

  const W = width;
  const H = height;
  const yawDeg = parseFloat(params.yaw ?? '-20');
  const elevDeg = parseFloat(params.elev ?? '30');
  const MAX_H = parseFloat(params.mh ?? '2.7');
  const H_ONE = parseFloat(params.h1 ?? '0.80');
  const P_EXP = parseFloat(params.pe ?? '0.72');
  const CELL = parseFloat(params.cell ?? '0.86');
  const STEP = 1.0;

  const { stats, cells, weeks } = data;
  const weeksCount = stats.weeks || 53;
  const gridW = weeksCount * STEP;
  const gridD = 7 * STEP;
  const scalePeak = Math.max(1, stats.scalePeak || stats.peak || 1);

  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  renderer.setSize(W, H);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NoToneMapping;
  renderer.setClearColor(new THREE.Color(theme.bg), transparentBg ? 0 : 1);
  renderer.domElement.style.display = 'block';
  if (host) host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = transparentBg ? null : new THREE.Color(theme.bg);

  scene.add(new THREE.AmbientLight(0xffffff, 1.5184));
  const keyDir = new THREE.Vector3(-0.5664, 0.7378, 0.3664).normalize();
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.copy(keyDir).multiplyScalar(90);
  key.castShadow = true;
  key.shadow.mapSize.set(fixedOrbit ? 2048 : 4096, fixedOrbit ? 2048 : 4096);
  key.shadow.camera.left = -38;
  key.shadow.camera.right = 38;
  key.shadow.camera.top = 38;
  key.shadow.camera.bottom = -38;
  key.shadow.camera.near = 10;
  key.shadow.camera.far = 180;
  key.shadow.bias = -0.0003;
  key.shadow.normalBias = 0.02;
  scene.add(key);
  scene.add(key.target);

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(gridW * 3, gridD * 6),
    new THREE.ShadowMaterial({ opacity: theme.shadowOpacity })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.005;
  ground.receiveShadow = true;
  scene.add(ground);

  const materials = [theme.l0, ...theme.levels].map((hex) => new THREE.MeshLambertMaterial({
    color: new THREE.Color(hex),
  }));

  function heightFor(count) {
    if (count <= 0) return 0.02;
    if (count === 1) return H_ONE;
    const denom = Math.max(1e-6, Math.pow(scalePeak, P_EXP) - 1);
    const h = H_ONE + (MAX_H - H_ONE) * ((Math.pow(count, P_EXP) - 1) / denom);
    return Math.min(MAX_H, Math.max(H_ONE, h));
  }

  const geoCache = new Map();
  function getGeo(h, isL0) {
    const k = Math.round(h * 200) / 200;
    const key = (isL0 ? 'z' : 'h') + k;
    if (!geoCache.has(key)) {
      if (isL0) geoCache.set(key, new THREE.BoxGeometry(CELL, k, CELL));
      else {
        const radius = Math.min(0.09, k * 0.14);
        geoCache.set(key, new RoundedBoxGeometry(CELL, k, CELL, 3, radius));
      }
    }
    return geoCache.get(key);
  }

  const root = new THREE.Group();
  scene.add(root);
  const fitPoints = [];

  for (const c of cells) {
    const h = heightFor(c.count);
    const isL0 = c.count === 0;
    const cx = c.w * STEP - gridW / 2 + STEP / 2;
    const cz = c.row * STEP - gridD / 2 + STEP / 2;
    const mesh = new THREE.Mesh(getGeo(h, isL0), materials[c.level]);
    mesh.position.set(cx, h / 2, cz);
    mesh.castShadow = !isL0;
    mesh.receiveShadow = false;
    root.add(mesh);
    fitPoints.push(new THREE.Vector3(cx, isL0 ? 0.02 : h, cz));
    if (!isL0) fitPoints.push(new THREE.Vector3(cx, 0, cz));
  }

  function makeLabelMesh(text, sizeWorld, colorHex, align) {
    const cw = 512, ch = 128;
    const canvas = document.createElement('canvas');
    canvas.width = cw; canvas.height = ch;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, cw, ch);
    ctx.fillStyle = colorHex;
    ctx.font = '600 62px "Segoe UI", -apple-system, "Liberation Sans", "DejaVu Sans", sans-serif';
    ctx.textBaseline = 'middle';
    const padPx = 18;
    if (align === 'left') { ctx.textAlign = 'left'; ctx.fillText(text, padPx, ch / 2 + 2); }
    else if (align === 'right') { ctx.textAlign = 'right'; ctx.fillText(text, cw - padPx, ch / 2 + 2); }
    else { ctx.textAlign = 'center'; ctx.fillText(text, cw / 2, ch / 2 + 2); }
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
    tex.generateMipmaps = true;
    tex.minFilter = THREE.LinearMipmapLinearFilter;
    tex.magFilter = THREE.LinearFilter;
    const planeW = sizeWorld * (cw / ch);
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(planeW, sizeWorld),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, toneMapped: false })
    );
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.y = 0.03;
    mesh.userData.visLeft = align === 'left' ? 0 : (align === 'right' ? -text.length * sizeWorld * 0.56 : -text.length * sizeWorld * 0.28);
    mesh.userData.visRight = align === 'left' ? text.length * sizeWorld * 0.56 : (align === 'right' ? 0 : text.length * sizeWorld * 0.28);
    mesh.userData.offsetX = align === 'left' ? (planeW / 2 - padWorld(sizeWorld)) : (align === 'right' ? (-planeW / 2 + padWorld(sizeWorld)) : 0);
    return mesh;
  }
  function padWorld(sizeWorld) { return sizeWorld * (18 / 128); }

  const monthSize = parseFloat(params.ms ?? '1.5');
  const daySize = parseFloat(params.ds ?? '1.3');
  const zNear = gridD / 2 + parseFloat(params.zn ?? '1.65');
  const months = buildMonths(weeks, gridW, STEP);
  for (const m of months) {
    const lm = makeLabelMesh(m.label, monthSize, theme.label, 'left');
    lm.position.x = m.x + lm.userData.offsetX;
    lm.position.z = zNear;
    root.add(lm);
    fitPoints.push(new THREE.Vector3(m.x + lm.userData.visLeft - 0.15, 0, zNear + monthSize * 0.7));
    fitPoints.push(new THREE.Vector3(m.x + lm.userData.visRight + 0.15, 0, zNear - monthSize * 0.7));
  }

  const xLeft = -gridW / 2 - parseFloat(params.xl ?? '1.75');
  for (const [row, name] of [[1, 'Mon'], [3, 'Wed'], [5, 'Fri']]) {
    const lm = makeLabelMesh(name, daySize, theme.label, 'right');
    lm.position.x = xLeft + lm.userData.offsetX;
    lm.position.z = row * STEP - gridD / 2 + STEP / 2;
    root.add(lm);
    fitPoints.push(new THREE.Vector3(xLeft + lm.userData.visLeft - 0.15, 0, lm.position.z + daySize * 0.7));
  }

  const camera = new THREE.OrthographicCamera(-10, 10, 10, -10, 0.1, 1000);
  const lookTarget = new THREE.Vector3(0, 0.6, 0.4);
  const aspect = W / H;
  const fillX = parseFloat(params.fx ?? '0.90');
  const fillY = parseFloat(params.fy ?? '0.88');
  const yawMin = parseFloat(params.yawMin ?? '-26');
  const yawMax = parseFloat(params.yawMax ?? '-14');

  function camDir(yaw, elev) {
    const a = THREE.MathUtils.degToRad(yaw);
    const e = THREE.MathUtils.degToRad(elev);
    return new THREE.Vector3(Math.cos(e) * Math.sin(a), Math.sin(e), Math.cos(e) * Math.cos(a));
  }

  function localBounds(yw, el) {
    camera.position.copy(camDir(yw, el)).multiplyScalar(200).add(lookTarget);
    camera.up.set(0, 1, 0);
    camera.lookAt(lookTarget);
    camera.updateMatrixWorld(true);
    const inv = camera.matrixWorldInverse;
    const tmp = new THREE.Vector3();
    let minVx = Infinity, maxVx = -Infinity, minVy = Infinity, maxVy = -Infinity;
    for (const p of fitPoints) {
      tmp.copy(p).applyMatrix4(inv);
      if (tmp.x < minVx) minVx = tmp.x;
      if (tmp.x > maxVx) maxVx = tmp.x;
      if (tmp.y < minVy) minVy = tmp.y;
      if (tmp.y > maxVy) maxVy = tmp.y;
    }
    return { minVx, maxVx, minVy, maxVy };
  }

  let fixedHalfH = null;
  let fixedCenterVx = 0, fixedCenterVy = 0;
  if (fixedOrbit) {
    let sumCx = 0, sumCy = 0, cnt = 0;
    for (let i = 0; i <= 32; i++) {
      const yw = yawMin + (yawMax - yawMin) * i / 32;
      const b = localBounds(yw, elevDeg);
      sumCx += (b.minVx + b.maxVx) / 2;
      sumCy += (b.minVy + b.maxVy) / 2;
      cnt++;
    }
    const avgCx = sumCx / cnt, avgCy = sumCy / cnt;
    let needHalfH = 0;
    for (let i = 0; i <= 32; i++) {
      const yw = yawMin + (yawMax - yawMin) * i / 32;
      const b = localBounds(yw, elevDeg);
      const needW = Math.max(Math.abs(b.minVx - avgCx), Math.abs(b.maxVx - avgCx));
      const needH = Math.max(Math.abs(b.minVy - avgCy), Math.abs(b.maxVy - avgCy));
      needHalfH = Math.max(needHalfH, needH / fillY, (needW / fillX) / aspect);
    }
    fixedHalfH = needHalfH;
    fixedCenterVx = avgCx;
    fixedCenterVy = avgCy;
  }

  function placeCamera(yaw, elev = elevDeg) {
    camera.position.copy(camDir(yaw, elev)).multiplyScalar(200).add(lookTarget);
    camera.up.set(0, 1, 0);
    camera.lookAt(lookTarget);
    let halfH, halfW, cxLocal, cyLocal;
    if (fixedOrbit && fixedHalfH !== null) {
      halfH = fixedHalfH;
      halfW = halfH * aspect;
      cxLocal = fixedCenterVx;
      cyLocal = fixedCenterVy;
    } else {
      camera.updateMatrixWorld(true);
      const b = localBounds(yaw, elev);
      halfH = Math.max((b.maxVy - b.minVy) / (2 * fillY), (b.maxVx - b.minVx) / (2 * fillX) / aspect);
      halfW = halfH * aspect;
      cxLocal = (b.minVx + b.maxVx) / 2;
      cyLocal = (b.minVy + b.maxVy) / 2;
    }
    camera.left = cxLocal - halfW;
    camera.right = cxLocal + halfW;
    camera.top = cyLocal + halfH;
    camera.bottom = cyLocal - halfH;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
    renderer.render(scene, camera);
  }

  placeCamera(yawDeg, elevDeg);
  return { renderer, scene, camera, theme, stats, transparentBg, placeCamera };
}

export function decorateCard({ width, height, theme, stats, transparentBg }) {
  const card = document.getElementById('card');
  card.style.width = width + 'px';
  card.style.height = height + 'px';
  const bg = transparentBg ? 'transparent' : theme.bg;
  card.style.background = bg;
  document.documentElement.style.background = bg;
  document.body.style.background = bg;
  document.getElementById('title').style.color = theme.labelStrong;
  document.getElementById('subtitle').style.color = theme.label;
  document.getElementById('legend').style.color = theme.label;
  document.getElementById('footer').style.color = theme.footer;
  document.getElementById('title').textContent = `${stats.total.toLocaleString('en-US')} contributions`;
  document.getElementById('subtitle').textContent =
    `Fourfire  ·  ${shortMonth(stats.firstDate)} ${stats.firstDate.slice(0, 4)} – ${shortMonth(stats.lastDate)} ${stats.lastDate.slice(0, 4)}  ·  ${stats.active} active days  ·  best day ${stats.peak}`;
  document.getElementById('footer').textContent = 'github.com/Fourfire-lee';
  const sw = document.getElementById('swatches');
  sw.innerHTML = '';
  for (const c of [theme.l0, ...theme.levels]) {
    const d = document.createElement('div');
    d.className = 'sw';
    d.style.background = c;
    sw.appendChild(d);
  }
}

