// Draws one explainer scene: a labelled 3D diagram built from the storyboard, with 2D text on top.
// Everything is a pure function of the frame number so that cached renders stay reproducible.
import * as T from '/three.module.js';

const plan = window.sceneData;
const {width, height, accent, background, surface, ink} = plan;
const look = plan.look;
const portrait = height > width;
const unit = portrait ? width / 1080 : width / 1920;
const fonts = {
    sans: '"Arial", "Liberation Sans", sans-serif',
    hand: '"Segoe Print", "Comic Sans MS", cursive',
    mono: '"Consolas", "DejaVu Sans Mono", monospace',
    round: '"Trebuchet MS", "Noto Sans", sans-serif',
    serif: '"Georgia", "Liberation Serif", serif',
};
const FONT = fonts[look?.typography.family] || '"Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif';
const titleWeight = look?.typography.titleWeight ?? 700;

const clamp = (value, low = 0, high = 1) => Math.max(low, Math.min(high, value));
const ease = value => 1 - (1 - clamp(value)) ** 3;
const isLight = new T.Color(background).getHSL({}, T.SRGBColorSpace).l > .55;
const noise = n => { const x = Math.sin(n * 127.1 + 31.7) * 43758.5453; return x - Math.floor(x); };

// ---------------------------------------------------------------- page layout
const canvas = document.querySelector('canvas');
canvas.width = width;
canvas.height = height;
const ctx = canvas.getContext('2d');

function wrap(text, size, max, weight = 600) {
    ctx.font = `${weight} ${size}px ${FONT}`;
    const lines = [];
    let line = '';
    for (const word of String(text).split(/\s+/)) {
        const next = line ? `${line} ${word}` : word;
        if (line && ctx.measureText(next).width > max) { lines.push(line); line = word; } else line = next;
    }
    if (line) lines.push(line);
    return lines;
}

const left = Math.max(plan.safe.left, 64 * unit);
const right = width - Math.max(plan.safe.right, 64 * unit);
const top = Math.max(plan.safe.top, 54 * unit);
const bottom = plan.content_band ? plan.content_band[1] : height - Math.max(plan.safe.bottom, 46 * unit);

let titleSize = (portrait ? 68 : 62) * unit * (look ? 1.18 : 1);
let titleLines = wrap(plan.title, titleSize, right - left, titleWeight);
while (titleLines.length > 2 && titleSize > 34 * unit) {
    titleSize -= 4 * unit;
    titleLines = wrap(plan.title, titleSize, right - left, titleWeight);
}
const titleBottom = top + 30 * unit + titleLines.slice(0, 2).length * titleSize * 1.18;
const formulas = (plan.diagram?.details || []).slice(0, 3);
const formulaSize = (portrait ? 40 : 38) * unit;
const footerSize = (portrait ? 40 : 34) * unit;
const footerHeight = footerSize * 2.1;
const formulaTop = bottom - footerHeight - formulas.length * formulaSize * 1.55 - 8 * unit;
const area = {
    x: left,
    y: Math.round(titleBottom + 14 * unit),
    width: Math.round(right - left),
    height: Math.round(Math.max(200 * unit, formulaTop - titleBottom - 24 * unit)),
};

// ---------------------------------------------------------------- 3D stage
const gpu = new T.WebGLRenderer({alpha: true, antialias: true, preserveDrawingBuffer: true});
gpu.setPixelRatio(1);
gpu.setSize(area.width, area.height);
gpu.setClearColor(0, 0);
gpu.shadowMap.enabled = true;
gpu.shadowMap.type = T.PCFSoftShadowMap;
const info = gpu.getContext().getExtension('WEBGL_debug_renderer_info');
window.rendererName = String(gpu.getContext().getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gpu.getContext().RENDERER));

const scene = new T.Scene();
const camera = new T.PerspectiveCamera(30, area.width / area.height, .1, 400);
scene.add(new T.HemisphereLight(0xffffff, new T.Color(background), isLight ? 2.2 : 1.7));
const sun = new T.DirectionalLight(0xffffff, look?.lighting.key ?? 2.2);
sun.position.set(-7, 14, 9);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, {left: -16, right: 16, top: 16, bottom: -16, near: 1, far: 50});
sun.shadow.radius = 5;
scene.add(sun);
const rim = new T.DirectionalLight(new T.Color(accent), look?.lighting.rim ?? 1.3);
rim.position.set(9, 3, -6);
scene.add(rim);
const stage = new T.Group();
scene.add(stage);

const hues = [accent, '#8f7ee7', '#f0a64b', '#4fc79a', '#e66b8a', '#5aa9e6'];
const calm = new T.Color(surface).lerp(new T.Color(ink), isLight ? .2 : .14);
const solid = (color, extra = {}) => new T.MeshStandardMaterial({
    color, metalness: look?.materials.metalness ?? .22, roughness: look?.materials.roughness ?? .42, ...extra,
});
const lineMaterial = new T.MeshBasicMaterial({color: new T.Color(ink), transparent: true, opacity: .28});

