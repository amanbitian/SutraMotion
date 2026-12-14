const assert = require('node:assert/strict');
const {existsSync, readFileSync, writeFileSync} = require('node:fs');
const path = require('node:path');
const {performance} = require('node:perf_hooks');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const root = path.resolve(__dirname, '..');
const evidence = process.env.SUTRAMOTION_LIVE_EVIDENCE;
const file = name => evidence && path.join(evidence, name);
const hasComparison = evidence && existsSync(file('projection.json'));
const origin = 'http://sutramotion-live.test';
const base = '/api/ai-editor/projects';
const types = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.png': 'image/png',
    '.webp': 'image/webp', '.mp4': 'video/mp4'};
const defaultTimeline = {profile: {width: 320, height: 180, fps: 25}, markers: [],
    tracks: [{id: 'video', name: 'Video', kind: 'video', muted: false, clips: [
        {id: 'first', asset_id: 'fixture', start_ms: 0, source_in_ms: 0, source_out_ms: 1800, speed: 1,
            opacity: 1, gain: 1, fit: 'contain', fade_in_ms: 0, fade_out_ms: 0},
    ], cues: []}], composition: {id: 'main', schema_version: 1, background: '#101216', transforms: {},
        overlays: [{kind: 'text', id: 'title', text: 'New title', font_scale: .07, animation: 'rise',
            start_ms: 0, end_ms: 800, color: '#ffffff', transform: {}}]}};

async function launch() {
    for (const options of [
        ...(process.env.SUTRAMOTION_CHROMIUM ? [{executablePath: process.env.SUTRAMOTION_CHROMIUM}] : []),
        ...['chromium', 'chrome', 'msedge'].map(channel => ({channel})),
    ]) {
        try { return await chromium.launch(options); } catch {}
    }
    throw new Error('Chromium is required');
}

function serve(route, name) {
    const type = types[path.extname(name)];
    if (!type || !existsSync(name)) return route.fulfill({status: 404});
    const body = readFileSync(name);
    const range = route.request().headers().range?.match(/^bytes=(\d+)-(\d*)$/);
    if (!range) return route.fulfill({body, contentType: type, headers: {'accept-ranges': 'bytes'}});
    const start = Number(range[1]), end = Math.min(body.length - 1, range[2] ? Number(range[2]) : body.length - 1);
    if (end < start) return route.fulfill({status: 416, headers: {'content-range': `bytes */${body.length}`}});
    return route.fulfill({body: body.subarray(start, end + 1), status: 206, contentType: type,
        headers: {'accept-ranges': 'bytes', 'content-range': `bytes ${start}-${end}/${body.length}`}});
}

