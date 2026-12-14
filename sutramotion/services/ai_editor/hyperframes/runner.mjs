import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {copyFileSync, createReadStream, createWriteStream, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {pipeline} from 'node:stream/promises';
import {setImmediate} from 'node:timers/promises';
import {createRenderJob, executeRenderJob} from '@hyperframes/producer';

const packageInfo = JSON.parse(readFileSync('/opt/sutramotion/node_modules/@hyperframes/producer/package.json', 'utf8'));
if (packageInfo.version !== '0.10.40') throw new Error('HyperFrames producer version mismatch');

function tool(binary, args) {
    const result = spawnSync(binary, args, {encoding: 'utf8', maxBuffer: 128 * 1024, timeout: 200000, killSignal: 'SIGKILL'});
    if (result.error || result.status !== 0) {
        throw new Error(`${binary}: ${result.error?.message || result.stderr?.slice(-1000) || result.signal}`);
    }
    return result.stdout.trim();
}

// A host crash must not leave a detached renderer running indefinitely.
setTimeout(() => process.exit(124), 590_000).unref();
let last = 0;
function progress(value) {
    if (value > last + .009) {
        writeFileSync('/out/progress', value.toFixed(3));
        last = value;
    }
}
const plan = JSON.parse(readFileSync('/input/plan.json', 'utf8'));
const project = '/work/project';
mkdirSync(project);
copyFileSync('/input/index.html', project + '/index.html');
copyFileSync('/opt/sutramotion/node_modules/gsap/dist/gsap.min.js', project + '/gsap.min.js');
copyFileSync('/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf', project + '/local-bold.ttf');
const externalInterfaces = Object.values(networkInterfaces()).flat().filter(address => !address.internal);
if (externalInterfaces.length) throw new Error('HyperFrames requires a network-disabled container');
console.log(JSON.stringify({
    version: packageInfo.version, node: process.version,
    adapter: createHash('sha256').update(readFileSync(new URL(import.meta.url))).digest('hex'),
    chromium: tool('/usr/local/bin/hf-chromium', ['--version']),
    ffmpeg: tool('ffmpeg', ['-version']).split('\n')[0],
    network: 'loopback-only',
}));
for (const args of plan.prepare) {
    tool('ffmpeg', args);
    await setImmediate();
}
progress(0.2);
const options = {
    fps: plan.fps, quality: plan.preview ? 'draft' : 'standard', format: plan.format,
    workers: 1, useGpu: false, hdrMode: 'force-sdr', allowOutsideProjectAssets: false, includeOutsideScripts: false,
    expectedOutputDimensions: {width: plan.width, height: plan.height},
};
const destination = plan.format === 'png-sequence' ? '/work/frames' : '/work/visual.' + plan.format;
const job = createRenderJob(options);
const cancel = new AbortController();
process.once('SIGTERM', () => cancel.abort());
await executeRenderJob(job, project, destination, current => {
    // The producer reports progress as a percentage.
    progress(0.2 + 0.64 * Math.max(0, Math.min(current.progress / 100, 1)));
}, cancel.signal);

if (plan.format === 'mp4') {
    const inputs = plan.audio ? ['-i', '/work/mix.wav'] : [];
    const audio = plan.audio ? ['-map', '1:a:0', '-c:a', 'aac', '-b:a', '192k'] : ['-an'];
    tool('ffmpeg', ['-y', '-v', 'error', '-nostdin', '-i', destination, ...inputs, '-map', '0:v:0', ...audio,
        '-c:v', 'copy', '-map_metadata', '-1', '-movflags', '+faststart', '-fs', String(plan.maxBytes), '/out/result.mp4']);
} else {
    let source = destination;
    if (plan.format === 'png-sequence') {
        const files = readdirSync(destination).filter(name => name.endsWith('.png'));
        if (files.length !== 1) throw new Error('Frame export must contain exactly one PNG');
        source += '/' + files[0];
    }
    if (statSync(source).size >= plan.maxBytes) throw new Error('Graphics output exceeds the byte limit');
    await pipeline(createReadStream(source), createWriteStream('/out/result.' + (plan.format === 'mov' ? 'mov' : 'png')));
}
progress(0.9);
