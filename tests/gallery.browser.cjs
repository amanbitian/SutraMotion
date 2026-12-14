// Run with node --test tests/gallery.browser.cjs. Uses the existing renderer's Playwright installation.
const assert = require('node:assert/strict');
const {readFileSync, statSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const {chromium} = require(process.env.SUTRAMOTION_PLAYWRIGHT_MODULE ||
    '../sutramotion/nodes/three_film/node_modules/playwright-core');

const root = path.resolve(__dirname, '..');
const origin = 'http://sutramotion-gallery.test';
const motion = require('../sutramotion/motion_engine/styles.json');
const presets = {
    swiss: 'Swiss Editorial', whiteboard: 'Whiteboard', neon: 'Neon Circuit', soft_shapes: 'Soft Shapes',
    ink: 'Ink & Paper', blueprint: 'Blueprint', paper_cut: 'Paper Cutout', pixel: 'Pixel Arcade',
    platformer: 'Retro Platformer', math_dark: 'Dark Math',
};
const descriptions = [
    'Bold typography, a clean grid, and geometric motion.', 'Ink outlines, a paper background, and drawn-in diagrams.',
    'Electric highlights, grid lines, and signal pulses.', 'Warm colors, rounded shapes, and offset shadows.',
    'A warm page, serif titles, and editorial diagrams.', 'Technical grid, construction marks, and bright linework.',
    'Stacked paper shapes, grain, and collage-like shadows.', 'Stepped shapes, checkerboard details, and chunky motion.',
    'Bright sky, brick blocks, and bouncy side-scroller motion.', 'A dark board, graph-paper grid, and blue and gold math shapes.',
];
const styles = Object.fromEntries(Object.entries(presets).map(
    ([id, name], index) => [id, {name, description: descriptions[index]}]));
const saved = {id: 'film_saved_1', title: 'Signals', style: {preset: 'ink'}, style_name: 'Editorial print',
    renderer: 'threejs', episodes: 1, episode: 1};
const cover = '/api/media/projects/film_saved_1/build/cover.webp';
const types = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html',
    '.png': 'image/png', '.webp': 'image/webp', '.mp4': 'video/mp4'};

async function launch() {
    if (process.env.SUTRAMOTION_CHROMIUM) {
        return chromium.launch({executablePath: process.env.SUTRAMOTION_CHROMIUM});
    }
    for (const channel of ['chromium', 'chrome', 'msedge']) {
        try { return await chromium.launch({channel}); } catch {}
    }
    throw new Error('Install a Chromium browser or set SUTRAMOTION_CHROMIUM');
}

async function open(browser, options = {}) {
    const page = await browser.newPage(options);
    const errors = [], clips = [], payloads = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
        const {pathname, origin: requestedOrigin} = new URL(route.request().url());
        if (requestedOrigin !== origin) return route.abort();
        if (pathname.endsWith('.mp4')) clips.push(pathname);
        if (pathname === '/api/explainers/local') {
            payloads.push(route.request().postDataJSON());
            return route.fulfill({status: 202, json: {id: 'film_created_1'}});
        }
        const fixture = {
            '/api/me': {name: 'Gallery test', role: 'owner', csrf_token: 'test'},
            '/api/projects': [{id: saved.id, title: saved.title, formats: ['youtube'], stage: 'draft'}],
            '/api/project-covers': {covers: {[saved.id]: cover}},
            '/api/explainers': {projects: [saved], styles},
            '/api/jobs': [],
            '/api/gpus': {lanes: []},
            '/api/motion/styles': {styles: motion},
            '/api/presenter-studio/profiles': {profiles: []},
            '/api/projects/film_saved_1/storyboard': {storyboard: {scenes: []}, revision: 'test'},
            '/api/projects/film_saved_1/bundles': [],
        }[pathname];
        if (fixture) return route.fulfill({json: fixture});
        if (pathname.startsWith('/api/') && pathname !== cover) return route.fulfill({status: 404, json: {}});
        // Simulate one missing generated thumbnail, while leaving the renderer selection available.
        if (pathname.endsWith('/threejs-math_dark-legacy.webp')) return route.fulfill({status: 404});
        if (pathname.endsWith('/threejs-whiteboard-legacy.mp4')) return route.fulfill({status: 404});
        const relative = pathname === cover ? 'web/assets/gallery/v1/classic-ink.webp' :
            pathname === '/' ? 'web/index.html' : pathname.startsWith('/assets/') ? 'web' + pathname : pathname.slice(1);
        const file = path.join(root, relative);
        if (statSync(file, {throwIfNoEntry: false})?.isFile() && types[path.extname(file)]) {
            return route.fulfill({body: readFileSync(file), contentType: types[path.extname(file)]});
        }
        return route.fulfill({status: 404});
    });
    await page.goto(origin);
    await page.getByRole('button', {name: /Explainers$/}).filter({visible: true}).click();
    await page.locator('#film-create').waitFor();
    return {page, clips, errors, payloads};
}

