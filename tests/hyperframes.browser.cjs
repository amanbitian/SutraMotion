const assert = require('node:assert/strict');
const {readFileSync, existsSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const origin = 'http://sutramotion-editor.test';
const base = '/api/ai-editor/projects';
const project = {id: 'edit-fixture', title: 'Composition test', revision: 7, assets: [],
    timeline: {profile: {width: 320, height: 180, fps: 25}, markers: [],
        tracks: [{id: 'video', name: 'Video', kind: 'video', clips: [
            {id: 'clip', asset_id: 'fixture', start_ms: 0, source_in_ms: 0, source_out_ms: 2000, speed: 1},
        ], cues: []}]}};
const types = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.png': 'image/png'};

async function open(browser, available) {
    const page = await browser.newPage();
    const payloads = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const jobs = `${base}/${project.id}/jobs`;
    await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const fixtures = {
            '/api/me': {role: 'owner', csrf_token: 'fixture-token'},
            [base]: [project],
            [`${base}/${project.id}`]: project,
            '/api/ai-editor/capabilities': {core: {ffmpeg: true}, optional: {hyperframes: {
                available, status: available ? 'Available · experimental' : 'Not installed',
            }}},
            [jobs]: [],
        };
        if (url.pathname === jobs && route.request().method() === 'POST') {
            payloads.push(route.request().postDataJSON());
            return route.fulfill({status: 202, json: {id: 'job-fixture'}});
        }
        if (url.pathname in fixtures) return route.fulfill({json: fixtures[url.pathname]});
        const relative = url.pathname === '/ai-editor' ? 'web/ai-editor.html' : url.pathname.slice(1);
        const file = path.join(__dirname, '..', relative);
        const type = types[path.extname(file)];
        return type && existsSync(file) ? route.fulfill({body: readFileSync(file), contentType: type})
            : route.fulfill({status: 404});
    });
    const capability = page.waitForResponse(result => result.url().endsWith('/capabilities'));
    await page.goto(origin + '/ai-editor');
    await capability;
    await page.waitForFunction(() => !document.querySelector('#show-export').disabled);
    return {page, payloads, errors};
}

test('AI Editor HyperFrames controls preserve FFmpeg defaults', async t => {
    let browser;
    for (const options of [
        ...(process.env.SUTRAMOTION_CHROMIUM ? [{executablePath: process.env.SUTRAMOTION_CHROMIUM}] : []),
        ...['chromium', 'chrome', 'msedge'].map(channel => ({channel})),
    ]) {
        try { browser = await chromium.launch(options); break; } catch {}
    }
    assert.ok(browser, 'Install a local Chromium browser');
    t.after(() => browser.close());

    const unavailable = await open(browser, false);
    await unavailable.page.locator('#show-export').click();
    assert.equal(await unavailable.page.locator('#export-project [name=backend]').inputValue(), 'ffmpeg');
    assert.equal(await unavailable.page.locator('#export-project option[value=hyperframes]').evaluate(option => option.disabled), true);
    await unavailable.page.getByRole('button', {name: 'Queue export'}).click();
    assert.deepEqual(unavailable.payloads, [{kind: 'render', expected_revision: 7, backend: 'ffmpeg'}]);
    assert.deepEqual(unavailable.errors, []);
    await unavailable.page.close();

    const verified = await open(browser, true);
    await verified.page.locator('#render-preview').click();
    const selector = verified.page.locator('#preview-settings [name=backend]');
    assert.equal(await selector.inputValue(), 'ffmpeg');
    await selector.selectOption('hyperframes');
    await verified.page.getByRole('button', {name: 'Queue preview'}).click();
    await verified.page.locator('#preview-settings').waitFor({state: 'hidden'});
    await verified.page.locator('#show-export').click();
    await verified.page.locator('#export-project [name=backend]').selectOption('hyperframes');
    await verified.page.getByRole('button', {name: 'Queue export'}).click();
    assert.deepEqual(verified.payloads, [
        {kind: 'preview', expected_revision: 7, backend: 'hyperframes'},
        {kind: 'render', expected_revision: 7, backend: 'hyperframes'},
    ]);
    assert.deepEqual(verified.errors, []);
    await verified.page.close();
});
