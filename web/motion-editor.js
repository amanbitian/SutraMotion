import {MotionEvaluator} from './motion-evaluator.js';

const id = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2, '0')).join('');
const clamp = (x, min, max) => Math.min(max, Math.max(min, x));
const eases = ['linear', 'hold', 'ease-in', 'ease-out', 'ease-in-out', 'bezier', 'spring'];
const transitions = ['cut', 'dissolve', 'fade', 'slide', 'wipe', 'zoom', 'blur', 'push', 'mask-reveal', 'geometric'];
const geometry = ['x', 'y', 'scale', 'rotation', 'opacity', 'anchor_x', 'anchor_y', 'crop', 'mask'];
const defaults = {x: 0, y: 0, scale: 1, rotation: 0, opacity: 1, color: '#ef9660', anchor_x: .5, anchor_y: .5,
    crop: [0, 0, 0, 0], mask: 1, gain: 1, progress: 0};
const scopes = (ids, global = false) => global ? {kind: 'project'} : {kind: 'selection', ids};

function options(select, entries, name) {
    const before = select.value;
    const key = JSON.stringify(entries);
    if (select.dataset.options !== key) {
        select.replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
        select.dataset.options = key;
    }
    const next = name || before;
    if (entries.some(([value]) => value === next)) select.value = next;
}

