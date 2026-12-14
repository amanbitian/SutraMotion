import {galleryThumbnail, skillGallery} from './gallery.js';

const route = '/api/cinematic';
const working = ['queued', 'running'];
const finished = ['failed', 'cancelled', 'interrupted', 'quarantined'];
const starter = [
    {title: 'Crossing the platform', seconds: 4, setting: 'station', camera: 'tracking', action: 'walk', cast: ['amber']},
    {title: 'The signal', seconds: 4, setting: 'station', camera: 'orbit', action: 'wave', cast: ['amber', 'teal']},
];

export function cinematicStudio({app, api, esc, isActive, notify}) {
    let catalog, selected, timer, busy = false, version = 0, catalogVersion = 0;
    let current, canProduce = false;

    const options = (items, current) => items.map(value =>
        `<option value="${esc(value)}" ${current === value ? 'selected' : ''}>${esc(value.replace('_', ' '))}</option>`).join('');
    const card = (title, content) => `<section class="card anime-card"><div class="card-head"><h2>${title}</h2></div>${content}</section>`;
    const button = (action, label, extra = '') => `<button type="button" class="btn" data-cinematic="${action}" ${extra}>${label}</button>`;
    const chip = value => `<span class="pill anime-status" data-status="${esc(value)}">${esc(value)}</span>`;
    const post = (path, body) => api(route + path, {method: 'POST', body});

    function shotEditor(shot) {
        return `<fieldset class="anime-evidence cinematic-shot"><legend>Shot</legend>
            <label>Shot title<input class="field" name="title" required maxlength="100" value="${esc(shot.title)}"></label>
            <div class="anime-fields">
                <label>Duration (seconds)<input class="field" type="number" name="seconds" min="4" max="8" value="${shot.seconds}" required></label>
                <label>Set<select class="field" name="setting" aria-label="Set">${options(['station', 'courtyard', 'ridge'], shot.setting)}</select></label>
                <label>Camera<select class="field" name="camera" aria-label="Camera">${options(['tracking', 'orbit', 'dolly', 'locked'], shot.camera)}</select></label>
                <label>Action<select class="field" name="action" aria-label="Action">${options(['walk', 'run', 'wave', 'nod', 'turn', 'hold'], shot.action)}</select></label>
            </div>
            <div class="cinematic-cast">
                ${['amber', 'teal'].map(actor => `<label class="anime-check"><input type="checkbox" name="cast" value="${actor}"
                    ${shot.cast.includes(actor) ? 'checked' : ''}> ${actor === 'amber' ? 'Amber' : 'Teal'}</label>`).join('')}
            </div>
            <label>Art direction<textarea class="field" rows="2" maxlength="400" name="direction">${esc(shot.direction || '')}</textarea></label>
            ${button('remove-shot', 'Remove shot')}</fieldset>`;
    }

    function setup() {
        return card('New cinematic project', `<form class="anime-form" id="cinematic-form">
            <label>Film title<input class="field" name="film_title" value="Last light at the station" required maxlength="100"></label>
            <div class="anime-fields">
                <label>Canvas<select class="field" name="format" aria-label="Canvas">${options(['landscape','portrait'], 'landscape')}</select></label>
                <label>Lighting<select class="field" name="palette" aria-label="Lighting">${options(['dusk','moonlight','daybreak'], 'dusk')}</select></label>
                <label>Output<select class="field" name="output" aria-label="Output">
                    <option value="playblast">3D playblast</option>${catalog.h3 ? '<option value="h3">H3 guided render</option>' : ''}</select></label>
                <label>Shot planning<select class="field" name="planning" aria-label="Shot planning">
                    <option value="manual">Edit shots</option><option value="director">Direct with Dual GPU Studio</option></select></label>
            </div>
            <fieldset id="cinematic-brief" hidden disabled>
                <label>Director brief<textarea class="field" rows="4" maxlength="1800" name="brief"
                    placeholder="Describe the sequence and the character actions." required></textarea></label>
                <div class="anime-fields">
                    <label>Shot count<input class="field" type="number" min="1" max="6" value="2" name="director_shots" required></label>
                    <label>Seconds per shot<input class="field" type="number" min="4" max="8" value="4" name="director_seconds" required></label>
                </div>
            </fieldset>
            <fieldset id="cinematic-manual"><div class="cinematic-shot-list">${starter.map(shotEditor).join('')}</div>
                ${button('add-shot', 'Add shot')}</fieldset>
            <button class="btn primary">Queue cinematic render</button>
        </form>`);
    }

    function projectList() {
        return `<div class="anime-list">${catalog.projects.map(item => `<button type="button" data-cinematic="open"
            data-id="${esc(item.id)}" class="anime-episode-item ${item.id === selected ? 'selected' : ''}"
            aria-pressed="${item.id === selected}">
            ${galleryThumbnail(item.state === 'completed' ? route + '/' + encodeURIComponent(item.id) + '/files/cover' : '', '—')}
            <span><strong>${esc(item.title)}</strong>
            <small>${item.output === 'h3' ? 'H3 guided render' : '3D playblast'} · ${esc(item.format)}</small></span>${chip(item.state)}</button>`).join('')
            || '<p class="subtle">Cinematic projects appear here after queuing.</p>'}</div>`;
    }

    function updateView(element, html) {
        if (element && element.dataset.view !== html) {
            element.innerHTML = html;
            element.dataset.view = html;
        }
    }

    async function refreshCatalog(pane) {
        const revision = ++catalogVersion;
        const next = await api(route);
        if (!pane.isConnected || !isActive() || revision !== catalogVersion) return false;
        catalog = next;
        updateView(pane.querySelector('#cinematic-list'), projectList());
        return true;
    }

    function detail(value, producer, pane) {
        const file = route + '/' + encodeURIComponent(value.id) + '/files/';
        const controls = producer && working.includes(value.state) ? button('cancel', 'Cancel render')
            : producer && finished.includes(value.state) ? button('retry', 'Retry render') : '';
        if (pane.dataset.project !== value.id) {
            pane.innerHTML = card(esc(value.title), `<div data-cinema-section="status"></div>
                <div data-cinema-section="film"></div><div data-cinema-section="stages"></div>
                <div data-cinema-section="shots"></div>`);
            pane.dataset.project = value.id;
        }
        const section = name => pane.querySelector(`[data-cinema-section="${name}"]`);
        updateView(section('status'), `<div class="anime-detail-head">${chip(value.state)}${controls}</div>
            ${value.error ? `<p role="alert" class="anime-error">${esc(value.error)}</p>` : ''}`);
        updateView(section('film'), value.manifest ? `<video class="anime-video" controls playsinline preload="metadata" aria-label="Film preview"
                poster="${file}cover" src="${file}video"></video>
                <p class="subtle">${value.manifest.seconds} s · ${value.manifest.fps} fps · ${value.manifest.size.join(' × ')}</p>
                <div class="actions anime-downloads"><a class="btn" href="${file}video?download=true">Download MP4</a>
                ${producer ? button('edit', 'Use shots in a new version') : ''}</div>` : '');
        updateView(section('stages'), value.nodes.length ? `<ol class="anime-stages">${value.nodes.map(node =>
                `<li><span>${esc(node.node)}</span>${chip(node.state)}</li>`).join('')}</ol>` : '<p class="subtle">Waiting for the local worker.</p>');
        const shotList = section('shots');
        const renderedShots = value.shots.map((row, index) => `<details class="anime-details">
                <summary>${esc(row.shot.title)} · ${row.shot.seconds} s</summary>
                <p class="subtle">${esc(row.shot.setting)} · ${esc(row.shot.camera)} camera · ${esc(row.shot.action)}</p>
                ${row.guide ? `<video class="anime-video" controls playsinline preload="none" aria-label="Shot ${index+1} guide"
                    poster="${file}cover?shot=${index+1}" src="${file}guide?shot=${index+1}"></video>
                    <p class="actions anime-downloads"><a class="btn" href="${file}guide?shot=${index+1}&download=true">Download 3D guide</a>
                    <a class="btn" href="${file}scene?shot=${index+1}&download=true">Download glTF scene</a>
                    ${row.h3 ? `<a class="btn" href="${file}h3?shot=${index+1}&download=true">Download H3 shot</a>` : ''}</p>` : ''}
                </details>`).join('');
        if (shotList.dataset.view !== renderedShots) {
            const expanded = [...shotList.querySelectorAll('details')].map(item => item.open);
            updateView(shotList, renderedShots);
            shotList.querySelectorAll('details').forEach((item, index) => { item.open = expanded[index] || false; });
        }
    }

    async function load(producer) {
        const pane = app.querySelector('#cinematic-pane');
        if (!pane || !isActive() || pane.dataset.loading) return;
        pane.dataset.loading = 'true';
        try {
            if (!await refreshCatalog(pane)) return;
            pane.innerHTML = `<div class="anime-layout"><div class="anime-sidebar">${producer ? setup() : ''}
                ${card('Cinematic projects', '<div id="cinematic-list"></div>')}</div>
                <div id="cinematic-detail" aria-live="polite">${card('Preview', '<p class="subtle">Select a project to inspect its shots and render.</p>')}</div></div>`;
            updateView(pane.querySelector('#cinematic-list'), projectList());
            await show(producer);
            poll(producer, pane);
        } catch (error) {
            if (pane.isConnected) pane.innerHTML = `<p class="anime-error" role="alert">${esc(error.message)}</p>`;
        }
    }

    async function show(producer) {
        const id = selected, revision = ++version;
        const pane = app.querySelector('#cinematic-detail');
        if (!id || !pane || !isActive()) return;
        if (pane.dataset.project && pane.dataset.project !== id) {
            delete pane.dataset.project;
            pane.innerHTML = '<p class="subtle">Loading the selected project…</p>';
        }
        const value = await api(route + '/' + encodeURIComponent(id));
        if (pane.isConnected && isActive() && revision === version) {
            current = value;
            detail(value, producer, pane);
        }
    }

    function poll(producer, pane) {
        if (!pane.isConnected || !isActive()) return;
        clearTimeout(timer);
        if (!catalog?.projects.some(item => working.includes(item.state))) return;
        timer = setTimeout(async () => {
            if (!pane.isConnected || !isActive()) return;
            try {
                if (!await refreshCatalog(pane)) return;
                const item = catalog.projects.find(project => project.id === selected);
                if (item && (working.includes(item.state) || current?.job_id !== item.job_id || current?.state !== item.state)) {
                    await show(producer);
                }
            } catch {
                // The worker may reconnect between polls.
            } finally {
                if (pane.isConnected && isActive()) poll(producer, pane);
            }
        }, 3500);
    }

    app.addEventListener('change', event => {
        if (!isActive() || event.target.name !== 'planning') return;
        const manual = event.target.value === 'manual';
        const form = event.target.form;
        form.querySelector('#cinematic-manual').hidden = !manual;
        form.querySelector('#cinematic-manual').disabled = !manual;
        form.querySelector('#cinematic-brief').hidden = manual;
        form.querySelector('#cinematic-brief').disabled = manual;
    });

    app.addEventListener('click', async event => {
        const item = event.target.closest('[data-cinematic]');
        if (!item || !isActive() || busy) return;
        const action = item.dataset.cinematic;
        const form = app.querySelector('#cinematic-form');
        try {
            if (action === 'add-shot') {
                const list = form.querySelector('.cinematic-shot-list');
                if (list.children.length < 6) list.insertAdjacentHTML('beforeend', shotEditor({...starter[0], title: 'New shot'}));
                else notify('A project can hold up to six shots');
            } else if (action === 'remove-shot') {
                item.closest('.cinematic-shot').remove();
            } else if (action === 'open') {
                selected = item.dataset.id;
                updateView(app.querySelector('#cinematic-list'), projectList());
                await show(canProduce);
            } else if (action === 'edit' && current?.shots.length && form) {
                form.elements.film_title.value = current.title;
                for (const field of ['format', 'palette', 'output']) {
                    const value = current.request[field];
                    if ([...form.elements[field].options].some(option => option.value === value)) form.elements[field].value = value;
                }
                form.elements.planning.value = 'manual';
                form.elements.planning.dispatchEvent(new Event('change', {bubbles: true}));
                form.querySelector('.cinematic-shot-list').innerHTML = current.shots.map(row => shotEditor(row.shot)).join('');
                form.elements.film_title.focus();
            } else if (action === 'cancel' || action === 'retry') {
                const pane = item.closest('#cinematic-pane');
                busy = item.disabled = true;
                await post('/' + encodeURIComponent(selected) + '/' + action);
                if (!pane.isConnected || !isActive() || !await refreshCatalog(pane)) return;
                await show(canProduce);
                poll(canProduce, pane);
            }
        } catch (error) {
            notify(error.message);
        } finally {
            busy = item.disabled = false;
        }
    });

    app.addEventListener('submit', async event => {
        const form = event.target;
        if (form.getAttribute('id') !== 'cinematic-form' || !isActive()) return;
        event.preventDefault();
        if (busy) return;
        const data = new FormData(form);
        const isManual = data.get('planning') === 'manual';
        const shots = isManual ? [...form.querySelectorAll('.cinematic-shot')].map(row => {
            const field = name => row.querySelector(`[name="${name}"]`).value;
            return {title: field('title'), seconds: Number(field('seconds')), setting: field('setting'),
                camera: field('camera'), action: field('action'), direction: field('direction'),
                cast: [...row.querySelectorAll('[name=cast]:checked')].map(input => input.value)};
        }) : [];
        if (isManual && (!shots.length || shots.some(shot => !shot.cast.length))) {
            notify('Add a shot and select at least one actor for each shot');
            return;
        }
        const submit = event.submitter;
        const pane = form.closest('#cinematic-pane');
        busy = true;
        if (submit) submit.disabled = true;
        try {
            const queued = await post('', {title: data.get('film_title'), format: data.get('format'),
                palette: data.get('palette'), output: data.get('output'), brief: isManual ? '' : data.get('brief'),
                director_shots: Number(data.get('director_shots') || 2),
                director_seconds: Number(data.get('director_seconds') || 4), shots});
            selected = queued.id;
            if (!pane.isConnected || !isActive() || !await refreshCatalog(pane)) return;
            await show(canProduce);
            poll(canProduce, pane);
            notify('Cinematic render queued');
        } catch (error) {
            notify(error.message);
        } finally {
            busy = false;
            if (submit) submit.disabled = false;
        }
    });

    return {view(producer) {
        canProduce = producer;
        queueMicrotask(() => void load(producer));
        return skillGallery('Cinematic Studio')
            + '<div id="cinematic-pane"><p class="subtle">Loading cinematic projects…</p></div>';
    }, load};
}
