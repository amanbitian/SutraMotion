const assert = require('node:assert/strict');
const {mkdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const {performance} = require('node:perf_hooks');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const url = process.env.SUTRAMOTION_MOTION_URL;
const evidence = process.env.SUTRAMOTION_MOTION_EVIDENCE;
const frames = [4, 10, 20, 25, 30, 40];

async function launch() {
    for (const config of [
        ...(process.env.SUTRAMOTION_CHROMIUM ? [{executablePath: process.env.SUTRAMOTION_CHROMIUM}] : []),
        ...['chromium', 'chrome', 'msedge'].map(channel => ({channel})),
    ]) {
        try { return await chromium.launch(config); } catch {}
    }
    throw new Error('Chromium is required');
}

async function seek(page, frame) {
    await page.locator('#scrubber').evaluate((el, value) => {
        el.value = String(value);
        el.dispatchEvent(new Event('input', {bubbles: true}));
    }, frame * 40);
    await page.waitForFunction((frame) => {
        const canvas = document.querySelector('#live-canvas');
        const videos = [...canvas.querySelectorAll('video:not([hidden])')];
        return Number(canvas.dataset.frame) === frame && videos.length &&
            videos.every(video => video.readyState >= 2 && !video.seeking &&
                Math.abs(video.currentTime - (frame * .04 - (video.dataset.liveId === 'closing' ? .8 : 0))) < .025);
    }, frame);
}

test('phase 4 motion editor and arbitrary-frame seeking use the real editor API', {skip: !url}, async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({viewport: {width: 1460, height: 1000}});
    page.setDefaultTimeout(12000);
    const errors = [];
    const jobs = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
        if (request.method() === 'POST' && request.url().endsWith('/jobs')) jobs.push(request.postDataJSON());
    });
    await page.goto(`${url}?project=${process.env.SUTRAMOTION_MOTION_PROJECT}`);
    await page.getByText('Revision 1', {exact: true}).waitFor();
    const opening = performance.now();
    await page.getByRole('button', {name: 'Live composition', exact: true}).click();
    await seek(page, 0);
    const openMs = performance.now() - opening;
    await page.locator('#live-viewport').evaluate(el => { el.style.width = '320px'; el.style.height = '180px'; });
    const samples = [];
    for (const frame of [25, 4, 40, 10, 30, 20, 25]) {
        const start = performance.now();
        await seek(page, frame);
        samples.push(performance.now() - start);
        if (evidence && frames.includes(frame)) {
            mkdirSync(evidence, {recursive: true});
            await page.locator('#live-canvas').screenshot({path: join(evidence, `live-${frame}.png`)});
        }
        if (frame === 25) {
            assert.equal(await page.locator('[data-live-id=closing]').evaluate(el => Number(el.style.opacity)), .5);
            assert.match(await page.locator('[data-live-id=title]').count().then(String), /^0$/);
        }
    }
    await seek(page, 10);
    const playback = page.locator('#live-rate');
    await playback.selectOption('-1');
    await page.locator('#live-play').click();
    await page.waitForFunction(() => Number(document.querySelector('#live-canvas').dataset.frame) <= 6);
    await page.locator('#live-play').click();
    await playback.selectOption('1');
    await seek(page, 10);
    await page.getByRole('button', {name: 'Motion', exact: true}).click();
    const form = page.locator('#motion-key');
    await form.getByLabel('Layer').selectOption('title');
    await form.getByLabel('Property').selectOption('x');
    await form.getByLabel('Time (ms)').fill('400');
    await form.getByLabel('Value').fill('0.24');
    await form.getByLabel('Interpolation', {exact: true}).selectOption('bezier');
    await form.getByLabel('x1', {exact: true}).fill('.22');
    const draft = performance.now();
    await page.getByRole('button', {name: 'Add keyframe'}).click();
    await page.getByRole('button', {name: 'Apply object edits'}).waitFor();
    const editMs = performance.now() - draft;
    assert.match(await page.locator('[data-live-id=title]').evaluate(el => el.style.translate), /^76.8px/);
    assert.equal(await page.locator('#editor-revision').textContent(), 'Revision 1');
    await page.getByRole('button', {name: 'Show before'}).click();
    assert.doesNotMatch(await page.locator('[data-live-id=title]').evaluate(el => el.style.translate), /^76.8px/);
    await page.getByRole('button', {name: 'Show draft'}).click();
    await page.getByRole('button', {name: 'Apply object edits'}).click();
    await page.getByText('Revision 2', {exact: true}).waitFor();
    await page.getByRole('button', {name: 'x keyframe at 400 ms'}).waitFor();
    if (evidence) await page.screenshot({path: join(evidence, 'motion-editor.png'), fullPage: true});
    await page.getByRole('button', {name: 'x keyframe at 400 ms'}).click();
    await page.getByRole('button', {name: 'Copy', exact: true}).click();
    await seek(page, 12);
    await page.getByRole('button', {name: 'Paste at playhead'}).click();
    await page.getByRole('button', {name: 'Reject object edits'}).click();
    await page.locator('#undo-edit').click();
    await page.getByText('Revision 3', {exact: true}).waitFor();
    await page.getByRole('button', {name: 'x keyframe at 400 ms'}).waitFor({state: 'detached'});
    await page.locator('#motion-inspector summary').filter({hasText: 'Motion components'}).click();
    await page.locator('#motion-component').getByLabel('Template').selectOption('bars');
    await page.waitForFunction(() => document.querySelector('#motion-component-image').naturalWidth > 0);
    await page.getByRole('button', {name: 'Load synthetic example'}).click();
    assert.match(await page.getByLabel('Approved inputs (JSON)').inputValue(), /Sample A/);
    assert.deepEqual(jobs, []);
    assert.deepEqual(errors, []);
    if (evidence) writeFileSync(join(evidence, 'browser-metrics.json'), JSON.stringify({openMs, editMs, seekMs: samples}, null, 2));
});