function add(geometry, material, position = [0, 0, 0], parent = stage) {
    const mesh = new T.Mesh(geometry, material);
    mesh.position.set(...position);
    mesh.castShadow = !material.transparent;
    mesh.receiveShadow = !material.transparent;
    parent.add(mesh);
    return mesh;
}

function slab(w, h, d, radius = .18) {
    if (look) {
        d *= look.geometry.depth;
        radius = Math.min(w / 2, h / 2, look.geometry.corner);
    }
    const x = w / 2 - radius, y = h / 2 - radius;
    const shape = new T.Shape();
    shape.absarc(x, y, radius, 0, Math.PI / 2);
    shape.absarc(-x, y, radius, Math.PI / 2, Math.PI);
    shape.absarc(-x, -y, radius, Math.PI, Math.PI * 1.5);
    shape.absarc(x, -y, radius, Math.PI * 1.5, Math.PI * 2);
    const bevel = Math.min(.06, d / 4);
    const geometry = new T.ExtrudeGeometry(shape, {
        depth: d - bevel * 2, bevelThickness: bevel, bevelSize: bevel, bevelOffset: -bevel,
        bevelSegments: 3, curveSegments: 10,
    });
    geometry.center();
    return geometry;
}

const narrow = area.width / area.height < 1;
const actors = [];   // update(time, progress, active) callbacks
const labels = [];   // {at: () => Vector3, text, index, width}
const extents = [];  // points that the camera must keep in view
const label = (at, text, index, maxWidth, options = {}) => {
    const position = typeof at === 'function' ? at : () => at;
    labels.push({at: position, text, index, width: maxWidth, ...options});
};

// plan.marks holds the frame at which the narrator reaches each item; every highlight follows it.
let marks = [];
let now = Infinity;  // the frame being drawn; before the first one, everything counts as reached
const markOf = index => marks[Math.min(index, marks.length - 1)];
const reached = index => now >= markOf(index) - 3;
const spokenNow = () => marks.reduce((best, mark, i) => reached(i) && (best < 0 || mark >= marks[best]) ? i : best, -1);
const pop = index => 1 + .13 * Math.max(0, 1 - Math.abs(now - markOf(index) - 4) / 10);

// Items appear one after another, then light up as the narration reaches them.
function highlight(object, material, index, color) {
    material.emissive = new T.Color(color);
    actors.push((time, progress, active) => {
        const entered = ease((time - .15 - index * .22) / (look?.animation.reveal ?? .7));
        object.scale.setScalar((.35 + .65 * entered) * pop(index));
        const lit = index === active;
        material.color.set(reached(index) ? color : calm);
        material.emissiveIntensity = lit ? .42 + .14 * Math.sin(time * 4) : reached(index) ? .12 : 0;
    });
}

function curve(points, radius = .035, material = lineMaterial) {
    const path = new T.CatmullRomCurve3(points.map(point => new T.Vector3(...point)));
    add(new T.TubeGeometry(path, 48, radius, 8, false), material);
    return path;
}

function packets(path, index, color = accent, count = 3) {
    for (let i = 0; i < count; i++) {
        const dot = add(new T.SphereGeometry(.1, 18, 12), solid(color, {emissive: color, emissiveIntensity: .8}));
        actors.push((time, progress, active) => {
            dot.visible = reached(index);
            path.getPointAt((time * .5 + i / count) % 1, dot.position);
        });
    }
}

function arrowHead(path, color) {
    const head = add(new T.ConeGeometry(.13, .3, 18), solid(color));
    path.getPointAt(.97, head.position);
    head.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), path.getTangentAt(.97));
}

// ---------------------------------------------------------------- diagrams
function flow(items, tokens) {
    const vertical = portrait;
    const w = vertical ? 4.6 : 2.5, h = vertical ? 1.15 : 1.5;
    const step = vertical ? h + (tokens ? .65 : .75) : w + .95;
    const place = i => vertical ? [0, ((items.length - 1) / 2 - i) * step, 0] : [(i - (items.length - 1) / 2) * step, tokens ? .8 : 0, 0];
    items.forEach((text, i) => {
        const [x, y, z] = place(i);
        const material = solid(calm);
        const box = add(slab(w, h, .55), material, [x, y, z]);
        highlight(box, material, i, hues[0]);
        label(new T.Vector3(x, y, .45), text, i, w, {inside: true});
        if (i) {
            const [px, py] = place(i - 1);
            const path = curve(vertical ? [[px, py - h / 2, 0], [x, y + h / 2 + .06, 0]] : [[px + w / 2, py, 0], [x - w / 2 - .06, y, 0]]);
            arrowHead(path, accent);
            packets(path, i, accent, 2);
        }
        if (tokens && !vertical) {
            for (let k = 0; k < 6; k++) {
                const level = .25 + noise(i * 11 + k) * 1.35;
                const bar = add(new T.BoxGeometry(.28, 1, .28), solid(hues[1]), [x + (k - 2.5) * .36, -1.9, 0]);
                actors.push((time, progress, active) => {
                    bar.scale.y = Math.max(.04, level * ease((time - .6 - i * .25 - k * .05) / .8));
                    bar.position.y = -2.1 + bar.scale.y / 2;
                    bar.material.color.set(reached(i) ? hues[1] : calm);
                });
            }
            curve([[x, y - h / 2, 0], [x, -.55, 0]], .02);
        }
    });
}