export function motionEditor({request, snapshot, project, getTime, seek, preview, selection, active, open}) {
    const panel = document.getElementById('motion-inspector'), lane = document.getElementById('motion-lane');
    const review = document.getElementById('object-review');
    const mounted = review.parentNode === panel;
    if (mounted) review.remove();
    panel.innerHTML = `
      <p id="motion-status" role="status" class="edit-muted">Open Live composition to edit animation.</p>
      <div id="motion-controls" hidden>
        <form id="motion-key" class="edit-edit-form">
          <label>Layer <select class="field" name="target"></select></label>
          <label>Property <select class="field" name="property"></select></label>
          <div class="edit-form-pair">
            <label>Time (ms) <input type="number" class="field" name="time" min="0" step="1" required></label>
            <label>Value <input class="field" name="value" required></label>
          </div>
          <label>Interpolation <select class="field" name="ease" aria-label="Interpolation"></select></label>
          <canvas id="motion-curve" width="320" height="100" aria-label="Interpolation curve" role="img"></canvas>
          <div id="motion-curve-fields" class="edit-form-pair" hidden>
            ${['x1', 'y1', 'x2', 'y2'].map((key, index) =>
                `<label>${key} <input type="number" class="field" name="${key}" min="0" max="1" step=".01" value="${[.42, 0, .58, 1][index]}"></label>`).join('')}
          </div>
          <div class="edit-actions-row">
            <button type="submit" class="btn edit-button" id="motion-add">Add keyframe</button>
            <button type="button" class="btn edit-button" id="motion-delete">Remove keyframe</button>
            <button type="button" class="btn edit-button" id="motion-copy">Copy</button>
            <button type="button" class="btn edit-button" id="motion-paste" disabled>Paste at playhead</button>
          </div>
          <div class="edit-form-pair">
            <label>Track duration (ms) <input type="number" class="field" name="duration" min="1" step="1"></label>
            <button type="button" class="btn edit-button" id="motion-duration">Retime keys</button>
          </div>
        </form>
        <details class="edit-module"><summary>Animation presets</summary>
          <form id="motion-preset" class="edit-edit-form">
            <label>Preset <select class="field" name="preset"><option value="rise">Rise</option><option value="drift">Drift</option><option value="pop">Spring pop</option><option value="draw">Draw component</option><option value="camera-push">Camera push</option></select></label>
            <label>Duration (ms) <input type="number" class="field" name="duration" min="1" value="600" step="1" required></label>
            <label class="edit-check"><input type="checkbox" name="group">Use Objects multi-selection</label>
            <button type="submit" class="btn edit-button">Preview preset</button>
          </form>
        </details>
        <details class="edit-module"><summary>Motion components</summary>
          <form id="motion-component" class="edit-edit-form">
            <label>Template <select class="field" name="component"></select></label>
            <img id="motion-component-image" alt="" loading="lazy" hidden>
            <p id="motion-component-detail" class="edit-muted"></p>
            <label>Approved inputs (JSON) <textarea class="field" name="parameters" rows="4"></textarea></label>
            <label>Duration (ms) <input type="number" class="field" name="duration" min="1" value="1200" required></label>
            <label class="edit-check"><input type="checkbox" name="update">Update selected component</label>
            <div class="edit-actions-row">
              <button type="button" class="btn edit-button" id="motion-example">Load synthetic example</button>
              <button type="submit" class="btn edit-button" id="motion-insert">Preview component</button>
            </div>
          </form>
        </details>
        <details class="edit-module"><summary>Transitions</summary>
          <form id="motion-transition" class="edit-edit-form">
            <label>Outgoing clip <select class="field" name="outgoing"></select></label>
            <label>Incoming clip <select class="field" name="incoming"></select></label>
            <label>Transition <select class="field" name="kind"></select></label>
            <label>Direction <select class="field" name="direction"><option>left</option><option>right</option><option>up</option><option>down</option></select></label>
              <label>Beat anchor <select class="field" name="cue"></select></label>
            <button type="submit" class="btn edit-button">Preview transition</button>
            <div id="motion-transitions"></div>
          </form>
        </details>
        <details class="edit-module"><summary>Effects, cues and ducking</summary>
          <form id="motion-extra" class="edit-edit-form">
              <label>Operation <select class="field" name="op"><option value="set_motion_effect">Layer effect</option><option value="set_animation_cue">Animation cue</option><option value="set_ducking">Ducking range</option><option value="synchronize_to_word">Sync key to word</option><option value="synchronize_to_beat">Sync key to beat</option><option value="synchronize_to_event">Sync key to event</option><option value="register_intermediate">Register intermediate</option></select></label>
            <label>Parameters (JSON) <textarea name="value" class="field" rows="4" required></textarea></label>
            <button type="submit" class="btn edit-button">Preview motion edit</button>
          </form>
        </details>
      </div>`;
    if (mounted) panel.prepend(review);
    const q = selector => panel.querySelector(selector);
    const form = q('#motion-key'), component = q('#motion-component'), transition = q('#motion-transition');
    const canvas = q('#motion-curve'), context = canvas.getContext('2d');
    const fields = form.elements, curveNames = ['x1', 'y1', 'x2', 'y2'];
    let registry, pendingRegistry, selectedTime = null, copied, dragCurve, revision, markerKey;

    const doc = () => snapshot()?.document;
    const motion = () => doc()?.motion || {};
    const target = () => fields.target.value;
    const prop = () => fields.property.value;
    const layers = () => snapshot()?.layers || [];
    const track = () => motion().tracks?.find(item => item.target === target() && item.property === prop());
    const message = text => { q('#motion-status').textContent = text; };
    const kind = type => layers().find(layer => layer.id === type)?.kind;
    const media = () => project()?.timeline.tracks.filter(item => item.kind === 'video').flatMap(item => item.clips) || [];

    function properties(layer) {
        if (target() === '__camera') return ['x', 'y', 'scale', 'rotation'];
        if (target() === '__background') return ['color'];
        if (layer?.kind === 'audio') return ['gain'];
        return [...geometry, ...(['caption', 'text', 'shape', 'svg', 'component'].includes(layer?.kind) ? ['color'] : []),
            ...(layer?.kind === 'component' ? ['progress'] : []), ...(layer?.audio_stream !== null && layer?.asset_id ? ['gain'] : [])];
    }

    function interpolation() {
        return {ease: fields.ease.value, ...(fields.ease.value === 'bezier'
            ? {bezier: curveNames.map(name => Number(fields[name].value))} : {})};
    }

    function curve() {
        const u = interpolation(), {width, height} = canvas;
        q('#motion-curve-fields').hidden = u.ease !== 'bezier';
        context.clearRect(0, 0, width, height);
        context.strokeStyle = '#685a76';
        context.strokeRect(8, 8, width - 16, height - 16);
        const point = (x, y) => [8 + x * (width - 16), height - 8 - y * (height - 16)];
        context.beginPath();
        for (let n = 0; n <= 80; n++) {
            context[n ? 'lineTo' : 'moveTo'](...point(n / 80, MotionEvaluator.ease(u, n / 80)));
        }
        context.strokeStyle = '#ffb46d';
        context.stroke();
        if (u.bezier) for (let i = 0; i < 4; i += 2) {
            context.beginPath();
            context.arc(...point(u.bezier[i], u.bezier[i + 1]), 5, 0, Math.PI * 2);
            context.fillStyle = '#ffb46d';
            context.fill();
        }
    }

    function loadKey(time = Math.round(getTime()), key = null) {
        selectedTime = key?.time_ms ?? null;
        const keys = track()?.keys;
        const value = key?.value ?? (keys?.length ? MotionEvaluator.sample(keys, time) : defaults[prop()]);
        fields.time.value = time;
        fields.value.value = Array.isArray(value) ? JSON.stringify(value) : (value ?? '');
        fields.ease.value = key?.ease || 'linear';
        if (key?.bezier) curveNames.forEach((name, i) => { fields[name].value = key.bezier[i]; });
        fields.duration.value = keys?.length > 1 ? keys.at(-1).time_ms - keys[0].time_ms : '';
        q('#motion-add').textContent = key ? 'Update keyframe' : 'Add keyframe';
        q('#motion-delete').disabled = !key;
        curve();
    }

    function value() {
        if (prop() === 'color') return fields.value.value.trim();
        if (prop() === 'crop') return JSON.parse(fields.value.value);
        if (!fields.value.value.trim() || !Number.isFinite(Number(fields.value.value))) throw new Error('Enter a finite numeric value.');
        return Number(fields.value.value);
    }
    const submit = (operation, key = target(), global = false) => preview(
        [{...operation, ...(key ? {id: key} : {})}], scopes(key ? [key] : [], global || key.startsWith('__')));

    async function guarded(work) {
        try {
            await work();
            message('Review the motion draft above the inspector.');
        } catch (error) { message(error.message); }
    }

    function submitKey(time, key = null) {
        const frame = key ? {...key, time_ms: time} : {time_ms: time, value: value(), ...interpolation()};
        return submit({op: selectedTime === null ? 'add_keyframe' : 'update_keyframe',
            value: {property: prop(), time_ms: selectedTime ?? time, key: frame}});
    }

    function markerLane() {
        const state = doc();
        lane.hidden = !state || (!active() && !state.motion);
        document.getElementById('motion-lane-label').hidden = lane.hidden;
        if (lane.hidden) return;
        const keys = track()?.keys || [];
        const markers = motion().cues || [];
        const duration = Number(document.getElementById('scrubber').max) || state.duration_ms || 1;
        const key = JSON.stringify([state.revision, state.draft, duration, target(), prop(), keys, markers, selectedTime]);
        if (markerKey === key) return;
        markerKey = key;
        lane.replaceChildren();
        const scale = document.createElement('div');
        scale.className = 'edit-motion-scale';
        function marker(time, label, type, callback, pressed = false) {
            const button = document.createElement('button');
            button.type = 'button';
            button.style.left = `${clamp(time / duration * 100, 0, 100)}%`;
            button.className = `edit-motion-marker ${type}`;
            button.title = label;
            button.setAttribute('aria-label', label);
            button.setAttribute('aria-pressed', String(pressed));
            button.addEventListener('click', callback);
            scale.append(button);
            return button;
        }
        for (const entry of keys) {
            const button = marker(entry.time_ms, `${prop()} keyframe at ${entry.time_ms} ms`, 'key', () => {
                open();
                seek(entry.time_ms);
                loadKey(entry.time_ms, entry);
                markerLane();
            }, entry.time_ms === selectedTime);
            let initial;
            button.addEventListener('pointerdown', event => {
                initial = event.clientX;
                button.setPointerCapture(event.pointerId);
            });
            button.addEventListener('pointerup', event => {
                if (initial === undefined || Math.abs(event.clientX - initial) < 5) return;
                const rect = scale.getBoundingClientRect();
                const next = Math.round(clamp((event.clientX - rect.left) / rect.width, 0, 1) * duration);
                selectedTime = entry.time_ms;
                guarded(() => submitKey(next, entry));
            });
        }
        for (const cue of markers) marker(cue.time_ms,
            `${cue.provenance} ${cue.kind} · ${cue.label} · ${cue.time_ms} ms`, 'cue', () => seek(cue.time_ms));
        if (!keys.length && !markers.length) {
            const empty = document.createElement('span');
            empty.textContent = 'Motion keyframes and cues';
            scale.append(empty);
        }
        lane.append(scale);
    }

    function componentParams() {
        const item = registry?.find(entry => entry.id === component.elements.component.value);
        const image = q('#motion-component-image');
        image.hidden = !item?.preview;
        if (item?.preview) image.src = item.preview;
        else image.removeAttribute('src');
        q('#motion-component-detail').textContent = item?.renderer === 'layout'
            ? 'Select the picture layers in Objects, then preview the layout.'
            : item?.detail || 'Supply your approved text, numbers or diagram labels.';
        q('#motion-insert').disabled = !item?.editable;
        q('#motion-insert').textContent = item?.renderer === 'layout' ? 'Preview layout' : 'Preview component';
        q('#motion-example').disabled = !item?.example;
        const existing = layers().find(layer => layer.id === target())?.layer?.component;
        component.elements.parameters.value = JSON.stringify(existing?.template === item?.id ? existing :
            {template: item?.id, version: item?.version}, null, 2);
    }

    function extraParams() {
        const form = q('#motion-extra'), at = Math.round(getTime());
        const values = {
            set_motion_effect: {mask: 'rounded', radius: .08, blend: 'normal', shadow: true, brightness: 1, saturation: 1,
                parallax: 0, motion_blur: 0},
            set_animation_cue: {id: id(), kind: 'event', label: '', time_ms: at, provenance: 'approved'},
            set_ducking: {target: target(), start_ms: at, end_ms: at + 400, gain: .35, ramp_ms: 120},
            register_intermediate: {renderer: 'threejs', sha256: project()?.assets.find(
                item => item.id === layers().find(layer => layer.id === target())?.asset_id)?.sha256 || ''},
        };
        form.elements.value.value = JSON.stringify(values[form.elements.op.value] ||
            {cue_id: '', property: prop(), key: {time_ms: at, value: defaults[prop()], ease: 'ease-out'}}, null, 2);
    }

    function sync() {
        const state = doc(), controls = q('#motion-controls');
        controls.hidden = !state;
        if (!state) {
            message('Open Live composition to edit animation.');
            markerLane();
            return;
        }
        const changed = revision !== `${state.project_id}:${state.revision}`;
        if (changed) {
            revision = `${state.project_id}:${state.revision}`;
            message('Set keys on the live composition clock.');
        }
        const candidates = layers().map(item => [item.id, item.intermediate
            ? `${item.id} · ${item.intermediate.renderer} intermediate`
            : item.layer?.text || item.text || `${item.id} · ${item.kind}`]);
        const targetBefore = target();
        options(fields.target, [...candidates, ['__camera', 'Composition camera'], ['__background', 'Background']], changed ? selection()[0] : null);
        const propBefore = prop();
        options(fields.property, properties(layers().find(item => item.id === target())).map(value => [value, value.replaceAll('_', ' ')]));
        if (changed || targetBefore !== target() || propBefore !== prop() || !fields.time.value) loadKey();
        const clips = media().map(clip => [clip.id, clip.id]);
        for (const name of ['incoming', 'outgoing']) options(transition.elements[name], clips);
        options(transition.elements.cue, [['', 'Use the overlap start'], ...(motion().cues || [])
            .filter(item => item.kind === 'beat' && item.provenance !== 'estimated')
            .map(item => [item.id, `${item.label} · ${item.time_ms} ms`])]);
        const list = q('#motion-transitions');
        list.replaceChildren(...(motion().transitions || []).map(entry => {
            const row = document.createElement('div'), amount = document.createElement('input');
            row.className = 'edit-actions-row';
            amount.type = 'number'; amount.min = '0'; amount.max = '5000'; amount.value = entry.duration_ms;
            amount.setAttribute('aria-label', `${entry.kind} duration (ms)`);
            const button = document.createElement('button'); button.type = 'button'; button.className = 'btn edit-button';
            button.textContent = `Retime ${entry.kind}`;
            button.onclick = () => guarded(() => submit({op: 'set_transition_duration', value: {id: entry.id,
                duration_ms: Number(amount.value)}}, '', true));
            const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'btn edit-button';
            remove.textContent = 'Remove';
            remove.onclick = () => guarded(() => submit({op: 'remove_transition', value: entry.id}, '', true));
            row.append(amount, button, remove);
            return row;
        }));
        if (!registry && !pendingRegistry) pendingRegistry = request('/api/ai-editor/motion-components').then(items => {
            registry = items;
            options(component.elements.component, items.map(item => [item.id, `${item.category} · ${item.name}`]));
            componentParams();
        }).catch(error => { message(error.message); }).finally(() => { pendingRegistry = null; });
        markerLane();
    }

    options(fields.ease, eases.map(item => [item, item]));
    options(transition.elements.kind, transitions.map(item => [item, item]));
    for (const element of panel.querySelectorAll('form')) element.addEventListener('submit', event => {
        event.preventDefault();
        event.stopPropagation();
    });
    fields.target.addEventListener('change', () => {
        options(fields.property, properties(layers().find(item => item.id === target())).map(value => [value, value]));
        loadKey(); markerLane(); extraParams();
    });
    fields.property.addEventListener('change', () => { loadKey(); markerLane(); });
    form.addEventListener('input', event => { if (event.target === fields.ease || curveNames.includes(event.target.name)) curve(); });
    canvas.addEventListener('pointerdown', event => {
        if (fields.ease.value !== 'bezier') return;
        dragCurve = (event.offsetX / canvas.clientWidth) < .5 ? 0 : 2;
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
        if (dragCurve === undefined) return;
        fields[curveNames[dragCurve]].value = clamp(event.offsetX / canvas.clientWidth, 0, 1).toFixed(2);
        fields[curveNames[dragCurve + 1]].value = clamp(1 - event.offsetY / canvas.clientHeight, 0, 1).toFixed(2);
        curve();
    });
    for (const type of ['pointerup', 'pointercancel']) canvas.addEventListener(type, () => { dragCurve = undefined; });
    form.addEventListener('submit', () => guarded(() => submitKey(Number(fields.time.value))));
    q('#motion-delete').onclick = () => guarded(() => submit({op: 'remove_keyframe',
        value: {property: prop(), time_ms: selectedTime}}));
    q('#motion-copy').onclick = () => guarded(async () => {
        copied = {value: value(), ...interpolation()};
        q('#motion-paste').disabled = false;
    });
    q('#motion-paste').onclick = () => guarded(() => {
        selectedTime = null;
        return submitKey(Math.round(getTime()), copied);
    });
    q('#motion-duration').onclick = () => guarded(() => {
        const current = track();
        const duration = Number(fields.duration.value);
        if (!current || current.keys.length < 2 || duration <= 0) throw new Error('Select a track with at least two keys.');
        const start = current.keys[0].time_ms, span = current.keys.at(-1).time_ms - start;
        const keys = current.keys.map(key => ({...key, time_ms: start + Math.round((key.time_ms - start) * duration / span)}));
        return submit({op: 'replace_motion_track', value: {...current, keys}});
    });
    q('#motion-preset').addEventListener('submit', event => guarded(() => {
        const data = new FormData(event.target), name = data.get('preset'), start = Math.round(getTime());
        const ids = name === 'camera-push' ? ['__camera'] : data.get('group') ? selection() : [target()];
        return preview(ids.map(id => ({op: 'apply_animation_preset', id, value: {name, start_ms: start,
            end_ms: start + Number(data.get('duration'))}})), scopes(ids, ids.includes('__camera')));
    }));
    component.elements.component.addEventListener('change', componentParams);
    q('#motion-example').onclick = () => {
        const item = registry.find(entry => entry.id === component.elements.component.value);
        component.elements.parameters.value = JSON.stringify(item.example, null, 2);
    };
    component.addEventListener('submit', () => guarded(() => {
        const template = registry.find(item => item.id === component.elements.component.value);
        if (template?.renderer === 'layout') {
            const ids = selection();
            const expected = template.id === 'image-overlay' ? 1 : 2;
            if (ids.length !== expected || ids.some(id => !['video', 'image'].includes(kind(id))))
                throw new Error(`Select ${expected} picture ${expected === 1 ? 'layer' : 'layers'} in Objects for this layout.`);
            const placements = {
                'image-overlay': [[.31, .24, .28]],
                'picture-in-picture': [[0, 0, 1], [.31, .24, .28]],
                'split-screen': [[-.25, 0, .48], [.25, 0, .48]],
                'screen-layout': [[-.15, 0, .70], [.35, .14, .26]],
            };
            return preview(ids.flatMap((id, index) => {
                const [x, y, scale] = placements[template.id][index];
                return [{op: 'set_position', id, value: {x, y}}, {op: 'set_scale', id, value: scale}];
            }), scopes(ids));
        }
        const value = JSON.parse(component.elements.parameters.value);
        const start = Math.round(getTime());
        if (component.elements.update.checked) return submit({op: 'set_component_properties', value});
        if (value.words) value.words = value.words.map(word => ({...word, time_ms: word.time_ms + start}));
        return submit({op: 'create_motion_component', value: {id: id(), start_ms: start,
            end_ms: start + Number(component.elements.duration.value), component: value}}, '', true);
    }));
    transition.addEventListener('submit', () => guarded(() => {
        const incoming = media().find(clip => clip.id === transition.elements.incoming.value);
        const outgoing = media().find(clip => clip.id === transition.elements.outgoing.value);
        if (!incoming || !outgoing) throw new Error('Select two picture clips.');
        const start = incoming.start_ms;
        const duration = transition.elements.kind.value === 'cut' ? 0 :
            outgoing.start_ms + Math.round((outgoing.source_out_ms - outgoing.source_in_ms) / outgoing.speed) - start;
        return submit({op: 'add_transition', value: {id: id(), incoming: incoming.id, outgoing: outgoing.id,
            kind: transition.elements.kind.value, direction: transition.elements.direction.value, start_ms: start,
            duration_ms: duration, cue_id: transition.elements.cue.value || null}}, '', true);
    }));
    q('#motion-extra').elements.op.addEventListener('change', extraParams);
    q('#motion-extra').addEventListener('submit', event => guarded(() => {
        const op = event.target.elements.op.value, data = JSON.parse(event.target.elements.value.value);
        return submit({op, value: data}, op === 'set_animation_cue' ? '' : target(), op === 'set_animation_cue');
    }));
    extraParams();
    return {sync, followSelection() {
        markerLane();
        if (active() && selectedTime === null && document.activeElement !== fields.time &&
            document.activeElement !== fields.value) fields.time.value = Math.round(getTime());
    }};
}