async function setup(browser, comparison = false, profile = null) {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(7000);
    if (comparison) await page.addInitScript(() => {
        window.liveAnalysers = [];
        const createGain = AudioContext.prototype.createGain;
        AudioContext.prototype.createGain = function () {
            const gain = createGain.call(this);
            const analyser = this.createAnalyser();
            analyser.fftSize = 256;
            gain.connect(analyser);
            window.liveAnalysers.push(analyser);
            return gain;
        };
    });
    const project = {id: 'edit-live', title: 'Live test', revision: 1,
        timeline: comparison ? JSON.parse(readFileSync(file('timeline.json'))) : structuredClone(defaultTimeline)};
    if (profile) project.timeline.profile = {...project.timeline.profile, ...profile};
    for (const track of project.timeline.tracks) {
        track.clips ||= [];
        track.cues ||= [];
        for (const clip of track.clips) {
            clip.source_in_ms ??= 0;
            clip.speed ??= 1;
        }
    }
    project.timeline.markers ||= [];
    const assetId = project.timeline.tracks[0].clips[0].asset_id;
    const sources = {name: 'Fixture video', kind: 'video', available: true, width: 640, height: 360,
        audio_streams: comparison ? 1 : 0, proxies: [540]};
    project.assets = [{id: assetId, ...sources, duration_ms: 2000}];
    const routeBase = `${base}/${project.id}`;
    const results = {requests: [], errors: [], missing: false, forceConflict: false, jobPosts: 0, revisions: []};
    page.on('pageerror', error => results.errors.push(error.message));
    await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const method = route.request().method();
        if (url.pathname === routeBase + '/live') {
            const revision = Number(url.searchParams.get('revision'));
            const since = url.searchParams.has('since') ? Number(url.searchParams.get('since')) : null;
            if (revision !== project.revision) return route.fulfill({status: 409, json: {detail: 'Project changed.'}});
            const document = comparison ? JSON.parse(readFileSync(file('projection.json'))) : {
                profile: project.timeline.profile, duration_ms: 1800, duration_frames: 45, caption_size: 9,
                warnings: [], upsert: [
                    {id: 'first', kind: 'video', asset_id: assetId, order: 0, frames: [0, 45],
                        clip: project.timeline.tracks[0].clips[0], opacity: 1, style: 'object-fit:contain;', audio_stream: null},
                    {id: 'title', kind: 'text', order: 1, frames: [0, 20], animation: 'rise',
                        art_style: 'font-size:22px;color:white;', layer: project.timeline.composition.overlays[0]},
                ],
            };
            return route.fulfill({json: {...document, project_id: project.id, revision, base_revision: since,
                background: project.timeline.composition.background || '#101216', remove: [],
                assets: {[assetId]: {...sources, available: !results.missing}},
                upsert: since === null ? document.upsert : since === revision ? [] : document.upsert.filter(layer => layer.id === 'title'),
            }});
        }
        if (url.pathname === routeBase + '/revisions' && method === 'POST') {
            if (results.forceConflict) {
                results.forceConflict = false;
                project.revision++;
                return route.fulfill({status: 409, json: {detail: `Project changed. Current revision is ${project.revision}`}});
            }
            const data = route.request().postDataJSON();
            assert.equal(data.expected_revision, project.revision);
            results.revisions.push(data.timeline);
            project.timeline = data.timeline;
            project.revision++;
            return route.fulfill({json: project, status: 201});
        }
        if (url.pathname.includes('/media') || url.pathname.endsWith('/proxy/540/video')) {
            results.requests.push(url.pathname);
            if (results.missing) return route.fulfill({status: 404});
            const generated = url.pathname.endsWith('/proxy/540/video') ? file('large-proxy.mp4') :
                url.pathname.includes('/jobs/') ? file('export.mp4') : file(comparison ? 'source.mp4' : 'large-original.mp4');
            return serve(route, generated && existsSync(generated) ? generated : path.join(root, 'web/assets/hyperframes/diagram.mp4'));
        }
        if (url.pathname === routeBase + '/jobs' && method === 'POST') {
            results.jobPosts++;
            return route.fulfill({status: 500, json: {detail: 'Unexpected render job'}});
        }
        const fixtures = {
            '/api/me': {role: 'owner', csrf_token: 'test-token'},
            '/api/ai-editor/capabilities': {optional: {hyperframes: {available: true}, live_composition: {available: true}}},
            [base]: [project], [routeBase]: project,
            [routeBase + '/jobs']: [{id: 'export', revision: 1, kind: 'render', state: 'completed', nodes: [],
                result: {duration_ms: 1800, width: 320, height: 180, fps: 25, range: {start_ms: 0}}}],
        };
        if (url.pathname in fixtures) return route.fulfill({json: fixtures[url.pathname]});
        const local = url.pathname === '/ai-editor' ? 'web/ai-editor.html' : url.pathname.slice(1);
        return serve(route, path.join(root, local));
    });
    await page.goto(origin + '/ai-editor');
    await page.getByText('Revision 1', {exact: true}).waitFor();
    return {page, results};
}

async function seek(page, ms) {
    await page.locator('#scrubber').evaluate((el, value) => {
        el.value = String(value);
        el.dispatchEvent(new Event('input', {bubbles: true}));
    }, ms);
}

test('FPV HUD cleanup defaults to keeping telemetry and can be enabled and cleared', async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const {page, results} = await setup(browser);
    await page.locator('[data-item=first]').click();
    const setting = page.getByLabel('FPV HUD cleanup');
    const save = page.getByRole('button', {name: 'Save clip', exact: true});
    assert.equal(await setting.inputValue(), '');
    await setting.selectOption('dji-right');
    await save.click();
    await page.getByText('Revision 2', {exact: true}).waitFor();
    assert.equal(results.revisions[0].tracks[0].clips[0].hud_cleanup, 'dji-right');
    assert.equal(await setting.inputValue(), 'dji-right');
    await setting.selectOption('');
    await save.click();
    await page.getByText('Revision 3', {exact: true}).waitFor();
    assert.equal(results.revisions[1].tracks[0].clips[0].hud_cleanup, null);
    assert.equal(await setting.inputValue(), '');
    assert.deepEqual(results.errors, []);
});

async function readyFrame(page, frame, sourceTime = null) {
    await page.waitForFunction(({frame, sourceTime}) => {
        const stage = document.querySelector('#live-canvas');
        const video = stage.querySelector('video:not([hidden])');
        return Number(stage.dataset.frame) === frame && video && !video.seeking && video.readyState >= 2 &&
            (sourceTime === null || Math.abs(video.currentTime - sourceTime) < .02);
    }, {frame, sourceTime}, {timeout: 7000});
}

