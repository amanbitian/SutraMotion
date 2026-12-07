export function presenterEditor({app, api, esc, active, notify, renderApp, setProfiles}) {
    const base = '/api/presenter-studio';
    const blankScene = () => ({layout:'bubble', text:'', caption:''});
    const blankFilm = () => ({title:'', format:'youtube', brand_color:'#21162e', template:false, pronunciation:{}, scenes:[blankScene()]});
    let catalogue = {projects:[], assets:[], adapters:[]};
    let sources = {profiles:[], renders:[]};
    let trainingSamples = [];
    let film = blankFilm();
    let project = null;
    let jobs = [];
    let batch = '';
    let lexicon = '';
    let polling = false;
    let recorder = null;
    let dialogue = [];
    let speechTimer = null;
    const tabs = [
        {id:'editor', label:'Video Editor'},
        {id:'voice', label:'Voice Cloning'},
        {id:'avatar', label:'Avatar Creation'},
    ];
    let currentTab = 'editor';
    const references = {voice:'', presenter:''};

    const option = (value, name, selected) => `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(name)}</option>`;
    const choices = (rows, selected, placeholder) => option('', placeholder, selected)
        + rows.map(row => option(row.id, row.name, selected)).join('');
    const field = (label, name, html) => `<label>${label}<select class="field" name="${name}">${html}</select></label>`;

    function sceneView(scene, index) {
        const type = scene.recording ? 'recording' : scene.presenter ? 'presenter' : scene.photo ? 'photo' : 'render';
        return `<fieldset data-presenter-scene="${index}">
            <legend>Scene ${index + 1}</legend>
            <div class="form-row">
                ${field('Source', 'type', [...['render', 'presenter', 'photo'], ...(scene.recording ? ['recording'] : [])].map(value =>
                    option(value, {render:'Existing render', presenter:'Presenter take', photo:'Talking photo', recording:'Translated recording'}[value], type)).join(''))}
                ${field('Existing render', 'render', choices(sources.renders, scene.render, 'Choose a rendered video'))}
                ${field('Presenter take', 'presenter', choices(sources.profiles.filter(row => row.kind === 'presenter'), scene.presenter, 'Choose a take'))}
                ${field('Talking photo', 'photo', choices(catalogue.assets.filter(row => row.kind === 'image' && row.authorized_photo), scene.photo, 'Choose an authorized photo'))}
                ${field('Voice', 'voice', choices(sources.profiles.filter(row => row.kind === 'voice'), scene.voice, 'Stock narration'))}
                ${field('Trained adapter', 'adapter', choices(catalogue.adapters || [], scene.adapter, 'Profile default'))}
                ${field('Layout', 'layout', Object.entries({full:'Full screen',side:'Side by side',bubble:'Corner bubble',off:'Presenter off'})
                    .map(([value, label]) => option(value, label, scene.layout)).join(''))}
                ${field('Background', 'background', choices(catalogue.assets.filter(row => ['image','video'].includes(row.kind)), scene.background, 'Brand color'))}
                <label>Scene color <input class="field" name="color" value="${esc(scene.color || '')}" placeholder="#21162e"></label>
                <label>Remove solid backdrop <input class="field" name="key_color" value="${esc(scene.key_color || '')}" placeholder="#00ff00"></label>
            </div>
            ${scene.recording ? `<p class="subtle">Source ${scene.source_start.toFixed(1)}–${scene.source_end.toFixed(1)} s · ${esc(scene.language)}</p>` : ''}
            <label>Narration <textarea class="field" name="text" maxlength="1600">${esc(scene.text)}</textarea></label>
            <label>Caption <input class="field" name="caption" maxlength="240" value="${esc(scene.caption)}"></label>
            <div class="actions">
                <button class="btn" type="button" data-presenter-move="-1" ${index === 0 ? 'disabled' : ''}>Move up</button>
                <button class="btn" type="button" data-presenter-move="1" ${index === film.scenes.length - 1 ? 'disabled' : ''}>Move down</button>
                <button class="btn" type="button" data-presenter-remove ${film.scenes.length === 1 ? 'disabled' : ''}>Remove</button>
            </div></fieldset>`;
    }

    function results() {
        const visibleJobs = jobs.filter(job => currentTab === 'voice' ? job.training : !job.training);
        return visibleJobs.map(job => `<p>${esc(job.title)} · ${esc(job.state)} ${esc(job.error || '')}
            ${job.state === 'completed' && job.training ? `<a href="${base}/editor/training/${esc(job.job_id)}">Download voice adapter</a>` : ''}
            ${job.state === 'completed' && !job.training ? `<a href="${base}/compositions/${esc(job.job_id)}">Watch</a>
                <a download="presenter-video.mp4" href="${base}/compositions/${esc(job.job_id)}">Download MP4</a>` : ''}
            ${['failed','cancelled','interrupted'].includes(job.state) ? `<button type="button" class="btn" data-presenter-retry="${esc(job.job_id)}">Retry</button>` : ''}
            ${['queued','running'].includes(job.state) ? `<button type="button" class="btn" data-presenter-cancel="${esc(job.job_id)}">Cancel</button>` : ''}
            </p>`).join('');
    }

    function trainingView() {
        const sample = (group, index) => `<fieldset data-training-sample="${group}"><legend>${group === 'train' ? 'Training' : 'Validation'} sample ${index}</legend>
            ${field('Recording', 'asset', choices(trainingSamples, '', 'Choose a recording'))}
            <label>Transcript <textarea class="field" name="transcript" maxlength="6000" required></textarea></label>
            </fieldset>`;
        return `<details><summary>Train a voice adapter</summary>
            <form id="presenter-training">
                ${field('Voice profile', 'voice', choices(sources.profiles.filter(row => row.kind === 'voice'), '', 'Choose an authorized voice'))}
                <label>Iterations <input class="field" name="iterations" type="number" min="20" max="1000" value="100" required></label>
                ${sample('train', 1)}${sample('train', 2)}${sample('validation', 1)}
                <label><input name="authorized" type="checkbox" required> I have permission to train on all selected recordings.</label>
                <button class="btn">Queue training</button>
            </form>
        </details>`;
    }

    function profileView(kind) {
        const voice = kind === 'voice';
        const media = catalogue.assets.filter(row => voice ? row.kind === 'audio' : ['video','recording'].includes(row.kind));
        return `<div class="card-head"><h2>${voice ? 'Create a voice clone profile' : 'Create an avatar from a video'}</h2></div>
            <form id="presenter-profile">
                <input type="hidden" name="kind" value="${kind}">
                ${field('Revise local profile', 'profile', choices(sources.profiles.filter(row => row.local && row.kind === kind), '', 'Create new profile'))}
                <div class="form-row">
                    <label>Name <input name="name" class="field" maxlength="100" required></label>
                    ${field(voice ? 'Voice reference' : 'Presenter take', 'asset', choices(media, references[kind], 'Import or record media first'))}
                    <label>Trim start (s) <input name="start" type="number" class="field" min="0" max="119" step=".01" value="0" required></label>
                    <label>Trim end (s) <input name="end" type="number" class="field" min=".01" max="120" step=".01" value="5" required></label>
                </div>
                ${voice ? `<label>Delivery <input name="delivery" class="field" maxlength="250"></label>
                <label>Exact reference transcript <textarea name="transcript" class="field" maxlength="3500"></textarea></label>`
                : `<div class="form-row">
                    <label>Zoom <input name="zoom" type="number" class="field" min="1" max="2.5" step=".05" value="1"></label>
                    <label>Horizontal framing <input name="x" type="number" class="field" min="-100" max="100" value="0"></label>
                    <label>Vertical framing <input name="y" type="number" class="field" min="-100" max="100" value="0"></label>
                </div>`}
                <button class="btn primary">${voice ? 'Save voice profile' : 'Save avatar profile'}</button>
            </form>`;
    }

    function mediaView() {
        const mode = {
            editor:{types:[['image','Image or logo'], ['video','Background video'], ['recording','Recording to translate']], accept:'.png,.jpg,.jpeg,.webp,.mp4,.mov'},
            voice:{types:[['audio','Voice reference or recorded consent']], accept:'.wav,.mp3,.m4a,.webm,.flac,.ogg'},
            avatar:{types:[['video','Presenter take'], ['image','Talking photo'], ['audio','Recorded consent']], accept:'.mp4,.mov,.png,.jpg,.jpeg,.webp,.wav,.mp3,.m4a,.webm,.flac,.ogg'},
        }[currentTab];
        return `<form id="presenter-media" class="form-row">
            <label>Media <input class="field" name="file" type="file" accept="${mode.accept}" required></label>
            ${field('Use as', 'kind', mode.types.map(([value, name], index) => option(value, name, index === 0 ? value : '')).join(''))}
            ${currentTab !== 'voice' ? '<label>Permission statement for likeness use <input class="field" name="consent" maxlength="2000"></label>' : ''}
            <button class="btn">Import media</button>
            ${currentTab === 'voice' && window.MediaRecorder && navigator.mediaDevices?.getUserMedia
                ? '<button type="button" class="btn" data-presenter-record>Record voice reference</button>' : ''}
        </form>`;
    }

    function avatarPreview() {
        const takes = sources.profiles.filter(row => row.kind === 'presenter');
        const photos = catalogue.assets.filter(row => row.kind === 'image' && row.authorized_photo);
        return `<div class="card-head"><h2>Generate an avatar clip</h2></div>
            <form id="presenter-avatar-preview">
                <p class="subtle">Choose a saved avatar profile or import a photo with permission. Lip sync requires available GPU capacity.</p>
                ${field('Avatar profile', 'presenter', choices(takes, '', 'Choose a video-based avatar'))}
                ${field('Talking photo', 'photo', choices(photos, '', 'Choose an authorized photo'))}
                ${field('Narration voice', 'voice', choices(sources.profiles.filter(row => row.kind === 'voice'), '', 'Stock voice'))}
                <label>Narration <textarea class="field" name="text" maxlength="1600" required></textarea></label>
                <button class="btn primary">Queue avatar clip</button>
            </form>`;
    }

    function switcher() {
        return `<div class="presenter-tabs" role="tablist" aria-label="Presenter Studio">
            ${tabs.map(({id, label}) => `<button class="btn" type="button" id="presenter-tab-${id}" role="tab"
                data-presenter-tab="${id}" aria-controls="presenter-workspace" aria-selected="${currentTab === id}"
                tabindex="${currentTab === id ? 0 : -1}">${label}</button>`).join('')}
        </div>`;
    }

    function openTab(id, focus = false) {
        if (!tabs.some(tab => tab.id === id)) return;
        remember();
        if (recorder?.state === 'recording') recorder.stop();
        if (currentTab === 'avatar' && id !== 'avatar') window.speechSynthesis?.cancel();
        currentTab = id;
        renderApp();
        if (focus) app.querySelector(`#presenter-tab-${id}`)?.focus();
        if (id === 'avatar') displayDialogue();
    }

    function liveView() {
        const layers = ['hair_back', 'torso', 'head', 'eyes_open', 'brows_neutral', 'mouth_X', 'hair_front'];
        return `<details><summary>Interactive illustrated avatar</summary>
            <p class="subtle">Type a question. Dual GPU Studio writes the reply and your browser can read it using an installed voice.</p>
            <div class="presenter-live">
                <div class="presenter-live-rig" role="img" aria-label="Illustrated SutraMotion presenter">
                    ${layers.map(name => `<img alt="" ${name === 'mouth_X' ? 'data-live-mouth' : ''} src="${base}/editor/live-art/${name}.png">`).join('')}
                </div>
                <div>
                    <div data-avatar-dialogue aria-live="polite"></div>
                    <form id="presenter-live">
                        <label>Your question <input class="field" name="question" maxlength="800" required></label>
                        <div class="actions">
                            <button class="btn">Ask avatar</button>
                            <button class="btn" type="button" data-presenter-speak>Speak reply</button>
                            <button class="btn" type="button" data-presenter-quiet>Stop speaking</button>
                        </div>
                    </form>
                </div>
            </div>
        </details>`;
    }

    function displayDialogue() {
        const panel = app.querySelector('[data-avatar-dialogue]');
        if (!panel) return;
        panel.replaceChildren(...dialogue.slice(-4).map(turn => {
            const line = document.createElement('p');
            line.textContent = (turn.role === 'user' ? 'You: ' : 'Avatar: ') + turn.content;
            return line;
        }));
    }

    function speakReply() {
        const reply = dialogue.at(-1);
        if (!reply || reply.role !== 'assistant') throw new Error('Ask the avatar a question first');
        const synth = window.speechSynthesis;
        const voice = synth?.getVoices().find(item => item.localService && item.lang.toLowerCase().startsWith('en'));
        if (!voice) throw new Error('No installed English speech voice is available in this browser');
        synth.cancel();
        const message = new SpeechSynthesisUtterance(reply.content);
        message.voice = voice;
        let mouthIndex = 0;
        const animate = shape => {
            const mouth = app.querySelector('[data-live-mouth]');
            if (mouth) mouth.src = base + '/editor/live-art/mouth_' + shape + '.png';
        };
        const stop = () => { clearInterval(speechTimer); animate('X'); };
        message.onstart = () => {
            clearInterval(speechTimer);
            speechTimer = setInterval(() => {
                if (!active()) { synth.cancel(); stop(); return; }
                animate('AXBXCXD'[mouthIndex++ % 7]);
            }, 135);
        };
        message.onend = stop;
        message.onerror = stop;
        synth.speak(message);
    }

    function view(producer) {
        if (!producer) return '';
        if (currentTab !== 'editor') {
            const voice = currentTab === 'voice';
            return `<section class="card presenter-editor">
                <div class="card-head"><h2>${voice ? 'Add a voice reference' : 'Add an avatar reference'}</h2></div>
                ${mediaView()}
                ${profileView(voice ? 'voice' : 'presenter')}
                ${voice ? trainingView() : avatarPreview() + liveView()}
                <div id="presenter-film-results" aria-live="polite">${results()}</div>
            </section>`;
        }
        return `<section class="card presenter-editor">
            <div class="card-head"><h2>Presenter video editor</h2></div>
            <div class="form-row">
                ${field('Saved project or template', 'project', option('', 'New project', project?.id)
                    + catalogue.projects.map(row => option(row.id, `${row.title}${row.template ? ' (template)' : ''} · v${row.revision}`, project?.id)))}
                <button class="btn" type="button" data-presenter-copy>Use as template</button>
            </div>
            ${mediaView()}
            <form id="presenter-translate" class="form-row">
                ${field('Recording to translate', 'recording', choices(catalogue.assets.filter(row => row.kind === 'recording' && row.authorized_photo), '', 'Choose an authorized recording'))}
                ${field('Translate to', 'target', Object.entries({hi:'Hindi',en:'English',es:'Spanish',fr:'French',de:'German',it:'Italian',pt:'Portuguese'})
                    .map(([code, label]) => option(code, label, 'hi')).join(''))}
                <button class="btn">Draft translated scenes</button>
            </form>
            <details><summary>Draft a script with Dual GPU Studio</summary>
                <form id="presenter-script">
                    <label>Video brief <textarea class="field" name="brief" minlength="5" maxlength="4000" required></textarea></label>
                    <button class="btn">Draft scenes</button>
                </form>
            </details>
            <form id="presenter-film">
                <div class="form-row">
                    <label>Title <input class="field" name="title" required maxlength="100" value="${esc(film.title)}"></label>
                    ${field('Format', 'format', option('youtube','Landscape',film.format) + option('reel','Portrait',film.format))}
                    <label>Brand color <input name="brand_color" type="color" value="${esc(film.brand_color)}"></label>
                    ${field('Brand logo', 'brand_logo', choices(catalogue.assets.filter(row => row.kind === 'image'), film.brand_logo, 'No logo'))}
                    <label><input name="template" type="checkbox" ${film.template ? 'checked' : ''}> Save as template</label>
                </div>
                ${film.scenes.map(sceneView).join('')}
                <div class="actions">
                    <button type="button" class="btn" data-presenter-add ${film.scenes.length >= 24 ? 'disabled' : ''}>Add scene</button>
                    <button type="button" class="btn" data-presenter-preview>Preview first scene</button>
                    <button class="btn" value="save">Save project</button>
                    <button class="btn primary" value="render">Queue video</button>
                </div>
                <label>Pronunciation substitutions <textarea class="field" name="lexicon" placeholder="SutraMotion=sootra motion">${esc(lexicon)}</textarea></label>
                <label>Batch CSV <textarea class="field" name="csv" placeholder="name&#10;Asha" maxlength="500000">${esc(batch)}</textarea></label>
                <p class="subtle">Use {{column}} in narration, captions or the title to personalize each video.</p>
                <button class="btn" value="batch">Queue personalised batch</button>
            </form>
            <div id="presenter-film-results" aria-live="polite">${results()}</div>
        </section>`;
    }

    function remember() {
        const form = app.querySelector('#presenter-film');
        if (!form) return;
        const data = new FormData(form);
        batch = data.get('csv');
        lexicon = data.get('lexicon');
        film = {...film, title:data.get('title'), format:data.get('format'), brand_color:data.get('brand_color'),
            brand_logo:data.get('brand_logo') || null,
            template:data.has('template'), scenes:[...form.querySelectorAll('[data-presenter-scene]')].map((row, index) => {
                const fields = Object.fromEntries([...row.querySelectorAll('[name]')].map(input => [input.name, input.value]));
                const scene = {layout:fields.layout, text:fields.text, caption:fields.caption};
                if (fields.type === 'recording') {
                    const {recording, source_start, source_end, language} = film.scenes[index];
                    Object.assign(scene, {recording, source_start, source_end, language});
                }
                for (const key of [fields.type, 'background', 'color', 'key_color']) {
                    if (fields[key]) scene[key] = fields[key];
                }
                if (fields.type !== 'render' && fields.voice) {
                    scene.voice = fields.voice;
                    if (fields.adapter) scene.adapter = fields.adapter;
                }
                return scene;
            })};
    }

    function loadProject(id) {
        const row = catalogue.projects.find(item => item.id === id);
        if (row) {
            const {id, revision, ...document} = row;
            project = {id, revision};
            film = structuredClone(document);
        } else {
            project = null;
            film = blankFilm();
        }
        lexicon = Object.entries(film.pronunciation).map(([word, spoken]) => word + '=' + spoken).join('\n');
        batch = '';
        renderApp();
    }

    async function refresh(profiles, renders) {
        sources = {profiles, renders};
        catalogue = await api(base + '/editor');
        jobs = catalogue.jobs;
        try { trainingSamples = (await api(base + '/editor/training-samples')).samples; }
        catch { trainingSamples = []; }
    }

    function loadScript(title, script) {
        remember();
        const paragraphs = script.trim().split(/\n\s*\n/);
        const scenes = paragraphs.flatMap(paragraph => paragraph.match(/[\s\S]{1,1550}(?:\s|$)|[\s\S]{1,1550}/g) || []);
        if (scenes.length > 24) throw new Error('Shorten the draft to fit 24 scenes');
        film = {...blankFilm(), title, scenes:scenes.map(text => ({...blankScene(), text:text.trim()}))};
        project = null;
        batch = '';
        lexicon = '';
        currentTab = 'editor';
        renderApp();
        app.querySelector('#presenter-film')?.scrollIntoView({block:'center', behavior:'smooth'});
    }

    function updateResults() {
        const panel = app.querySelector('#presenter-film-results');
        if (panel) panel.innerHTML = results();
    }

    async function queueVideo(document, csv) {
        const response = await api(base + '/editor/renders', {method:'POST', body:{film:document, csv}});
        jobs = [...response.jobs, ...jobs].slice(0, 100);
        updateResults();
        notify(response.jobs.length === 1 ? 'Video queued' : `${response.jobs.length} videos queued`);
    }

    app.addEventListener('change', event => {
        if (event.target.closest('.presenter-editor') && event.target.name === 'project') loadProject(event.target.value);
        if (event.target.closest('#presenter-profile') && event.target.name === 'profile') {
            const form = event.target.form;
            const row = sources.profiles.find(item => item.id === event.target.value);
            if (!row) return;
            for (const [name, value] of Object.entries({...row.settings, asset:row.asset, name:row.name, kind:row.kind})) {
                if (form.elements[name]) form.elements[name].value = value;
            }
        }
    });
    app.addEventListener('input', event => {
        if (event.target.closest('#presenter-film')) remember();
    });

    app.addEventListener('click', async event => {
        const tab = event.target.closest('[data-presenter-tab]');
        if (tab) { openTab(tab.dataset.presenterTab, true); return; }
        const button = event.target.closest('.presenter-editor button');
        if (!button) return;
        const {dataset} = button;
        try {
            if ('presenterRecord' in dataset) {
                if (recorder && recorder.state === 'recording') {
                    recorder.stop();
                    return;
                }
                const mime = ['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus']
                    .find(type => MediaRecorder.isTypeSupported(type));
                if (!mime) throw new Error('This browser has no supported recording format');
                const stream = await navigator.mediaDevices.getUserMedia({audio:true});
                const chunks = [];
                const recording = new MediaRecorder(stream, {mimeType:mime});
                recorder = recording;
                recording.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
                recording.onstop = () => {
                    stream.getTracks().forEach(track => track.stop());
                    recorder = null;
                    const extension = mime.includes('mp4') ? 'm4a' : mime.includes('ogg') ? 'ogg' : 'webm';
                    const mediaForm = app.querySelector('#presenter-media');
                    const input = new DataTransfer();
                    input.items.add(new File(chunks, 'Voice reference.' + extension, {type:mime}));
                    if (mediaForm && currentTab === 'voice' && active() && input.files[0]?.size) {
                        mediaForm.elements.file.files = input.files;
                        mediaForm.elements.kind.value = 'audio';
                        button.textContent = 'Record voice reference';
                        notify('Recording ready. Select Import media to save it.');
                    }
                };
                recording.start();
                button.textContent = 'Stop recording';
                setTimeout(() => { if (recording.state === 'recording') recording.stop(); }, 120000);
                return;
            }
            if ('presenterSpeak' in dataset) { speakReply(); return; }
            if ('presenterQuiet' in dataset) { window.speechSynthesis?.cancel(); return; }
            if ('presenterRetry' in dataset || 'presenterCancel' in dataset) {
                const id = dataset.presenterRetry || dataset.presenterCancel;
                const job = jobs.find(item => item.job_id === id);
                const action = dataset.presenterRetry ? 'retry' : 'cancel';
                const result = await api('/api/jobs/' + encodeURIComponent(id) + '/' + action, {method:'POST'});
                Object.assign(job, result, {error:null});
                updateResults();
                return;
            }
            if (button.type !== 'button') return;
            remember();
            if ('presenterPreview' in dataset) {
                await queueVideo({...film, title:film.title || 'Scene preview', scenes:film.scenes.slice(0, 1)});
                return;
            }
            if ('presenterCopy' in dataset) {
                project = null;
                film.template = false;
                film.title += ' copy';
            }
            if ('presenterAdd' in dataset) film.scenes.push(blankScene());
            const row = button.closest('[data-presenter-scene]');
            if (row) {
                const index = Number(row.dataset.presenterScene);
                if ('presenterRemove' in dataset) film.scenes.splice(index, 1);
                if ('presenterMove' in dataset) {
                    const next = index + Number(dataset.presenterMove);
                    [film.scenes[index], film.scenes[next]] = [film.scenes[next], film.scenes[index]];
                }
            }
            renderApp();
        } catch (error) { notify(error.message); }
    });

    app.addEventListener('keydown', event => {
        const tab = event.target.closest('[data-presenter-tab]');
        if (!tab || !['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault();
        const index = tabs.findIndex(item => item.id === tab.dataset.presenterTab);
        const next = {Home:0, End:tabs.length - 1, ArrowLeft:(index + tabs.length - 1) % tabs.length,
            ArrowRight:(index + 1) % tabs.length}[event.key];
        openTab(tabs[next].id, true);
    });

    app.addEventListener('submit', async event => {
        const form = event.target;
        if (!['presenter-film','presenter-media','presenter-translate','presenter-training','presenter-profile',
            'presenter-script','presenter-live','presenter-avatar-preview'].includes(form.id)) return;
        event.preventDefault();
        const button = event.submitter;
        if (button) button.disabled = true;
        remember();
        try {
            if (form.id === 'presenter-avatar-preview') {
                const {presenter, photo, voice, text} = Object.fromEntries(new FormData(form));
                if (Boolean(presenter) === Boolean(photo)) throw new Error('Choose one avatar profile or one talking photo');
                await queueVideo({title:'Avatar preview', scenes:[{presenter:presenter || null, photo:photo || null,
                    voice:voice || null, text, layout:'full'}]});
            } else if (form.id === 'presenter-live') {
                const question = new FormData(form).get('question').trim();
                if (!question) throw new Error('Enter a question first');
                const turns = [...dialogue.slice(-8), {role:'user', content:question}];
                const result = await api(base + '/editor/live-reply', {method:'POST', body:{turns}});
                dialogue = [...turns, {role:'assistant', content:result.reply}];
                displayDialogue();
                form.reset();
                try { speakReply(); } catch { notify('Reply ready'); }
            } else if (form.id === 'presenter-script') {
                const data = Object.fromEntries(new FormData(form));
                const result = await api(base + '/editor/script', {method:'POST', body:data});
                loadScript(result.title, result.script);
                notify('Script drafted. Review scenes and assign presenters before rendering.');
            } else if (form.id === 'presenter-profile') {
                const data = Object.fromEntries(new FormData(form));
                const previous = sources.profiles.find(row => row.id === data.profile);
                const {profile, ...body} = data;
                if (!body.asset) throw new Error('Choose an imported reference before saving');
                for (const key of ['start','end','x','y','zoom']) {
                    if (key in body) body[key] = Number(body[key]);
                }
                if (previous) Object.assign(body, {id:previous.id, revision:previous.version});
                await api(base + '/editor/profiles', {method:'POST', body});
                sources.profiles = (await api(base + '/profiles')).profiles;
                setProfiles(sources.profiles);
                renderApp();
                notify('Profile saved. Record consent for this version before using it.');
            } else if (form.id === 'presenter-training') {
                const data = new FormData(form);
                const body = {voice:data.get('voice'), iterations:Number(data.get('iterations')),
                    authorized:data.has('authorized'), train:[], validation:[]};
                for (const row of form.querySelectorAll('[data-training-sample]')) {
                    body[row.dataset.trainingSample].push({asset:row.querySelector('[name=asset]').value,
                        text:row.querySelector('[name=transcript]').value});
                }
                const job = await api(base + '/editor/training', {method:'POST', body});
                jobs.unshift({...job, training:true});
                updateResults();
                notify('Voice training queued');
            } else if (form.id === 'presenter-translate') {
                const body = Object.fromEntries(new FormData(form));
                if (!body.recording) throw new Error('Choose an authorized recording');
                const result = await api(base + '/editor/translation', {method:'POST', body});
                const asset = catalogue.assets.find(item => item.id === body.recording);
                film = {...blankFilm(), title:`Translation · ${asset.name}`.slice(0, 100), scenes:result.scenes};
                project = null;
                batch = '';
                lexicon = '';
                renderApp();
                notify('Review the timing and translated narration before rendering');
            } else if (form.id === 'presenter-media') {
                const data = new FormData(form);
                const file = data.get('file');
                if (!file.size || file.size > 36 * 1024 * 1024) throw new Error('Choose a file up to 36 MB');
                const encoded = await new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(String(reader.result).split(',')[1]);
                    reader.onerror = () => reject(new Error('Could not read the file'));
                    reader.readAsDataURL(file);
                });
                const item = await api(base + '/editor/media', {method:'POST',
                    body:{name:file.name, data:encoded, kind:data.get('kind'), consent:data.get('consent') || ''}});
                catalogue.assets.unshift(item);
                if (item.kind === 'audio' && currentTab === 'voice') references.voice = item.id;
                if (item.kind === 'video' && currentTab === 'avatar') references.presenter = item.id;
                if (['audio','recording'].includes(item.kind)) trainingSamples.unshift(item);
                renderApp();
                notify('Media imported');
            } else {
                const pronunciation = {};
                for (const line of lexicon.split('\n').filter(line => line.trim())) {
                    const equal = line.indexOf('=');
                    if (equal < 1 || !line.slice(equal + 1).trim()) throw new Error('Write each pronunciation as word=spoken form');
                    Object.defineProperty(pronunciation, line.slice(0, equal).trim(), {value:line.slice(equal + 1).trim(), enumerable:true, configurable:true});
                }
                film.pronunciation = pronunciation;
                if (button?.value === 'save') {
                    const saved = await api(base + '/editor/projects', {method:'POST', body:{film, ...project}});
                    catalogue.projects = [saved, ...catalogue.projects.filter(row => row.id !== saved.id)];
                    loadProject(saved.id);
                    notify('Project saved');
                } else {
                    if (button?.value === 'batch' && !batch.trim()) throw new Error('Paste the CSV rows first');
                    await queueVideo(film, button?.value === 'batch' ? batch : null);
                }
            }
        } catch (error) { notify(error.message); }
        finally { if (button) button.disabled = false; }
    });

    setInterval(async () => {
        if (!active() || polling) return;
        const running = jobs.filter(job => ['queued','running'].includes(job.state));
        if (!running.length) return;
        polling = true;
        try {
            let adapterReady = false;
            for (const job of running.slice(0, 5)) {
                const status = await api('/api/jobs/' + encodeURIComponent(job.job_id));
                Object.assign(job, {state:status.state, error:status.error});
                if (job.training && job.state === 'completed') adapterReady = true;
            }
            if (adapterReady && active()) {
                catalogue = await api(base + '/editor');
                renderApp();
            }
            updateResults();
        } catch (error) { console.error(error); }
        finally { polling = false; }
    }, 2500);

    return {view, refresh, loadScript, switcher, section: () => currentTab,
        audioChoices: () => choices(catalogue.assets.filter(row => row.kind === 'audio'), '', 'No audio attached')};
}