function fork(source, branches, trunk) {
    const first = trunk ? 1 : 0;  // a trunk is the first item, ahead of the source
    const rows = branches.length;
    const gap = 1.55;
    const spread = portrait ? .78 : 1;
    const from = narrow ? [0, rows * gap / 2 + 1.5, 0] : [-4.2 * spread, 0, 0];
    const origin = solid(calm);
    highlight(add(slab(3, 1.4, .6), origin, from), origin, first, hues[0]);
    label(new T.Vector3(from[0], from[1], .5), source, first, 3, {inside: true});
    if (trunk) {
        const pre = narrow ? [0, from[1] + 2.1, 0] : [from[0] - 4 * spread, 0, 0];
        const material = solid(calm);
        highlight(add(slab(2.6, 1.2, .5), material, pre), material, 0, hues[1]);
        label(new T.Vector3(pre[0], pre[1], .45), trunk, 0, 2.6, {inside: true});
        const path = curve(narrow ? [[0, pre[1] - .6, 0], [0, from[1] + .75, 0]] : [[pre[0] + 1.3, 0, 0], [from[0] - 1.56, 0, 0]]);
        arrowHead(path, accent);
        packets(path, 0, accent, 2);
    }
    branches.forEach((text, i) => {
        const y = ((rows - 1) / 2 - i) * gap;
        const to = narrow ? [.7, y - .4, 0] : [3.6 * spread, y, 0];
        const material = solid(calm);
        highlight(add(slab(3.5, 1.15, .5), material, to), material, first + 1 + i, hues[(i % 5) + 1]);
        label(new T.Vector3(to[0], to[1], .45), text, first + 1 + i, 3.5, {inside: true});
        const path = curve(narrow
            ? [[-1.1, from[1] - .7, 0], [-2.1, (from[1] + to[1]) / 2, .4], [to[0] - 1.8, to[1], 0]]
            : [[from[0] + 1.5, 0, 0], [(from[0] + to[0]) / 2, y * .8, .5], [to[0] - 1.8, y, 0]]);
        arrowHead(path, hues[(i % 5) + 1]);
        packets(path, first + 1 + i, hues[(i % 5) + 1]);
    });
}

function groups(items) {
    const step = portrait && items.length > 2 ? 2.35 : 3.5;
    items.forEach((text, i) => {
        const x = (i - (items.length - 1) / 2) * step;
        const color = hues[i % hues.length];
        const group = new T.Group();
        group.position.x = x;
        stage.add(group);
        add(new T.CylinderGeometry(step * .4, step * .44, .3, 48), solid(calm), [0, -1.6, 0], group);
        for (let k = 0; k < 14; k++) {
            const material = solid(color);
            const shape = i % 2 ? new T.SphereGeometry(.24, 24, 16) : slab(.42, .42, .42, .08);
            const piece = add(shape, material, [0, 0, 0], group);
            const angle = k * 2.399, radius = step * .27 * Math.sqrt((k + 1) / 14);
            actors.push((time, progress, active) => {
                const entered = ease((time - .2 - i * .3 - k * .05) / .8);
                piece.position.set(Math.cos(angle + time * .22) * radius,
                    -1.15 + (k % 5) * .46 * entered + Math.sin(time * 1.4 + k) * .06, Math.sin(angle + time * .22) * radius);
                piece.scale.setScalar(entered);
                material.color.set(reached(i) ? color : calm);
            });
        }
        label(new T.Vector3(x, -2.25, step * .36), text, i, step * .95);
        extents.push(new T.Vector3(x - step / 2, 1.6, 0), new T.Vector3(x + step / 2, -2.6, 0));
    });
}