test('live player synchronizes controls, proxies and saved revision patches', async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const {page, results} = await setup(browser);
    assert.equal(results.requests.filter(url => url.includes('/assets/')).length, 0);
    await page.getByRole('button', {name: 'Fixture video', exact: false}).filter({hasText: 'Fixture video'}).first().click();
    assert.equal(await page.locator('#source-view').isVisible(), true);
    const opening = performance.now();
    await page.getByRole('button', {name: 'Live composition', exact: true}).click();
    await readyFrame(page, 0);
    const openMs = performance.now() - opening;
    await page.locator('#live-viewport').focus();
    await page.keyboard.press('ArrowRight');
    await readyFrame(page, 1);
    await page.keyboard.press('ArrowLeft');
    await readyFrame(page, 0);
    await page.keyboard.press('Space');
    await page.waitForFunction(() => Number(document.querySelector('#live-canvas').dataset.frame) >= 3);
    await page.locator('#live-play').click();
    assert.equal(await page.locator('#live-play').textContent(), 'Play');
    assert.equal(await page.locator('#live-canvas video').evaluate(video => video.paused), true);
    await page.locator('#live-rate').selectOption('2');
    await page.locator('[data-item=first]').click();
    await page.locator('#live-scope').selectOption('scene');
    await page.locator('#live-play').click();
    await page.waitForFunction(() => Number(document.querySelector('#scrubber').value) >= 80);
    await page.locator('#live-play').click();
    await page.locator('#live-scope').selectOption('range');
    await page.locator('#live-in').fill('0.4');
    await page.locator('#live-out').fill('0.64');
    await page.locator('#live-loop').check();
    await page.locator('#live-play').click();
    await page.waitForFunction(() => Number(document.querySelector('#live-canvas').dataset.frame) >= 12).catch(async error => {
        const sample = await page.evaluate(() => {
            const video = document.querySelector('#live-canvas video');
            return {frame: document.querySelector('#live-canvas').dataset.frame,
                status: document.querySelector('#live-status').textContent,
                button: document.querySelector('#live-play').textContent,
                video: [video.currentTime, video.readyState, video.paused, video.seeking, video.duration,
                    video.seekable.length ? [video.seekable.start(0), video.seekable.end(0)] : [],
                    video.buffered.length ? [video.buffered.start(0), video.buffered.end(0)] : [], video.src]};
        });
        throw new Error(JSON.stringify({sample, errors: results.errors}), {cause: error});
    });
    await page.locator('#live-play').click();
    const selected = Number(await page.locator('#live-canvas').getAttribute('data-frame'));
    assert.ok(selected >= 10 && selected <= 15);
    await page.locator('#live-scope').selectOption('timeline');
    await page.locator('#live-quality').selectOption('draft');
    await page.waitForFunction(() => document.querySelector('#live-canvas video').src.includes('/proxy/540/video'));
    const seeking = performance.now();
    await seek(page, 800);
    await readyFrame(page, 20, .8);
    const proxySeekMs = performance.now() - seeking;
    let playback = null;
    if (evidence && existsSync(file('large-original.mp4'))) {
        await page.locator('#live-quality').selectOption('full');
        await page.locator('#live-size').selectOption('1920');
        await page.locator('#live-rate').selectOption('1');
        await seek(page, 0);
        await readyFrame(page, 0, 0);
        const video = page.locator('#live-canvas video');
        await video.evaluate(el => {
            const {totalVideoFrames, droppedVideoFrames} = el.getVideoPlaybackQuality();
            el.dataset.baseline = JSON.stringify({totalVideoFrames, droppedVideoFrames});
        });
        await page.locator('#live-play').click();
        await page.waitForFunction(() => document.querySelector('#live-canvas video').currentTime >= 1);
        await page.locator('#live-play').click();
        playback = await video.evaluate(el => {
            const before = JSON.parse(el.dataset.baseline), now = el.getVideoPlaybackQuality();
            return {width: el.videoWidth, height: el.videoHeight, sourceSeconds: el.currentTime,
                decodedFrames: now.totalVideoFrames - before.totalVideoFrames,
                droppedFrames: now.droppedVideoFrames - before.droppedVideoFrames};
        });
        assert.equal(playback.width, 1920);
        assert.ok(playback.decodedFrames > 6, JSON.stringify(playback));
        await page.locator('#live-quality').selectOption('draft');
        await seek(page, 800);
        await readyFrame(page, 20, .8);
    }
    await page.locator('#live-guides').check();
    assert.equal(await page.locator('#live-safe').isVisible(), true);
    await page.locator('#live-canvas video').evaluate(el => { el.dataset.identity = 'retained'; });
    await page.locator('[data-inspector=composition]').click();
    await page.locator('#live-settings [name=background]').fill('#482644');
    const patching = performance.now();
    await page.getByRole('button', {name: 'Save composition settings'}).click();
    await page.waitForFunction(() => document.querySelector('#live-canvas').style.backgroundColor === 'rgb(72, 38, 68)').catch(async error => {
        const diagnostic = await page.locator('body').innerText();
        throw new Error(JSON.stringify({errors: results.errors, diagnostic: diagnostic.slice(-4000)}), {cause: error});
    });
    const patchMs = performance.now() - patching;
    assert.equal(await page.locator('#live-canvas').getAttribute('data-frame'), '20');
    assert.equal(await page.locator('#live-canvas video').getAttribute('data-identity'), 'retained');
    results.forceConflict = true;
    await page.locator('#live-settings [name=background]').fill('#225522');
    await page.getByRole('button', {name: 'Save composition settings'}).click();
    await page.getByText(/Project changed. Current revision is 3/).waitFor({state: 'visible'});
    await page.getByRole('button', {name: 'Reload saved revision'}).waitFor();
    assert.equal(await page.locator('#live-canvas').evaluate(el => el.style.backgroundColor), 'rgb(72, 38, 68)');
    await page.getByRole('button', {name: 'Live vs. rendered'}).click();
    assert.equal(await page.locator('#render-view').isVisible(), true);
    await page.getByRole('button', {name: 'Source', exact: true}).click();
    assert.equal(await page.locator('#live-canvas video').count(), 0);
    results.missing = true;
    await page.getByRole('button', {name: 'Live composition', exact: true}).click();
    await page.getByRole('button', {name: 'Reload saved revision'}).click();
    await page.getByText(/Missing original/).waitFor();
    await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
    assert.equal(await page.locator('#live-canvas video').count(), 0);
    assert.equal(await page.locator('#live-controls').isVisible(), false);
    assert.equal(results.jobPosts, 0);
    assert.deepEqual(results.errors, []);
    if (evidence) writeFileSync(file('browser-timings.json'), JSON.stringify({openMs, patchMs, proxySeekMs, playback}, null, 2));
});

