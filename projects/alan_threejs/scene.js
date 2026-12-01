import * as THREE from 'three';

const width = 1920, height = 1080;
const teal = '#68f4db', gold = '#ffc47a', slate = '#42596b';
const output = document.createElement('canvas');
output.width = width;
output.height = height;
output.setAttribute('aria-label', 'Inside an Alan interview answer');
document.body.append(output);
const ctx = output.getContext('2d', { alpha: false });

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(width, 700);
renderer.setClearColor(0, 0);
const scene = new THREE.Scene();
const camera = new THREE.OrthographicCamera(-8, 8, 4.67, -4.67, .1, 100);
camera.position.set(0, 8, 10);
camera.lookAt(0, 0, 0);
scene.add(new THREE.HemisphereLight(0xbde8ff, 0x152333, 2.4));
const light = new THREE.DirectionalLight(0xe2faff, 2.1);
light.position.set(-4, 8, 6);
scene.add(light);
const grid = new THREE.GridHelper(24, 28, 0x294c5c, 0x244050);
grid.material.transparent = true;
grid.material.opacity = .25;
grid.position.y = -.09;
scene.add(grid);

function box(parent, w, h, d, material, x = 0, y = 0, z = 0) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  mesh.position.set(x, y, z);
  parent.add(mesh);
  return mesh;
}

function station(x, z, color) {
  const group = new THREE.Group();
  group.position.set(x, 0, z);
  scene.add(group);
  const face = new THREE.MeshStandardMaterial({color: 0x193647, metalness: .45, roughness: .36});
  const trim = new THREE.MeshBasicMaterial({color});
  box(group, 2.5, .18, 1.8, trim, 0, .13);
  box(group, 2.38, .36, 1.68, face, 0, .29);
  box(group, 1.76, .10, 1.13, trim, 0, .51);
  box(group, 1.67, .12, 1.04, face, 0, .57);
  for (let i = 0; i < 7; i++) {
    const pinX = (i - 3) * .29;
    box(group, .08, .09, .28, trim, pinX, .19, 1.01);
    box(group, .08, .09, .28, trim, pinX, .19, -1.01);
  }
  return { group, trim, color };
}

const input = station(-5.1, .6, teal);
const live = station(-.85, .6, teal);
const background = station(-.85, -2.6, gold);
const human = station(4.7, .6, '#c9deff');
const stations = [input, live, background, human];

function lane(points, color) {
  const curve = new THREE.CatmullRomCurve3(points.map(([x, z]) => new THREE.Vector3(x, .14, z)));
  const trace = new THREE.MeshBasicMaterial({ color, transparent: true });
  scene.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 28, .026, 5, false), trace));
  const packet = new THREE.Mesh(new THREE.IcosahedronGeometry(.14, 0), new THREE.MeshBasicMaterial({ color }));
  scene.add(packet);
  return { curve, trace, packet };
}

const lanes = [
  lane([[-5.1, .6], [-3, .6], [-.85, .6]], teal),
  lane([[-.85, .6], [1.8, .6], [4.7, .6]], teal),
  lane([[-.85, -2.6], [1.7, -2.6], [3.4, -1.6], [4.7, .6]], gold)
];
const shots = {
  hook:    { active: [0, 1],    paths: [0],       labels: ['VOICE', 'ALAN', '', ''] },
  listen:  { active: [0, 1],    paths: [0],       labels: ['MICROPHONE', 'TRANSCRIPT', '', ''] },
  reply:   { active: [0, 1, 3], paths: [0, 1],    labels: ['ANSWER', 'LIVE MODEL', '', 'NEXT QUESTION'] },
  review:  { active: [1, 2, 3], paths: [1, 2],    labels: ['', 'LIVE MODEL', 'BACKGROUND MODEL', 'REPORT'] },
  human:   { active: [2, 3],    paths: [2],       labels: ['', '', 'EVIDENCE', 'HUMAN REVIEWER'] }
};