const legacyPayload = {
    idea: 'Explain how signals travel', script: null, seconds: 30, format: 'youtube', episodes: 1,
    voice: 'am_michael', audio: 'score', character: true, align: 'whisperx', video_device: 'auto',
    render_now: true, renderer: 'threejs', reuse_style: null, style_name: '', style: {preset: 'neon'},
    photo: null, music: null, style_reference: null, footage: null, screen: null,
};

async function submit(page) {
    await page.locator('[name=idea]').fill(legacyPayload.idea);
    const response = page.waitForResponse(result => result.url().endsWith('/api/explainers/local'));
    await page.locator('#film-create button.primary').click();
    await response;
}

test('SutraMotion visual gallery in Chromium', async t => {
    const browser = await launch();
    t.after(() => browser.close());
    const radio = (page, name) => page.getByRole('radio', {name, exact: true});

    await t.test('legacy form submission preserves the exact request object', async () => {
        const {page, clips, errors, payloads} = await open(browser, {reducedMotion: 'reduce'});
        const visual = page.getByRole('region', {name: 'Visual styles'});
        assert.equal(await visual.getByRole('radio').count(), 10);
        await radio(page, 'Neon Circuit').check();
        await submit(page);
        assert.deepEqual(payloads, [legacyPayload]);
        assert.deepEqual(clips, []);
        assert.deepEqual(errors, []);
        await page.close();
    });

    await t.test('route switching, saved-style cover, and programmable submission', async () => {
        const {page, payloads} = await open(browser, {reducedMotion: 'reduce'});
        await page.getByRole('radio', {name: 'Classic SutraMotion'}).check();
        assert.equal(await page.locator('[name=three_look]').isDisabled(), true);
        assert.equal(await page.getByRole('region', {name: 'Motion styles'}).count(), 0);
        await radio(page, 'Programmable Motion').check();
        const motionGallery = page.getByRole('region', {name: 'Motion styles'});
        assert.equal(await motionGallery.getByRole('radio').count(), 7);
        await radio(page, 'Pixel Science').check();
        const preview = motionGallery.getByRole('button', {name: 'Preview Pixel Science'});
        await preview.click();
        const dialog = page.getByRole('dialog');
        await dialog.getByLabel('Preview source').selectOption('1');
        assert.match(await dialog.locator('img').getAttribute('src'), /\/assets\/motion\/pixel_science.webp$/);
        assert.equal(await dialog.getByText('Curated cover', {exact: true}).last().isVisible(), true);
        await page.keyboard.press('Escape');
        await page.getByText('Reuse a saved style', {exact: true}).click();
        await radio(page, 'Editorial print').check();
        const image = page.getByRole('region', {name: 'Saved styles'}).locator('img');
        assert.equal(await image.getAttribute('src'), cover);
        await page.waitForFunction(url => Array.from(document.images).some(img => img.src.endsWith(url) && img.naturalWidth), cover);
        await submit(page);
        assert.deepEqual(payloads, [{...legacyPayload, renderer: 'classic', style: {preset: 'swiss'},
            reuse_style: saved.id, motion: {direction: {style: {id: 'pixel_science', version: '1.0.0'},
                effects: 'none', camera: 'still', transition: 'reveal', solver: 'procedural',
                intensity: .65, complexity: 3, pace: 1, physics: .5}, device: 'cpu', visual_review: false}}]);
        await page.close();
    });

    await t.test('search, categories, favorites, keyboard, and failed thumbnails', async () => {
        const {page, errors} = await open(browser, {reducedMotion: 'reduce', viewport: {width: 375, height: 812}});
        const visual = page.getByRole('region', {name: 'Visual styles'});
        await visual.scrollIntoViewIfNeeded();
        assert.equal(await visual.locator('.gallery-grid').evaluate(el =>
            getComputedStyle(el).gridTemplateColumns.split(' ').length), 2);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
        await visual.getByLabel('Category').selectOption('Technical');
        assert.equal(await visual.getByRole('radio').count(), 3);
        await visual.getByLabel('Favorites', {exact: true}).focus();
        await page.keyboard.press('Tab');
        assert.equal(await radio(page, 'Neon Circuit').evaluate(el => el === document.activeElement), true);
        await page.keyboard.press('End');
        assert.equal(await radio(page, 'Dark Math').isChecked(), true);
        const broken = visual.locator('[data-gallery-id=math_dark] img');
        await broken.waitFor({state: 'hidden'});
        assert.equal(await visual.getByText('Preview unavailable').last().isVisible(), true);
        await visual.getByRole('button', {name: 'Favorite Dark Math'}).click();
        await visual.getByLabel('Favorites', {exact: true}).check();
        assert.equal(await visual.getByRole('radio').count(), 1);
        await visual.getByRole('searchbox').fill('abc123');
        assert.equal(await visual.getByRole('status').textContent(), 'No matching items.');
        assert.deepEqual(errors, []);
        await page.close();
    });

    await t.test('reduced-motion dialog loads a muted sample only on request', async () => {
        const {page, clips} = await open(browser, {reducedMotion: 'reduce'});
        const trigger = page.getByRole('button', {name: 'Preview Neon Circuit', exact: true});
        await trigger.hover();
        await trigger.click();
        const dialog = page.getByRole('dialog', {name: 'Neon Circuit'});
        assert.equal(await dialog.isVisible(), true);
        assert.deepEqual(clips, []);
        await dialog.getByRole('button', {name: 'Play muted sample'}).click();
        const video = dialog.locator('video');
        await page.waitForFunction(() => document.querySelector('.gallery-dialog video')?.currentTime > 0);
        assert.equal(await video.evaluate(el => el.muted && el.controls), true);
        await page.keyboard.press('Escape');
        await dialog.waitFor({state: 'detached'});
        assert.equal(await trigger.evaluate(el => el === document.activeElement), true);
        assert.equal(clips.length, 1);
        await page.close();
    });

    await t.test('desktop hover is deferred, and enhanced Three.js explicitly opts in', async () => {
        const {page, clips, payloads} = await open(browser, {viewport: {width: 1366, height: 1000}});
        const visual = page.getByRole('region', {name: 'Visual styles'});
        const card = visual.locator('[data-gallery-id=neon]');
        assert.deepEqual(clips, []);
        await card.hover();
        await card.locator('.gallery-playing').waitFor();
        await page.mouse.move(0, 0);
        await card.locator('video').waitFor({state: 'detached'});
        await page.getByLabel('Use enhanced Three.js visuals').check();
        assert.match(await card.locator('img').getAttribute('src'), /threejs-neon-enhanced.webp$/);
        await radio(page, 'Neon Circuit').check();
        if (process.env.SUTRAMOTION_GALLERY_SCREENSHOT) {
            await visual.scrollIntoViewIfNeeded();
            await visual.screenshot({path: process.env.SUTRAMOTION_GALLERY_SCREENSHOT});
        }
        await submit(page);
        assert.deepEqual(payloads, [{...legacyPayload, three_look: '1.0.0'}]);
        await page.close();
    });

    await t.test('missing motion, project browsing, and workflow availability', async () => {
        const {page, clips, errors} = await open(browser, {reducedMotion: 'reduce'});
        await page.getByRole('button', {name: 'Preview Whiteboard', exact: true}).click();
        const dialog = page.getByRole('dialog', {name: 'Whiteboard'});
        await dialog.getByRole('button', {name: 'Play muted sample'}).click();
        await dialog.getByRole('button', {name: /Motion unavailable/}).waitFor();
        assert.equal(await dialog.locator('img').isVisible(), true);
        await dialog.getByRole('button', {name: 'Close'}).click();
        const films = page.getByRole('region', {name: 'Your films'});
        await films.getByRole('radio', {name: 'Signals'}).check();
        await page.getByRole('heading', {name: 'Signals', exact: true}).waitFor();
        await page.getByRole('button', {name: 'Clear selection'}).click();
        await page.getByRole('heading', {name: 'Signals', exact: true}).waitFor({state: 'detached'});
        await page.getByRole('button', {name: /Home$/}).filter({visible: true}).click();
        await page.getByText('Visual editing workflows', {exact: true}).click();
        const skills = page.getByRole('region', {name: 'Editing workflows'});
        assert.equal(await skills.getByText('Planned', {exact: true}).count(), 2);
        assert.equal(await skills.getByText('Experimental', {exact: true}).count(), 4);
        assert.equal(await skills.getByText('Implemented', {exact: true}).count(), 5);
        await skills.getByRole('button', {name: 'Preview Podcast packages'}).click();
        const planned = page.getByRole('dialog', {name: 'Podcast packages'});
        assert.equal(await planned.getByText('Illustrative cover').isVisible(), true);
        assert.equal(await planned.getByRole('button', {name: 'Play muted sample'}).count(), 0);
        assert.equal(clips.length, 1);
        assert.deepEqual(errors, []);
        await page.close();
    });
});
