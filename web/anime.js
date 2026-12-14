import {cinematicStudio} from './cinematic.js';
import {galleryThumbnail, skillGallery} from './gallery.js';

const route = '/api/story-studio';
const beats = ['hook', 'conflict', 'reaction', 'explanation', 'resolution', 'takeaway'];
const defaultBeats = ['hook', 'conflict', 'explanation', 'resolution', 'takeaway'];
const active = new Set(['queued', 'running']);
const stopped = new Set(['failed', 'cancelled', 'interrupted', 'quarantined']);

export function animeStudio({app, api, esc, isActive, notify, renderApp}) {
    let catalog, panel = 'episodes', episodeId, channelKey, characterKey, compiled, timer, busy = false;
    const cinema = cinematicStudio({app, api, esc, isActive: () => isActive() && panel === 'cinematic', notify});
    let requestKey, requestBody, loadError = '', profileDraft, queueDraft;
    const text = (label, name, value = '', attrs = '') =>
        `<label>${label}<input class="field" name="${name}" value="${esc(value)}" ${attrs}></label>`;
    const area = (label, name, value = '', attrs = '') =>
        `<label>${label}<textarea class="field" rows="3" name="${name}" ${attrs}>${esc(value)}</textarea></label>`;
    const select = (label, name, choices, value) => `<label>${label}<select class="field" name="${name}" aria-label="${esc(label)}">
        ${choices.map(([key, title]) => `<option value="${esc(key)}" ${key === value ? 'selected' : ''}>${esc(title)}</option>`).join('')}</select></label>`;
    const action = (name, label, attrs = '') => `<button class="btn" type="button" data-anime="${name}" ${attrs}>${label}</button>`;
    const wrap = (title, content) => `<section class="card anime-card"><div class="card-head"><h2>${title}</h2></div>${content}</section>`;
    const chip = value => `<span class="pill anime-status" data-status="${esc(value)}">${esc(value)}</span>`;
    const latest = items => [...new Map([...items].reverse().map(item => [item.id, item])).values()];
    const key = item => item ? `${item.id}@${item.version}` : '';
    const exact = (items, keyValue) => items.find(item => key(item) === keyValue);
    const lines = input => String(input || '').split('\n').map(item => item.trim()).filter(Boolean);
    const post = (path, body, headers) => api(route + path, {method: 'POST', body, headers});

    function evidenceRow(item = {}) {
        return `<fieldset class="anime-evidence"><legend>Reviewed source</legend><div class="anime-fields">
            ${text('Claim ID', 'claim_id', item.id, 'required pattern="[a-z][a-z0-9_]{0,39}" placeholder="example_claim"')}
            ${text('Source title', 'claim_title', item.title, 'required maxlength="100"')}
            </div>${text('Source URL', 'claim_url', item.url, 'type="url" required maxlength="1000"')}
            ${area('Supporting quotation', 'claim_quotation', item.quotation, 'required maxlength="1600"')}
            ${area('Approved narration wording', 'claim_wording', item.approved_wording, 'required maxlength="280"')}
            ${action('remove-source', 'Remove source')}</fieldset>`;
    }

    function channels(producer) {
        const saved = exact(catalog.channels, channelKey);
        const profile = profileDraft || saved || {};
        const versions = [['', 'New channel'], ...catalog.channels.map(item => [key(item), `${item.name} · v${item.version}`])];
        const known = latest(catalog.characters);
        const history = saved && saved.version !== knownVersion(catalog.channels, saved.id);
        const disabled = !producer || history;
        return wrap('Channel profiles', `<div class="anime-profile-picker">${select('Profile version', 'choose-channel', versions, channelKey || '')}</div>
            ${!producer && !saved ? '<p class="subtle">Choose a saved channel to see its settings.</p>' : `
            <form id="anime-channel" class="anime-form"><fieldset ${disabled ? 'disabled' : ''}>
                <div class="anime-fields">
                ${text('Channel ID', 'id', profile.id, `required pattern="[a-z][a-z0-9_]{0,39}" placeholder="forest_tales" ${saved ? 'readonly' : ''}`)}
                ${text('Name', 'name', profile.name, 'required maxlength="100"')}
                ${text('Audience', 'audience', profile.audience ?? 'General audience', 'required maxlength="100"')}
                ${text('Tone', 'tone', profile.tone ?? 'Warm and conversational', 'required maxlength="100"')}
                </div>${text('Subject or genre', 'niche', profile.niche, 'required minlength="3" maxlength="400"')}
                <div class="anime-fields">
                ${select('Mode', 'mode', [['fiction', 'Fiction'], ['educational', 'Educational · reviewed evidence']], profile.mode)}
                ${select('Format', 'format', [['reel', 'Portrait · 9:16'], ['youtube', 'Landscape · 16:9']], profile.format)}
                ${text('Minimum seconds', 'min_seconds', profile.min_seconds ?? 45, 'type="number" min="12" max="120" required')}
                ${text('Maximum seconds', 'max_seconds', profile.max_seconds ?? 60, 'type="number" min="12" max="120" required')}
                ${select('Palette', 'palette', [['dusk', 'Dusk'], ['daylight', 'Daylight'], ['moonlight', 'Moonlight']], profile.palette)}
                ${select('Background', 'background', [['illustrated', 'Local illustrated sets'],
                    ...(catalog.comfyui || profile.background === 'comfyui' ? [['comfyui', 'Local ComfyUI scenery']] : [])], profile.background)}
                ${select('Animation', 'animation', [['existing', 'Existing Anime'], ['procedural', 'Procedural Stories'],
                    ['pixel', 'Pixel Stories'], ['hybrid', 'Hybrid Anime']], profile.animation)}
                ${select('Audio', 'audio', [['kokoro', 'Local Kokoro voices'], ['silent', 'Captioned · silent']], profile.audio)}
                ${text('Minimum script score', 'minimum_script_score', profile.minimum_script_score ?? 85,
                    'type="number" min="0" max="100" required')}
                ${text('Minimum visual score', 'minimum_visual_score', profile.minimum_visual_score ?? 85,
                    'type="number" min="0" max="100" required')}
                </div>
                <fieldset class="anime-cast"><legend>Recurring cast</legend>
                    ${known.map(actor => `<label><input type="checkbox" name="cast" value="${esc(actor.id)}"
                        ${profile.cast?.includes(actor.id) ? 'checked' : ''}> ${esc(actor.name)}</label>`).join('')
                        || `<p class="subtle">Add a character in the Cast tab first.</p>`}
                </fieldset>
                ${text('Scene beats in order', 'beats', (profile.beats || defaultBeats).join(', '),
                    `required aria-describedby="anime-beats"`)}
                <small class="subtle" id="anime-beats">Available beats · ${beats.join(', ')}</small>
                ${area('Mandatory instructions · one per line', 'rules', profile.rules?.filter(rule => rule.mandatory).map(rule => rule.instruction).join('\n'))}
                ${area('Preferences · one per line', 'preferences', profile.rules?.filter(rule => !rule.mandatory).map(rule => rule.instruction).join('\n'))}
                <div class="anime-fields">
                ${area('Required dialogue phrases · one per line', 'required_phrases', profile.required_phrases?.join('\n'))}
                ${area('Forbidden dialogue phrases · one per line', 'forbidden_phrases', profile.forbidden_phrases?.join('\n'))}
                </div>
                <div class="anime-sources" ${(profile.mode || 'fiction') !== 'educational' ? 'hidden' : ''}>
                    <p class="subtle">Supply passages you have reviewed and the exact wording the episode may use.</p>
                    <div id="anime-sources">${(profile.evidence || []).map(evidenceRow).join('')}</div>
                    ${action('add-source', 'Add reviewed source')}</div>
                <label class="anime-check"><input type="checkbox" name="review_visuals" ${profile.review_visuals ? 'checked' : ''}> Require local visual model review</label>
                <label class="anime-check"><input type="checkbox" name="verify_speech" ${profile.verify_speech ? 'checked' : ''}> Verify dialogue with local Whisper</label>
                <label class="anime-check"><input type="checkbox" name="auto_export" ${profile.auto_export !== false ? 'checked' : ''}> Enable package downloads after validation</label>
                ${disabled ? '' : `<div class="actions">${action('compile', 'Check requirements')}
                    <button class="btn primary">${saved ? 'Save new version' : 'Create channel'}</button></div>`}
            </fieldset></form>`}
            <div id="anime-compiled">${compiled ? checks(compiled, []) : ''}</div>`);
    }

    function knownVersion(items, id) {
        return latest(items).find(item => item.id === id)?.version;
    }

    function characters(producer) {
        const actor = exact(catalog.characters, characterKey) || {};
        const versions = [['', 'New character'], ...catalog.characters.map(item => [key(item), `${item.name} · v${item.version}`])];
        const disabled = !producer || actor.id && actor.version !== knownVersion(catalog.characters, actor.id);
        return wrap('Character registry', `<div class="anime-profile-picker">${select('Character version', 'choose-character', versions, characterKey || '')}</div>
            ${!producer && !actor.id ? '<p class="subtle">Choose a saved character to see their design and voice.</p>' : `
            <form id="anime-character" class="anime-form"><fieldset ${disabled ? 'disabled' : ''}>
                <div class="anime-fields">
                ${text('Character ID', 'id', actor.id, `required pattern="[a-z][a-z0-9_]{0,39}" placeholder="juniper" ${actor.id ? 'readonly' : ''}`)}
                ${text('Name', 'name', actor.name, 'required maxlength="100"')}
                ${select('Character design', 'species', [['owl', 'Owl'], ['rabbit', 'Rabbit'], ['fox', 'Fox']], actor.species)}
                ${select('Synthetic voice', 'voice', [['af_heart', 'Heart'], ['af_bella', 'Bella'], ['am_michael', 'Michael'], ['am_adam', 'Adam']], actor.voice)}
                ${text('Primary color', 'primary', actor.primary || '#c6a783', 'type="color"')}
                ${text('Wardrobe color', 'wardrobe', actor.wardrobe || '#48788c', 'type="color"')}
                </div>${area('Personality and dialogue style', 'personality', actor.personality, 'required minlength="3" maxlength="400"')}
                ${disabled ? '' : `<button class="btn primary">${actor.id ? 'Save new version' : 'Create character'}</button>`}
            </fieldset></form>`}`);
    }

    function queueForm() {
        const choices = latest(catalog.channels).map(item => [key(item), `${item.name} · v${item.version}`]);
        if (!choices.length) return wrap('New episode', `<p class="subtle">Create a character and a channel to queue an episode.</p>
            ${action('cast', 'Open Cast')} ${action('channels', 'Open Channels')}`);
        const draft = queueDraft || {};
        return wrap('New episode', `<form id="anime-episode" class="anime-form">
            ${select('Channel', 'channel', choices, draft.channel)}
            ${text('Topic', 'topic', draft.topic, 'maxlength="300" placeholder="Leave blank for automatic topic discovery"')}
            ${area('Episode direction', 'brief', draft.brief, 'maxlength="1600" placeholder="A setting, a conflict, or a point to cover"')}
            ${text('Episodes', 'count', draft.count ?? 1, 'type="number" min="1" max="8" required')}
            <button class="btn primary">Queue production</button>
        </form>`);
    }

    function schedules(producer) {
        const choices = latest(catalog.channels).map(item => [key(item), `${item.name} · v${item.version}`]);
        const timetable = (catalog.schedules || []).map(item => {
            const version = `${item.request.channel_id}@${item.request.channel_version}`;
            const channel = exact(catalog.channels, version);
            const status = item.stopped ? 'stopped' : item.remaining ? 'scheduled' : 'completed';
            const next = new Date(item.next_at).toLocaleString();
            return `<li><div><strong>${esc(channel?.name || item.request.channel_id)}</strong>
                <small>v${Number(item.request.channel_version)} · ${Number(item.remaining)} remaining${status === 'scheduled' ? ` · Next after ${esc(next)}` : ''}</small>
                </div>${chip(status)}
                ${producer && status === 'scheduled' ? action('stop-schedule', 'Stop', `data-id="${esc(item.id)}"`) : ''}</li>`;
        }).join('');
        return `<div class="anime-layout">
            ${producer ? wrap('Recurring production', choices.length ? `<form id="anime-schedule" class="anime-form">
                ${select('Channel', 'channel', choices)}
                ${text('Interval in minutes', 'interval_minutes', 1440, 'required type="number" min="15" max="10080"')}
                ${text('Episode limit', 'episode_limit', 5, 'required type="number" min="1" max="100"')}
                ${area('Direction for each episode', 'brief', '', 'maxlength="1600"')}
                <p class="subtle">The worker queues a new topic after each interval. It waits for the preceding episode and stops at the limit.</p>
                <button class="btn primary">Start schedule</button></form>` :
                '<p class="subtle">Create a channel to schedule recurring episodes.</p>') : ''}
            ${wrap('Schedules', timetable ? `<ul class="anime-checks">${timetable}</ul>` :
                '<p class="subtle">No production schedules yet.</p>')}</div>`;
    }

    function episodeList() {
        const counts = Object.entries(catalog.counts || {});
        return `${counts.length ? `<p class="anime-metrics">${counts.map(([status, count]) => `<span><b>${count}</b> ${esc(status)}</span>`).join('')}</p>` : ''}
            <div class="anime-list">${catalog.episodes.map(item => `<button class="anime-episode-item ${item.id === episodeId ? 'selected' : ''}"
                type="button" data-anime="open" data-id="${esc(item.id)}" aria-pressed="${item.id === episodeId}">
                ${galleryThumbnail(item.state === 'completed' ? route + '/episodes/' + encodeURIComponent(item.id) + '/files/cover' : '', '—')}
                <span><strong>${esc(item.title)}</strong><small>${esc(item.channel.name)} · v${item.channel.version}</small></span>${chip(item.state)}
            </button>`).join('') || '<p class="subtle">Queued episodes appear here.</p>'}</div>`;
    }

    function checks(requirements, results) {
        const titles = new Map(requirements.map(rule => [rule.id, rule]));
        const all = [...new Set([...titles.keys(), ...results.map(item => item.id)])];
        return `<ul class="anime-checks">${all.map(id => {
            const rule = titles.get(id), finding = results.find(item => item.id === id);
            const validator = {critic: 'Script review', script: 'Script check', media: 'Media check'}[rule?.validator];
            return `<li><div><strong>${esc(rule?.instruction || id)}</strong>
                ${finding ? `<small>${esc(finding.observation)}${finding.scenes?.length ? ` · Scenes ${finding.scenes.join(', ')}` : ''}</small>`
                           : validator ? `<small>${validator}${rule.mandatory ? ' · Required' : ' · Preference'}</small>` : ''}
                </div>${chip(finding?.outcome || 'pending')}</li>`;
        }).join('')}</ul>`;
    }

    function storyboard(report) {
        const script = report.script?.script;
        if (!script) return '';
        const words = new Map((report.sources || report.manifest?.sources || []).map(source => [source.id, source.approved_wording]));
        return `<details class="anime-details"><summary>Storyboard · ${script.scenes.length} scenes</summary>
            <ol class="anime-scenes">${script.scenes.map(scene => `<li><strong>${esc(scene.title)}</strong>
                <small>${esc(scene.beat)} · ${esc(scene.setting)} · ${esc(scene.framing)}</small>
                ${scene.lines.map(line => `<p><b>${esc(line.speaker)}</b> ${esc(line.text || words.get(line.claim_id) || line.claim_id)}</p>`).join('')}
            </li>`).join('')}</ol></details>`;
    }

    function episodeDetail(report, producer) {
        const path = route + '/episodes/' + encodeURIComponent(report.id) + '/files/';
        const manifest = report.manifest;
        const displayReport = report.script || report.attempts.at(-1);
        const controls = producer && active.has(report.state) ? action('cancel', 'Cancel episode', `data-id="${esc(report.id)}"`) :
            producer && stopped.has(report.state) ? action('retry', 'Retry episode', `data-id="${esc(report.id)}"`) : '';
        return wrap(esc(report.title), `<div class="anime-detail-head">${chip(report.state)}${controls}</div>
            ${report.error ? `<p role="alert" class="anime-error">${esc(report.error)}</p>` : ''}
            ${manifest ? `<video class="anime-video" controls preload="metadata" poster="${path}cover" playsinline
                aria-label="${esc(report.title)}"><source src="${path}video" type="video/mp4">
                <track kind="captions" src="${path}captions" srclang="en" label="English" default></video>
                <p class="subtle">${manifest.duration_seconds.toFixed(1)} s · ${manifest.format === 'reel' ? '9:16' : '16:9'} · script score ${manifest.script_score}/100</p>
                ${report.auto_export ? `<div class="actions anime-downloads">${[['video', 'MP4'], ['subtitles', 'SRT'], ['cover', 'Cover'], ['manifest', 'Manifest']]
                    .map(([role, label]) => `<a class="btn" href="${path}${role}?download=true">${label}</a>`).join('')}</div>` :
                    '<p class="subtle">Package downloads are disabled by this channel.</p>'}` : ''}
            ${report.nodes.length ? `<ol class="anime-stages">${report.nodes.map(node =>
                `<li><span>${esc(node.node)}</span>${chip(node.state)}</li>`).join('')}</ol>` : '<p class="subtle">Waiting for the local worker.</p>'}
            ${storyboard(report)}
            ${report.concepts?.ranked.length ? `<details class="anime-details"><summary>Topic concepts</summary>
                <ol>${report.concepts.ranked.map(item => `<li>${esc(item.premise)}<small>${esc(item.rationale)}</small></li>`).join('')}</ol></details>` : ''}
            <details class="anime-details" ${report.state === 'quarantined' ? 'open' : ''}>
                <summary>Compliance report${displayReport?.score != null ? ` · ${displayReport.score}/100` : ''}</summary>
                ${displayReport?.error ? `<p class="anime-error">${esc(displayReport.error)}</p>` : ''}
                ${checks(report.requirements, [...(displayReport?.findings || []), ...report.technical])}
                ${manifest?.sources?.length ? `<p><strong>Reviewed sources</strong></p><ul>${manifest.sources.map(item =>
                    `<li><a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a></li>`).join('')}</ul>` : ''}
            </details>
            ${report.attempts.length > 1 ? `<details class="anime-details"><summary>Script attempts</summary>
                <ol>${report.attempts.map(item => `<li>${item.accepted ? 'Accepted' : 'Returned for repair'}
                    ${item.score != null ? ` · ${item.score}/100` : ''}
                    ${item.error ? `<small>${esc(item.error)}</small>` : ''}
                    ${item.findings.filter(finding => finding.outcome === 'fail').map(finding => `<small>${esc(finding.observation)}</small>`).join('')}</li>`).join('')}</ol></details>` : ''}`);
    }

    let canProduce = false;
    function view(producer) {
        canProduce = producer;
        const tabs = [['episodes', 'Episodes'], ['cinematic', 'Cinematic Studio'], ['channels', 'Channels'],
            ['cast', 'Cast'], ['schedules', 'Schedules']];
        return `<div class="anime-workspace">
            <div class="heading-row"><div><h1>Story Studio</h1>
                <p>Develop and render original animated shorts with a recurring cast and channel rules.</p></div></div>
            <nav class="anime-tabs" aria-label="Story Studio">${tabs.map(([id, label]) =>
                action(id, label, `aria-pressed="${panel === id}"`)).join('')}</nav>
            ${loadError ? `<p role="alert" class="anime-error">${esc(loadError)} ${action('reload', 'Retry loading')}</p>` : ''}
            ${panel === 'cinematic' ? '' : skillGallery('Anime Creation', 'Story Studio')}
            ${panel === 'cinematic' ? cinema.view(producer) : !catalog ? '<p class="subtle">Loading Story Studio…</p>' :
            panel === 'channels' ? channels(producer) : panel === 'cast' ? characters(producer) :
            panel === 'schedules' ? schedules(producer) :
            `<div class="anime-layout"><div class="anime-sidebar">${producer ? queueForm() : ''}
                ${wrap('Episode queue', `<div id="anime-queue">${episodeList()}</div>`)}</div>
                <div id="anime-detail" aria-live="polite">${wrap('Episode details',
                    '<p class="subtle">Select an episode to see its storyboard, checks and output.</p>')}</div></div>`}
            </div>`;
    }

    function readChannel(form) {
        const data = new FormData(form);
        const profile = Object.fromEntries(data);
        const instructions = lines(data.get('rules')).map(instruction => ({instruction, mandatory: true}));
        instructions.push(...lines(data.get('preferences')).map(instruction => ({instruction, mandatory: false})));
        const sources = profile.mode === 'educational' ? [...form.querySelectorAll('.anime-evidence')].map(row => ({
            id: row.querySelector('[name=claim_id]').value, title: row.querySelector('[name=claim_title]').value,
            url: row.querySelector('[name=claim_url]').value, quotation: row.querySelector('[name=claim_quotation]').value,
            approved_wording: row.querySelector('[name=claim_wording]').value,
        })) : [];
        for (const name of ['claim_id', 'claim_title', 'claim_url', 'claim_quotation', 'claim_wording', 'preferences']) delete profile[name];
        return {...profile, cast: data.getAll('cast'), rules: instructions, evidence: sources,
            auto_export: data.has('auto_export'), beats: String(data.get('beats')).split(',').map(beat => beat.trim()),
            min_seconds: Number(profile.min_seconds), max_seconds: Number(profile.max_seconds),
            minimum_script_score: Number(profile.minimum_script_score),
            minimum_visual_score: Number(profile.minimum_visual_score),
            review_visuals: data.has('review_visuals'), verify_speech: data.has('verify_speech'),
            required_phrases: lines(data.get('required_phrases')), forbidden_phrases: lines(data.get('forbidden_phrases'))};
    }

    let detailRevision = 0;
    async function showEpisode() {
        const id = episodeId, ticket = ++detailRevision;
        if (!id || panel !== 'episodes' || !isActive()) return;
        try {
            const report = await api(route + '/episodes/' + encodeURIComponent(id));
            const node = app.querySelector('#anime-detail');
            if (node && isActive() && ticket === detailRevision) {
                const content = episodeDetail(report, canProduce);
                if (node.dataset.report !== content) {
                    const opened = [...node.querySelectorAll('details')].map(item => item.open);
                    node.innerHTML = content;
                    node.dataset.report = content;
                    node.querySelectorAll('details').forEach((item, index) => {
                        if (opened[index]) item.open = true;
                    });
                }
            }
        } catch (error) {
            if (isActive() && ticket === detailRevision) notify(error.message);
        }
    }

    function poll() {
        clearTimeout(timer);
        if (!isActive() || panel !== 'episodes' || !(catalog?.episodes.some(item => active.has(item.state)) ||
            catalog?.schedules?.some(item => !item.stopped && item.remaining))) return;
        timer = setTimeout(async () => {
            if (!isActive() || panel !== 'episodes') return;
            try {
                catalog = await api(route);
                const list = app.querySelector('#anime-queue');
                if (list) list.innerHTML = episodeList();
                await showEpisode();
            } catch {
                // The worker and the browser can reconnect independently.
            } finally {
                poll();
            }
        }, 3500);
    }

    async function load() {
        try {
            catalog = await api(route);
            loadError = '';
        } catch (error) {
            loadError = error.message;
        }
        if (!isActive()) return;
        renderApp();
        if (panel === 'cinematic') return cinema.load(canProduce);
        await showEpisode();
        poll();
    }

    function openPanel(name) {
        const form = app.querySelector('#anime-channel');
        if (form && canProduce && !form.elements.id.readOnly && !form.elements.id.disabled) profileDraft = readChannel(form);
        const queue = app.querySelector('#anime-episode');
        if (queue) queueDraft = Object.fromEntries(new FormData(queue));
        panel = name;
        renderApp();
        if (panel === 'cinematic') {
            void cinema.load(canProduce);
            return;
        }
        void showEpisode();
        poll();
    }

    app.addEventListener('change', event => {
        const field = event.target;
        if (!isActive() || !field.closest('.anime-workspace')) return;
        if (field.name === 'choose-character') {
            characterKey = field.value;
            renderApp();
        } else if (field.name === 'choose-channel') {
            channelKey = field.value;
            compiled = profileDraft = null;
            renderApp();
        } else if (field.name === 'mode') {
            const sources = field.form.querySelector('.anime-sources');
            sources.hidden = field.value !== 'educational';
            sources.querySelectorAll('input,textarea').forEach(input => { input.disabled = sources.hidden; });
        }
    });

    app.addEventListener('click', async event => {
        const button = event.target.closest('[data-anime]');
        if (!button || !isActive() || busy) return;
        const name = button.dataset.anime;
        if (['episodes', 'cinematic', 'channels', 'cast', 'schedules'].includes(name)) return openPanel(name);
        if (name === 'reload') return load();
        if (name === 'open') {
            episodeId = button.dataset.id;
            app.querySelector('#anime-queue').innerHTML = episodeList();
            return showEpisode();
        }
        if (name === 'add-source') return app.querySelector('#anime-sources').insertAdjacentHTML('beforeend', evidenceRow());
        if (name === 'remove-source') return button.closest('fieldset').remove();
        busy = button.disabled = true;
        try {
            if (name === 'compile') {
                const form = button.form;
                if (!form.reportValidity()) return;
                compiled = (await post('/channels/validate', readChannel(form))).requirements;
                app.querySelector('#anime-compiled').innerHTML = checks(compiled, []);
            } else if (name === 'retry' || name === 'cancel') {
                await post('/episodes/' + encodeURIComponent(button.dataset.id) + '/' + name);
                queueDraft = app.querySelector('#anime-episode') ? Object.fromEntries(new FormData(app.querySelector('#anime-episode'))) : null;
                await load();
            } else if (name === 'stop-schedule') {
                await post('/schedules/' + encodeURIComponent(button.dataset.id) + '/stop');
                await load();
            }
        } catch (error) {
            notify(error.message);
        } finally {
            busy = button.disabled = false;
        }
    });

    app.addEventListener('submit', async event => {
        const form = event.target;
        const formId = form.getAttribute('id');
        if (!isActive() || !['anime-character', 'anime-channel', 'anime-episode', 'anime-schedule'].includes(formId)) return;
        event.preventDefault();
        if (busy) return;
        busy = true;
        const submit = event.submitter;
        if (submit) submit.disabled = true;
        try {
            const values = Object.fromEntries(new FormData(form));
            if (formId === 'anime-character') {
                const version = exact(catalog.characters, characterKey)?.version || 0;
                characterKey = key(await post('/characters?base_version=' + version, values));
                notify('Character version saved');
            } else if (formId === 'anime-channel') {
                const version = exact(catalog.channels, channelKey)?.version || 0;
                channelKey = key(await post('/channels?base_version=' + version, readChannel(form)));
                compiled = profileDraft = null;
                notify('Channel version saved');
            } else if (formId === 'anime-schedule') {
                const channel = exact(catalog.channels, values.channel);
                await post('/schedules', {channel_id: channel.id, channel_version: channel.version,
                    brief: values.brief, interval_minutes: Number(values.interval_minutes), episode_limit: Number(values.episode_limit)});
                notify('Production schedule started');
            } else {
                const channel = exact(catalog.channels, values.channel);
                const body = {channel_id: channel.id, channel_version: channel.version, topic: values.topic,
                    brief: values.brief, count: Number(values.count)};
                const fingerprint = JSON.stringify(body);
                if (requestBody !== fingerprint) requestKey = crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
                requestBody = fingerprint;
                const batch = await post('/episodes', body, {'Idempotency-Key': requestKey});
                episodeId = batch[0].id;
                queueDraft = {channel: values.channel};
                requestKey = requestBody = null;
                notify(batch.length === 1 ? 'Episode queued' : `${batch.length} episodes queued`);
            }
            await load();
        } catch (error) {
            notify(error.message);
        } finally {
            busy = false;
            if (submit) submit.disabled = false;
        }
    });

    return {view, load};
}