function stack(items) {
    const gap = .95, w = portrait ? 3.6 : 5.2;
    const base = -(items.length - 1) * gap / 2;
    items.forEach((text, i) => {
        const y = base + i * gap;
        const material = solid(calm);
        const layer = add(slab(w, 3, .42, .35), material, [-1.3, y, 0]);
        layer.rotation.x = -Math.PI / 2;
        highlight(layer, material, i, hues[i % hues.length]);
        label(new T.Vector3(-1.3 + w / 2 + 1.9, y, .9), text, i, 3.1);
        curve([[-1.3 + w / 2, y, .9], [-1.3 + w / 2 + .35, y, .9]], .025);
    });
    const beam = add(new T.TorusGeometry(.5, .04, 10, 64), solid(accent, {emissive: accent, emissiveIntensity: 1}), [-1.3, base, 0]);
    beam.rotation.x = Math.PI / 2;
    beam.scale.set(w * 1.15, 3.6, 1);
    actors.push(time => { beam.position.y = base - .3 + ((time * .55) % 1) * (items.length * gap - .35); });
}

function matrix(items, causal) {
    const n = Math.max(items.length, 3);
    const cell = 1.05, offset = (n - 1) * cell / 2;
    for (let row = 0; row < n; row++) {
        for (let column = 0; column < n; column++) {
            const masked = causal && column > row;
            const value = masked ? .06 : .18 + noise(row * 17 + column * 5) * 1.05;
            const material = solid(calm, masked ? {transparent: true, opacity: .28} : {});
            const tile = add(new T.BoxGeometry(.88, 1, .88), material, [column * cell - offset, 0, row * cell - offset]);
            actors.push((time, progress, active) => {
                const current = spokenNow();
                const grow = ease((time - .15 - (row + column) * .07) / .8);
                tile.scale.y = Math.max(.05, (reached(row) ? value : .08) * grow);
                tile.position.y = tile.scale.y / 2;
                material.color.set(masked ? ink : row === current ? '#f0a64b' : reached(row) ? accent : calm);
                material.emissive.set(material.color);
                material.emissiveIntensity = !masked && row === current ? .3 : 0;
            });
        }
    }
    items.forEach((text, i) => {
        label(new T.Vector3(-offset - 1.9, .25, i * cell - offset), text, i, 2.4);
    });
    extents.push(new T.Vector3(-offset - 3.1, 0, offset), new T.Vector3(offset + .6, 1.4, -offset - .6));
    return {elevation: 1.02, azimuth: 0, floor: false};
}

function bars(items, values) {
    const data = values?.length === items.length ? values : items.map((_, i) => i + 1);
    const highest = Math.max(...data) || 1;
    const step = portrait ? 1.7 : 2.4;
    items.forEach((text, i) => {
        const x = (i - (items.length - 1) / 2) * step;
        const level = Math.max(.12, data[i] / highest * 4);
        const material = solid(calm);
        const bar = add(new T.BoxGeometry(step * .56, 1, step * .56), material, [x, 0, 0]);
        material.emissive = new T.Color(hues[i % hues.length]);
        actors.push((time, progress, active) => {
            bar.scale.y = Math.max(.05, level * ease((time - .25 - i * .3) / 1.4));
            bar.position.y = -2 + bar.scale.y / 2;
            material.color.set(reached(i) ? hues[i % hues.length] : calm);
            material.emissiveIntensity = i === active ? .35 : 0;
        });
        label(new T.Vector3(x, -2.55, step * .3), text, i, step * .95);
        extents.push(new T.Vector3(x - step / 2, 2.3, 0), new T.Vector3(x + step / 2, -2.9, 0));
    });
    add(new T.BoxGeometry(items.length * step + .4, .12, step), solid(calm), [0, -2.08, 0]);
}

