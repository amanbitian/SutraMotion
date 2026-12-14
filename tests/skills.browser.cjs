const assert = require('node:assert/strict');
const {mkdirSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const url = process.env.SUTRAMOTION_SKILL_TEST_URL;
const evidence = process.env.SUTRAMOTION_SKILL_EVIDENCE;

async function launch() {
    for (const options of [
        ...(process.env.SUTRAMOTION_CHROMIUM ? [{executablePath: process.env.SUTRAMOTION_CHROMIUM}] : []),
        ...['chromium', 'chrome', 'msedge'].map(channel => ({channel})),
    ]) {
        try { return await chromium.launch(options); } catch {}
    }
    throw new Error('Chromium is required');
}

test('gallery, real skill draft and local preference approval', {skip: !url}, async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({viewport: {width: 1460, height: 1000}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(30000);
    const errors = [];
    const requests = [];
    const media = [];
    page.on('pageerror', error => errors.push(String(error)));
    page.on('request', request => {
        if (request.method() === 'POST') requests.push(new URL(request.url()).pathname);
        if (request.url().includes('/editing-skills/') && request.url().endsWith('.mp4')) media.push(request.url());
    });
    await page.goto(`${url}?project=${process.env.SUTRAMOTION_SKILL_TEST_PROJECT}`);
    await page.getByText('Revision 0', {exact: true}).waitFor();
    await page.getByText('Executable editing skills', {exact: true}).click();
    const workshop = page.locator('#editing-skills-panel');
    const item = workshop.locator('[data-gallery-id="minimal-editorial@1.0.0"]');
    await item.waitFor();
    assert.equal(await workshop.locator('.gallery-tile').count(), 12);
    await item.locator('img').evaluate(img => img.decode());
    assert.equal(media.length, 0);
    await item.getByRole('button', {name: 'Preview Minimal Editorial', exact: true}).click();
    assert.equal(media.length, 0);
    const previewRequest = page.waitForResponse(response => response.url().endsWith('/editing-skills/minimal-editorial.mp4') && response.ok());
    await page.getByRole('dialog').getByRole('button', {name: 'Play muted sample'}).click();
    const sample = page.getByRole('dialog').getByLabel(/Verified HyperFrames example/);
    await sample.waitFor();
    assert.equal(await sample.evaluate(video => video.muted), true);
    await previewRequest;
    await page.keyboard.press('Escape');
    await workshop.getByRole('searchbox').fill('financial');
    assert.equal(await workshop.locator('.gallery-tile:visible').count(), 1);
    await workshop.getByRole('searchbox').clear();
    await workshop.getByLabel('Compare with', {exact: true}).selectOption('cinematic-dark@1.0.0');
    await workshop.locator('#exec-skill-details').getByRole('heading', {name: 'Cinematic Dark'}).waitFor();
    await item.getByRole('button', {name: 'Favorite Minimal Editorial'}).click();
    assert.equal(await item.getByRole('button', {name: 'Favorite Minimal Editorial'}).getAttribute('aria-pressed'), 'true');
    assert.equal(requests.length, 0);
    await workshop.getByLabel('Footage and narration').selectOption({index: 0});
    await workshop.getByLabel('Draft title').fill('A locally edited story');
    await workshop.getByLabel('Script', {exact: true}).fill('Start with a clear observation. Follow with a practical explanation.');
    const starting = Date.now();
    await workshop.getByRole('button', {name: 'Generate skill draft'}).click();
    await workshop.getByRole('button', {name: 'Preview editable draft'}).waitFor();
    const draftMs = Date.now() - starting;
    // The editor can open the saved projection while switching the monitor to Live.
    await page.route('**/projects/*/live?*', async route => {
        const response = await route.fetch();
        await new Promise(resolve => setTimeout(resolve, 120));
        await route.fulfill({response});
    });
    await workshop.getByRole('button', {name: 'Preview editable draft'}).click();
    await page.getByText(/Draft from r0/).waitFor();
    assert.equal(await page.locator('#editor-revision').textContent(), 'Revision 0');
    if (evidence) {
        mkdirSync(evidence, {recursive: true});
        await page.locator('#live-viewport').screenshot({path: join(evidence, 'skill-live-draft.png')});
        await workshop.locator('#exec-skill-result').screenshot({path: join(evidence, 'skill-draft-report.png')});
    }
    await workshop.getByRole('button', {name: 'Apply skill draft'}).click();
    await page.getByText('Revision 1', {exact: true}).waitFor();
    await page.getByText(/Revision 1 · Frame/).waitFor();
    const title = page.locator('[data-live-id$="-title"] .art').filter({hasText: 'A locally edited story'});
    await page.locator('#scrubber').evaluate(el => { el.value = '300'; el.dispatchEvent(new Event('input', {bubbles: true})); });
    await title.click();
    await page.getByLabel('Frame correction').fill('Make the selected title 20% smaller');
    await page.getByLabel('Editing profile').selectOption('rules');
    await page.getByRole('button', {name: 'Propose object edit'}).click();
    await page.getByRole('button', {name: 'Apply object edits'}).waitFor();
    assert.match(await title.evaluate(el => el.closest('[data-live-id]').style.transform), /scale\(0.8\)/);
    await page.getByRole('button', {name: 'Apply object edits'}).click();
    await page.getByText('Revision 2', {exact: true}).waitFor();
    await workshop.getByText('Editorial memory', {exact: true}).click();
    await workshop.getByLabel('Preference or correction').fill('Keep the pace measured in this project.');
    await workshop.getByLabel('Rule effect').selectOption('longer-shots');
    await workshop.getByRole('button', {name: 'Propose preference'}).click();
    await workshop.getByRole('button', {name: 'Approve', exact: true}).click();
    await workshop.getByText('project · approved · v2', {exact: true}).waitFor();
    assert.equal(requests.some(path => path.endsWith('/jobs')), false);
    assert.deepEqual(errors, []);
    console.log(`SKILL_BROWSER_DRAFT_MS ${draftMs}`);
});
