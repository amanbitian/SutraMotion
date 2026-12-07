// Renders scene.mjs in a headless Chromium and pipes every frame to FFmpeg.
// Usage: node render.cjs <scene.json> <output.mp4> <ffmpeg>
const fs = require('node:fs');
const path = require('node:path');
const {once} = require('node:events');
const {spawn} = require('node:child_process');

function playwright() {
    const names = [process.env.SUTRAMOTION_PLAYWRIGHT_MODULE, 'playwright-core', 'playwright'].filter(Boolean);
    for (const name of names) {
        try { return require(name); } catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
    }
    throw new Error(`Playwright is not installed. Run "npm install" in ${__dirname}`);
}

const GPU = [process.platform === 'win32' ? '--use-angle=d3d11' : '--use-angle=gl-egl', '--enable-gpu', '--ignore-gpu-blocklist'];
const CPU = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];

async function launch(chromium, args) {
    const executable = process.env.SUTRAMOTION_CHROMIUM;
    const browsers = executable ? [{executablePath: executable}]
        : [{channel: 'chromium'}, {channel: 'chrome'}, {channel: 'msedge'}];
    let failure;
    for (const browser of browsers) {
        try { return await chromium.launch({headless: true, ...browser, args}); } catch (error) { failure = error; }
    }
    throw new Error(`No usable Chromium, Chrome or Edge was found. ${failure.message.split('\n')[0]}`);
}

async function open(chromium, scene, args) {
    const origin = 'http://sutramotion-render.test';
    const files = new Map([
        ['/scene.mjs', [path.join(__dirname, 'scene.mjs'), 'text/javascript']],
        ...['three.module.js', 'three.core.js'].map(name => ['/' + name, [path.join(scene.modules, name), 'text/javascript']]),
    ]);
    if (scene.photo) files.set('/photo.png', [scene.photo, 'image/png']);
    const browser = await launch(chromium, args);
    try {
        const page = await browser.newPage({viewport: {width: scene.width, height: scene.height}});
        const failed = new Promise((_, reject) => page.on('pageerror', error => reject(error)));
        failed.catch(() => {});
        await page.route('**/*', route => {
            const url = new URL(route.request().url());
            if (url.origin !== origin) return route.abort();
            if (url.pathname === '/') return route.fulfill({contentType: 'text/html', body: '<meta charset="utf-8"><canvas></canvas><script type="module" src="/scene.mjs"></script>'});
            const file = files.get(url.pathname);
            return file ? route.fulfill({path: file[0], contentType: file[1]}) : route.abort();
        });
        await page.addInitScript(data => { window.sceneData = data; }, scene);
        await page.goto(origin);
        await Promise.race([page.waitForFunction(() => typeof window.drawFilm === 'function', null, {timeout: 45000}), failed]);
        const renderer = await page.evaluate(() => window.rendererName);
        return {browser, page, renderer};
    } catch (error) {
        await browser.close();
        throw error;
    }
}

async function render() {
    const [config, output, ffmpeg] = process.argv.slice(2);
    const scene = JSON.parse(fs.readFileSync(config, 'utf8'));
    const {chromium} = playwright();
    let session;
    if (scene.device !== 'cpu') {
        try { session = await open(chromium, scene, GPU); } catch (error) {
            console.error(`GPU drawing was unavailable, using the CPU: ${error.message.split('\n')[0]}`);
        }
    }
    session ||= await open(chromium, scene, CPU);
    const {browser, page, renderer} = session;
    let encoder;
    try {
        const still = Math.min(scene.frames - 1, Math.round(scene.frames * .9));
        const thumbnail = await page.evaluate(frame => window.drawFilm(frame, 'image/png'), still);
        fs.writeFileSync(output.replace(/\.mp4$/, '.png'), Buffer.from(thumbnail, 'base64'));
        encoder = spawn(ffmpeg, ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', '30', '-c:v', 'mjpeg', '-i', 'pipe:0',
            '-vf', 'scale=in_range=full:out_range=limited,format=yuv420p', '-frames:v', String(scene.frames), '-an',
            '-c:v', 'libx264', '-profile:v', 'high', '-preset', 'veryfast', '-crf', '18', '-g', '30', '-threads', '4',
            '-movflags', '+faststart', output], {windowsHide: true, stdio: ['pipe', 'ignore', 'inherit']});
        const finished = once(encoder, 'close');
        encoder.stdin.on('error', error => console.error(error.message));
        for (let frame = 0; frame < scene.frames; frame++) {
            if (encoder.exitCode !== null) throw new Error('FFmpeg stopped before encoding the scene');
            const data = await page.evaluate(index => window.drawFilm(index, 'image/jpeg'), frame);
            if (!encoder.stdin.write(Buffer.from(data, 'base64'))) await once(encoder.stdin, 'drain');
        }
        encoder.stdin.end();
        const [code] = await finished;
        if (code) throw new Error(`FFmpeg exited with code ${code}`);
        const device = /swiftshader|llvmpipe|software|basic render/i.test(renderer) ? 'cpu' : 'gpu';
        process.stdout.write(JSON.stringify({renderer, device}));
    } finally {
        if (encoder && encoder.exitCode === null) encoder.kill();
        await browser.close();
    }
}

render().catch(error => { console.error(error.message); process.exitCode = 1; });