function loss(items) {
    const heightAt = (x, z) => .16 * (x * x * .8 + z * z * 1.2) + .22 * Math.sin(x * 1.6) * Math.cos(z * 1.4) - 1.6;
    const geometry = new T.PlaneGeometry(9, 7, 64, 52);
    geometry.rotateX(-Math.PI / 2);
    const position = geometry.attributes.position, colors = [];
    const low = new T.Color(accent), high = new T.Color(hues[1]);
    for (let i = 0; i < position.count; i++) {
        const y = heightAt(position.getX(i), position.getZ(i));
        position.setY(i, y);
        const color = low.clone().lerp(high, clamp((y + 1.7) / 3.4));
        colors.push(color.r, color.g, color.b);
    }
    geometry.setAttribute('color', new T.Float32BufferAttribute(colors, 3));
    geometry.computeVertexNormals();
    add(geometry, solid(0xffffff, {vertexColors: true, side: T.DoubleSide}));
    add(geometry, new T.MeshBasicMaterial({color: new T.Color(ink), wireframe: true, transparent: true, opacity: .09}));
    // Walk downhill from a corner so that the ball shows a real descent on this surface.
    const points = [];
    let x = 3.9, z = 2.6;
    for (let i = 0; i < 60; i++) {
        points.push(new T.Vector3(x, heightAt(x, z) + .22, z));
        const dx = (heightAt(x + .01, z) - heightAt(x - .01, z)) / .02;
        const dz = (heightAt(x, z + .01) - heightAt(x, z - .01)) / .02;
        x -= .16 * dx;
        z -= .16 * dz;
    }
    const path = new T.CatmullRomCurve3(points);
    add(new T.TubeGeometry(path, 120, .045, 8), solid('#f0a64b', {emissive: '#f0a64b', emissiveIntensity: .7}));
    const ball = add(new T.SphereGeometry(.25, 32, 20), solid('#f0a64b', {emissive: '#f0a64b', emissiveIntensity: .5}));
    // The ball rolls to each item's place on the slope as that item is spoken.
    const place = i => items.length > 1 ? i / (items.length - 1) : 1;
    actors.push((time, progress, active) => {
        const before = marks.reduce((best, mark, i) => active >= 0 && i !== active && mark < marks[active]
            && (best < 0 || mark > marks[best]) ? i : best, -1);
        const from = before < 0 ? 0 : place(before), to = active < 0 ? 0 : place(active);
        path.getPointAt(clamp(from + (to - from) * ease((now - markOf(Math.max(0, active)) + 3) / 24)), ball.position);
    });
    items.forEach((text, i) => {
        const at = path.getPointAt(items.length > 1 ? i / (items.length - 1) : 0)
            .add(new T.Vector3(0, .8 + (items.length - 1 - i) * (portrait ? 1 : .35), 0));
        label(at, text, i, 2.5);
    });
    return {elevation: .62, azimuth: -.3, floor: false};
}

function rotation(items) {
    const radius = 2.6;
    add(new T.TorusGeometry(radius, .025, 10, 120), lineMaterial);
    add(new T.TorusGeometry(radius * .5, .012, 8, 90), lineMaterial);
    curve([[-radius - .4, 0, 0], [radius + .4, 0, 0]], .015);
    curve([[0, -radius - .4, 0], [0, radius + .4, 0]], .015);
    items.forEach((text, i) => {
        const color = hues[i % hues.length];
        const arm = new T.Group();
        stage.add(arm);
        add(new T.CylinderGeometry(.065, .065, radius - .3, 14), solid(color), [(radius - .3) / 2, 0, 0], arm).rotation.z = -Math.PI / 2;
        add(new T.ConeGeometry(.2, .42, 20), solid(color), [radius - .16, 0, 0], arm).rotation.z = -Math.PI / 2;
        const angle = time => .45 + i * Math.PI * 2 / items.length + time * (.22 + i * .09);
        actors.push(time => { arm.rotation.z = angle(time); });
        let seconds = 0;
        actors.push(time => { seconds = time; });
        label(() => new T.Vector3(Math.cos(angle(seconds)) * (radius + .75), Math.sin(angle(seconds)) * (radius + .55), 0), text, i, 2.2);
    });
    extents.push(new T.Vector3(-radius - 1.9, -radius - 1.1, 0), new T.Vector3(radius + 1.9, radius + 1.1, 0));
    return {floor: false};
}

function orbit(items) {
    const [center, ...others] = items.length > 1 ? items : [plan.title, ...items];
    const core = solid(calm);
    const heart = add(new T.IcosahedronGeometry(1.15, 1), core);
    core.flatShading = true;
    highlight(heart, core, 0, hues[0]);
    actors.push(time => heart.rotation.set(time * .18, time * .27, 0));
    add(new T.IcosahedronGeometry(1.55, 1), new T.MeshBasicMaterial({color: new T.Color(accent), wireframe: true, transparent: true, opacity: .2}));
    label(new T.Vector3(0, 0, 1.7), center, 0, 2.9, {inside: true});
    const rx = narrow ? 2.7 : portrait ? 3.9 : 4.6, ry = narrow ? 3.7 : 2.25;
    others.forEach((text, i) => {
        const angle = (others.length === 1 ? 0 : others.length === 2 ? Math.PI * i : Math.PI / 2 - i * Math.PI * 2 / others.length)
            + (others.length === 4 ? Math.PI / 4 : 0);
        const to = [Math.cos(angle) * rx, Math.sin(angle) * ry, 0];
        const color = hues[(i % 5) + 1];
        const material = solid(calm);
        const moon = add(new T.SphereGeometry(.55, 36, 24), material, to);
        highlight(moon, material, i + 1, color);
        const path = curve([[to[0] * .3, to[1] * .3, 0], [to[0] * .62, to[1] * .62, .6], [to[0] * .9, to[1] * .9, 0]], .025);
        packets(path, i + 1, color, 2);
        label(new T.Vector3(to[0], to[1] + (to[1] > .5 ? 1.05 : -1.05), .2), text, i + 1, 2.8);
    });
    extents.push(new T.Vector3(-rx - 1.4, -ry - 1.5, 0), new T.Vector3(rx + 1.4, ry + 1.5, 0));
    return {floor: false};
}

