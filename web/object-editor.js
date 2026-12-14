const q = id => document.getElementById(id);
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const round = value => Number(value.toFixed(4));
const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2, '0')).join('');
const transform = item => ({x: 0, y: 0, scale: 1, rotation: 0, opacity: 1, ...item?.transform});
const labels = {
    set_position: 'Position', set_scale: 'Scale', set_rotation: 'Rotation', set_opacity: 'Opacity',
    set_text: 'Text', set_font: 'Font family', set_font_size: 'Font size', set_color: 'Color',
    set_background: 'Background', set_alignment: 'Alignment', set_layer_order: 'Layer order',
    set_visibility: 'Visibility', set_lock: 'Lock', add_shape: 'Add shape', add_text: 'Add text',
    add_image: 'Add image', duplicate_object: 'Duplicate', remove_object: 'Remove',
    group_objects: 'Group', ungroup_objects: 'Ungroup', set_object_start: 'Start time',
    set_object_end: 'End time', shift_object_timing: 'Shift timing', update_animation: 'Animation',
};
const general = ['set_position', 'set_scale', 'set_rotation', 'set_opacity', 'set_layer_order', 'set_visibility', 'set_lock'];
const timing = ['set_object_start', 'set_object_end', 'shift_object_timing', 'update_animation', 'remove_object'];

function operations(item) {
    if (!item) return [];
    if (item.object_style?.locked) return ['set_lock'];
    const picture = item.asset_id && ['video', 'image'].includes(item.kind);
    return [...general, ...(!picture ? timing : []),
        ...(['text', 'caption'].includes(item.kind) ? ['set_text', 'set_font', 'set_font_size', 'set_alignment'] : []),
        ...(['text', 'caption', 'shape', 'svg'].includes(item.kind) ? ['set_color'] : []),
        ...(['text', 'shape', 'svg', 'image', 'component', 'composition'].includes(item.kind) && !picture ? ['duplicate_object'] : []),
        ...(item.kind === 'composition' ? ['ungroup_objects'] : [])];
}