test('live controls remain usable in portrait and square editors', async t => {
    const browser = await launch();
    t.after(() => browser.close());
    for (const profile of [{width: 1080, height: 1920}, {width: 1080, height: 1080}]) {
        const {page} = await setup(browser, false, profile);
        await page.setViewportSize({width: 390, height: 844});
        await page.getByRole('button', {name: 'Live composition', exact: true}).click();
        await readyFrame(page, 0);
        const {width, height} = await page.locator('#live-canvas').boundingBox();
        assert.ok(width <= 390 && Math.abs(width / height - profile.width / profile.height) < .01);
        await page.getByRole('button', {name: 'Fullscreen'}).click();
        await page.waitForFunction(() => document.fullscreenElement?.classList.contains('edit-viewer'));
        await page.getByRole('button', {name: 'Fullscreen'}).click();
        await page.waitForFunction(() => !document.fullscreenElement);
        await page.close();
    }
});

test('capture live frames against the real exported composition', {skip: !hasComparison}, async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const {page} = await setup(browser, true);
    await page.getByRole('button', {name: 'Live composition', exact: true}).click();
    await page.locator('#live-viewport').evaluate(el => { el.style.width = '320px'; el.style.height = '180px'; });
    const timeline = JSON.parse(readFileSync(file('timeline.json')));
    for (const frame of [0, 1, 5, 9, 15, 19, 20, 21, 22, 23, 27, 33, 37]) {
        await seek(page, frame * 40);
        const ms = frame * 40;
        const clip = timeline.tracks[0].clips.findLast(item => item.start_ms <= ms);
        await readyFrame(page, frame, ((clip.source_in_ms || 0) + (ms - clip.start_ms) * (clip.speed || 1)) / 1000);
        await page.locator('#live-canvas').screenshot({path: file(`live-${frame}.png`)});
    }
    await seek(page, 0);
    await readyFrame(page, 0, .174);
    await page.evaluate(() => {
        const samples = [];
        const data = new Float32Array(256);
        const measure = () => {
            if (document.querySelector('#live-play').textContent === 'Pause') {
                let peak = 0;
                for (const analyser of window.liveAnalysers) {
                    analyser.getFloatTimeDomainData(data);
                    peak = Math.max(peak, ...data.map(Math.abs));
                }
                samples.push([Number(document.querySelector('#scrubber').value), peak]);
            }
            requestAnimationFrame(measure);
        };
        requestAnimationFrame(measure);
        window.liveAudioSamples = samples;
    });
    await page.getByRole('button', {name: 'Play', exact: true}).click();
    await page.waitForFunction(() => {
        const video = document.querySelector('#live-canvas video:not([hidden])');
        return video && !video.muted && !video.paused && video.playbackRate === 1.25;
    });
    await page.waitForFunction(() => document.querySelector('#live-play').textContent === 'Play');
    const samples = await page.evaluate(() => window.liveAudioSamples);
    assert.ok(samples.length >= 40);
    writeFileSync(file('browser-audio.json'), JSON.stringify(samples));
});