function turntable(product) {
    const model = new T.Group();
    stage.add(model);
    const body = solid(product.color, {metalness: .32, roughness: .26});
    const detail = solid(accent, {metalness: .18, roughness: .35});
    if (product.shape === 'bottle') {
        add(new T.CylinderGeometry(.78, 1, 2.7, 40), body, [0, 0, 0], model);
        add(new T.CylinderGeometry(.42, .72, .6, 40), body, [0, 1.65, 0], model);
        add(new T.CylinderGeometry(.42, .42, .42, 40), detail, [0, 2.1, 0], model);
        add(new T.CylinderGeometry(.94, .96, .6, 40), detail, [0, -.75, 0], model);
    } else {
        add(slab(2.7, 3.7, product.shape === 'device' ? .36 : 1.25, .28), body, [0, 0, 0], model);
        for (let index = 0; index < 3; index++) {
            add(new T.SphereGeometry(.19, 24, 12), detail, [-.83 + index * .43, 1.15, .22], model);
        }
        add(slab(1.2, .13, .05, .05), detail, [0, -.77, .24], model);
    }
    const positions = model.children.map(part => part.position.clone());
    const separation = product.explode || 0;
    extents.push(new T.Vector3(-2, -2.3 - separation, -2), new T.Vector3(2, 2.6 + separation, 2));
    actors.push((_, progress) => {
        model.rotation.y = .45 + progress * Math.PI * 2 * product.turns;
        for (const [index, part] of model.children.entries()) {
            const spread = (2 * index / Math.max(1, positions.length - 1) - 1) * separation;
            part.position.y = positions[index].y + spread * ease(progress);
        }
    });
    return {floor: true, elevation: .21, azimuth: .15};
}

const diagram = plan.diagram;
const items = (diagram?.labels?.length ? diagram.labels : plan.cards?.length ? plan.cards : [plan.title]).slice(0, 6);
marks = plan.marks?.length === items.length ? plan.marks
    : items.map((_, i) => Math.round(plan.frames * .82 * i / items.length));
const motif = plan.motif || '';
const kind = diagram?.kind
    || (/tokens/.test(motif) ? 'tokens' : /attention/.test(motif) ? 'matrix' : /growth/.test(motif) ? 'stack'
        : plan.layout === 'compare' ? 'groups' : plan.layout === 'sequence' || /path|route/.test(motif) ? 'flow' : 'orbit');
let view;
if (plan.product) view = turntable(plan.product);
else if (kind === 'flow') view = flow(items, false);
else if (kind === 'tokens') view = flow(items, true);
else if (kind === 'fork') view = fork(items[0], items.slice(1));
else if (kind === 'routes') view = fork(items[1], items.slice(2), items[0]);
else if (kind === 'groups') view = groups(items);
else if (kind === 'stack') view = stack(items);
else if (kind === 'matrix') view = matrix(items, false);
else if (kind === 'grid') view = matrix(items, true);
else if (kind === 'bars') view = bars(items, diagram?.values);
else if (kind === 'loss') view = loss(items);
else if (kind === 'rotation') view = rotation(items);
else view = orbit(items);
const {elevation = .2, azimuth = 0, floor = true} = view || {};

// ---------------------------------------------------------------- camera
actors.forEach(update => update(60, 1, spokenNow()));
stage.updateMatrixWorld(true);
const bounds = new T.Box3().setFromObject(stage);
extents.forEach(point => bounds.expandByPoint(point));
labels.forEach(item => {
    const at = item.at(), half = item.width / 2;
    bounds.expandByPoint(new T.Vector3(at.x - half, at.y - .6, at.z));
    bounds.expandByPoint(new T.Vector3(at.x + half, at.y + .6, at.z));
});
const middle = bounds.getCenter(new T.Vector3());
const direction = new T.Vector3(Math.sin(azimuth) * Math.cos(elevation), Math.sin(elevation), Math.cos(azimuth) * Math.cos(elevation));
const sideways = new T.Vector3().crossVectors(new T.Vector3(0, 1, 0), direction).normalize();
const upward = new T.Vector3().crossVectors(direction, sideways);
const tangent = Math.tan(T.MathUtils.degToRad(camera.fov / 2));
let distance = 4;
for (const x of [bounds.min.x, bounds.max.x]) for (const y of [bounds.min.y, bounds.max.y]) for (const z of [bounds.min.z, bounds.max.z]) {
    const corner = new T.Vector3(x, y, z).sub(middle);
    const depth = corner.dot(direction);
    distance = Math.max(distance, depth + Math.abs(corner.dot(sideways)) / (tangent * camera.aspect * .95),
        depth + Math.abs(corner.dot(upward)) / (tangent * .93));
}
if (floor) {
    const ground = new T.Mesh(new T.PlaneGeometry(80, 80), new T.ShadowMaterial({opacity: isLight ? .12 : .3}));
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = bounds.min.y - .15;
    ground.receiveShadow = true;
    scene.add(ground);
    const grid = new T.GridHelper(60, 60, accent, ink);
    grid.position.y = bounds.min.y - .14;
    grid.material.transparent = true;
    grid.material.opacity = .07;
    scene.add(grid);
}
const dust = new Float32Array(360);
for (let i = 0; i < 120; i++) dust.set([(noise(i) - .5) * 28, (noise(i + 200) - .5) * 14, -3 - noise(i + 400) * 14], i * 3);
const motes = new T.Points(new T.BufferGeometry().setAttribute('position', new T.BufferAttribute(dust, 3)),
    new T.PointsMaterial({color: new T.Color(accent), size: .07, transparent: true, opacity: .5}));
