const assert = require('node:assert/strict');
const {mkdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const url = process.env.SUTRAMOTION_OBJECT_BROWSER_URL;
const evidence = process.env.SUTRAMOTION_OBJECT_EVIDENCE;

async function launch() {
    for (const options of [
        ...(process.env.SUTRAMOTION_CHROMIUM ? [{executablePath: process.env.SUTRAMOTION_CHROMIUM}] : []),
        ...['chromium', 'chrome', 'msedge'].map(channel => ({channel})),
    ]) {
        try { return await chromium.launch(options); } catch {}
    }
    throw new Error('Chromium is required');
}

test('object interaction, private agent draft, commit and undo against the editor API', {skip: !url}, async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({viewport: {width: 1460, height: 1050}});
    page.setDefaultTimeout(10000);
    const errors = [];
    const requests = [];
    page.on('pageerror', error => errors.push(String(error)));
    page.on('request', request => {
        if (request.method() === 'POST') requests.push({url: request.url(), body: request.postDataJSON()});
    });
    await page.goto(`${url}?project=${process.env.SUTRAMOTION_OBJECT_PROJECT}`);
    await page.getByText('Revision 1', {exact: true}).waitFor();
    await page.getByRole('button', {name: 'Live composition', exact: true}).click();
    const canvas = page.locator('#live-canvas');
    const title = page.locator('[data-live-id="title"] .art');
    await page.locator('#scrubber').evaluate(el => { el.value = '320'; el.dispatchEvent(new Event('input', {bubbles: true})); });
    await page.waitForFunction(() => document.querySelector('#live-canvas').dataset.frame === '8');
    await page.locator('#live-canvas video:not([hidden])').evaluate(video =>
        video.readyState >= 2 || new Promise(resolve => video.addEventListener('loadeddata', resolve, {once: true})));
    if (evidence) {
        mkdirSync(evidence, {recursive: true});
        await canvas.screenshot({path: join(evidence, 'live-before.png')});
    }
    await title.click();
    const selection = page.locator('[data-object-layer=title]');
    assert.equal(await selection.getAttribute('aria-pressed'), 'true');
    const layer = page.locator('[data-object-layer=lower]');
    await layer.click({modifiers: ['Shift']});
    assert.equal(await layer.getAttribute('aria-pressed'), 'true');
    await selection.click();
    const resize = await page.getByRole('button', {name: 'Resize selected object'}).boundingBox();
    await page.mouse.move(resize.x + 6, resize.y + 6);
    await page.mouse.down();
    await page.mouse.move(resize.x + 37, resize.y + 16, {steps: 5});
    await page.mouse.up();
    await page.getByRole('button', {name: 'Reject object edits'}).waitFor();
    await page.getByRole('button', {name: 'Reject object edits'}).click();
    assert.equal(await canvas.getAttribute('data-frame'), '8');
    assert.match(await title.evaluate(el => el.closest('[data-live-id]').style.transform), /scale\(1\)/);

    await page.getByRole('button', {name: 'Circle region'}).click();
    const target = await title.boundingBox();
    const center = [target.x + target.width / 2, target.y + target.height / 2];
    const radius = [target.width / 2 - 2, target.height / 2 + 5];
    await page.mouse.move(center[0], center[1]);
    await page.mouse.down();
    for (let step = 1; step <= 28; step++) {
        const angle = step * Math.PI / 14;
        await page.mouse.move(center[0] + radius[0] * Math.cos(angle), center[1] + radius[1] * Math.sin(angle));
    }
    await page.mouse.up();
    await page.getByText(/Region overlaps/).waitFor().catch(async error => {
        const status = await page.locator('#object-status').textContent();
        throw new Error(`Region interaction failed. ${status}; bounds ${JSON.stringify(target)}; mode ${await page.locator('#mark-live-region').getAttribute('aria-pressed')}`, {cause: error});
    });
    await selection.click();
    await page.getByLabel('Frame correction').fill('Make the selected title 20% smaller');
    await page.getByLabel('Editing profile').selectOption(process.env.SUTRAMOTION_OBJECT_BROWSER_PROFILE || 'fast');
    await page.getByRole('button', {name: 'Propose object edit'}).click();
    await page.waitForFunction(() => document.querySelector('#object-summary').textContent.includes('Scale title 20% smaller'));
    assert.ok(await page.getByRole('button', {name: 'Apply object edits'}).isVisible());
    assert.match(await title.evaluate(el => el.closest('[data-live-id]').style.transform), /scale\(0.8\)/);
    assert.equal(await canvas.getAttribute('data-frame'), '8');
    assert.equal(await page.locator('#editor-revision').textContent(), 'Revision 1');
    if (evidence) {
        await canvas.screenshot({path: join(evidence, 'live-draft.png')});
        await page.screenshot({path: join(evidence, 'review.png'), fullPage: true});
    }
    await page.getByRole('button', {name: 'Show before'}).click();
    assert.match(await title.evaluate(el => el.closest('[data-live-id]').style.transform), /scale\(1\)/);
    await page.getByRole('button', {name: 'Show draft'}).click();
    await page.getByRole('button', {name: 'Apply object edits'}).click();
    await page.getByText('Revision 2', {exact: true}).waitFor();
    await page.locator('#undo-edit').click();
    await page.getByText('Revision 3', {exact: true}).waitFor();
    await page.waitForFunction(() => /scale\(1\)/.test(document.querySelector('[data-live-id=title]').style.transform));
    await page.locator('#redo-edit').click();
    await page.getByText('Revision 4', {exact: true}).waitFor();
    await page.waitForFunction(() => /scale\(0.8\)/.test(document.querySelector('[data-live-id=title]').style.transform));
    assert.equal(requests.some(request => request.url.endsWith('/jobs') && ['preview','render'].includes(request.body.kind)), false);
    const submission = requests.find(request => request.url.endsWith('/object-proposals')).body;
    assert.equal(submission.request.feedback.frame, 8);
    assert.ok(submission.request.feedback.region && submission.request.feedback.candidates.includes('title'));
    assert.deepEqual(errors, []);
    if (evidence) writeFileSync(join(evidence, 'browser-operations.json'), JSON.stringify(
        requests.filter(request => /object-patch|object-proposals|restore/.test(request.url)).map(request => request.body), null, 2));
});