function text(label, x, y, size, color, weight = 500, align = 'left') {
  ctx.font = `${weight} ${size}px "Segoe UI", Arial, sans-serif`;
  ctx.fillStyle = color;
  ctx.textAlign = align;
  ctx.fillText(label, x, y);
}

function render(beat, t, fraction, index, count, subtitle = '') {
  const shot = shots[beat.id];
  const accent = beat.id === 'review' ? gold : teal;
  const shade = ctx.createLinearGradient(0, 0, width, height);
  shade.addColorStop(0, '#101e2b');
  shade.addColorStop(1, '#060b14');
  ctx.fillStyle = shade;
  ctx.fillRect(0, 0, width, height);
  camera.position.x = Math.sin(t * .37) * .43;
  camera.lookAt(0, 0, 0);
  stations.forEach(({group, trim, color}, i) => {
    const active = shot.active.includes(i);
    trim.color.set(active ? color : slate);
    group.position.y = active ? .045 + .065 * Math.sin(t * 2 + i) : 0;
  });
  lanes.forEach(({curve, trace, packet}, i) => {
    const active = shot.paths.includes(i);
    trace.opacity = active ? .85 : .14;
    packet.visible = active;
    packet.position.copy(curve.getPoint((t * .66 + i * .39) % 1));
    packet.position.y += .32;
    packet.rotation.y = t * 2;
  });
  renderer.render(scene, camera);
  ctx.drawImage(renderer.domElement, 0, 250);

  text('SUTRAMOTION', 45, 35, 13, '#c3d5e5', 700);
  text('ALAN  /  INSIDE ONE ANSWER', 915, 35, 13, '#c3d5e5', 650, 'right');
  ctx.fillStyle = '#365064';
  ctx.fillRect(45, 49, 870, 1);
  text(beat.tag, 45, 78, 15, accent, 700);
  text(beat.title, 45, 120, 37, '#f3f8ff', 700);

  stations.forEach(({group, color}, i) => {
    if (!shot.labels[i]) return;
    const point = group.position.clone();
    point.y += .9;
    point.project(camera);
    const x = (point.x + 1) * width / 2;
    const y = (1 - point.y) * 350 + 270;
    ctx.font = '700 25px "Segoe UI", Arial, sans-serif';
    const w = ctx.measureText(shot.labels[i]).width + 38;
    ctx.fillStyle = '#091521';
    ctx.beginPath();
    ctx.roundRect(x - w / 2, y - 32, w, 42, 9);
    ctx.fill();
    text(shot.labels[i], x, y, 25, color, 700, 'center');
  });

  text(beat.caption, 48, 422, 22, '#e0edfb', 600);
  const lines = subtitle.split('\n').filter(Boolean);
  lines.forEach((line, i) => {
    ctx.font = '600 19px "Segoe UI", Arial, sans-serif';
    const w = ctx.measureText(line).width + 26;
    ctx.fillStyle = '#060b14';
    ctx.fillRect((width - w) / 2, 444 + i * 24, w, 24);
    text(line, width / 2, 462 + i * 24, 19, '#ffffff', 600, 'center');
  });
  const tile = (870 - 8 * (count - 1)) / count;
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = '#2b4054';
    ctx.fillRect(45 + i * (tile + 8), 512, tile, 3);
    ctx.fillStyle = accent;
    ctx.fillRect(45 + i * (tile + 8), 512, tile * (i < index ? 1 : i === index ? fraction : 0), 3);
  }
}

window.drawAlanFrames = (frames) => frames.map((args) => {
  render(...args);
  return output.toDataURL('image/jpeg', .90).split(',')[1];
});

if (!new URLSearchParams(location.search).has('export')) {
  const beats = await fetch('./beats.json').then((response) => response.json());
  let start;
  renderer.setAnimationLoop((now) => {
    start ??= now;
    const t = (now - start) / 1000;
    const index = Math.floor(t / 7) % beats.length;
    render(beats[index], t % 7, (t % 7) / 7, index, beats.length);
  });
}