scene.add(motes);

// ---------------------------------------------------------------- overlay
let photo;
if (plan.photo) {
    const image = new Image();
    image.src = '/photo.png';
    try { await image.decode(); photo = image; } catch { photo = null; }
}
const pixelsPerUnit = area.height / (2 * tangent * distance);
const rgba = (hex, alpha) => `rgba(${[1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)).join(',')},${alpha})`;

function pill(item, active, time, placed) {
    const point = item.at().clone().applyMatrix4(stage.matrixWorld).project(camera);
    const maxWidth = Math.max(150 * unit, Math.min(item.width * pixelsPerUnit, 500 * unit));
    let size = (portrait ? 40 : 38) * unit;
    let lines = wrap(item.text, size, maxWidth - 24 * unit, 650);
    while ((lines.length > 2 || lines.some(line => ctx.measureText(line).width > maxWidth - 24 * unit)) && size > 17 * unit) {
        size -= 2 * unit;
        lines = wrap(item.text, size, maxWidth - 24 * unit, 650);
    }
    lines = lines.slice(0, 3);
    const w = Math.min(maxWidth, Math.max(...lines.map(line => ctx.measureText(line).width)) + 30 * unit);
    const h = lines.length * size * 1.18 + 16 * unit;
    const x = clamp(area.x + (point.x + 1) / 2 * area.width, area.x + w / 2, area.x + area.width - w / 2);
    let y = clamp(area.y + (1 - point.y) / 2 * area.height, area.y + h / 2, area.y + area.height - h / 2);
    // Move a label that would cover an earlier one: above it, or below when there is no room above.
    for (let pass = 0; pass < placed.length; pass++) {
        const hit = placed.find(other => Math.abs(x - other.x) < (w + other.w) / 2 && Math.abs(y - other.y) < (h + other.h) / 2);
        if (!hit) break;
        const above = hit.y - (hit.h + h) / 2 - 6 * unit;
        y = above - h / 2 >= area.y ? above : hit.y + (hit.h + h) / 2 + 6 * unit;
    }
    placed.push({x, y, w, h});
    ctx.save();
    // A label waits faintly until the narrator names it.
    ctx.globalAlpha = ease((time - .35 - item.index * .22) / .5) * (reached(item.index) ? 1 : .45);
    ctx.beginPath();
    ctx.roundRect(x - w / 2, y - h / 2, w, h, 12 * unit);
    ctx.fillStyle = rgba(surface, item.inside ? .86 : .93);
    ctx.fill();
    ctx.lineWidth = (item.index === active ? 4 : 1.5) * unit;
    ctx.strokeStyle = item.index === active ? accent : rgba(ink, .2);
    ctx.stroke();
    ctx.fillStyle = ink;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    lines.forEach((line, i) => ctx.fillText(line, x, y + (i - (lines.length - 1) / 2) * size * 1.18, w - 14 * unit));
    ctx.restore();
}

function drawPattern(pattern) {
    const step = 86 * unit;
    ctx.save();
    ctx.strokeStyle = rgba(ink, .12);
    ctx.fillStyle = rgba(ink, .12);
    ctx.lineWidth = Math.max(.5, unit);
    ctx.beginPath();
    if (pattern === "grid" || pattern === "rules") {
        for (let x = left; x < width; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, height); }
        for (let y = top; y < height; y += step) { ctx.moveTo(0, y); ctx.lineTo(width, y); }
        ctx.stroke();
    } else if (pattern === "grain") {
        for (let n = 0; n < 1400; n++) ctx.fillRect(noise(n * 2) * width, noise(n * 2 + 1) * height, 3 * unit, 2 * unit);
    } else if (pattern === "halo") {
        for (const [x, y, r] of [[.12, .7, .23], [.93, .18, .2]]) {
            ctx.beginPath();
            ctx.arc(width * x, height * y, height * r, 0, Math.PI * 2);
            ctx.fill();
        }
    } else {
        for (let y = 0; y < height / step; y++) {
            for (let x = 0; x < width / step; x++) {
                if (pattern === "dots") ctx.fillRect(x * step, y * step, 4 * unit, 4 * unit);
                else if (pattern === "blocks" && y === Math.floor(height / step)) {
                    ctx.strokeRect(x * step, y * step, step, step);
                } else if (pattern === "checks" && (x + y) % 2 === 0) {
                    ctx.fillRect(x * step, y * step, step, step);
                }
            }
        }
    }
    ctx.restore();
}

