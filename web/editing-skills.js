import {gallery} from './gallery.js';

const base = '/api/ai-editor';
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);
const reference = item => `${item.ref.id}@${item.ref.version}`;
const option = (key, label) => `<option value="${escape(key)}">${escape(label)}</option>`;
const formNumber = value => Number(value || 0);

export function editingSkills({request, project, capabilities, refresh, livePreview, closePreview, commit}) {
    const root = document.getElementById('editing-skills-panel');
    if (!root) return null;
    root.innerHTML = `
        <p id="skills-workbench-status" class="edit-muted" role="status">Loading local skill versions…</p>
        <div class="edit-actions-row">
          <label>Renderer <select id="exec-skill-renderer" class="field"><option value="">All renderers</option><option value="hyperframes">HyperFrames</option><option value="ffmpeg">FFmpeg</option></select></label>
          <label>Compare with <select id="exec-skill-compare" class="field" aria-label="Compare with"></select></label>
        </div>
        <div id="exec-skill-gallery"></div>
        <div id="exec-skill-details" class="skill-columns skill-details"></div>
        <div class="skill-columns">
          <form id="exec-skill-run" class="edit-edit-form">
            <h3>Generate editable draft</h3>
            <label>Mode <select name="mode" class="field"><option value="assisted">Assisted</option><option value="manual">Manual</option><option value="autonomous">Autonomous</option></select></label>
            <label>Footage and narration <select name="assets" class="field" multiple size="3"></select></label>
            <label>Music <select name="music" class="field"></select></label>
            <label>Approved transcript <select name="transcript" class="field"><option value="">None</option></select></label>
            <label>Draft title <input name="title" class="field" maxlength="100"></label>
            <label>Editing brief <textarea name="brief" class="field" maxlength="1400"></textarea></label>
            <label>Script <textarea name="script" class="field" maxlength="1600"></textarea></label>
            <label>Approved components (JSON array) <textarea name="components" class="field" placeholder='[{"template":"bars","labels":["A"],"values":[12]}]'></textarea></label>
            <label id="exec-skill-cuts" hidden>Manual source cuts (JSON array) <textarea name="cuts" class="field" placeholder='[{"asset_id":"…","in_ms":0,"out_ms":3000}]'></textarea></label>
            <div class="edit-form-pair">
              <label>Target duration (seconds) <input type="number" min="2" max="45" value="6" name="duration" class="field" required></label>
              <label>Correction limit <input type="number" min="0" max="2" value="1" name="correction" class="field"></label>
            </div>
            <label>Channel ID for approved preferences <input name="channel" class="field" maxlength="64"></label>
            <div class="edit-actions-row">
              <label class="edit-check"><input name="proof" type="checkbox"> Verify an MP4 proof</label>
              <label class="edit-check"><input name="model" type="checkbox"> Use local planning model</label>
              <label class="edit-check"><input name="critic" type="checkbox"> Use local visual reviewer</label>
              <label class="edit-check"><input name="native" type="checkbox"> Generate native 3D turntable</label>
              <label class="edit-check"><input name="stabilize" type="checkbox"> Prepare an FPV stabilized copy</label>
            </div>
            <button class="btn edit-button" type="submit">Generate skill draft</button>
          </form>
          <section class="skill-result" aria-label="Skill draft">
            <div id="exec-skill-result"></div>
            <label>Decision note <textarea class="field" id="exec-skill-note" maxlength="360"></textarea></label>
            <div id="exec-skill-result-actions" class="edit-actions-row" hidden>
              <button type="button" class="btn edit-button" data-skill-control="preview">Preview editable draft</button>
              <button type="button" class="btn edit-button" data-skill-control="before">Show saved revision</button>
              <button type="button" class="btn edit-button" data-skill-control="accept">Apply skill draft</button>
              <button type="button" class="btn edit-button" data-skill-control="reject">Reject skill draft</button>
            </div>
          </section>
        </div>
        <details class="edit-module"><summary>Build or customize a skill</summary>
          <form id="exec-skill-builder" class="edit-edit-form">
            <label>Reference source <select name="asset" class="field"></select></label>
            <label class="edit-check"><input type="checkbox" name="authorized" required> I’m authorized to analyze this reference</label>
            <button class="btn edit-button" type="submit">Analyze reference traits</button>
          </form>
          <p class="edit-muted" id="exec-skill-builder-result"></p>
          <pre id="exec-skill-observations" hidden></pre>
          <label>Reviewable specification (JSON) <textarea id="exec-skill-spec" class="field" rows="10" spellcheck="false"></textarea></label>
          <div class="edit-actions-row">
            <button class="btn edit-button" type="button" data-skill-control="duplicate">Duplicate selected version</button>
            <button class="btn edit-button" type="button" data-skill-control="preview-spec" disabled>Preview reference specification</button>
            <button class="btn edit-button" type="button" data-skill-control="save-spec">Save reviewed version</button>
            <button class="btn edit-button" type="button" data-skill-control="import">Import JSON into quarantine</button>
          </div>
        </details>
        <details class="edit-module"><summary>Editorial memory</summary>
          <p class="edit-muted">Approve a preference to reuse it. Decision notes remain one-off feedback.</p>
          <div id="exec-skill-memory" class="skill-table"></div>
          <form id="exec-skill-preference" class="edit-edit-form">
            <label>Scope <select name="scope" class="field"><option value="project">Project</option><option value="one-off">One-off</option><option value="channel">Channel</option><option value="skill">Skill version</option><option value="global">Global</option></select></label>
            <label>Preference or correction <textarea name="text" class="field" maxlength="360" required></textarea></label>
            <label>Rule effect <select name="effect" class="field"><option value="">Guidance only</option><option value="shorter-shots">Shorter shots</option><option value="longer-shots">Longer shots</option><option value="restrained-motion">Restrained motion</option><option value="quiet-music">Quiet music</option></select></label>
            <button type="submit" class="btn edit-button" id="exec-preference-save">Propose preference</button>
          </form>
        </details>`;
    const q = selector => root.querySelector(selector);
    const form = q('#exec-skill-run');
    let entries = [], selected = '', pinned, tracked, builder, builderResult, draft, memory = [], editing, lastProject, jobs = [], busy = false;
    let listLoaded = false;
    const selectedEntry = () => entries.find(item => reference(item) === selected);
    const path = (suffix = '') => `${base}/projects/${encodeURIComponent(project().id)}${suffix}`;
    const status = text => { q('#skills-workbench-status').textContent = text; };
    const post = (endpoint, body) => request(endpoint, {method: 'POST', body});

    function detail(item, primary) {
        if (!item) return '';
        const data = item.manifest;
        const ref = escape(reference(item));
        if (!data) return `<div><strong>${ref}</strong><p>${escape(item.reason)}</p></div>`;
        const caps = capabilities();
        const missing = (data.dependencies || []).filter(name => caps?.core?.[name] === false ||
            (name === 'hyperframes' && caps?.optional?.hyperframes?.available === false));
        const optional = (data.optional_dependencies || []).filter(name =>
            (name === 'speech-model' && caps?.optional?.['faster-whisper']?.available === false &&
                caps?.optional?.['whisper.cpp']?.available === false) ||
            (name === 'visual-reviewer' && caps?.optional?.editor_critic?.configured === false));
        return `<div><h3>${escape(data.name)}</h3><p>${ref} · ${escape(item.state)} · ${escape(data.status)}</p>
          <p>${escape(data.description)}</p>
          <p class="edit-muted">${escape(data.renderers.join(', '))} · ${escape(data.complexity)} render load</p>
          <p class="edit-muted">Required for export · ${escape(data.dependencies.join(', '))}</p>
          ${data.optional_dependencies.length ? `<p class="edit-muted">Optional · ${escape(data.optional_dependencies.join(', '))}</p>` : ''}
          ${missing.length ? `<p class="skill-note">Proof rendering requires ${escape(missing.join(', '))}.</p>` : ''}
          ${optional.length ? `<p class="edit-muted">Optional unavailable tools: ${escape(optional.join(', '))}</p>` : ''}
          <p>${escape(data.limitations.join(' '))}</p>
          ${primary ? `<div class="edit-actions-row">
             <button type="button" class="btn edit-button" data-skill-control="pin">Pin this version</button>
             <button type="button" class="btn edit-button" data-skill-control="${item.state === 'enabled' ? 'disable' : item.state === 'quarantined' ? 'approve' : 'enable'}">${item.state === 'enabled' ? 'Disable' : item.state === 'quarantined' ? 'Approve imported version' : 'Enable'}</button>
             ${item.state !== 'quarantined' ? `<a class="btn edit-button" href="${base}/editing-skills/${encodeURIComponent(item.ref.id)}/${encodeURIComponent(item.ref.version)}/package" download="${ref}.json">Export package</a>` : ''}
           </div><p class="edit-muted">${pinned ? `Project pin · ${escape(reference(pinned))}` : 'The first run pins the selected version.'}</p>` : ''}
          <details><summary>Workflow and provenance</summary>
            <p>${escape([...data.instructions, data.pacing_rules, data.caption_rules, data.audio_rules].join(' '))}</p>
            <ul>${data.provenance.map(source => `<li>${escape(source.repository)} · ${escape(source.license)}${source.commit ? ` · ${escape(source.commit.slice(0, 12))}` : ''}</li>`).join('')}</ul>
          </details></div>`;
    }

    function renderDetails() {
        const compared = entries.find(item => reference(item) === q('#exec-skill-compare').value);
        q('#exec-skill-details').innerHTML = detail(selectedEntry(), true) + detail(compared, false);
    }

    function renderGallery() {
        const renderer = q('#exec-skill-renderer').value;
        const cards = entries.filter(item => !renderer || item.manifest?.renderers.includes(renderer)).map(item => {
            const data = item.manifest;
            return {id: reference(item), name: data?.name || item.ref.id, category: data?.category || 'quarantine',
                description: `${item.ref.version} · ${data ? `${data.complexity} render load · ${data.description}` : item.reason}`,
                status: `${item.state} · ${data?.status || 'unreviewed'} · ${data?.renderers.join(', ') || 'unavailable'}`,
                samples: data ? [{image: data.thumbnail.replace('/web/assets/', '/assets/'), video: data.motion_preview?.replace('/web/assets/', '/assets/'),
                    label: data.preview_label}] : []};
        });
        q('#exec-skill-gallery').innerHTML = gallery(cards, {name: 'exec-skill', value: selected,
            label: 'Executable skills', scope: 'exec-skills', favorite: true});
        const comparison = q('#exec-skill-compare');
        const prior = comparison.value;
        comparison.innerHTML = option('', 'Select another version') + cards.map(item => option(item.id, `${item.name} · ${item.id}`)).join('');
        if (cards.some(item => item.id === prior)) comparison.value = prior;
        renderDetails();
    }

    function fillOptions(element, html) {
        if (element.dataset.items === html) return;
        const prior = Array.from(element.selectedOptions, element => element.value);
        element.innerHTML = html;
        element.dataset.items = html;
        for (const item of element.options) item.selected = prior.includes(item.value);
        if (!element.multiple && element.selectedIndex < 0) element.selectedIndex = 0;
    }

    function updateSources() {
        const assets = project()?.assets || [];
        fillOptions(form.elements.assets, assets.map(item => option(item.id, `${item.name} · ${item.kind}`)).join(''));
        fillOptions(form.elements.music, option('', 'None') + assets.filter(a => a.kind === 'audio').map(a => option(a.id, a.name)).join(''));
        fillOptions(q('#exec-skill-builder').elements.asset, option('', 'Current project') +
            assets.filter(a => a.kind !== 'audio').map(a => option(a.id, a.name)).join(''));
        fillOptions(form.elements.transcript, option('', 'None') + jobs.filter(j => j.kind === 'transcribe' && j.state === 'completed')
            .map(j => option(j.id, assets.find(a => a.id === j.asset_id)?.name || j.id)).join(''));
    }

    async function guarded(action) {
        if (busy) return;
        busy = true;
        try { await action(); }
        catch (error) { status(error.message); }
        finally { busy = false; }
    }

    async function reloadLibrary(prefer) {
        entries = (await request(`${base}/editing-skills`)).skills;
        listLoaded = true;
        if (prefer) selected = prefer;
        if (!selected || !selectedEntry()) selected = reference(entries.find(item => item.ref.id === 'minimal-editorial') || entries[0]);
        renderGallery();
    }

    async function reloadMemory() {
        if (!project()) return;
        const result = await request(`${base}/editorial-memory?project_id=${encodeURIComponent(project().id)}&history=true`);
        memory = result.preferences;
        const latest = [...new Map([...memory].reverse().map(item => [item.id, item])).values()];
        q('#exec-skill-memory').innerHTML = latest.map(item => {
            const data = `data-id="${escape(item.id)}" data-version="${item.version}"`;
            return `<p><strong>${escape(item.scope)} · ${escape(item.state)} · v${item.version}</strong> ${escape(item.text)}</p>
            <div class="edit-actions-row">
                ${item.state === 'pending' ? `<button type="button" class="btn edit-button" data-memory="approve" ${data}>Approve</button>` : ''}
                ${item.state !== 'disabled' ? `<button type="button" class="btn edit-button" data-memory="disable" ${data}>Disable</button>` : ''}
                <button type="button" class="btn edit-button" data-memory="edit" ${data}>Edit</button>
                ${memory.filter(old => old.id === item.id && old.version !== item.version).slice(0, 3).map(old =>
                    `<button type="button" class="btn edit-button" data-memory="restore" ${data} data-restore="${old.version}">Restore v${old.version}</button>`).join('')}
            </div>`;
        }).join('') + result.one_off_feedback.map(item =>
            `<p class="edit-muted">${escape(item.action)} · Revision ${item.revision} · ${escape(item.note)}</p>`).join('');
    }

    async function reloadProject() {
        const pid = project()?.id;
        if (!pid || pid === lastProject) return;
        closePreview();
        lastProject = pid;
        tracked = null; builder = null; builderResult = null; draft = null; editing = null;
        q('#exec-skill-result').textContent = '';
        q('#exec-skill-result-actions').hidden = true;
        q('[data-skill-control=preview-spec]').disabled = true;
        const data = await request(path('/skill-pin'));
        if (project()?.id !== pid) return;
        pinned = data.pin;
        if (pinned) selected = reference(pinned);
        renderGallery();
        updateSources();
        await reloadMemory();
    }

    function extractParameters(specification) {
        const data = new FormData(form);
        const text = data.get('components').trim();
        return {
            expected_revision: project().revision, ...(specification ? {
                specification_job: specification, specification_override: JSON.parse(q('#exec-skill-spec').value),
            } : {ref: selectedEntry().ref}),
            mode: specification && data.get('mode') === 'autonomous' ? 'assisted' : data.get('mode'),
            brief: data.get('brief'), title: data.get('title'), script: data.get('script'),
            asset_ids: data.getAll('assets'), music_id: data.get('music') || null,
            channel: data.get('channel').trim() || null, components: text ? JSON.parse(text) : [],
            transcript_job: data.get('transcript') || null, target_ms: Math.round(formNumber(data.get('duration')) * 1000),
            correction_limit: formNumber(data.get('correction')), verify_output: data.has('proof') ||
                data.has('critic') || data.get('mode') === 'autonomous',
            use_model: data.has('model'), use_critic: data.has('critic'), native_turntable: data.has('native'),
            stabilize_video: data.has('stabilize'),
            manual_cuts: data.get('cuts').trim() && data.get('mode') === 'manual' ? JSON.parse(data.get('cuts')) : [],
        };
    }

    async function run(specification = null) {
        if (!project() || (!selectedEntry()?.manifest && !specification)) throw new Error('Select an editor project and skill version.');
        closePreview();
        const job = await post(path('/skill-runs'), extractParameters(specification));
        tracked = job.id; draft = null;
        q('#exec-skill-result').textContent = 'Skill draft queued.';
        q('#exec-skill-result-actions').hidden = true;
        status('The existing editor worker is preparing the draft.');
        refresh();
    }

    function resultDisplay() {
        const result = draft.result;
        const checks = result.technical;
        const editorial = result.editorial;
        q('#exec-skill-result').innerHTML = `
            <h3>${escape(result.skill.id)} · ${escape(result.skill.version)}</h3>
            <p>Technical ${escape(checks.state)} · output ${escape(checks.output)} · review ${escape(editorial.state)}</p>
            ${editorial.autonomous_hold && !draft.decision ? `<p>${escape(editorial.autonomous_hold)}</p>` : ''}
            ${draft.decision ? `<p>${escape(draft.decision.action)} · Revision ${draft.decision.revision}</p>` : ''}
            ${result.proof ? `<a class="btn edit-button" href="${path(`/skill-runs/${draft.id}/proof`)}" target="_blank" rel="noopener">Watch verification MP4</a>` : ''}
            <details><summary>Technical checks</summary><pre>${escape(JSON.stringify(checks.checks, null, 2))}</pre></details>
            <details><summary>Editorial assessment</summary><pre>${escape(JSON.stringify(editorial, null, 2))}</pre></details>
            <details><summary>Execution evidence</summary><pre>${escape(JSON.stringify(result.evidence, null, 2))}</pre></details>`;
        q('#exec-skill-result-actions').hidden = Boolean(draft.decision);
        q('[data-skill-control=accept]').disabled = checks.state !== 'passed';
    }

    root.addEventListener('change', event => {
        if (event.target.name === 'exec-skill') { selected = event.target.value; renderDetails(); }
        if (event.target.id === 'exec-skill-renderer') renderGallery();
        if (event.target.id === 'exec-skill-compare') renderDetails();
        if (event.target === form.elements.mode) {
            q('#exec-skill-cuts').hidden = event.target.value !== 'manual';
            if (event.target.value === 'autonomous') form.elements.proof.checked = true;
        }
    });
    for (const element of root.querySelectorAll('form')) element.addEventListener('submit', event => {
        event.preventDefault();
        event.stopPropagation();
    });
    form.addEventListener('submit', () => guarded(() => run()));
    q('#exec-skill-builder').addEventListener('submit', event => guarded(async () => {
        if (!selectedEntry()?.manifest) throw new Error('Select a reviewed base version.');
        const data = new FormData(event.target);
        const job = await post(path('/skill-builder'), {expected_revision: project().revision, ref: selectedEntry().ref,
            asset_id: data.get('asset') || null, authorized: data.has('authorized')});
        builder = job.id; builderResult = null;
        q('[data-skill-control=preview-spec]').disabled = true;
        q('#exec-skill-builder-result').textContent = 'Reference measurements queued.';
        refresh();
    }));
    q('#exec-skill-preference').addEventListener('submit', event => guarded(async () => {
        const fields = new FormData(event.target), scope = fields.get('scope');
        const preference = {scope, text: fields.get('text'), effect: scope === 'one-off' ? null : fields.get('effect') || null,
            project_id: ['project','one-off'].includes(scope) ? project().id : null,
            supporting_revision: ['project','one-off'].includes(scope) ? project().revision : null,
            skill: scope === 'skill' ? selectedEntry()?.ref : null, channel: scope === 'channel' ? form.elements.channel.value.trim() : null};
        await post(`${base}/editorial-memory${editing ? '/' + editing.id : ''}`,
            {action: 'propose', preference, expected_version: editing?.version ?? 0});
        editing = null;
        event.target.reset();
        q('#exec-preference-save').textContent = 'Propose preference';
        await reloadMemory();
    }));
    root.addEventListener('click', event => {
        const button = event.target.closest('[data-skill-control],[data-memory]');
        if (!button) return;
        guarded(async () => {
            const control = button.dataset.skillControl;
            const current = selectedEntry();
            if (button.dataset.memory) {
                const item = memory.find(item => item.id === button.dataset.id && item.version === Number(button.dataset.version));
                if (button.dataset.memory === 'edit') {
                    editing = item;
                    const target = q('#exec-skill-preference');
                    target.elements.scope.value = item.scope;
                    target.elements.text.value = item.text;
                    target.elements.effect.value = item.effect || '';
                    if (item.channel) form.elements.channel.value = item.channel;
                    q('#exec-preference-save').textContent = 'Propose edited preference';
                    target.elements.text.focus();
                    return;
                }
                await post(`${base}/editorial-memory/${item.id}`, {action: button.dataset.memory,
                    expected_version: item.version, restore_version: button.dataset.restore ? Number(button.dataset.restore) : null});
                await reloadMemory();
            } else if (control === 'pin') {
                pinned = await post(path('/skill-pin'), {expected_revision: project().revision, ref: current.ref});
                renderDetails();
                status('Skill version pinned to this project.');
            } else if (['enable','disable','approve'].includes(control)) {
                await post(`${base}/editing-skills/lifecycle`, {ref: current.ref, action: control});
                await reloadLibrary();
            } else if (control === 'duplicate') {
                const copy = structuredClone(current.manifest);
                copy.ref = {id: `${copy.ref.id.slice(0, 35)}-custom`, version: '1.0.0'};
                copy.name = `${copy.name} Custom`.slice(0, 72);
                q('#exec-skill-spec').value = JSON.stringify(copy, null, 2);
                q('#exec-skill-spec').focus();
            } else if (control === 'import') {
                const imported = await post(`${base}/editing-skills/import`, {package: q('#exec-skill-spec').value});
                await reloadLibrary(reference(imported));
                status('Imported version is in quarantine.');
            } else if (control === 'save-spec') {
                const saved = await post(`${base}/editing-skills/reviewed`, {manifest: JSON.parse(q('#exec-skill-spec').value), reviewed: true});
                await reloadLibrary(reference(saved));
                status('Reviewed version saved. Pin it when you are ready to use it.');
            } else if (control === 'preview-spec') {
                await run(builderResult.id);
            } else if (control === 'preview') {
                await livePreview(await request(path(`/skill-runs/${draft.id}/live`)));
                status('Showing the private skill draft in Live composition.');
            } else if (control === 'before') {
                closePreview();
                status('Showing the saved revision.');
            } else if (['accept','reject'].includes(control)) {
                const updated = await post(path(`/skill-runs/${draft.id}/decision`),
                    {expected_revision: project().revision, action: control, note: q('#exec-skill-note').value});
                closePreview();
                if (control === 'accept') commit(updated);
                draft = await request(path(`/skill-runs/${draft.id}`));
                resultDisplay();
                await reloadMemory();
            }
        });
    });

    return {
        async show() {
            try {
                if (!listLoaded) await reloadLibrary();
                await reloadProject();
                updateSources();
                status(project() ? 'Choose a skill and authorized project media.' : 'Open a project to run a skill.');
            } catch (error) { status(error.message); }
        },
        async refresh(items) {
            jobs = items;
            if (!project() || !listLoaded || !document.getElementById('editing-skills-workbench').open) return;
            try {
                await reloadProject();
                updateSources();
                if (!tracked) tracked = jobs.find(item => item.kind === 'skill_run')?.id;
                const job = jobs.find(item => item.id === tracked);
                if (job && job.state === 'completed' && draft?.id !== job.id) {
                    draft = await request(path(`/skill-runs/${job.id}`));
                    if (draft.decision?.action === 'accepted' && draft.decision.revision > project().revision)
                        commit(await request(path()), true);
                    resultDisplay();
                    status(draft.decision ? 'The draft has a recorded decision.' : 'Skill draft ready for review.');
                } else if (job && job.state !== 'completed') {
                    q('#exec-skill-result').textContent = job.error || `${job.state} · ${job.nodes?.at(-1)?.node || 'Editor worker'}`;
                }
                const referenceJob = jobs.find(item => item.id === builder);
                if (referenceJob && referenceJob.state === 'completed' && builderResult?.id !== referenceJob.id) {
                    builderResult = referenceJob;
                    q('#exec-skill-builder-result').textContent = 'Review the measured traits and edit this original specification before saving.';
                    q('#exec-skill-observations').textContent = JSON.stringify(referenceJob.result.observations, null, 2);
                    q('#exec-skill-observations').hidden = false;
                    q('#exec-skill-spec').value = JSON.stringify(referenceJob.result.manifest, null, 2);
                    q('[data-skill-control=preview-spec]').disabled = false;
                } else if (referenceJob && referenceJob.state !== 'completed') {
                    q('#exec-skill-builder-result').textContent = referenceJob.error || referenceJob.state;
                }
            } catch (error) { status(error.message); }
        },
    };
}