export function objectEditor({request, path, project, player, openInspector, commit, getTime, jobRefresh, visible, vision}) {
    const viewport = q('live-viewport'), stage = q('live-canvas'), overlay = q('object-overlay');
    const outlines = q('object-outlines'), canvas = overlay.querySelector('canvas'), context = canvas.getContext('2d');
    const fields = q('object-property'), instruction = q('object-instruction');
    const mode = q('mark-live-region'), status = q('object-status'), choices = q('object-selection');
    const handles = new Map();
    let selected = new Set(), proposal, pending, busy = false, mark = false, region, stroke, gesture;
    let signature = '', revisionKey = '', inspectionKey = '';

    function report(value) { status.textContent = value; }
    function scene() { return player()?.snapshot(); }
    function row(id) { return scene()?.layers.find(item => item.id === id); }
    function title(item) { return item?.text || item?.layer?.text || ({video: 'Video clip', composition: 'Group'})[item?.kind] || item?.kind || 'Object'; }
    function elements() { return [...stage.querySelectorAll('[data-live-id]')]; }
    function element(id) { return elements().find(node => node.dataset.liveId === id); }
    function art(el) { return el?.querySelector(':scope > .art') || el; }
    function bounds(el) {
        const box = art(el)?.getBoundingClientRect(), frame = stage.getBoundingClientRect();
        if (!box?.width || !box.height || !frame.width || !frame.height) return null;
        const coords = [clamp((box.left - frame.left) / frame.width, 0, 1), clamp((box.top - frame.top) / frame.height, 0, 1),
            clamp((box.right - frame.left) / frame.width, 0, 1), clamp((box.bottom - frame.top) / frame.height, 0, 1)].map(round);
        return coords[0] < coords[2] && coords[1] < coords[3] ? coords : null;
    }
    function point(event) {
        const box = stage.getBoundingClientRect();
        return [clamp((event.clientX - box.left) / box.width, 0, 1), clamp((event.clientY - box.top) / box.height, 0, 1)];
    }

    function draw() {
        if (overlay.hidden) return;
        const outer = overlay.getBoundingClientRect(), frame = stage.getBoundingClientRect();
        for (const id of handles.keys()) {
            if (!selected.has(id) || !bounds(element(id))) {
                handles.get(id).remove();
                handles.delete(id);
            }
        }
        for (const id of selected) {
            const node = element(id), rectangle = art(node)?.getBoundingClientRect();
            if (!rectangle?.width || !rectangle.height || node.hidden) continue;
            if (!handles.has(id)) {
                const outline = document.createElement('div');
                outline.className = 'object-outline';
                for (const [kind, label] of [['scale', 'Resize selected object'], ['rotation', 'Rotate selected object']]) {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'object-handle';
                    button.dataset.gesture = kind;
                    button.dataset.objectId = id;
                    button.setAttribute('aria-label', label);
                    outline.append(button);
                }
                outlines.append(outline);
                handles.set(id, outline);
            }
            const box = handles.get(id);
            const [dx, dy] = gesture?.kind === 'position' && gesture.ids.includes(id) ? gesture.delta : [0, 0];
            Object.assign(box.style, {left: `${rectangle.left - outer.left + dx * frame.width}px`,
                top: `${rectangle.top - outer.top + dy * frame.height}px`, width: `${rectangle.width}px`, height: `${rectangle.height}px`});
            box.querySelectorAll('button').forEach(button => {
                button.disabled = Boolean(proposal || pending || row(id)?.object_style?.locked);
            });
        }
        const size = [Math.max(1, Math.round(outer.width)), Math.max(1, Math.round(outer.height))];
        if (canvas.width !== size[0] || canvas.height !== size[1]) [canvas.width, canvas.height] = size;
        context.clearRect(0, 0, ...size);
        const points = stroke || (region?.frame === Number(stage.dataset.frame) ? region.points : []);
        if (points.length > 1) {
            context.beginPath();
            points.forEach(([x, y], i) => context[i ? 'lineTo' : 'moveTo'](
                frame.left - outer.left + x * frame.width, frame.top - outer.top + y * frame.height));
            context.strokeStyle = '#ffb46d';
            context.lineWidth = 2.5;
            context.stroke();
        }
    }

    function properties(reset = false) {
        const item = row([...selected][0]), input = fields.elements.operation;
        const allowed = [...operations(item), ...(selected.size > 1 ? ['group_objects'] : []),
            'set_background', 'add_text', 'add_shape', 'add_image'];
        const previous = reset ? null : input.value;
        input.replaceChildren(...allowed.map(value => new Option(labels[value], value)));
        if (allowed.includes(previous)) input.value = previous;
        propertyInput();
    }

    function propertyInput() {
        const op = fields.elements.operation.value, item = row([...selected][0]), style = item?.object_style || {};
        const root = q('object-value');
        root.replaceChildren();
        const make = (name, label, value, config = {}) => {
            const wrapper = document.createElement('label');
            wrapper.textContent = label;
            const input = document.createElement(config.options ? 'select' : 'input');
            input.name = name;
            input.className = 'field';
            if (config.options) input.replaceChildren(...config.options.map(([id, name]) => new Option(name, id)));
            else Object.assign(input, {required: true, ...config});
            input.value = value;
            wrapper.append(input);
            root.append(wrapper);
        };
        const number = (label, value, min, max, step = .01, name = 'value') =>
            make(name, label, value, {type: 'number', min, max, step});
        const select = (label, value, options, name = 'value') =>
            make(name, label, value, {options: options.map(item => Array.isArray(item) ? item : [item, item])});
        if (op === 'set_position') {
            number('X', transform(item).x, -1, 1, .0001, 'x');
            number('Y', transform(item).y, -1, 1, .0001, 'y');
        } else if (op === 'set_scale') number('Scale', transform(item).scale, .05, 4, .0001);
        else if (op === 'set_rotation') number('Degrees', transform(item).rotation, -360, 360, .0001);
        else if (op === 'set_opacity') number('Opacity', transform(item).opacity, 0, 1, .0001);
        else if (op === 'set_layer_order') number('Layer order', item?.z_index ?? item?.order ?? 0, -256, 512, 1);
        else if (op === 'set_font_size') number('Fraction of frame height', style.font_scale ?? item?.layer?.font_scale ?? .07, .02, .18, .0001);
        else if (op === 'set_object_start' || op === 'set_object_end') {
            const fps = scene()?.document.profile.fps || 25;
            number('Timeline seconds', (item?.frames[op === 'set_object_start' ? 0 : 1] || 0) / fps, 0, 14_400, .001);
        } else if (op === 'shift_object_timing') number('Seconds', 0, -14_400, 14_400, .001);
        else if (op === 'set_text') make('value', 'Text', item?.text || item?.layer?.text || '', {maxLength: 240});
        else if (op === 'set_font') select('Family', style.font || 'sans', ['sans', 'serif', 'mono']);
        else if (op === 'set_alignment') select('Alignment', style.alignment || 'center', ['left', 'center', 'right']);
        else if (op === 'update_animation') {
            select('Animation', item?.animation || 'none', ['none', 'fade', 'rise']);
            number('Delay (s)', (style.animation_delay_ms || 0) / 1000, 0, 10, .001, 'delay');
        }
        else if (op === 'set_lock') select('Lock', style.locked ? 'false' : 'true', [['true', 'Lock'], ['false', 'Unlock']]);
        else if (op === 'set_visibility') select('Visibility', style.visible === false ? 'true' : 'false', [['true', 'Show'], ['false', 'Hide']]);
        else if (op === 'set_background' || op === 'set_color') {
            make('value', 'Color', (op === 'set_background' ? scene()?.document.background :
                style.color || item?.layer?.color) || '#ffffff', {type: 'color'});
        } else if (op.startsWith('add_')) {
            const end = (scene()?.document.duration_ms || 0) / 1000;
            number('Start (s)', round(Math.min(getTime() / 1000, Math.max(0, end - .2))), 0, end, .001, 'start');
            number('End (s)', round(Math.min(end, getTime() / 1000 + 2)), 0, end, .001, 'end');
            if (op === 'add_text') make('value', 'Text', 'New title', {maxLength: 240});
            if (op === 'add_shape') select('Shape', 'rectangle', ['rectangle', 'ellipse']);
            if (op === 'add_image') {
                const images = project().assets.filter(asset => asset.kind === 'image').map(asset => [asset.id, asset.name]);
                select('Project image', images[0]?.[0] || '', images);
            }
        }
    }

    function renderSelection() {
        const all = scene()?.layers.filter(layer => layer.kind !== 'audio') || [];
        const key = JSON.stringify([all.map(item => [item.id, title(item), item.object_style, item.transform]), [...selected]]);
        if (key === signature) return;
        signature = key;
        choices.replaceChildren(...all.map(item => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'btn edit-button';
            button.dataset.objectLayer = item.id;
            button.setAttribute('aria-pressed', String(selected.has(item.id)));
            button.textContent = `${title(item)}${item.object_style?.locked ? ' · Locked' : ''}`;
            return button;
        }));
        const primary = row([...selected][0]);
        q('object-info').textContent = primary
            ? `${selected.size} selected · ${primary.kind} · ${primary.id}${primary.asset_id ? ' · Source clip' : ''}`
            : 'Select a layer on the live frame. Shift-click to select several.';
        properties();
    }

    function sync() {
        const current = project(), state = scene();
        const key = current ? `${current.id}/${current.revision}` : '';
        if (revisionKey !== key) {
            if (revisionKey.split('/')[0] !== key.split('/')[0]) selected.clear();
            revisionKey = key;
            pending = null;
            proposal = null;
            region = null;
            q('object-review').hidden = true;
        }
        const open = visible() && Boolean(state);
        q('object-editor').hidden = !open;
        overlay.hidden = !open;
        viewport.classList.toggle('object-editing', open);
        q('object-image-label').hidden = !vision();
        if (open) {
            if (inspectionKey !== key) {
                inspectionKey = key;
                report('Select an editable layer or circle a region.');
            }
            if (proposal && !proposal.before && !state.document.draft) player().showDraft(proposal.result.projection);
            renderSelection();
            draw();
        }
    }

    function choose(id, additive) {
        if (!additive) selected.clear();
        if (id) {
            if (additive && selected.has(id)) selected.delete(id);
            else selected.add(id);
        }
        openInspector();
        renderSelection();
        draw();
    }

    function currentScope() {
        const kind = instruction.elements.scope.value;
        const ids = [...selected];
        return {kind, ids, ...(kind === 'range' ? {interval: [instruction.elements.start, instruction.elements.end]
            .map(input => Math.round(Number(input.value) * 1000))} : {})};
    }

    async function patch(body, action) {
        return request(path('/object-patch'), {method: 'POST',
            body: {action, expected_revision: project().revision, ...body}});
    }

    async function review(body, explanation = '') {
        const original = revisionKey;
        const result = await patch(body, 'preview_patch');
        if (original !== revisionKey || !player()?.showDraft(result.projection)) return;
        proposal = {body, result, before: false};
        q('object-summary').textContent = explanation ? `${result.summary} · ${explanation}` : result.summary;
        q('object-changes').replaceChildren(...result.edits.map(edit => {
            const item = document.createElement('li');
            const value = edit.value === null ? '' : ` · ${typeof edit.value === 'object' ? JSON.stringify(edit.value) : edit.value}`;
            item.textContent = `${labels[edit.op] || edit.op}${edit.id ? ` · ${title(row(edit.id))} (${edit.id})` : ''}${value}`;
            return item;
        }));
        q('object-before').textContent = 'Show before';
        q('object-before').setAttribute('aria-pressed', 'false');
        q('object-review').hidden = false;
        q('object-review').scrollIntoView({block: 'nearest'});
        report('Draft is visible on the live frame. Apply or reject it.');
        sync();
    }

    async function guarded(callback) {
        if (busy) return;
        busy = true;
        try { await callback(); }
        catch (error) { report(error.message); }
        finally { busy = false; }
    }

    async function manual(edits, override) {
        if (scene()?.document.skillDraft) throw new Error('Apply or leave the skill draft before staging object changes.');
        if (proposal || pending) throw new Error('Apply or reject the open proposal first.');
        player().pause();
        await review({scope: override || currentScope(), edits});
    }

    function makeEdit() {
        const edit = new FormData(fields), op = edit.get('operation'), raw = edit.get('value');
        if (op === 'set_background') return [{op, value: raw}];
        if (op === 'group_objects') return [{op, value: {id: uid(), ids: [...selected]}}];
        if (op.startsWith('add_')) return [{op, value: {id: uid(),
            start_ms: Math.round(Number(edit.get('start')) * 1000), end_ms: Math.round(Number(edit.get('end')) * 1000),
            ...(op === 'add_text' ? {text: raw} : op === 'add_image' ? {asset_id: raw} : {shape: raw})}}];
        let value = raw;
        if (op === 'set_position') value = {x: Number(edit.get('x')), y: Number(edit.get('y'))};
        if (op === 'update_animation') value = {mode: raw, delay_ms: Math.round(Number(edit.get('delay')) * 1000)};
        if (['set_scale', 'set_opacity', 'set_rotation', 'set_layer_order', 'set_font_size'].includes(op)) value = Number(raw);
        if (['set_object_start', 'set_object_end', 'shift_object_timing'].includes(op)) value = Math.round(Number(raw) * 1000);
        if (['set_visibility', 'set_lock'].includes(op)) value = raw === 'true';
        return [...selected].map(id => ({op, id, value: op === 'duplicate_object' ? uid() : value}));
    }

    function clearMark() {
        mark = false;
        mode.setAttribute('aria-pressed', 'false');
    }

    viewport.addEventListener('pointerdown', event => {
        if (!scene() || !visible() || event.button !== 0 || proposal || pending) return;
        const box = stage.getBoundingClientRect();
        const handle = event.target.closest('[data-gesture]');
        if (!handle && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom)) return;
        player().pause();
        const at = point(event);
        if (mark) {
            stroke = [at, at];
            region = null;
            viewport.setPointerCapture(event.pointerId);
            draw();
            return;
        }
        const target = handle?.dataset.objectId || document.elementsFromPoint(event.clientX, event.clientY)
            .map(el => el.closest('[data-live-id]')).find(el => el && el.dataset.liveKind !== 'audio')?.dataset.liveId;
        if (!handle && (event.shiftKey || !selected.has(target))) choose(target, event.shiftKey);
        if (!target || event.shiftKey || !selected.has(target)) return;
        const rect = art(element(target)).getBoundingClientRect();
        gesture = {kind: handle?.dataset.gesture || 'position', at, delta: [0, 0], target,
            ids: [...selected], x: (rect.left + rect.right) / 2, y: (rect.top + rect.bottom) / 2,
            pointerX: event.clientX, pointerY: event.clientY};
        viewport.setPointerCapture(event.pointerId);
    });
    viewport.addEventListener('pointermove', event => {
        if (stroke && stroke.length < 240) stroke.push(point(event));
        if (gesture) gesture.delta = point(event).map((value, i) => value - gesture.at[i]);
        if (stroke || gesture) draw();
    });
    viewport.addEventListener('pointercancel', () => { stroke = null; gesture = null; draw(); });
    viewport.addEventListener('pointerup', event => {
        if (stroke) {
            const xs = stroke.map(p => p[0]), ys = stroke.map(p => p[1]);
            const left = clamp(Math.min(...xs) - .01, 0, .98), top = clamp(Math.min(...ys) - .01, 0, .98);
            const rect = [left, top, clamp(Math.max(...xs) + .01, left + .02, 1),
                clamp(Math.max(...ys) + .01, top + .02, 1)].map(round);
            const matches = elements().filter(node => {
                const b = bounds(node);
                return node.dataset.liveKind !== 'composition' && b && b[0] < rect[2] && b[2] > rect[0] && b[1] < rect[3] && b[3] > rect[1];
            }).map(node => node.dataset.liveId);
            const candidates = [...new Set(matches)].slice(0, 24);
            region = {rect, points: stroke, candidates, frame: Number(stage.dataset.frame)};
            stroke = null;
            if (candidates.length === 1) choose(candidates[0], false);
            else if (candidates.length > 1) {
                selected.clear();
                renderSelection();
                report(`Region overlaps ${candidates.map(id => title(row(id))).join(', ')}. Select the intended layers.`);
            } else report('No editable layer intersects the marked region.');
            clearMark();
            draw();
            return;
        }
        if (!gesture) return;
        const active = gesture;
        gesture = null;
        draw();
        if (Math.hypot(event.clientX - active.pointerX, event.clientY - active.pointerY) < 4) return;
        const edits = active.kind === 'position' ? active.ids.map(id => {
            const {x, y} = transform(row(id));
            const node = element(id), parent = node?.dataset.liveParent && element(node.dataset.liveParent);
            let [dx, dy] = active.delta;
            if (parent) {
                const matrix = new DOMMatrix(getComputedStyle(parent).transform);
                const inverse = matrix.inverse(), zero = inverse.transformPoint(new DOMPoint());
                const next = inverse.transformPoint(new DOMPoint(dx * stage.offsetWidth, dy * stage.offsetHeight));
                dx = (next.x - zero.x) / stage.offsetWidth;
                dy = (next.y - zero.y) / stage.offsetHeight;
            }
            return {op: 'set_position', id, value: {x: round(clamp(x + dx, -1, 1)), y: round(clamp(y + dy, -1, 1))}};
        }) : (() => {
            const base = transform(row(active.target)), dx = event.clientX - active.x, dy = event.clientY - active.y;
            const startX = active.pointerX - active.x, startY = active.pointerY - active.y;
            const angle = (Math.atan2(dy, dx) - Math.atan2(startY, startX)) * 180 / Math.PI;
            const next = active.kind === 'scale' ? clamp(base.scale * Math.hypot(dx, dy) / Math.max(1, Math.hypot(startX, startY)), .05, 4)
                : clamp(base.rotation + ((angle + 540) % 360 - 180), -360, 360);
            return [{op: `set_${active.kind}`, id: active.target, value: round(next)}];
        })();
        guarded(() => manual(edits, {kind: 'selection', ids: active.ids}));
    });

    async function screenshot(file) {
        if (!file?.size || !vision()) return;
        if (file.size > 4_000_000) throw new Error('Choose a frame image smaller than 4 MB.');
        const bitmap = await createImageBitmap(file);
        try {
            const target = document.createElement('canvas'), scale = Math.min(1, 640 / Math.max(bitmap.width, bitmap.height));
            target.width = Math.max(1, Math.round(bitmap.width * scale));
            target.height = Math.max(1, Math.round(bitmap.height * scale));
            const brush = target.getContext('2d');
            brush.drawImage(bitmap, 0, 0, target.width, target.height);
            if (region?.frame === Number(stage.dataset.frame)) {
                brush.beginPath();
                region.points.forEach(([x, y], i) => brush[i ? 'lineTo' : 'moveTo'](x * target.width, y * target.height));
                brush.lineWidth = 3;
                brush.strokeStyle = '#ffb46d';
                brush.stroke();
            }
            return target.toDataURL('image/jpeg', .8).split(',')[1];
        } finally { bitmap.close(); }
    }

    mode.addEventListener('click', () => {
        openInspector();
        if (proposal || pending) return;
        player()?.pause();
        mark = !mark;
        region = null;
        mode.setAttribute('aria-pressed', String(mark));
        report(mark ? 'Draw around the correction on this frame.' : 'Region cleared.');
        draw();
    });
    choices.addEventListener('click', event => {
        const id = event.target.closest('[data-object-layer]')?.dataset.objectLayer;
        if (id) choose(id, event.shiftKey);
    });
    outlines.addEventListener('click', event => {
        const handle = event.target.closest('[data-gesture]');
        if (!handle || event.detail !== 0) return;
        openInspector();
        fields.elements.operation.value = `set_${handle.dataset.gesture}`;
        propertyInput();
        q('object-value').querySelector('input')?.focus();
    });
    fields.elements.operation.addEventListener('change', propertyInput);
    fields.addEventListener('submit', event => {
        event.preventDefault();
        event.stopPropagation();
        guarded(() => manual(makeEdit()));
    });
    instruction.elements.scope.addEventListener('change', event => {
        q('object-range').hidden = event.target.value !== 'range';
    });
    instruction.addEventListener('submit', event => {
        event.preventDefault();
        event.stopPropagation();
        guarded(async () => {
            if (proposal || pending) throw new Error('Apply or reject the open proposal first.');
            if (scene()?.document.skillDraft) throw new Error('Apply or leave the skill draft before requesting object changes.');
            player().pause();
            const body = new FormData(instruction), scope = currentScope(), frame = Number(stage.dataset.frame);
            const annotation = region?.frame === frame ? region : null;
            if (annotation?.candidates.length > 1 && ![...selected].some(id => annotation.candidates.includes(id))) {
                throw new Error('Choose the intended object from the overlapping layers.');
            }
            const keys = [...new Set([...selected, ...(annotation?.candidates || [])])].slice(0, 24);
            const feedback = {frame, timestamp_ms: Math.round(getTime()), region: annotation?.rect,
                candidates: annotation?.candidates || [], bounds: Object.fromEntries(keys.map(id => [id, bounds(element(id))]).filter(([, b]) => b))};
            const original = revisionKey;
            const approved = body.get('approved-components')?.trim();
            const job = await request(path('/object-proposals'), {method: 'POST', body: {expected_revision: project().revision,
                request: {scope, feedback, instruction: body.get('instruction'), depth: body.get('depth'),
                    tool_budget: Number(body.get('budget')),
                    approved_components: approved ? JSON.parse(approved) : [],
                    screenshot: body.get('depth') === 'rules' ? undefined : await screenshot(body.get('screenshot')),
                    image_ids: project().assets.filter(asset => asset.kind === 'image').slice(0, 8).map(asset => asset.id)}}});
            if (original !== revisionKey) return;
            pending = {id: job.id, automatic: body.get('automatic') === 'on'};
            report('Waiting for the editor worker to propose operations.');
            await jobRefresh();
        });
    });
    q('object-before').addEventListener('click', () => {
        if (!proposal) return;
        proposal.before = !proposal.before;
        if (proposal.before) player().restoreSaved();
        else player().showDraft(proposal.result.projection);
        q('object-before').textContent = proposal.before ? 'Show draft' : 'Show before';
        q('object-before').setAttribute('aria-pressed', String(proposal.before));
        sync();
    });
    async function accept() {
        if (!proposal) return;
        const original = revisionKey;
        const updated = await patch(proposal.body, 'commit_revision');
        if (original !== revisionKey) return;
        proposal = null;
        q('object-review').hidden = true;
        player()?.restoreSaved();
        commit(updated);
        report('Object edits applied to a new revision.');
    }
    q('object-apply').addEventListener('click', () => guarded(accept));
    q('object-reject').addEventListener('click', () => {
        proposal = null;
        player()?.restoreSaved();
        q('object-review').hidden = true;
        report('Draft discarded.');
        sync();
    });
    new MutationObserver(() => { if (!overlay.hidden) draw(); })
        .observe(stage, {attributes: true, childList: true, attributeFilter: ['data-frame']});
    new ResizeObserver(draw).observe(viewport);
    return {sync, selectedIds: () => [...selected], async motionPreview(edits, scope) {
        if (busy) throw new Error('Wait for the current edit to finish.');
        busy = true;
        try { await manual(edits, scope); }
        finally { busy = false; }
    }, jobs(jobs) {
        const job = jobs.find(item => item.id === pending?.id);
        if (!job || !visible() || !scene() ||
            !['completed', 'failed', 'cancelled', 'interrupted', 'quarantined'].includes(job.state) || busy) return;
        const auto = pending.automatic;
        pending = null;
        if (job.state !== 'completed' || !job.result?.edits?.length) {
            report(job.result?.summary || job.error || 'No validated object edits were produced.');
            return;
        }
        guarded(async () => {
            await review({proposal_id: job.id}, job.result.model_input);
            if (auto) await accept();
        });
    }};
}