function draw(frame, type) {
    const cadence = look?.animation.cadence;
    const time = cadence ? Math.floor(frame / 30 * cadence) / cadence : frame / 30;
    const progress = frame / Math.max(1, plan.frames - 1);
    now = frame;
    const active = spokenNow();
    const sway = azimuth + (look?.camera.sway ?? (kind === 'matrix' || kind === 'grid' ? .045 : .09)) * Math.sin(time * .33);
    const push = look ? distance * (1 + look.camera.push * (1 - ease(progress)))
        : distance * (1.045 - .045 * ease(progress));
    camera.position.set(Math.sin(sway) * Math.cos(elevation), Math.sin(elevation), Math.cos(sway) * Math.cos(elevation))
        .multiplyScalar(push).add(middle);
    camera.lookAt(middle);
    motes.rotation.y = .05 * Math.sin(time * .2);
    actors.forEach(update => update(time, progress, active));
    stage.updateMatrixWorld(true);
    camera.updateMatrixWorld(true);
    gpu.render(scene, camera);

    const wash = ctx.createLinearGradient(0, 0, width * .35, height);
    wash.addColorStop(0, background);
    wash.addColorStop(1, '#' + new T.Color(background).lerp(new T.Color(accent),
        look?.background.wash ?? (isLight ? .1 : .16)).getHexString());
    ctx.fillStyle = wash;
    ctx.fillRect(0, 0, width, height);
    if (look) drawPattern(look.background.pattern);
    if (photo) {
        const zoom = Math.max(width / photo.width, height / photo.height) * (1 + progress * .035);
        ctx.globalAlpha = .22;
        ctx.drawImage(photo, (width - photo.width * zoom) / 2, (height - photo.height * zoom) / 2, photo.width * zoom, photo.height * zoom);
        ctx.globalAlpha = 1;
    }
    const glow = ctx.createRadialGradient(width / 2, area.y + area.height / 2, 0, width / 2, area.y + area.height / 2, area.width * .55);
    glow.addColorStop(0, rgba(accent, isLight ? .08 : .13));
    glow.addColorStop(1, rgba(accent, 0));
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(gpu.domElement, area.x, area.y);
    const placed = [];
    labels.forEach(item => pill(item, active, time, placed));

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    const rise = (1 - ease(time / .6)) * 18 * unit;
    ctx.fillStyle = accent;
    ctx.fillRect(left, top, 84 * unit * ease(time / .8), 6 * unit);
    ctx.fillStyle = ink;
    ctx.font = `${titleWeight} ${titleSize}px ${FONT}`;
    titleLines.slice(0, 2).forEach((line, i) => ctx.fillText(line, left, top + 28 * unit + titleSize * (.82 + i * 1.18) + rise, right - left));

    formulas.forEach((text, i) => {
        ctx.globalAlpha = ease((progress - .28 - i * .16) / .08);
        ctx.font = `600 ${formulaSize}px "Cambria Math", ${FONT}`;
        ctx.textAlign = 'center';
        ctx.fillStyle = i % 2 ? ink : accent;
        ctx.fillText(text, width / 2, formulaTop + (i + 1) * formulaSize * 1.5, right - left);
    });
    ctx.globalAlpha = 1;
    const beat = plan.beats.findLast(item => frame >= item.frame);
    const note = beat?.text || (kind === 'bars' ? 'Relative sizes, for illustration' : '');
    if (note) {
        ctx.font = `650 ${footerSize}px ${FONT}`;
        ctx.textAlign = 'center';
        ctx.fillStyle = beat ? accent : rgba(ink, .6);
        ctx.fillText(note, width / 2, bottom - footerSize * .5, right - left);
    }
    // A thin timeline doubles as a progress cue within the scene.
    ctx.fillStyle = rgba(ink, .12);
    ctx.fillRect(left, bottom, right - left, 3 * unit);
    ctx.fillStyle = accent;
    ctx.fillRect(left, bottom, (right - left) * progress, 3 * unit);
    if (plan.draft) {
        ctx.font = `700 ${20 * unit}px ${FONT}`;
        ctx.textAlign = 'right';
        ctx.fillStyle = rgba(ink, .55);
        ctx.fillText('DRAFT', right, top - 12 * unit);
    }
    return canvas.toDataURL(type, .95).split(',')[1];
}
window.drawFilm = draw;
