import {galleryThumbnail, skillGallery} from './gallery.js';

const $ = selector => document.querySelector(selector);
$('#edit-workflow-gallery').innerHTML = skillGallery('AI Video Editor');
const base = '/api/ai-editor';
const state = {
    project: null, projects: [], csrf: null, jobs: [], playhead: 0,
    assetId: null, clipId: null, trackId: null, renderId: null,
    view: 'source', inspector: 'clip', undo: [], redo: [],
    saving: false, loading: false, importing: false, polling: false,
};
const chunksize = 8 * 1024 * 1024;
const clipTypes = {video: 'Video', audio: 'Audio', caption: 'Captions'};
const editPresets = {
    cinematic: {name: 'Cinematic widescreen', profile: {width: 1920, height: 1080, fps: 60}, style: 'cinematic',
        target: 75, sequence: 'source',
        brief: 'Open on a wide establishing shot, vary camera height and distance, then finish on a longer wide hold. Keep the full original frame and original telemetry. Add no titles, captions or graphics.'},
    reel: {name: 'Vertical beat reel', profile: {width: 1080, height: 1920, fps: 30}, style: 'reel',
        target: 25, sequence: 'rank',
        brief: 'Open with the strongest readable action. Favor distinct shots and clean motion across cuts. Use a vertical frame and keep the subject centered. Add no titles or graphics.'},
    travel: {name: 'Travel montage', profile: {width: 1920, height: 1080, fps: 30}, style: 'travel',
        target: 60, sequence: 'source',
        brief: 'Show the place first, then alternate wide views and human-scale details. Favor smoother shots, a clear progression and a quiet closing image.'},
};
const ready = new Set(['failed', 'completed', 'cancelled', 'quarantined', 'interrupted']);
const dialog = $('#editor-dialog');
const dialogContent = $('#editor-dialog-content');
let noticeTimer;
let live;
let liveModule;
let objects;
let motionEditor;
let skillWorkbench;
const liveView = () => ['live', 'live-compare'].includes(state.view);

function escapeHTML(value = '') {
    return String(value).replace(/[&<>"']/g, char => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[char]);
}

function notice(message, error = false) {
    const panel = $('#editor-notice');
    panel.textContent = message;
    panel.dataset.error = String(error);
    panel.hidden = false;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { panel.hidden = true; }, error ? 8500 : 3650);
}

function report(error) {
    const message = error.message || String(error);
    const inline = dialog.open && dialogContent.querySelector('[role="alert"]');
    if (inline) {
        inline.hidden = false;
        inline.textContent = message;
    } else notice(message, true);
}

function requestError(data, status) {
    const detail = data.detail;
    const message = Array.isArray(detail) ? detail.map(item => {
        const field = Array.isArray(item.loc) ? item.loc.slice(1).join('.') : '';
        return field ? `${field} ${item.msg}` : item.msg;
    }).join('; ') : (detail?.message || detail);
    const error = new Error(typeof message === 'string' ? message : `Request failed (${status})`);
    error.status = status;
    return error;
}

async function api(path, {method = 'GET', body, signal} = {}, retried = false) {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (method !== 'GET' && state.csrf) headers['X-SutraMotion'] = state.csrf;
    const response = await fetch(path, {method, headers, signal, credentials: 'same-origin',
        body: body === undefined ? undefined : JSON.stringify(body)});
    const data = await response.json().catch(() => ({}));
    if (response.status === 403 && data.detail === 'Invalid request token' && !retried) {
        state.csrf = (await api('/api/me')).csrf_token;
        return api(path, {method, body, signal}, true);
    }
    if (!response.ok) throw requestError(data, response.status);
    return data;
}

function projectPath(suffix = '', id = state.project.id) {
    return `${base}/projects/${encodeURIComponent(id)}${suffix}`;
}

function timecode(time) {
    const total = Math.max(0, Math.round(time || 0));
    const whole = Math.floor(total / 1000);
    const sec = String(whole % 60).padStart(2, '0');
    const min = String(Math.floor(whole / 60) % 60).padStart(2, '0');
    const hours = whole >= 3600 ? `${Math.floor(whole / 3600)}:` : '';
    return `${hours}${min}:${sec}.${String(total % 1000).padStart(3, '0')}`;
}

function seconds(time) { return (time / 1000).toFixed(3); }
function milliseconds(data, name) { return Math.round(Number(data.get(name)) * 1000); }
function uid() {
    return Array.from(crypto.getRandomValues(new Uint8Array(12)), byte =>
        byte.toString(16).padStart(2, '0')).join('');
}

function outputMillis(sourceMillis, speed) {
    const [whole, decimal = ''] = String(speed).split('.');
    const divisor = BigInt(whole + decimal);
    const numerator = BigInt(sourceMillis) * 10n ** BigInt(decimal.length);
    const quotient = numerator / divisor;
    const twiceRemainder = numerator % divisor * 2n;
    return Number(quotient + (twiceRemainder > divisor || (twiceRemainder === divisor && quotient % 2n !== 0n) ? 1n : 0n));
}

function clipEnd(clip) {
    return clip.start_ms + outputMillis(clip.source_out_ms - clip.source_in_ms, clip.speed);
}

function timelineEnd(timeline = state.project?.timeline) {
    if (!timeline) return 0;
    return Math.max(0, ...timeline.tracks.map(track => Math.max(0,
        ...track.clips.map(clipEnd), ...track.cues.map(cue => cue.end_ms))));
}

function timelineExtent() {
    return Math.max(10000, timelineEnd(), ...(state.project?.timeline.markers || []).map(marker => marker.time_ms));
}

function assetById(id) { return state.project?.assets.find(asset => asset.id === id); }

function selection(timeline = state.project?.timeline) {
    const track = timeline?.tracks.find(item => item.id === state.trackId);
    const clip = track?.clips.find(item => item.id === state.clipId);
    const cue = track?.cues.find(item => item.id === state.clipId);
    return {track, clip, cue};
}

function selectItem(trackId, itemId, seek = true) {
    state.trackId = trackId;
    state.clipId = itemId;
    const {clip, cue} = selection();
    if (clip) state.assetId = clip.asset_id;
    state.inspector = 'clip';
    $('#inspector-tabs').querySelectorAll('button').forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.inspector === 'clip'));
    });
    if (seek) setPlayhead((clip || cue)?.start_ms ?? state.playhead, Boolean(clip));
    renderLibrary();
    renderInspector();
    renderTimeline();
    renderPreview();
    setControls();
    if (seek && clip) seekSource();
}

function enableProjectControls() {
    const locked = !state.project || state.saving || state.loading;
    document.querySelectorAll('[data-needs-project]').forEach(element => { element.disabled = locked; });
    $('#project-select').disabled = state.projects.length === 0 || state.loading || state.saving || state.importing;
    $('#new-project').disabled = state.loading || state.saving || state.importing;
    $('#media-picker').disabled = locked || state.importing;
}

function setControls() {
    enableProjectControls();
    const {track, clip, cue} = selection();
    const hasTimeline = timelineEnd() > 0;
    $('#undo-edit').disabled ||= state.undo.length === 0;
    $('#redo-edit').disabled ||= state.redo.length === 0;
    $('#render-preview').disabled ||= !hasTimeline;
    $('#show-export').disabled ||= !hasTimeline;
    $('#split-clip').disabled ||= !clip || track.locked || state.playhead <= clip.start_ms ||
        state.playhead >= clipEnd(clip);
    $('#delete-clip').disabled ||= !(clip || cue) || track.locked;
    $('#show-ripple-delete').disabled ||= !clip || track.locked;
    $('#scrubber').disabled = !state.project;
}

function mergeProject(project) {
    state.project = project;
    const row = {id: project.id, title: project.title, revision: project.revision};
    const index = state.projects.findIndex(item => item.id === project.id);
    if (index >= 0) state.projects[index] = row;
    else state.projects.unshift(row);
    if (!assetById(state.assetId)) state.assetId = null;
    const {track, clip, cue} = selection();
    if (!track) state.trackId = null;
    if (!clip && !cue) state.clipId = null;
}

function renderWorkspace() {
    $('#project-select').innerHTML = state.projects.length
        ? state.projects.map(item => `<option value="${escapeHTML(item.id)}">${escapeHTML(item.title)}</option>`).join('')
        : '<option value="">No projects</option>';
    if (state.project) $('#project-select').value = state.project.id;
    $('#editor-revision').textContent = state.project ? `Revision ${state.project.revision}` : '';
    $('#save-status').textContent = state.project ? 'Saved locally' : '';
    renderLibrary();
    renderInspector();
    renderTimeline();
    renderPreview();
    skillWorkbench?.refresh(state.jobs);
    renderJobs();
    setControls();
}

async function openProject(id) {
    if (state.loading || state.saving || state.importing) return;
    state.loading = true;
    setControls();
    try {
        const project = await api(projectPath('', id));
        changeProject(project);
        await refreshJobs();
    } finally {
        state.loading = false;
        setControls();
    }
}

function captions(format) {
    const tracks = state.project.timeline.tracks;
    const solo = tracks.some(track => track.kind === 'caption' && track.solo && !track.muted);
    const cues = tracks.filter(track =>
        track.kind === 'caption' && !track.muted && (!solo || track.solo)).flatMap(track => track.cues);
    if (!cues.length) throw new Error('There are no active captions to download.');
    const stamp = ms => {
        const clock = timecode(ms);
        const full = ms < 3600000 ? `00:${clock}` : clock.padStart(12, '0');
        return format === 'srt' ? full.replace('.', ',') : full;
    };
    const ordered = cues.toSorted((a, b) => a.start_ms - b.start_ms);
    const blocks = ordered.map((cue, index) => {
        const text = cue.text.split(/\r?\n/).filter(line => line.trim()).join('\n')
            .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
        return `${index + 1}\n${stamp(cue.start_ms)} --> ${stamp(cue.end_ms)}\n${text}`;
    });
    const body = (format === 'vtt' ? 'WEBVTT\n\n' : '') + blocks.join('\n\n') + '\n';
    const url = URL.createObjectURL(new Blob([body], {type: 'text/plain;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = `captions-r${state.project.revision}.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function ensureCaptionTrack(timeline, preferred) {
    let track = projectTrack(timeline, preferred);
    if (track?.kind === 'caption' && !track.locked) return track;
    track = timeline.tracks.find(row => row.kind === 'caption' && !row.locked);
    if (track) return track;
    track = newTrack('caption', 'Captions');
    timeline.tracks.push(track);
    return track;
}

async function applyJob(job) {
    if (!job?.result) return;
    if (job.kind === 'plan') {
        if (job.revision !== state.project.revision) throw new Error('Queue a proposal from the current revision.');
        showDialog('Review edit proposal', dialogForm('accept-plan',
            `<input type="hidden" name="proposal_id" value="${escapeHTML(job.id)}"><p class="edit-muted">${escapeHTML(job.result.summary || 'Review the proposed timeline changes.')}</p>
             <label>Proposed timeline <textarea class="field edit-plan-json" name="timeline" rows="12" spellcheck="false" required>${escapeHTML(JSON.stringify(job.result.timeline, null, 2))}</textarea></label>`,
            'Apply as new revision'));
        return;
    }
    if (job.kind === 'analyze') {
        const highlights = job.result.highlights;
        if (!highlights?.length) return;
        let track;
        await saveTimeline('Add visual highlights', timeline => {
            track = newTrack('video', `Highlights ${timeline.tracks.filter(row => row.name.startsWith('Highlights')).length + 1}`);
            let offset = 0;
            for (const range of highlights) {
                const asset = assetById(range.asset_id ?? job.asset_id);
                if (!asset) throw new Error('A source asset for these highlights is unavailable.');
                const start = range.output_start_ms ?? offset;
                track.clips.push({id: uid(), asset_id: asset.id, start_ms: start,
                    source_in_ms: range.source_start_ms, source_out_ms: range.source_end_ms, speed: 1,
                    fit: 'contain', opacity: 1, gain: 1});
                offset = start + range.source_end_ms - range.source_start_ms;
            }
            timeline.tracks.push(track);
        });
        selectItem(track.id, track.clips[0].id);
    }
    if (job.kind === 'transcribe') {
        const asset = assetById(job.asset_id);
        if (!asset) throw new Error('The source asset for this job is unavailable.');
        const {clip} = selection();
        if (clip?.asset_id !== asset.id) throw new Error('Select a timeline clip from the transcribed source first.');
        await saveTimeline('Add transcript captions', timeline => {
            const track = ensureCaptionTrack(timeline);
            const clipStart = clip.source_in_ms;
            const clipEndMs = clip.source_out_ms;
            const cues = job.result.cues.flatMap(cue => {
                const from = Math.max(clipStart, cue.start_ms);
                const to = Math.min(clipEndMs, cue.end_ms);
                if (from >= to) return [];
                const begin = clip.start_ms + outputMillis(from - clipStart, clip.speed);
                const end = clip.start_ms + outputMillis(to - clipStart, clip.speed);
                return begin < end && end <= timelineEnd(timeline)
                    ? [{id: uid(), start_ms: begin, end_ms: end, text: cue.text}] : [];
            });
            if (!cues.length) throw new Error('No transcript cues overlap the selected clip.');
            track.cues.push(...cues);
        });
    }
}

async function submitDialog(form) {
    const data = new FormData(form);
    if (form.id === 'project-create') {
        const project = await api(`${base}/projects`, {method: 'POST', body: {title: data.get('title').trim()}});
        changeProject(project);
    } else if (form.id === 'track-create') {
        const kind = data.get('kind');
        const track = newTrack(kind, data.get('name').trim() || clipTypes[kind]);
        await saveTimeline('Add track', timeline => { timeline.tracks.push(track); });
        selectItem(track.id, null, false);
    } else if (form.id === 'track-edit') {
        await saveTimeline('Rename track', timeline => {
            projectTrack(timeline, data.get('trackId')).name = data.get('name').trim();
        });
    } else if (form.id === 'caption-create') {
        const cue = {id: uid(), start_ms: milliseconds(data, 'start'), end_ms: milliseconds(data, 'end'),
            text: data.get('text').trim()};
        let track;
        await saveTimeline('Add caption', timeline => {
            track = ensureCaptionTrack(timeline, state.trackId);
            track.cues.push(cue);
        });
        selectItem(track.id, cue.id);
    } else if (form.id === 'marker-edit') {
        const marker = {id: data.get('marker_id') || uid(), time_ms: milliseconds(data, 'time'), label: data.get('label').trim()};
        await saveTimeline(data.get('marker_id') ? 'Edit marker' : 'Add marker', timeline => {
            timeline.markers = [...timeline.markers.filter(item => item.id !== marker.id), marker];
        });
        setPlayhead(marker.time_ms);
    } else if (form.id === 'revision-name') {
        await saveTimeline(data.get('label').trim(), () => {});
    } else if (form.id === 'preview-settings') {
        await enqueueJob('preview', {
            ...(data.has('range') ? {start_ms: milliseconds(data, 'start'), end_ms: milliseconds(data, 'end')} : {}),
            ...(data.get('backend') === 'hyperframes' ? {backend: 'hyperframes'} : {}),
        });
    } else if (form.id === 'export-project') {
        const backend = data.get('backend');
        await enqueueJob('render', backend === 'vaapi'
            ? {backend: 'ffmpeg', encoder: 'vaapi', gpu_lane: data.get('gpu_lane')}
            : {backend});
    } else if (form.id === 'proxy-settings') {
        await enqueueJob('proxy', {asset_id: data.get('asset'), proxy_size: Number(data.get('resolution'))});
    } else if (form.id === 'ripple-trim' || form.id === 'ripple-delete') {
        const trim = form.id === 'ripple-trim';
        const edit = {op: trim ? 'ripple_trim' : 'ripple_delete', clip_id: data.get('clip_id')};
        if (trim) Object.assign(edit, {
            source_in_ms: milliseconds(data, 'source-in'), source_out_ms: milliseconds(data, 'source-out'),
        });
        await saveEdit('/operations', trim ? 'Ripple trim' : 'Ripple delete', {edits: [edit], dry_run: false});
    } else if (form.id === 'speed-sections') {
        const edit = {op: 'speed_segments', clip_id: data.get('clip_id'), sections: [
            {source_out_ms: milliseconds(data, 'source-split'), speed: Number(data.get('speed-before'))},
            {source_out_ms: Number(data.get('source_end_ms')), speed: Number(data.get('speed-after'))},
        ]};
        await saveEdit('/operations', 'Set clip speed sections', {edits: [edit], dry_run: false});
    } else if (form.id === 'otio-import') {
        if (!(await importOtio(form))) return;
    } else if (form.id === 'telemetry-align') {
        await alignTelemetry(data);
        return;
    } else if (form.id === 'verify-export') {
        await enqueueJob('review', {source_job_id: data.get('job'), repair_gaps: data.has('repair-gaps'),
            vision: data.has('critic')});
    } else if (form.id === 'apply-flight-overlay') {
        const draft = state.flightOverlay;
        if (!draft || draft.project !== state.project.id || draft.revision !== state.project.revision) {
            throw new Error('The timeline changed. Align the log again to build a current overlay.');
        }
        await saveTimeline('Add flight telemetry overlay', () => draft.timeline);
        state.flightOverlay = null;
    } else if (form.id === 'add-review-note') {
        await api(projectPath('/review'), {method: 'POST', body: {revision: state.project.revision,
            time_ms: milliseconds(data, 'time'), body: data.get('body').trim()}});
        await showReview();
        return;
    } else if (form.id === 'accept-plan') {
        const job = state.jobs.find(item => item.id === data.get('proposal_id'));
        if (job?.revision !== state.project.revision) throw new Error('Queue a proposal from the current revision.');
        let proposed;
        try { proposed = JSON.parse(data.get('timeline')); }
        catch { throw new Error('The proposed timeline must be valid JSON.'); }
        if (proposed === null || typeof proposed !== 'object' || Array.isArray(proposed)) {
            throw new Error('The proposed timeline must be a JSON object.');
        }
        await saveTimeline('Apply edit proposal', () => proposed);
    }
    dialog.close();
}

async function renderDiagnostics() {
    const root = $('#diagnostics-content');
    root.textContent = 'Checking installed capabilities…';
    try {
        const result = await api(`${base}/capabilities`);
        setCapabilities(result);
        const rows = [
            ...Object.entries(result.core || {}).map(([name, detail]) => [name, detail]),
            ...Object.entries(result.optional || {}).map(([name, detail]) => [name, detail]),
        ];
        root.innerHTML = rows.map(([name, detail]) => {
            const installed = typeof detail === 'object' && detail !== null ? detail.available : detail;
            const status = detail?.status ||
                (installed === true ? 'Available' : installed === null ? 'Checked when queued' : 'Unavailable');
            return `<div class="edit-job"><div><h3>${escapeHTML(name)}</h3>
              ${detail?.detail ? `<small>${escapeHTML(detail.detail)}</small>` : ''}
              </div><span class="edit-muted">${escapeHTML(status)}</span></div>`;
        }).join('') || '<p class="edit-muted">No backend capability report was returned.</p>';
    } catch (error) {
        root.textContent = error.message;
    }
}

function setCapabilities(capabilities) {
    state.capabilities = capabilities;
    updateVisionControls($('#workflow-form'));
    $('[data-inspector=objects]').hidden = !capabilities.optional?.object_editing?.available;
    $('[data-inspector=motion]').hidden = !capabilities.optional?.motion_authoring?.available;
    $('#editing-skills-workbench').hidden = !capabilities.optional?.executable_skills?.available;
    renderPreview();
}

function selectInspector(name) {
    state.inspector = name;
    $('#inspector-tabs').querySelectorAll('button').forEach(item => {
        item.setAttribute('aria-pressed', String(item.dataset.inspector === name));
    });
    renderInspector();
}

function watchJob(job) {
    if (!job || job.state !== 'completed' || (!['preview', 'render'].includes(job.kind) &&
        !(job.kind === 'review' && job.result?.state === 'repair_ready'))) return;
    state.renderId = job.id;
    state.view = 'render';
    setPlayhead(job.result?.range?.start_ms ?? job.result?.start_ms ?? 0, false);
    renderPreview();
}

async function trackAction(trackId, action) {
    const track = projectTrack(state.project.timeline, trackId);
    if (!track || track.locked) return;
    await saveTimeline(action === 'remove' ? 'Remove track' : 'Reorder tracks', timeline => {
        const index = timeline.tracks.findIndex(item => item.id === trackId);
        if (action === 'remove') timeline.tracks.splice(index, 1);
        else {
            const next = index + (action === 'up' ? -1 : 1);
            if (next < 0 || next >= timeline.tracks.length) return;
            [timeline.tracks[index], timeline.tracks[next]] = [timeline.tracks[next], timeline.tracks[index]];
        }
    });
    if (action === 'remove') dialog.close();
    else showTrackOptions(trackId);
}

function inspectAsset(id, from = 0) {
    const asset = assetById(id);
    if (!asset) return;
    state.assetId = id;
    state.clipId = null;
    state.view = 'source';
    setPlayhead(from, false);
    renderLibrary();
    renderPreview();
    renderInspector();
    renderTimeline();
    setControls();
    seekSource();
}

function changeProject(project) {
    live?.close();
    Object.assign(state, {assetId: null, clipId: null, trackId: null, renderId: null, pendingPreview: null, playhead: 0,
        view: 'source', undo: [], redo: [], jobs: []});
    mergeProject(project);
    const url = new URL(window.location.href);
    url.searchParams.set('project', project.id);
    history.replaceState(null, '', url);
    renderWorkspace();
}

async function saveTimeline(label, mutate) {
    if (!state.project || state.saving || state.loading) return;
    const timeline = structuredClone(state.project.timeline);
    const updated = mutate(timeline) ?? timeline;
    if (updated.composition) {
        const pictures = new Set(updated.tracks.filter(track => ['video', 'caption'].includes(track.kind))
            .flatMap(track => [...track.clips, ...track.cues].map(clip => clip.id)));
        updated.composition.transforms = Object.fromEntries(Object.entries(updated.composition.transforms || {})
            .filter(([id]) => pictures.has(id)));
        const graphicIds = new Set(updated.composition.overlays.flatMap(layer => [layer.id, ...(layer.children || []).map(child => child.id)]));
        if (updated.composition.objects) updated.composition.objects = Object.fromEntries(
            Object.entries(updated.composition.objects).filter(([id]) => pictures.has(id) || graphicIds.has(id)));
        const motion = updated.composition.motion;
        if (motion) {
            const retained = new Set([...pictures, ...graphicIds, ...updated.tracks.flatMap(track => track.clips.map(clip => clip.id))]);
            motion.tracks = motion.tracks.filter(item => retained.has(item.target) || ['__camera', '__background'].includes(item.target));
            for (const key of ['effects', 'intermediates']) motion[key] = Object.fromEntries(
                Object.entries(motion[key] || {}).filter(([id]) => retained.has(id)));
            motion.cues = motion.cues.filter(item => !item.clip_id || retained.has(item.clip_id));
            const cues = new Set(motion.cues.map(item => item.id));
            motion.transitions = motion.transitions.filter(item => retained.has(item.outgoing) && retained.has(item.incoming) &&
                (!item.cue_id || cues.has(item.cue_id)));
            motion.ducks = motion.ducks.filter(item => retained.has(item.target));
        }
    }
    await saveEdit('/revisions', label, {timeline: updated});
}

async function saveEdit(endpoint, label, fields) {
    if (!state.project || state.saving || state.loading) return;
    const previous = state.project.revision;
    state.saving = true;
    $('#save-status').textContent = 'Saving…';
    setControls();
    try {
        const result = await api(projectPath(endpoint), {method: 'POST',
            body: {...fields, expected_revision: previous, label}});
        mergeProject(result);
        if (result.revision !== previous) {
            state.undo.push(previous);
            state.redo = [];
        }
        renderWorkspace();
    } catch (error) {
        $('#save-status').textContent = error.status === 409 ? 'Revision changed' : 'Edit could not be saved';
        if (error.status === 409 && liveView()) openLive(true).catch(report);
        throw error;
    } finally {
        state.saving = false;
        setControls();
    }
}

async function restoreRevision(revision, direction = 'history') {
    if (!state.project || state.saving || state.loading) return;
    const previous = state.project.revision;
    state.saving = true;
    setControls();
    try {
        const result = await api(projectPath('/restore'), {method: 'POST',
            body: {revision, expected_revision: previous}});
        mergeProject(result);
        if (direction === 'undo') {
            state.undo.pop();
            state.redo.push(previous);
        } else if (direction === 'redo') {
            state.redo.pop();
            state.undo.push(previous);
        } else if (result.revision !== previous) {
            state.undo.push(previous);
            state.redo = [];
        }
        renderWorkspace();
    } finally {
        state.saving = false;
        setControls();
    }
}

function renderLibrary() {
    const assets = state.project?.assets || [];
    $('#asset-count').textContent = String(assets.length);
    const empty = $('#media-empty');
    empty.hidden = assets.length > 0;
    empty.textContent = state.project ? 'Imported media will appear here.' : 'Create or open a project to import media.';
    $('#asset-list').innerHTML = assets.map(asset => {
        const title = escapeHTML(asset.name);
        const active = asset.id === state.assetId;
        const image = asset.kind === 'image' || asset.thumbnail
            ? projectPath(`/assets/${encodeURIComponent(asset.id)}/${asset.thumbnail ? 'thumbnail' : 'media'}`) : '';
        const icon = galleryThumbnail(image, asset.kind === 'audio' ? '♫' : '▶');
        const detail = asset.kind === 'image' ? `${asset.width} × ${asset.height}` : timecode(asset.duration_ms);
        return `<li class="edit-asset">
            <button type="button" class="edit-asset-select" data-asset="${escapeHTML(asset.id)}" aria-pressed="${active}" title="${title}">
              <span class="edit-asset-icon" aria-hidden="true">${icon}</span>
              <span><strong>${title}</strong><small>${escapeHTML(asset.kind)} · ${detail}</small></span>
            </button>
            <span class="edit-asset-controls">
              ${asset.kind === 'video' ? `<button type="button" class="edit-asset-add" data-proxy="${escapeHTML(asset.id)}" aria-label="Create editing proxy for ${title}" title="Create editing proxy">↘</button>` : ''}
              <button type="button" class="edit-asset-add" data-append="${escapeHTML(asset.id)}" aria-label="Add ${title} to timeline" title="Add to timeline">＋</button>
            </span>
          </li>`;
    }).join('');
}

function projectTrack(timeline, trackId) { return timeline.tracks.find(track => track.id === trackId); }

function newTrack(kind, name, id = uid()) {
    return {id, name, kind, muted: false, solo: false, locked: false, clips: [], cues: []};
}

async function appendAsset(asset) {
    if (!state.project || !asset) return;
    const kind = asset.kind === 'audio' ? 'audio' : 'video';
    let trackId = state.trackId;
    let clipId;
    await saveTimeline(`Add ${asset.name}`.slice(0, 100), timeline => {
        const selected = projectTrack(timeline, trackId);
        let track = selected?.kind === kind && !selected.locked ? selected
            : timeline.tracks.find(item => item.kind === kind && !item.locked);
        if (!track) {
            track = newTrack(kind, clipTypes[kind]);
            timeline.tracks.push(track);
        }
        clipId = uid();
        trackId = track.id;
        track.clips.push({id: clipId, asset_id: asset.id, start_ms: Math.max(0, ...track.clips.map(clipEnd)),
            source_in_ms: 0, source_out_ms: asset.kind === 'image' ? 3000 : asset.duration_ms,
            speed: 1, gain: 1, fit: 'contain', opacity: 1});
    });
    if (clipId) selectItem(trackId, clipId);
}

function renderTimeline() {
    const timeline = state.project?.timeline;
    const extent = timelineExtent();
    const scrubber = $('#scrubber');
    scrubber.max = String(extent);
    if (state.playhead > extent) state.playhead = extent;
    $('#edit-duration').textContent = timecode(timelineEnd(timeline));
    const scroller = $('#timeline-scroll');
    const motionLane = $('#motion-lane');
    const motionLabel = $('#motion-lane-label');
    scroller.after(motionLabel, motionLane);
    const scroll = [scroller.scrollLeft, scroller.scrollTop];
    const currentFocus = scroller.contains(document.activeElement) ? document.activeElement : null;
    const focusKeys = ['item', 'selectTrack', 'trackOptions', 'toggleTrack', 'marker'];
    const focusKey = focusKeys.find(key => currentFocus?.dataset[key]);
    if (!timeline) {
        scroller.innerHTML = '<p class="edit-muted edit-panel-empty">Your tracks and edits will appear here.</p>';
        paintPlayhead();
        return;
    }
    const zoom = Number($('#timeline-zoom').value);
    const ticks = Array.from({length: 11}, (_, index) => {
        const pos = index * 10;
        const time = timecode(extent * pos / 100);
        const offset = index === 0 ? '3px' : `${pos}%`;
        return `<span class="edit-tick${index === 10 ? ' end' : ''}" style="left:${offset}">${time.slice(0, -4)}</span>`;
    }).join('');
    const markers = timeline.markers.map(marker => `<button type="button" class="edit-marker"
      data-marker="${escapeHTML(marker.id)}" style="left:${100 * marker.time_ms / extent}%" title="${escapeHTML(marker.label)}"
      aria-label="Marker ${escapeHTML(marker.label)} at ${timecode(marker.time_ms)}"></button>`).join('');
    const tracks = timeline.tracks.map(track => {
        const labels = [['muted', 'M', 'Mute'], ['solo', 'S', 'Solo'], ['locked', 'L', 'Lock']];
        const toggles = labels.map(([key, label, title]) => `<button type="button" data-toggle-track="${key}"
             data-for-track="${escapeHTML(track.id)}" aria-pressed="${track[key]}" aria-label="${title} ${escapeHTML(track.name)}"
             title="${title} track">${label}</button>`).join('');
        const trackId = escapeHTML(track.id);
        const items = [...track.clips, ...track.cues].map(item => {
            const isCue = 'text' in item;
            const title = escapeHTML(isCue ? item.text : assetById(item.asset_id)?.name || 'Media');
            const end = isCue ? item.end_ms : clipEnd(item);
            const active = track.id === state.trackId && item.id === state.clipId;
            const duration = end - item.start_ms;
            return `<button type="button" class="edit-clip" data-item="${escapeHTML(item.id)}" data-for-track="${trackId}"
              data-kind="${track.kind}" style="left:${100 * item.start_ms / extent}%;width:${100 * duration / extent}%"
              aria-pressed="${active}" draggable="${!track.locked}"
              title="${title} · ${timecode(item.start_ms)}–${timecode(end)}">${title}</button>`;
        }).join('');
        return `<div class="edit-timeline-label">
          <div class="edit-track-name"><strong><button type="button" data-select-track="${trackId}" title="Select track">${escapeHTML(track.name)}</button></strong><small>${clipTypes[track.kind] || ''}</small></div>
          <div class="edit-track-buttons">${toggles}<button type="button" data-track-options="${trackId}" aria-label="Settings for ${escapeHTML(track.name)}" title="Track settings">⋯</button></div>
        </div>
        <div class="edit-lane" data-lane="${trackId}" aria-disabled="${track.locked}">
          ${items}<span class="edit-playline" aria-hidden="true"></span>
        </div>`;
    }).join('');
    scroller.innerHTML = `<div class="edit-timeline-grid" style="width:${zoom * 100}%">
      <div class="edit-timeline-label edit-ruler-label">TIMECODE</div>
      <div class="edit-lane edit-ruler" id="edit-ruler">${ticks}${markers}<span class="edit-playline" aria-hidden="true"></span></div>
      ${tracks}</div>${timeline.tracks.length ? '' : '<p class="edit-muted edit-panel-empty">Add a track or place media on the timeline.</p>'}`;
    $('#edit-ruler').after(motionLabel, motionLane);
    scroller.scrollLeft = scroll[0];
    scroller.scrollTop = scroll[1];
    if (focusKey) {
        const target = [...scroller.querySelectorAll('button')].find(button =>
            button.dataset[focusKey] === currentFocus.dataset[focusKey] && button.dataset.forTrack === currentFocus.dataset.forTrack);
        target?.focus({preventScroll: true});
    }
    paintPlayhead();
    motionEditor?.followSelection();
}

function paintPlayhead() {
    const fraction = 100 * state.playhead / timelineExtent();
    document.querySelectorAll('.edit-playline').forEach(line => { line.style.left = `${fraction}%`; });
    $('#scrubber').value = String(state.playhead);
    $('#scrubber').setAttribute('aria-valuetext', timecode(state.playhead));
    $('#playhead-time').textContent = timecode(state.playhead);
    const {track, clip} = selection();
    $('#split-clip').disabled = !clip || state.saving || state.loading || track.locked ||
        state.playhead <= clip.start_ms || state.playhead >= clipEnd(clip);
}

function setPlayhead(value, seek = true) {
    state.playhead = Math.max(0, Math.min(Math.round(value), timelineExtent()));
    paintPlayhead();
    motionEditor?.followSelection();
    if (seek) {
        if (liveView()) { live?.seek(state.playhead); return; }
        if (state.view !== 'render') seekSource();
        if (state.view !== 'source') seekRendered();
    }
}

function setMedia(el, src) {
    if (el.getAttribute('src') === src) return;
    if (src) el.setAttribute('src', src);
    else {
        el.removeAttribute('src');
        if (el instanceof HTMLMediaElement) el.load();
    }
}

function liveScene() {
    const {clip, cue} = selection();
    if (clip) return [clip.start_ms, clipEnd(clip)];
    if (cue) return [cue.start_ms, cue.end_ms];
    const marks = [0, ...state.project.timeline.markers.map(mark => mark.time_ms), timelineEnd()].sort((a, b) => a - b);
    return [marks.findLast(mark => mark <= state.playhead), marks.find(mark => mark > state.playhead) ?? timelineEnd()];
}

async function openLive(force = false) {
    liveModule ||= import('./live-composition.js');
    const module = await liveModule;
    if (!liveView() || !state.project) return;
    live ||= module.compositionPlayer({
        request: api, projectPath, getTime: () => state.playhead, onTime: ms => setPlayhead(ms, false), getScene: liveScene,
        onReload: async () => {
            const id = state.project.id;
            try {
                if (state.saving) return;
                const updated = await api(projectPath('', id));
                if (state.project?.id !== id || !liveView()) return;
                mergeProject(updated);
                renderWorkspace();
                await openLive(true);
            } catch (error) { report(error); }
        },
        onCompare: ({time, playing, rate}) => {
            if (state.view !== 'live-compare') return;
            const player = $('#render-video');
            const job = state.jobs.find(item => item.id === state.renderId);
            player.muted = true;
            const target = (time - (job?.result?.range?.start_ms ?? job?.result?.start_ms ?? 0)) / 1000;
            if (!playing || target < 0 || target >= player.duration) player.pause();
            if (!playing || Math.abs(player.currentTime - target) > .16) seekRendered();
            if (playing && target >= 0 && target < player.duration) {
                player.playbackRate = rate;
                if (player.paused) player.play().catch(() => {});
            }
        },
    });
    await live.load(state.project, force);
    if (state.capabilities?.optional?.object_editing?.available && liveView()) {
        const module = await import('./object-editor.js');
        objects ||= module.objectEditor({
            request: api, path: projectPath, project: () => state.project, player: () => live,
            openInspector: () => selectInspector('objects'), getTime: () => state.playhead,
            visible: () => liveView(), vision: () => Boolean(state.capabilities?.optional?.object_editing?.vision),
            jobRefresh: refreshJobs,
            commit: updated => {
                state.undo.push(state.project.revision);
                state.redo = [];
                mergeProject(updated);
                renderWorkspace();
            },
        });
        objects.sync();
        objects.jobs(state.jobs);
    }
    if (state.capabilities?.optional?.motion_authoring?.available && objects && liveView()) {
        const module = await import('./motion-editor.js');
        motionEditor ||= module.motionEditor({
            request: api, snapshot: () => live.snapshot(), project: () => state.project,
            getTime: () => state.playhead, seek: setPlayhead, selection: objects.selectedIds,
            active: () => state.inspector === 'motion', open: () => selectInspector('motion'),
            preview: async (edits, scope) => {
                await objects.motionPreview(edits, scope);
                motionEditor.sync();
            },
        });
        motionEditor.sync();
    }
}

function renderPreview() {
    const asset = assetById(state.assetId);
    const rendered = state.jobs.find(job => job.id === state.renderId && job.state === 'completed');
    if (state.view === 'compare' && (!asset || !rendered)) state.view = asset ? 'source' : 'render';
    if (state.view === 'render' && !rendered) state.view = 'source';
    if (state.view === 'live-compare' && !rendered) state.view = 'live';
    const showLive = liveView();
    const showSource = ['source', 'compare'].includes(state.view) && Boolean(asset);
    const showRender = ['render', 'compare', 'live-compare'].includes(state.view) && Boolean(rendered);
    $('#preview-mode').querySelectorAll('button').forEach(button => {
        const view = button.dataset.view;
        button.setAttribute('aria-pressed', String(view === state.view));
        button.disabled = view.startsWith('live')
            ? !state.capabilities?.optional?.live_composition?.available || !state.project ||
                timelineEnd() <= 0 || (view === 'live-compare' && !rendered)
            : (view !== 'render' && !asset) || (view !== 'source' && !rendered);
    });
    $('#preview-empty').hidden = showSource || showRender || showLive;
    $('#monitor-deck').hidden = !(showSource || showRender || showLive);
    $('#monitor-deck').classList.toggle('compare', ['compare', 'live-compare'].includes(state.view));
    $('#source-view').hidden = !showSource;
    $('#render-view').hidden = !showRender;
    $('#live-view').hidden = !showLive;
    $('#live-controls').hidden = !showLive;
    if (showLive) openLive().catch(report);
    else if (live?.isActive()) {
        live.close();
        objects?.sync();
        motionEditor?.sync();
    }
    $('#mark-live-region').hidden = !showLive || !state.capabilities?.optional?.object_editing?.available;
    if (state.project) {
        $('#preview-empty-title').textContent = 'Nothing selected';
        $('#preview-empty-detail').textContent = 'Select a source or render the timeline.';
    } else {
        $('#preview-empty-title').textContent = 'Start with your media';
        $('#preview-empty-detail').textContent = 'Open a project and import a file to begin editing.';
    }
    const media = asset ? projectPath(`/assets/${encodeURIComponent(asset.id)}/media`) : null;
    for (const kind of ['video', 'audio', 'image']) {
        const element = $(`#source-${kind}`);
        const show = asset?.kind === kind;
        element.hidden = !show;
        setMedia(element, show && !showLive ? media : null);
        if (!showSource && element instanceof HTMLMediaElement) element.pause();
    }
    const renderPlayer = $('#render-video');
    setMedia(renderPlayer, rendered && (!showLive || showRender) ? projectPath(`/jobs/${encodeURIComponent(rendered.id)}/media`) : null);
    if (state.view === 'live-compare') {
        renderPlayer.muted = true;
        renderPlayer.controls = false;
    } else if (!renderPlayer.controls) {
        renderPlayer.controls = true;
        renderPlayer.muted = false;
        renderPlayer.playbackRate = 1;
    }
    if (!showRender) renderPlayer.pause();
    const clip = selection().clip;
    const watchingClip = asset && clip?.asset_id === asset.id;
    const context = state.view === 'render' && rendered ? `Rendered revision ${rendered.revision}`
        : watchingClip ? `Source · ${asset.name}` : asset ? asset.name : 'Timeline playhead';
    $('#preview-context').textContent = showLive
        ? (showRender ? `Rendered revision ${rendered.revision}` :
            state.capabilities?.optional?.hyperframes?.available ? 'HyperFrames export available' : 'Live source playback · export runtime unavailable')
        : context;
}

function seekPlayer(element, time) {
    if (element.readyState < 1 || !Number.isFinite(element.duration)) return;
    const next = Math.max(0, Math.min(time / 1000, element.duration));
    if (Math.abs(element.currentTime - next) >= .009) element.currentTime = next;
}

function seekSource() {
    const asset = assetById(state.assetId);
    if (!asset || asset.kind === 'image') return;
    const clip = selection().clip;
    const time = clip?.asset_id === asset.id
        ? Math.max(clip.source_in_ms, Math.min(clip.source_out_ms,
            clip.source_in_ms + (state.playhead - clip.start_ms) * clip.speed)) : state.playhead;
    seekPlayer($(`#source-${asset.kind}`), time);
}

function seekRendered() {
    const job = state.jobs.find(item => item.id === state.renderId);
    seekPlayer($('#render-video'), state.playhead - (job?.result?.range?.start_ms ?? job?.result?.start_ms ?? 0));
}

function snapped(value, timeline, excludedId) {
    if (!$('#snap-timeline').checked) return Math.round(value);
    const fps = timeline.profile.fps;
    const frame = 1000 / fps;
    const boundaries = [0, state.playhead, ...timeline.markers.map(marker => marker.time_ms)];
    for (const track of timeline.tracks) {
        for (const clip of track.clips) {
            if (clip.id !== excludedId) boundaries.push(clip.start_ms, clipEnd(clip));
        }
        for (const cue of track.cues) {
            if (cue.id !== excludedId) boundaries.push(cue.start_ms, cue.end_ms);
        }
    }
    const edge = boundaries.reduce((best, candidate) =>
        Math.abs(candidate - value) < Math.abs(best - value) ? candidate : best, 0);
    return Math.abs(edge - value) <= Math.max(frame * 1.5, 45)
        ? edge : Math.round(Math.round(value / frame) * frame);
}

function timelinePosition(event, lane) {
    const bounds = lane.getBoundingClientRect();
    return Math.max(0, (event.clientX - bounds.left) / bounds.width * timelineExtent());
}

async function splitSelection() {
    const {track, clip} = selection();
    if (!clip || track.locked) return;
    const playhead = state.playhead;
    const cut = Math.round(clip.source_in_ms + (playhead - clip.start_ms) * clip.speed);
    if (cut <= clip.source_in_ms || cut >= clip.source_out_ms) {
        throw new Error('Move the playhead between the clip boundaries.');
    }
    const next = uid();
    await saveTimeline('Split clip', timeline => {
        const group = projectTrack(timeline, track.id);
        const original = group.clips.find(item => item.id === clip.id);
        const second = {...original, id: next, source_in_ms: cut};
        original.source_out_ms = cut;
        second.start_ms = clipEnd(original);
        group.clips.push(second);
    });
    selectItem(track.id, next);
}

async function deleteSelection() {
    const {track, clip, cue} = selection();
    if (!(clip || cue) || track.locked) return;
    await saveTimeline(cue ? 'Remove caption' : 'Remove clip', timeline => {
        const group = projectTrack(timeline, track.id);
        const field = cue ? 'cues' : 'clips';
        group[field] = group[field].filter(item => item.id !== state.clipId);
    });
}

function showRippleTrim() {
    const {track, clip} = selection();
    if (!clip || track.locked) return;
    const limits = {min: clip.source_in_ms / 1000, max: clip.source_out_ms / 1000};
    showDialog('Ripple trim clip', dialogForm('ripple-trim',
        `<input type="hidden" name="clip_id" value="${escapeHTML(clip.id)}">
         <p class="edit-muted">Shorten the source range and close the removed time across the timeline.</p>
         <div class="edit-form-pair">${numberField('Source in (s)', 'source-in', seconds(clip.source_in_ms), limits)}
         ${numberField('Source out (s)', 'source-out', seconds(clip.source_out_ms), limits)}</div>`, 'Apply ripple trim'));
}

function showRippleDelete() {
    const {track, clip} = selection();
    if (!clip || track.locked) return;
    showDialog('Ripple delete clip', dialogForm('ripple-delete',
        `<input type="hidden" name="clip_id" value="${escapeHTML(clip.id)}">
         <p class="edit-muted">Remove ${escapeHTML(assetById(clip.asset_id)?.name || 'this clip')} and close its time across the timeline. Audio, captions, and overlays follow the cut.</p>`, 'Apply ripple delete'));
}

function showSpeedSections() {
    const {track, clip} = selection();
    if (!clip || track.locked) return;
    const start = clip.source_in_ms;
    const end = clip.source_out_ms;
    if (end - start < 2) throw new Error('Choose a longer clip to split its speed.');
    showDialog('Set speed in two sections', dialogForm('speed-sections',
        `<input type="hidden" name="clip_id" value="${escapeHTML(clip.id)}">
         <input type="hidden" name="source_end_ms" value="${end}">
         ${numberField('Split at source time (s)', 'source-split', seconds(Math.round((start + end) / 2)),
           {min: (start + 1) / 1000, max: (end - 1) / 1000})}
         <div class="edit-form-pair">
           ${numberField('Speed before split (×)', 'speed-before', clip.speed, {min: .25, max: 4})}
           ${numberField('Speed after split (×)', 'speed-after', clip.speed, {min: .25, max: 4})}
         </div>`, 'Apply speed sections'));
}

function numberField(label, name, value, {min = 0, max = 14400, step = .001} = {}) {
    return `<label>${label}<input class="field" name="${name}" type="number" min="${min}" max="${max}" step="${step}"
      value="${escapeHTML(value)}" required></label>`;
}

function renderInspector() {
    const root = $('#inspector-content');
    root.hidden = ['objects', 'motion'].includes(state.inspector);
    $('#object-inspector').hidden = state.inspector !== 'objects';
    $('#motion-inspector').hidden = state.inspector !== 'motion';
    const review = $('#object-review');
    const host = $(state.inspector === 'motion' ? '#motion-inspector' : '#object-editor');
    if (review.parentNode !== host) host.prepend(review);
    if (state.inspector === 'motion') {
        motionEditor?.sync();
        return;
    }
    if (state.inspector === 'objects') {
        objects?.sync();
        return;
    }
    if (!state.project) {
        root.innerHTML = '<p class="edit-muted">Open a project to edit clip properties and output settings.</p>';
        return;
    }
    if (state.inspector === 'composition') {
        const composition = state.project.timeline.composition;
        const motion = (value, name = 'animation') => `<select name="${name}" class="field">${['none', 'fade', 'rise'].map(item =>
            `<option ${item === value ? 'selected' : ''}>${item}</option>`).join('')}</select>`;
        const transformFields = (value = {}) => `<div class="edit-form-pair">
            ${numberField('Position X', 'x', value.x ?? 0, {min: -1, max: 1, step: .01})}
            ${numberField('Position Y', 'y', value.y ?? 0, {min: -1, max: 1, step: .01})}
            ${numberField('Scale', 'scale', value.scale ?? 1, {min: .05, max: 4, step: .01})}
            ${numberField('Opacity', 'opacity', value.opacity ?? 1, {min: 0, max: 1, step: .01})}
          </div>`;
        const {track, clip} = selection();
        const layers = (composition?.overlays || []).map(item => `<details class="edit-module"><summary>${escapeHTML(item.text || item.kind)}</summary>
          <form id="live-layer-${escapeHTML(item.id)}" data-layer-id="${escapeHTML(item.id)}" class="edit-edit-form">
            ${item.kind === 'text' ? `<label>Layer text <textarea name="text" class="field" required maxlength="240">${escapeHTML(item.text)}</textarea></label>
                ${numberField('Font size (% of frame height)', 'font', Number((item.font_scale * 100).toFixed(3)), {min: 2, max: 18, step: .001})}` : ''}
            <label>Layer animation ${motion(item.animation)}</label>
            <div class="edit-form-pair">
              ${numberField('Layer start (s)', 'layer-start', seconds(item.start_ms), {max: timelineEnd() / 1000})}
              ${numberField('Layer end (s)', 'layer-end', seconds(item.end_ms), {max: timelineEnd() / 1000})}
            </div>
            ${transformFields(item.transform)}
            <button class="btn edit-button">Save layer</button>
            <button class="btn edit-button" type="button" data-remove-live-layer="${escapeHTML(item.id)}">Remove layer</button>
          </form></details>`).join('');
        root.innerHTML = `<form id="live-settings" class="edit-edit-form">
          <label>Composition background <input type="color" name="background" value="${escapeHTML(composition?.background || '#101216')}"></label>
          <label>Caption animation ${motion(composition?.caption_animation || 'none')}</label>
          <button class="btn edit-button">Save composition settings</button></form>
          ${track?.kind === 'video' && clip ? `<form id="live-transform" class="edit-edit-form">
            <h3>Selected clip transform</h3>${transformFields(composition?.transforms?.[clip.id])}
            <button class="btn edit-button" ${track.locked ? 'disabled' : ''}>Save transform</button></form>` : ''}
          <button type="button" class="btn edit-button" id="add-live-title" ${timelineEnd() ? '' : 'disabled'}>Add a title</button>
          ${layers}`;
        return;
    }
    if (state.inspector === 'settings') {
        const {width, height, fps} = state.project.timeline.profile;
        root.innerHTML = `<form id="profile-form" class="edit-edit-form">
          <label>Frame preset <select id="profile-preset" class="field">
            <option value="">Custom size</option><option value="1920,1080">Landscape · 1080p</option>
            <option value="1080,1920">Vertical · 1080p</option><option value="1080,1080">Square · 1080p</option>
            <option value="3840,2160">Landscape · 4K</option><option value="2160,3840">Vertical · 4K</option>
          </select></label>
          <div class="edit-form-pair">${numberField('Width', 'width', width, {min: 160, max: 3840, step: 2})}
            ${numberField('Height', 'height', height, {min: 160, max: 3840, step: 2})}</div>
          <label>Frames per second <select name="fps" class="field">${[24, 25, 30, 50, 60].map(rate =>
            `<option ${rate === fps ? 'selected' : ''}>${rate}</option>`).join('')}</select></label>
          <button class="btn edit-button">Save output settings</button>
        </form><button class="btn edit-button" type="button" id="import-otio">Import OTIO timeline</button>`;
        const preset = $('#profile-preset');
        const size = `${width},${height}`;
        if ([...preset.options].some(option => option.value === size)) preset.value = size;
        return;
    }
    if (state.inspector === 'workflow') {
        const options = state.project.assets.map(asset => `<option value="${escapeHTML(asset.id)}"
          ${asset.id === state.assetId ? ' selected' : ''}>${escapeHTML(asset.name)}</option>`).join('');
        const videos = state.project.assets.filter(asset => asset.kind === 'video');
        const extraOptions = videos.map(asset =>
            `<option value="${escapeHTML(asset.id)}">${escapeHTML(asset.name)}</option>`).join('');
        const musicOptions = state.project.assets.filter(asset => asset.kind === 'audio')
            .map(asset => `<option value="${escapeHTML(asset.id)}">${escapeHTML(asset.name)}</option>`).join('');
        root.innerHTML = `<form id="workflow-form" class="edit-edit-form">
          <label>Task <select name="kind" class="field">
            <option value="analyze">Find visual highlights</option>
            <option value="transcribe">Transcribe speech</option><option value="stabilize">Stabilize flight footage</option>
            <option value="beats">Analyze audio beats</option>
            <option value="plan-rules">Propose an edit using motion rules</option>
            <option value="plan-model">Propose an edit using the local model</option>
          </select></label>
          <label data-workflow-preset hidden>Edit preset <select name="workflow_preset" class="field" disabled>
            <option value="">Custom · current output settings</option>${Object.entries(editPresets).map(([id, preset]) =>
                `<option value="${id}">${preset.name}</option>`).join('')}
          </select></label><p data-preset-summary class="edit-muted" hidden></p>
          <label data-workflow-source>Source <select name="asset_id" class="field"><option value="">No source selected</option>${options}</select></label>
          <fieldset data-task="visual"><legend>Motion analysis</legend>
            ${videos.length > 1 ? `<label>Additional videos (up to 3)
              <select name="additional_assets" class="field" multiple size="4">${extraOptions}</select></label>` : ''}
            <label>Style <select name="style" class="field"><option value="cinematic">Cinematic</option><option value="freestyle">FPV freestyle</option><option value="travel">Travel</option><option value="reel">Reel</option><option value="raw-highlight">Raw highlights</option></select></label>
            <label>Shot order <select name="sequence" class="field"><option value="source">Source order</option>
              <option value="rank">Highest scoring first</option></select></label>
            ${numberField('Target length (s)', 'target', 30, {min: .5, max: 300, step: .1})}
            <label class="edit-check"><input type="checkbox" name="vision" disabled> Use local vision to rank shots</label>
            <details data-flight-ranges><summary>Keep or reject ranges on the primary source</summary>
              <label>Must keep (source seconds) <textarea class="field" name="must_keep" rows="2" placeholder="1.5–4.0"></textarea></label>
              <label>Reject (source seconds) <textarea class="field" name="reject" rows="2" placeholder="5–7.25"></textarea></label>
            </details>
            ${musicOptions ? `<label data-music-source>Music for beat placement <select name="music_asset_id" class="field">
              <option value="">No music</option>${musicOptions}</select></label>` : ''}
          </fieldset>
          <fieldset data-task="stabilize" hidden><legend>Translation-only stabilization</legend>
            <label>Strength <select class="field" name="strength"><option value="light">Light</option><option value="medium">Medium</option><option value="strong">Strong</option></select></label>
            ${numberField('Crop (%)', 'crop_percent', 4, {min: 2, max: 16, step: 1})}
            <label class="edit-check"><input type="checkbox" name="allow_8bit"> Allow conversion from higher bit-depth SDR to 8-bit</label>
            <p class="edit-muted">Creates a new source and preserves camera roll. Use only when the recording needs optical correction.</p>
          </fieldset>
          <fieldset data-task="transcribe" hidden><legend>Speech</legend>
            <label>Provider <select name="provider" class="field"><option value="faster-whisper">faster-whisper</option><option value="whisper.cpp">whisper.cpp</option></select></label>
            <label>Language code <input class="field" name="language" value="auto" pattern="(auto|[a-z]{2,3})" maxlength="4" required></label>
            <label class="edit-check"><input type="checkbox" name="translate"> Translate to English</label>
          </fieldset>
          <fieldset data-task="plan-model" hidden><legend>Local model</legend>
            <label>Model for this edit <select name="planner_model" class="field"><option value="">Workspace default</option></select></label>
            <label>Quality <select name="depth" class="field"><option value="fast">Fast</option><option value="professional">Professional</option><option value="studio">Studio</option></select></label>
            <label>Scope <select name="scope" class="field"><option value="timeline">Whole timeline</option><option value="clip" ${selection().clip ? '' : 'disabled'}>Selected clip</option></select></label>
            <label>Edit brief <textarea name="brief" class="field" maxlength="2500" rows="3" placeholder="Keep the opening reveal and tighten the cut."></textarea></label>
            <label class="edit-check" data-model-vision><input type="checkbox" name="vision" disabled> Include local vision evidence</label>
          </fieldset>
          <p class="edit-muted" data-workflow-hint hidden></p>
          <button class="btn edit-button">Queue task</button>
        </form>
        <p class="edit-muted">Open a completed job to inspect its results and apply it to the timeline.</p>
        <button type="button" id="telemetry-import" class="btn edit-button">Align flight telemetry</button>
        <form id="skill-search" class="edit-edit-form">
          <label>Find reviewed skills <input class="field" type="search" name="query" maxlength="512" placeholder="Motion, shorts, diagrams…"></label>
          <button class="btn edit-button">Search skills</button>
        </form><div id="skills-results" aria-live="polite"></div>`;
        const form = root.querySelector('#workflow-form');
        if (state.workflowTask) form.elements.kind.value = state.workflowTask;
        syncWorkflow(form);
        return;
    }
    const {track, clip, cue} = selection();
    if (cue) {
        root.innerHTML = `<h3>Caption</h3><form id="cue-edit" class="edit-edit-form">
          <label>Text <textarea class="field" name="text" maxlength="240" required rows="3" ${track.locked ? 'disabled' : ''}>${escapeHTML(cue.text)}</textarea></label>
          <div class="edit-form-pair">${numberField('Start (s)', 'start', seconds(cue.start_ms))}
            ${numberField('End (s)', 'end', seconds(cue.end_ms))}</div>
          <button class="btn edit-button" ${track.locked ? 'disabled' : ''}>Save caption</button>
        </form>`;
        if (track.locked) root.querySelectorAll('input').forEach(input => { input.disabled = true; });
        return;
    }
    if (!clip) {
        root.innerHTML = track ? `<h3>${escapeHTML(track.name)}</h3>
          <p class="edit-muted">Select an item on this track to change its properties.</p>
          <button class="btn edit-button" type="button" data-track-options="${escapeHTML(track.id)}">Track settings</button>`
            : '<p class="edit-muted">Select a timeline clip or caption to edit it.</p>';
        return;
    }
    const asset = assetById(clip.asset_id);
    const {x, y, width, height} = clip.crop || {x: 0, y: 0, width: 1, height: 1};
    const sourceMax = asset?.kind === 'image' ? 3600 : (asset?.duration_ms ?? 14400000) / 1000;
    const hudControls = track.kind === 'video' && asset?.kind === 'video' && !asset.rotation &&
        asset.width >= 320 && asset.width * 9 === asset.height * 16;
    const targets = state.project.timeline.tracks.filter(item => item.id === track.id ||
        (!item.locked && (item.kind === track.kind || (item.kind === 'audio' && asset?.has_audio)
            || (item.kind === 'video' && ['video', 'image'].includes(asset?.kind)))));
    const optionTags = targets.map(item => `<option value="${escapeHTML(item.id)}"
      ${item.id === track.id ? 'selected' : ''}>${escapeHTML(item.name)} · ${escapeHTML(item.kind)}</option>`).join('');
    const streamOptions = Array.from({length: asset?.audio_streams || 0}, (_, index) =>
        `<option value="${index}" ${index === clip.audio_stream ? 'selected' : ''}>Audio stream ${index + 1}</option>`).join('');
    root.innerHTML = `<h3>${escapeHTML(asset?.name || 'Clip')}</h3>
      ${track.locked ? '<p class="edit-muted">Unlock the track to edit this clip.</p>' : ''}
      <form id="clip-edit" class="edit-edit-form">
        <label>Track <select name="track" class="field">${optionTags}</select></label>
        <div class="edit-form-pair">
          ${numberField('Start (s)', 'start', seconds(clip.start_ms))}
          ${numberField('Speed (×)', 'speed', clip.speed, {min: .25, max: 4})}
          ${numberField('Source in (s)', 'source-in', seconds(clip.source_in_ms), {max: sourceMax})}
          ${numberField('Source out (s)', 'source-out', seconds(clip.source_out_ms), {max: sourceMax})}
        </div>
        ${asset?.has_audio ? `<div class="edit-form-pair">
          ${numberField('Gain (×)', 'gain', clip.gain, {min: 0, max: 4})}
          ${streamOptions ? `<label>Audio stream <select class="field" name="audio-stream">${streamOptions}</select></label>` : ''}
        </div>` : ''}
        <div class="edit-form-pair">
          ${numberField('Fade in (s)', 'fade-in', seconds(clip.fade_in_ms ?? 0))}
          ${numberField('Fade out (s)', 'fade-out', seconds(clip.fade_out_ms ?? 0))}
        </div>
        ${track.kind === 'video' ? `<div class="edit-form-pair"><label>Framing <select name="fit" class="field">
          <option value="contain">Fit</option><option value="cover" ${clip.fit === 'cover' ? 'selected' : ''}>Fill</option></select></label>
          ${numberField('Opacity', 'opacity', clip.opacity, {max: 1})}</div>
          <details ${clip.grade ? 'open' : ''}><summary>Color adjustments</summary>
            <div class="edit-form-pair">
              ${numberField('Brightness', 'brightness', clip.grade?.brightness ?? 0, {min: -.25, max: .25, step: 'any'})}
              ${numberField('Contrast (×)', 'contrast', clip.grade?.contrast ?? 1, {min: .5, max: 1.5, step: 'any'})}
              ${numberField('Saturation (×)', 'saturation', clip.grade?.saturation ?? 1, {min: 0, max: 2, step: 'any'})}
            </div>
          </details>
          <details ${clip.crop ? 'open' : ''}><summary>Source crop</summary>
            <fieldset>
              <label class="edit-check"><input name="crop" type="checkbox" ${clip.crop ? 'checked' : ''}> Crop source</label>
              <div class="edit-form-pair">
                ${numberField('Left', 'crop-x', x, {max: .95})}${numberField('Top', 'crop-y', y, {max: .95})}
                ${numberField('Width', 'crop-width', width, {min: .05, max: 1})}
                ${numberField('Height', 'crop-height', height, {min: .05, max: 1})}
              </div>
              <p class="edit-muted">Use fractions of the source frame.</p>
            </fieldset>
          </details>` : ''}
        ${hudControls ? `<label>FPV HUD cleanup <select name="hud-cleanup" class="field">
          <option value="">Keep original telemetry</option>
          <option value="dji-centered" ${clip.hud_cleanup === 'dji-centered' ? 'selected' : ''}>Clean centered readout</option>
          <option value="dji-right" ${clip.hud_cleanup === 'dji-right' ? 'selected' : ''}>Clean right-side readout</option>
          </select></label>
          <p class="edit-muted">DJI DVR presets. Check a rendered preview for softened detail behind the HUD.</p>` : ''}
        <div class="edit-actions-row"><button class="btn edit-button">Save clip</button>
          <button type="button" id="show-ripple-trim" class="btn edit-button">Ripple trim</button>
          <button type="button" id="show-speed-sections" class="btn edit-button">Speed sections</button></div>
      </form>`;
    if (track.locked) root.querySelectorAll('input, select, button').forEach(input => { input.disabled = true; });
}

async function saveProperties(form) {
    if (['live-settings', 'live-transform'].includes(form.id) || form.dataset.layerId) {
        const fields = new FormData(form);
        const transform = Object.fromEntries(['x', 'y', 'scale', 'opacity'].map(name => [name, Number(fields.get(name))]));
        const clip = selection().clip;
        await saveTimeline('Update composition properties', timeline => {
            const composition = timeline.composition ||= {schema_version: 1, overlays: [], transforms: {}};
            if (form.id === 'live-settings') {
                composition.background = fields.get('background');
                composition.caption_animation = fields.get('animation');
            } else if (form.id === 'live-transform' && clip) {
                composition.transforms[clip.id] = {...composition.transforms[clip.id], ...transform};
            } else {
                const layer = composition.overlays.find(item => item.id === form.dataset.layerId);
                if (!layer) throw new Error('Composition layer is no longer available.');
                layer.transform = {...layer.transform, ...transform};
                layer.animation = fields.get('animation');
                layer.start_ms = milliseconds(fields, 'layer-start');
                layer.end_ms = milliseconds(fields, 'layer-end');
                if (fields.has('text')) {
                    layer.text = fields.get('text');
                    layer.font_scale = Number(fields.get('font')) / 100;
                }
            }
        });
        return;
    }
    const data = new FormData(form);
    const {track, clip, cue} = selection();
    if (form.id === 'profile-form') {
        await saveTimeline('Set output profile', timeline => {
            timeline.profile = {width: Number(data.get('width')), height: Number(data.get('height')), fps: Number(data.get('fps'))};
        });
    }
    if (form.id === 'cue-edit' && cue && !track.locked) {
        await saveTimeline('Edit caption', timeline => {
            const current = projectTrack(timeline, track.id).cues.find(item => item.id === cue.id);
            Object.assign(current, {start_ms: milliseconds(data, 'start'),
                end_ms: milliseconds(data, 'end'), text: data.get('text').trim()});
        });
    }
    if (form.id === 'clip-edit' && clip && !track.locked) {
        const target = data.get('track');
        const sourceIn = milliseconds(data, 'source-in');
        const sourceOut = milliseconds(data, 'source-out');
        const speed = Number(data.get('speed'));
        const fadeIn = milliseconds(data, 'fade-in');
        const fadeOut = milliseconds(data, 'fade-out');
        if (sourceOut <= sourceIn) throw new Error('Source out must follow source in.');
        if (fadeIn + fadeOut > outputMillis(sourceOut - sourceIn, speed)) {
            throw new Error('Combined fades must fit within the edited clip duration.');
        }
        await saveTimeline('Edit clip', timeline => {
            const previousTrack = projectTrack(timeline, track.id);
            const current = previousTrack.clips.find(item => item.id === clip.id);
            Object.assign(current, {start_ms: milliseconds(data, 'start'), source_in_ms: sourceIn,
                source_out_ms: sourceOut, speed, fade_in_ms: fadeIn, fade_out_ms: fadeOut});
            if (data.has('gain')) current.gain = Number(data.get('gain'));
            if (data.has('audio-stream')) current.audio_stream = Number(data.get('audio-stream'));
            if (data.has('fit')) {
                current.fit = data.get('fit');
                current.opacity = Number(data.get('opacity'));
                current.crop = data.has('crop') ? {x: Number(data.get('crop-x')), y: Number(data.get('crop-y')),
                    width: Number(data.get('crop-width')), height: Number(data.get('crop-height'))} : null;
                current.grade = {brightness: Number(data.get('brightness')), contrast: Number(data.get('contrast')),
                    saturation: Number(data.get('saturation'))};
            }
            if (data.has('hud-cleanup')) current.hud_cleanup = data.get('hud-cleanup') || null;
            if (target !== track.id) {
                previousTrack.clips = previousTrack.clips.filter(item => item.id !== clip.id);
                const nextTrack = projectTrack(timeline, target);
                if (nextTrack.kind === 'audio') delete current.hud_cleanup;
                nextTrack.clips.push(current);
            }
        });
        selectItem(target, clip.id, false);
    }
}

function showDialog(title, body) {
    dialogContent.innerHTML = `<h2>${escapeHTML(title)}</h2><p class="edit-dialog-error" role="alert" hidden></p>${body}`;
    if (!dialog.open) dialog.showModal();
    dialogContent.querySelector('[autofocus]')?.focus();
}

function dialogForm(id, body, submitLabel) {
    return `<form id="${id}" class="edit-dialog-form">${body}
       <button class="btn primary edit-button">${escapeHTML(submitLabel)}</button></form>`;
}

function showNewProject() {
    showDialog('New project', dialogForm('project-create',
        '<label>Project name <input class="field" name="title" maxlength="160" required autofocus></label>', 'Create project'));
}

function syncWorkflow(form) {
    const kind = form.elements.kind.value;
    state.workflowTask = kind;
    const panel = ['analyze', 'plan-rules'].includes(kind) ? 'visual' : kind;
    const seedModel = kind === 'plan-model' && !timelineEnd();
    form.querySelectorAll('[data-task]').forEach(fieldset => {
        fieldset.hidden = panel !== fieldset.dataset.task && !(seedModel && fieldset.dataset.task === 'visual');
        fieldset.disabled = fieldset.hidden;
    });
    form.querySelector('[data-workflow-source]').hidden = kind === 'plan-model' && !seedModel;
    form.elements.asset_id.disabled = kind === 'plan-model' && !seedModel;
    form.querySelector('[data-model-vision]').hidden = seedModel;
    updateVisionControls(form);
    const presets = form.querySelector('[data-workflow-preset]');
    presets.hidden = !(seedModel || (kind === 'plan-rules' && !timelineEnd()));
    form.elements.workflow_preset.disabled = presets.hidden;
    updatePresetSummary(form);
    const music = form.querySelector('[data-music-source]');
    if (music) {
        music.hidden = presets.hidden;
        music.querySelector('select').disabled = music.hidden;
    }
    const ranges = form.querySelector('[data-flight-ranges]');
    ranges.hidden = !['plan-rules', 'analyze'].includes(kind);
    ranges.querySelectorAll('textarea').forEach(control => { control.disabled = ranges.hidden; });
    const hint = form.querySelector('[data-workflow-hint]');
    hint.textContent = kind === 'plan-rules' ? 'Assemble highlights into a blank timeline. For an existing edit, use visual highlight analysis and add a highlight track.'
        : seedModel ? 'Choose up to four videos. A soundtrack sets the cut timing before the model refines the shots.' : '';
    hint.hidden = !hint.textContent;
    if (kind === 'plan-model') listWorkflowModels(form);
}

function updatePresetSummary(form) {
    const summary = form.querySelector('[data-preset-summary]');
    const select = form.elements.workflow_preset;
    const preset = editPresets[select.value];
    summary.hidden = select.disabled || !preset;
    if (preset) {
        const {width, height, fps} = preset.profile;
        summary.textContent = `${width} × ${height} · ${fps} fps · ${preset.target}s starting target. Output settings apply with the proposal.`;
    }
}

function applyWorkflowPreset(form) {
    const preset = editPresets[form.elements.workflow_preset.value];
    if (preset) {
        form.elements.style.value = preset.style;
        form.elements.target.value = preset.target;
        form.elements.sequence.value = preset.sequence;
        if (!form.elements.brief.value.trim() || form.elements.brief.value === form.dataset.presetBrief) {
            form.elements.brief.value = preset.brief;
            form.dataset.presetBrief = preset.brief;
        }
    }
    updatePresetSummary(form);
}

async function listWorkflowModels(form) {
    const select = form.elements.planner_model;
    if (select.dataset.loading) return;
    select.dataset.loading = 'true';
    try {
        const status = await api('/api/llm');
        const selected = select.value;
        select.replaceChildren(new Option(status.model ? `Workspace default · ${status.model}` : 'Workspace default', ''));
        for (const model of status.models || []) select.add(new Option(model.id, model.id));
        if ([...select.options].some(option => option.value === selected)) select.value = selected;
        if (!status.connected) select.title = 'Connect Dual GPU Studio in Settings to choose an installed model.';
    } catch {
        select.title = 'The local model catalog could not be loaded. Check Studio settings.';
    } finally {
        delete select.dataset.loading;
    }
}

function updateVisionControls(form) {
    if (!form) return;
    const vision = state.capabilities?.optional?.vision;
    const configured = vision?.configured ?? (vision?.available === true || vision?.available === null);
    for (const option of form.querySelectorAll('[name="vision"]')) {
        option.disabled = !configured || Boolean(option.parentElement?.hidden);
        option.title = configured ? '' : (vision?.detail || 'Configure a local vision model to use this option.');
        if (!configured) option.checked = false;
    }
}

async function runWorkflow(form) {
    const data = new FormData(form);
    const selected = data.get('kind');
    const kind = selected.startsWith('plan') ? 'plan' : selected;
    const mode = kind === 'plan' ? selected.slice(5) : null;
    const model = mode === 'model';
    const motion = kind === 'analyze' || mode === 'rules' || (model && !timelineEnd());
    const asset = assetById(data.get('asset_id'));
    const additional = motion ? data.getAll('additional_assets') : [];
    if (!asset && !model && !additional.length) throw new Error('Select a source asset first.');
    if (motion && asset && asset.kind !== 'video') {
        throw new Error('Visual highlight analysis requires video.');
    }
    if (mode === 'rules' && timelineEnd()) throw new Error('Start a blank timeline to assemble highlights. Use visual highlight analysis to add a track to an edit.');
    if (['transcribe', 'beats'].includes(kind) && !asset.has_audio) {
        throw new Error('Select a source that has audio.');
    }
    const options = asset ? {asset_id: asset.id} : {};
    if (kind === 'stabilize') {
        if (asset?.kind !== 'video') throw new Error('Choose a video to stabilize.');
        Object.assign(options, {strength: data.get('strength'), crop_percent: Number(data.get('crop_percent')),
            allow_8bit: data.has('allow_8bit')});
    }
    if (kind === 'analyze' || mode === 'rules') {
        const parseRanges = name => String(data.get(name) || '').split(/\r?\n/).filter(value => value.trim()).map(line => {
            const pair = /^\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*$/.exec(line);
            if (!pair) throw new Error('Enter one range in seconds per line, such as 1.5–4.0.');
            return pair.slice(1).map(value => Math.round(Number(value) * 1000));
        });
        const must_keep = parseRanges('must_keep'), reject = parseRanges('reject');
        if (must_keep.length || reject.length) {
            if (!asset) throw new Error('Select the primary source for keep and reject ranges.');
            options.source_ranges = {[asset.id]: {must_keep, reject}};
        }
    }
    if (mode) options.mode = mode;
    if (model) {
        options.brief = (data.get('brief') || '').trim();
        if (!options.brief) throw new Error('Enter an edit brief first.');
        options.depth = data.get('depth');
        if (data.get('planner_model')) options.planner_model = data.get('planner_model');
        if (data.get('scope') === 'clip') {
            const clip = selection().clip;
            if (!clip) throw new Error('Select a clip before proposing a clip-scoped edit.');
            options.clip_id = clip.id;
        }
    }
    if (motion) {
        options.style = data.get('style');
        options.target_ms = milliseconds(data, 'target');
        if (data.get('sequence') === 'rank') options.chronological = false;
        const sources = [...new Set([...(asset ? [asset.id] : []), ...additional])];
        if (sources.length > 4) throw new Error('Select up to four source videos.');
        if (sources.length > 1 || (!asset && sources.length)) {
            delete options.asset_id;
            options.asset_ids = sources;
        }
        if (mode && data.get('music_asset_id')) options.music_asset_id = data.get('music_asset_id');
        const preset = editPresets[data.get('workflow_preset')];
        if (mode && preset) options.plan_profile = preset.profile;
    }
    if (data.has('vision')) options.vision = true;
    if (kind === 'transcribe') {
        options.provider = data.get('provider');
        options.language = data.get('language');
        options.translate = data.has('translate');
    }
    await enqueueJob(kind, options);
}

function showOtioImport() {
    showDialog('Import OTIO timeline', dialogForm('otio-import',
        `<p class="edit-muted">Import the referenced originals into this project first. Match each relative reference to an imported asset. The imported edit saves a new revision.</p>
         <label>OTIO document <input type="file" class="field" name="document" accept=".otio,application/json" required autofocus></label>
         <div id="otio-map" class="edit-edit-form"></div>`, 'Import timeline'));
}

async function prepareOtioForm(form) {
    const file = form.elements.document.files[0];
    const container = form.querySelector('#otio-map');
    container.replaceChildren();
    if (!file) return;
    if (file.size > 2_000_000) throw new Error('Choose an OTIO file below 2 MB.');
    let root;
    try { root = JSON.parse(await file.text()); }
    catch { throw new Error('Choose an OTIO file containing JSON.'); }
    if (form.elements.document.files[0] !== file) return;
    const refs = new Set();
    const pending = [root];
    while (pending.length) {
        const value = pending.pop();
        if (!value || typeof value !== 'object') continue;
        if (value.OTIO_SCHEMA === 'Clip.2' || value.OTIO_SCHEMA === 'Clip.1') {
            const ref = value.media_references?.[value.active_media_reference_key] || value.media_reference;
            if (typeof ref?.target_url === 'string') refs.add(ref.target_url);
        }
        for (const child of Object.values(value)) {
            if (child && typeof child === 'object') pending.push(child);
        }
    }
    if (!refs.size || refs.size > 96) throw new Error('Choose an OTIO timeline with up to 96 external media references.');
    const rows = [...refs].map(ref => {
        const fileName = ref.split('/').at(-1);
        const options = state.project.assets.map(asset => `<option value="${escapeHTML(asset.id)}"
            ${asset.name === fileName || fileName.startsWith(`${asset.id}.`) ? ' selected' : ''}>${escapeHTML(asset.name)}</option>`).join('');
        return `<label>${escapeHTML(ref)}<select name="asset-map" class="field" data-ref="${escapeHTML(ref)}" required>
          <option value="">Choose an imported asset</option>${options}</select></label>`;
    });
    container.innerHTML = rows.join('');
    form.dataset.referencesReady = 'true';
}

async function importOtio(form) {
    const file = form.elements.document.files[0];
    if (!file || !form.dataset.referencesReady) throw new Error('Select a valid OTIO document with mapped media.');
    const previous = state.project.revision;
    const mediaMap = Object.fromEntries([...form.querySelectorAll('[data-ref]')].map(select => [select.dataset.ref, select.value]));
    const result = await api(projectPath('/import-otio'), {method: 'POST',
        body: {expected_revision: previous, document: await file.text(), media_map: mediaMap}});
    state.undo.push(previous);
    state.redo = [];
    mergeProject(result.project);
    renderWorkspace();
    if (result.losses?.length) {
        showDialog('OTIO interchange report', `<pre class="edit-interchange-report">${escapeHTML(JSON.stringify(result.losses, null, 2))}</pre>`);
        return false;
    }
    return true;
}

function showTelemetry() {
    const {clip} = selection();
    const options = state.project.assets.filter(asset => asset.kind === 'video').map(asset =>
        `<option value="${escapeHTML(asset.id)}" ${asset.id === state.assetId ? ' selected' : ''}>${escapeHTML(asset.name)}</option>`).join('');
    if (!options) throw new Error('Import a video before aligning flight telemetry.');
    showDialog('Align flight telemetry', dialogForm('telemetry-align',
        `<label>Video <select class="field" name="asset" required>${options}</select></label>
         <label>Log <input type="file" class="field" name="telemetry" accept=".csv,.gpx" required></label>
         ${numberField('Offset (s)', 'offset', 0, {min: -604800, max: 604800, step: .001})}
         <details><summary>Two-point drift alignment</summary><div class="edit-form-pair">
           <label>Log anchor 1 (s) <input type="number" class="field" name="log1" min="0" max="14400" step=".001"></label>
           <label>Video anchor 1 (s) <input type="number" class="field" name="video1" min="0" max="14400" step=".001"></label>
           <label>Log anchor 2 (s) <input type="number" class="field" name="log2" min="0" max="14400" step=".001"></label>
           <label>Video anchor 2 (s) <input type="number" class="field" name="video2" min="0" max="14400" step=".001"></label>
         </div></details>
         <label class="edit-check"><input type="checkbox" name="include-location"> Include precise location in the report</label>
         ${clip && assetById(clip.asset_id)?.kind === 'video' ? `<input type="hidden" name="clip_id" value="${escapeHTML(clip.id)}">
           <label>Overlay fields for the selected clip <select name="overlay" multiple class="field" size="4">
             <option value="speed_mps">Recorded speed</option><option value="altitude_m">Recorded altitude</option>
             <option value="baro_altitude_m">Barometer altitude</option><option value="battery_v">Battery</option>
             <option value="rssi_dbm">Signal strength</option><option value="throttle_percent">Throttle</option>
             <option value="link_quality_percent">Link quality</option></select></label>` : ''}`, 'Align local log'));
}

async function alignTelemetry(data) {
    const file = data.get('telemetry');
    const format = file.name.split('.').at(-1).toLowerCase();
    if (!['csv', 'gpx'].includes(format) || file.size > 1_000_000) throw new Error('Choose a CSV or GPX log below 1 MB.');
    const anchorFields = ['log1', 'video1', 'log2', 'video2'];
    const body = {asset_id: data.get('asset'), format, document: await file.text(),
        offset_ms: milliseconds(data, 'offset'), include_location: data.has('include-location')};
    if (anchorFields.some(name => data.get(name) !== '')) {
        if (anchorFields.some(name => data.get(name) === '')) throw new Error('Enter all four times to use two-point alignment.');
        body.anchors = [[milliseconds(data, 'log1'), milliseconds(data, 'video1')],
            [milliseconds(data, 'log2'), milliseconds(data, 'video2')]];
    }
    const fields = data.getAll('overlay');
    if (fields.length) {
        if (fields.length > 4) throw new Error('Choose up to four recorded overlay fields.');
        Object.assign(body, {expected_revision: state.project.revision, clip_id: data.get('clip_id'), overlay_fields: fields});
    }
    const result = await api(projectPath('/telemetry'), {method: 'POST', body});
    const {overlay_timeline, overlay_revision, records, ...summary} = result;
    state.flightOverlay = overlay_timeline ? {project: state.project.id, revision: overlay_revision, timeline: overlay_timeline} : null;
    const apply = overlay_timeline ? dialogForm('apply-flight-overlay',
        `<p>${result.overlay_cue_count} recorded updates mapped to the selected clip.</p>`, 'Save flight overlay') : '';
    showDialog('Flight telemetry report', apply + `<pre class="edit-interchange-report">${escapeHTML(JSON.stringify({
        ...summary, sample_preview: records.slice(0, 12),
    }, null, 2))}</pre>`);
}

async function searchSkills(form) {
    const query = new URLSearchParams({q: new FormData(form).get('query') || ''});
    const result = await api(`${base}/skills?${query}`);
    const root = $('#skills-results');
    if (!root) return;
    root.innerHTML = result.skills.length ? `<ul class="edit-skill-list">${result.skills.map(skill =>
        `<li><strong>${escapeHTML(skill.label)}</strong><span>${escapeHTML(skill.entry_point)} · ${escapeHTML(skill.license)}</span></li>`).join('')}</ul>`
        : '<p class="edit-muted">No reviewed skills match this search.</p>';
}

function showAddTrack() {
    showDialog('Add track', dialogForm('track-create',
        `<label>Track type <select name="kind" class="field">${Object.entries(clipTypes).map(([value, label]) =>
            `<option value="${value}">${label}</option>`).join('')}</select></label>
         <label>Name <input class="field" name="name" maxlength="80" autofocus></label>`, 'Add track'));
}

function showTrackOptions(trackId) {
    const tracks = state.project.timeline.tracks;
    const track = projectTrack(state.project.timeline, trackId);
    if (!track) return;
    const index = tracks.indexOf(track);
    const allowed = !track.locked;
    const actions = [['up', 'Move up', allowed && index > 0], ['down', 'Move down', allowed && index + 1 < tracks.length],
        ['remove', 'Remove track', allowed]].map(([value, label, enabled]) =>
        `<button class="btn edit-button" type="button" data-track-action="${value}" data-for-track="${escapeHTML(trackId)}"
           ${enabled ? '' : 'disabled'}>${label}</button>`).join('');
    const form = `<form id="track-edit" class="edit-dialog-form">
        <input type="hidden" name="trackId" value="${escapeHTML(track.id)}">
        <label>Name <input class="field" name="name" maxlength="80" value="${escapeHTML(track.name)}"
          required autofocus ${allowed ? '' : 'disabled'}></label>
        <div class="edit-actions-row">${actions}</div>
        <button class="btn primary edit-button" ${allowed ? '' : 'disabled'}>Save track name</button>
      </form>`;
    showDialog('Track settings', form);
}

function showCaption() {
    const end = timelineEnd();
    if (!end) throw new Error('Add a media clip before placing captions.');
    const start = Math.min(state.playhead, Math.max(0, end - 1000));
    showDialog('Add caption', dialogForm('caption-create',
        `<label>Text <textarea class="field" name="text" maxlength="240" rows="3" autofocus required></textarea></label>
         <div class="edit-form-pair">${numberField('Start (s)', 'start', seconds(start), {max: end / 1000})}
         ${numberField('End (s)', 'end', seconds(Math.min(start + 1800, end)), {max: end / 1000})}</div>`, 'Add caption'));
}

function showMarker(marker) {
    const id = marker?.id || '';
    const remove = id ? `<button type="button" class="btn edit-button" data-remove-marker="${escapeHTML(id)}">Remove marker</button>` : '';
    showDialog(marker ? 'Edit marker' : 'Add marker', dialogForm('marker-edit',
        `<input type="hidden" name="marker_id" value="${escapeHTML(id)}">
        <label>Label <input class="field" name="label" maxlength="100" required autofocus value="${escapeHTML(marker?.label || '')}"></label>
        ${numberField('Time (s)', 'time', seconds(marker?.time_ms ?? state.playhead))}
        ${remove}`, 'Save marker'));
}

async function showRevisions() {
    const rows = await api(projectPath('/revisions'));
    const list = rows.map(row => `<div class="edit-job"><div><h3>${escapeHTML(row.label)}</h3>
      <small>Revision ${row.revision}${row.restored_from == null ? '' : ` · Restored from ${row.restored_from}`}
      · ${escapeHTML(new Date(row.created_at).toLocaleString())}</small></div>
      ${row.revision === state.project.revision ? '<span class="edit-muted">Current</span>'
        : `<div class="edit-actions-row"><button type="button" class="btn edit-button" data-diff-revision="${row.revision}">Compare</button>
          <button type="button" class="btn edit-button" data-restore="${row.revision}">Restore</button></div>`}</div>`).join('');
    showDialog('Project history', dialogForm('revision-name',
        '<label>Revision name <input class="field" name="label" maxlength="100" required autofocus></label>', 'Save named revision')
      + `<div class="edit-history">${list}</div>`);
}

async function showReview() {
    const {revision} = state.project;
    const notes = await api(projectPath(`/review?revision=${revision}`));
    const end = timelineEnd();
    const body = end ? dialogForm('add-review-note',
        `${numberField('Timeline time (s)', 'time', seconds(Math.min(state.playhead, end - 1)), {max: (end - 1) / 1000})}
        <label>Note <textarea class="field" name="body" maxlength="2000" rows="3" autofocus required></textarea></label>`, 'Add review note')
        : '<p class="edit-muted">Add media to the timeline before marking frames for review.</p>';
    const list = notes.map(note => `<div class="edit-job"><div><h3>${timecode(note.time_ms)}</h3>
        <p class="edit-note-text">${escapeHTML(note.body)}</p></div><div class="edit-actions-row">
        <button class="btn edit-button" type="button" data-review-frame="${note.time_ms}">Seek</button>
        ${note.resolved_at ? '<span class="edit-muted">Resolved</span>' :
            `<button class="btn edit-button" type="button" data-resolve-note="${escapeHTML(note.id)}">Resolve</button>`}
        </div></div>`).join('');
    showDialog(`Review notes · revision ${revision}`, body + `<div class="edit-history">${list}</div>`);
}

async function showRevisionDiff(revision) {
    const candidate = await api(projectPath(`/revisions/${revision}`));
    const before = candidate.timeline;
    const current = state.project.timeline;
    const groups = [['Tracks', before.tracks, current.tracks, track => track.name],
        ['Clips', before.tracks.flatMap(track => track.clips.map(clip => ({...clip, track: track.id}))),
            current.tracks.flatMap(track => track.clips.map(clip => ({...clip, track: track.id}))),
            clip => assetById(clip.asset_id)?.name || clip.id],
        ['Captions', before.tracks.flatMap(track => track.cues), current.tracks.flatMap(track => track.cues), cue => cue.text],
        ['Markers', before.markers, current.markers, marker => marker.label]];
    const changes = groups.map(([title, oldRows, newRows, label]) => {
        const oldMap = new Map(oldRows.map(item => [item.id, item]));
        const newMap = new Map(newRows.map(item => [item.id, item]));
        const rows = [];
        for (const [id, item] of oldMap) {
            if (!newMap.has(id)) rows.push(`Removed ${label(item)}`);
            else if (title === 'Tracks' ? ['name', 'kind', 'muted', 'solo', 'locked'].some(key => item[key] !== newMap.get(id)[key])
                : JSON.stringify(item) !== JSON.stringify(newMap.get(id))) rows.push(`Changed ${label(item)}`);
        }
        for (const [id, item] of newMap) if (!oldMap.has(id)) rows.push(`Added ${label(item)}`);
        return rows.length ? `<h3>${title}</h3><ul>${rows.map(row => `<li>${escapeHTML(row)}</li>`).join('')}</ul>` : '';
    }).join('');
    const trackOrder = before.tracks.map(track => track.id).join(',') !== current.tracks.map(track => track.id).join(',');
    const changedProfile = JSON.stringify(before.profile) !== JSON.stringify(current.profile);
    showDialog(`Revision ${revision} to ${state.project.revision}`, `<div class="edit-interchange-report">
        ${changedProfile ? `<p>Profile · ${before.profile.width} × ${before.profile.height}, ${before.profile.fps} fps →
           ${current.profile.width} × ${current.profile.height}, ${current.profile.fps} fps</p>` : ''}
        ${trackOrder ? '<p>Track order changed.</p>' : ''}
        ${changes || (!changedProfile && !trackOrder ? '<p class="edit-muted">The timelines are identical.</p>' : '')}</div>`);
}

function hyperframesOption() {
    const info = state.capabilities?.optional?.hyperframes;
    const label = info?.available ? 'Experimental · verified CPU runtime' : info?.status || 'Runtime unverified';
    return `<option value="hyperframes" ${info?.available ? '' : 'disabled'}>HyperFrames · ${escapeHTML(label)}</option>`;
}

function showPreviewSettings() {
    const end = timelineEnd();
    const {clip, cue} = selection();
    const start = clip?.start_ms ?? cue?.start_ms ?? 0;
    const selectedEnd = Math.min(clip ? clipEnd(clip) : (cue?.end_ms ?? end), start + 60000);
    showDialog('Render preview', dialogForm('preview-settings', `<p class="edit-muted">Render the first 30 seconds or choose a range of up to 60 seconds.</p>
      <label>Renderer <select name="backend" class="field"><option value="ffmpeg">FFmpeg CPU</option>
        ${hyperframesOption()}</select></label>
      <label class="edit-check"><input type="checkbox" name="range" ${clip || cue ? 'checked' : ''}> Render time range</label>
      <div class="edit-form-pair">${numberField('Start (s)', 'start', seconds(start), {max: end / 1000})}
      ${numberField('End (s)', 'end', seconds(selectedEnd), {max: end / 1000})}</div>`, 'Queue preview'));
}

function showExport() {
    const {width, height, fps} = state.project.timeline.profile;
    const capabilities = state.capabilities?.optional;
    const mlt = capabilities?.mlt?.available === true || capabilities?.mlt?.detected === true;
    const amd = capabilities?.amd_encode?.available === true || capabilities?.amd_encode?.configured === true;
    const lanes = capabilities?.amd_encode?.lanes;
    const laneOptions = [['youtube', 'YouTube'], ['reel', 'Reel']].map(([id, label]) => {
        const lane = lanes?.[id];
        return `<option value="${id}" ${lane?.available === false ? 'disabled' : ''}>
          ${label}${lane?.card ? ` · ${escapeHTML(lane.card)}` : ''}</option>`;
    }).join('');
    showDialog('Export video', dialogForm('export-project', `<p class="edit-muted">MP4 · ${width} × ${height} · ${fps} fps</p>
      <label>Renderer <select name="backend" class="field"><option value="ffmpeg">FFmpeg CPU</option>
        ${amd ? '<option value="vaapi">FFmpeg AMD VAAPI with CPU fallback</option>' : ''}
        ${mlt ? '<option value="mlt">MLT</option>' : ''}${hyperframesOption()}</select></label>
      ${amd ? `<label data-gpu-lane hidden>GPU assignment <select name="gpu_lane" class="field" disabled>
        <option value="auto">Automatic by output format</option>${laneOptions}</select></label>` : ''}
      <p class="edit-muted">Download the finished file from Jobs &amp; exports.</p>`, 'Queue export')
      + '<div class="edit-actions-row edit-export-formats"><button class="btn edit-button" type="button" data-export-otio>Queue OTIO package</button><button class="btn edit-button" type="button" data-captions-format="srt">Download SRT</button><button class="btn edit-button" type="button" data-captions-format="vtt">Download VTT</button></div>');
}

const jobNames = {
    ingest: 'Inspect media', preview: 'Preview render', render: 'Video export', analyze: 'Visual highlights',
    plan: 'Edit proposal', transcribe: 'Transcription', interchange: 'Editor interchange', beats: 'Audio beats',
    review: 'Output review', stabilize: 'Optical stabilization', proxy: 'Editing proxy',
    object_plan: 'Object edit proposal',
    skill_run: 'Executable skill draft', skill_builder: 'Reference style study',
};

function defaultJobProgress(job) {
    const node = job.nodes?.find(item => item.state === 'running');
    const eta = job.eta;
    const elapsed = job.state === 'running' ? eta?.remaining : (job.state === 'queued' ? eta?.starts_in : null);
    const units = elapsed < 120 ? `${elapsed} s` : `${Math.ceil(elapsed / 60)} min`;
    return `${node ? `<small>${escapeHTML(node.node)}</small>` : ''}${elapsed > 0
        ? `<small>${job.state === 'queued' ? 'Starts in' : 'Remaining'} about ${units}</small>` : ''}`;
}

function describeVision(vision, source = '') {
    if (vision?.sources) return Object.entries(vision.sources).map(([id, report]) =>
        describeVision(report, assetById(id)?.name || 'Source unavailable')).join('');
    const name = source ? ` · ${escapeHTML(source)}` : '';
    if (vision?.state === 'unavailable') {
        return `<p class="edit-muted">Vision unavailable${name}${vision.reason ? ` · ${escapeHTML(vision.reason)}` : ''}</p>`;
    }
    if (vision?.state !== 'observed') return '';
    const count = vision.observations?.length ?? 0;
    const selection = vision.selection;
    const outcome = selection?.state === 'reranked'
        ? (selection.changed ? ' · Highlight selection changed' : ' · The same shots ranked highest')
        : selection?.state === 'below_confidence_threshold' ? ' · Observations were below the confidence threshold' : '';
    return `<p class="edit-muted">Vision reviewed ${count} ${count === 1 ? 'shot' : 'shots'}${name}${outcome}</p>`;
}

function renderJobResult(job) {
    const result = job.result;
    if (!result) return '';
    const escaped = escapeHTML(job.id);
    if (job.kind === 'review') {
        const actions = (result.actions || []).map(item => `<li>Close gap ${timecode(item.start_ms)}–${timecode(item.end_ms)}</li>`).join('');
        const visual = result.critic;
        const findings = (visual?.findings || []).map(item => `<li>${timecode(item.output_ms)} · ${escapeHTML(item.note)}</li>`).join('');
        return `<p class="edit-muted">${escapeHTML(result.reason || '')}</p>${actions ? `<ul>${actions}</ul>` : ''}
          ${visual ? `<p class="edit-muted">${escapeHTML(visual.reason || `Model reviewed ${Object.keys(visual.sample_frames || {}).length} output frames.`)}</p>` : ''}
          ${findings ? `<ul>${findings}</ul>` : ''}
          ${result.state === 'repair_ready' && job.revision === state.project.revision
            ? `<button type="button" class="btn edit-button" data-apply-repair="${escaped}">Apply verified repair to timeline</button>` : ''}`;
    }
    if (job.kind === 'stabilize') return `<p class="edit-muted">Verified derived copy · ${result.crop_percent}% crop · roll preserved</p>
      <button type="button" class="btn edit-button" data-asset="${escapeHTML(result.asset_id)}">Inspect stabilized source</button>`;
    const previewJob = ['preview', 'render'].includes(job.kind);
    if (previewJob) {
        const encoder = result.backend === 'hyperframes' ? 'HyperFrames CPU' :
            result.encoder || (result.backend === 'mlt' ? 'MLT' : null);
        const fallback = result.encoder_fallback_reason;
        const encoderNote = encoder ? `<p class="edit-muted">Encoder ${escapeHTML(encoder)}${fallback ? ` · CPU fallback · ${escapeHTML(fallback)}` : ''}</p>` : '';
        const review = result.inspection;
        if (!review) return encoderNote;
        if (review.state === 'unavailable') return `${encoderNote}<p class="edit-muted">Output sampling unavailable.</p>`;
        const ranges = [...review.observations.map(item => ({...item, label: item.kind === 'black' ? 'Near black' : 'Quiet audio'})),
            ...review.uncovered_video.map(item => ({...item, label: 'No active video clip'}))];
        if (!ranges.length) return `${encoderNote}<p class="edit-muted">${review.state === 'partial' ? 'Partial output sampling' : 'Output sampling'} · No ranges flagged</p>`;
        return `${encoderNote}<details><summary>${ranges.length} range${ranges.length === 1 ? '' : 's'} to review${review.state === 'partial' ? ' · partial sampling' : ''}</summary>
          <ul>${ranges.map(item => `<li>${escapeHTML(item.label)} · ${timecode(item.start_ms)}–${timecode(item.end_ms)}</li>`).join('')}</ul></details>`;
    }
    if (job.kind === 'analyze') {
        const rows = (result.highlights || []).map((item, index) => `<li>${timecode(item.source_start_ms)}–${timecode(item.source_end_ms)}
          · ${escapeHTML(item.label?.replaceAll('_', ' ') || 'Highlight')}
          ${item.asset_id ? `<small>${escapeHTML(assetById(item.asset_id)?.name || 'Source unavailable')}</small>` : ''}
          ${item.rationale ? `<small>${escapeHTML(item.rationale)}</small>` : ''}
          ${Number.isFinite(item.score) ? `<small>Score ${item.score.toFixed(2)}</small>` : ''}
          <button type="button" class="btn edit-button" data-highlight="${index}" data-job="${escaped}">Preview source</button></li>`).join('');
        return `<details data-result="${escaped}"><summary>Highlight report · ${result.highlights?.length || 0} selected</summary>
          ${describeVision(result.vision)}
          ${rows ? `<ol class="edit-result-list">${rows}</ol>` : '<p class="edit-muted">No highlights reached the selection criteria.</p>'}
          ${(result.limitations || []).map(item => `<p class="edit-muted">${escapeHTML(item)}</p>`).join('')}
          ${rows ? `<button type="button" class="btn edit-button" data-apply-job="${escaped}">Add highlight track</button>` : ''}</details>`;
    }
    if (job.kind === 'plan') {
        return `<details data-result="${escaped}"><summary>Edit proposal</summary>
          ${result.summary ? `<p class="edit-muted">${escapeHTML(result.summary)}</p>` : ''}
          ${result.director_fallback ? `<p class="edit-muted">${escapeHTML(result.director_fallback)}</p>` : ''}
          ${result.planner_model ? `<p class="edit-muted">Model · ${escapeHTML(result.planner_model)}</p>` : ''}
          ${result.evidence?.music ? `<p class="edit-muted">Music · ${result.beat_cuts?.length || 0} cuts matched to nearby audio onsets</p>` : ''}
          ${describeVision(result.evidence?.vision)}
          ${result.timeline ? `<button type="button" class="btn edit-button" data-apply-job="${escaped}"
           ${job.revision !== state.project.revision ? 'disabled title="Create a proposal from the current revision"' : ''}>Review proposal</button>` : ''}
          <pre>${escapeHTML(JSON.stringify(result, null, 2))}</pre></details>`;
    }
    if (job.kind === 'transcribe') {
        const rows = (result.cues || []).slice(0, 120).map(item =>
            `<li>${timecode(item.start_ms)} · ${escapeHTML(item.text)}</li>`).join('');
        return `<details data-result="${escaped}"><summary>Transcript · ${escapeHTML(result.language || 'unknown language')}</summary>
          <label>Search transcript <input type="search" class="field" data-transcript-search="${escaped}"></label>
          <ol class="edit-result-list" data-transcript-list="${escaped}">${rows}</ol>
          ${rows ? `<button type="button" class="btn edit-button" data-apply-job="${escaped}">Add transcript captions</button>` : ''}</details>`;
    }
    return `<details data-result="${escaped}"><summary>Result</summary><pre>${escapeHTML(JSON.stringify(result, null, 2))}</pre></details>`;
}

function renderJobs() {
    const target = $('#job-list');
    const keepOpen = [...target.querySelectorAll('details[open]')].map(item => item.dataset.result);
    const filters = new Map([...target.querySelectorAll('[data-transcript-search]')].map(item =>
        [item.dataset.transcriptSearch, item.value]));
    $('#job-count').textContent = String(state.jobs.filter(job => !ready.has(job.state)).length);
    target.innerHTML = state.jobs.length ? state.jobs.map(job => {
        const id = escapeHTML(job.id);
        const video = job.state === 'completed' && (['preview', 'render'].includes(job.kind)
            || (job.kind === 'review' && job.result?.state === 'repair_ready')) && job.result;
        const canReview = job.state === 'completed' && job.kind === 'render' && job.revision === state.project.revision;
        const interchange = job.state === 'completed' && job.kind === 'interchange' && job.result;
        const currentStage = job.nodes?.find(item => item.state === 'running');
        const progress = currentStage ? `<progress value="${Math.max(0, Math.min(1, Number(currentStage.progress) || 0))}"
          max="1" aria-label="Stage progress"></progress>` : '';
        return `<article class="edit-job">
          <div><h3>${jobNames[job.kind] || escapeHTML(job.kind)} · ${escapeHTML(job.state)}</h3>
            <small>Revision ${job.revision} · ${escapeHTML(new Date(job.created_at).toLocaleString())}</small>
            ${defaultJobProgress(job)}</div>
          <div class="edit-actions-row">
            ${video ? `<button type="button" class="btn edit-button" data-watch="${id}">Watch</button>` : ''}
            ${video || interchange ? `<a class="btn edit-button" href="${projectPath(`/jobs/${id}/media?artifact=${interchange ? 'package' : 'video'}&download=true`)}" download>Download</a>` : ''}
            ${video || (job.kind === 'review' && job.state === 'completed') ? `<a class="btn edit-button" href="${projectPath(`/jobs/${id}/media?artifact=manifest&download=true`)}" download>Manifest</a>` : ''}
            ${canReview ? `<button type="button" class="btn edit-button" data-review-export="${id}">Review export</button>` : ''}
            ${video && job.result?.captions ? ['srt', 'vtt', 'ass'].map(format => `<a class="btn edit-button" href="${projectPath(`/jobs/${id}/media?artifact=${format}&download=true`)}" download>${format.toUpperCase()}</a>`).join('') : ''}
            ${!ready.has(job.state) ? `<button type="button" class="btn edit-button" data-job-action="cancel" data-job="${id}">Cancel</button>` : ''}
            ${ready.has(job.state) && job.state !== 'completed' ? `<button type="button" class="btn edit-button" data-job-action="retry" data-job="${id}">Retry</button>` : ''}
          </div>
          ${progress}${job.error ? `<p class="edit-job-error">${escapeHTML(job.error)}</p>` : ''}
          ${renderJobResult(job)}
          </article>`;
    }).join('') : '<p class="edit-muted">Queued work and downloadable files appear here.</p>';
    target.querySelectorAll('details').forEach(item => { item.open = keepOpen.includes(item.dataset.result); });
    target.querySelectorAll('[data-transcript-search]').forEach(input => {
        const value = filters.get(input.dataset.transcriptSearch);
        if (value) {
            input.value = value;
            filterTranscript(input);
        }
    });
}

function filterTranscript(input) {
    const job = state.jobs.find(item => item.id === input.dataset.transcriptSearch);
    const list = input.parentElement.nextElementSibling;
    const term = input.value.trim().toLocaleLowerCase();
    const matches = (job?.result?.cues || []).filter(cue => cue.text.toLocaleLowerCase().includes(term));
    list.innerHTML = matches.slice(0, 120).map(cue =>
        `<li>${timecode(cue.start_ms)} · ${escapeHTML(cue.text)}</li>`).join('');
    if (matches.length > 120) list.insertAdjacentHTML('beforeend', `<li>${matches.length - 120} more matches. Refine the search to see them.</li>`);
}

async function refreshJobs() {
    if (!state.project || state.polling) return;
    state.polling = true;
    const id = state.project.id;
    try {
        const jobs = await api(projectPath('/jobs', id));
        if (state.project.id !== id) return;
        const assetsChanged = jobs.some(job => ['ingest', 'stabilize'].includes(job.kind) && job.state === 'completed' &&
            job.result?.asset_id && !assetById(job.result.asset_id));
        if (assetsChanged) {
            const update = await api(projectPath('', id));
            if (state.project.id !== id) return;
            state.project.assets = update.assets;
            renderLibrary();
            if (state.inspector === 'workflow') renderInspector();
        }
        objects?.jobs(jobs);
        skillWorkbench?.refresh(jobs);
        if (JSON.stringify(jobs) === JSON.stringify(state.jobs)) return;
        const known = new Set(state.jobs.filter(job => job.kind === 'proxy' && job.state === 'completed').map(job => job.id));
        const newProxy = jobs.some(job => job.kind === 'proxy' && job.state === 'completed' && !known.has(job.id));
        state.jobs = jobs;
        const render = jobs.find(job => ['render', 'preview'].includes(job.kind) && job.state === 'completed' && job.result);
        if (!state.renderId && render) state.renderId = render.id;
        const pending = jobs.find(job => job.id === state.pendingPreview);
        if (pending && ready.has(pending.state)) {
            if (pending.state === 'completed') {
                state.renderId = pending.id;
                state.view = 'render';
                state.playhead = pending.result?.range?.start_ms ?? pending.result?.start_ms ?? 0;
                paintPlayhead();
                notice('Preview ready');
            }
            state.pendingPreview = null;
        }
        renderJobs();
        renderPreview();
        if (newProxy && liveView()) openLive(true).catch(report);
    } finally {
        state.polling = false;
    }
}

async function enqueueJob(kind, options = {}) {
    if (!state.project) return;
    const job = await api(projectPath('/jobs'), {method: 'POST',
        body: {kind, expected_revision: state.project.revision, ...options}});
    if (kind === 'preview') state.pendingPreview = job.id;
    $('#jobs-details').open = true;
    await refreshJobs();
    notice(`${jobNames[kind] || 'Job'} queued. Leave the SutraMotion worker running.`);
}

function xhrChunk(url, blob, progress) {
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open('PUT', url);
        request.responseType = 'json';
        request.timeout = 60000;
        request.setRequestHeader('Content-Type', 'application/octet-stream');
        if (state.csrf) request.setRequestHeader('X-SutraMotion', state.csrf);
        request.upload.addEventListener('progress', event => progress(event.loaded));
        request.addEventListener('load', () => {
            if (request.status >= 200 && request.status < 300 && request.response) resolve(request.response);
            else reject(requestError(request.response || {}, request.status));
        });
        request.addEventListener('error', () => reject(new Error('Upload connection was interrupted')));
        request.addEventListener('timeout', () => reject(new Error('Upload chunk timed out')));
        request.send(blob);
    });
}

function readResume(key) {
    try { return sessionStorage.getItem(key); }
    catch { return null; }
}

function writeResume(key, uploadId) {
    try {
        if (uploadId) sessionStorage.setItem(key, uploadId);
        else sessionStorage.removeItem(key);
    } catch {}
}

async function uploadFile(file, license) {
    const progress = $('#import-progress');
    const projectId = state.project.id;
    const key = `sutramotion-editor:${projectId}:${file.name}:${file.size}:${file.lastModified}`;
    const uploads = projectPath('/uploads');
    const previous = readResume(key);
    let upload;
    if (previous) {
        try { upload = await api(`${uploads}/${encodeURIComponent(previous)}`); }
        catch (error) { if (error.status !== 404) throw error; }
    }
    if (!upload) {
        upload = await api(uploads, {method: 'POST', body: {name: file.name, size: file.size, ...(license ? {license} : {})}});
        writeResume(key, upload.id);
    }
    const target = `${uploads}/${encodeURIComponent(upload.id)}`;
    progress.hidden = false;
    progress.max = file.size;
    progress.value = upload.received;
    progress.setAttribute('aria-label', `Uploading ${file.name}`);
    let failures = 0;
    while (!upload.job_id && upload.received < file.size) {
        const offset = upload.received;
        const blob = file.slice(offset, Math.min(file.size, offset + (state.capabilities?.max_chunk_bytes || chunksize)));
        try {
            upload = await xhrChunk(`${target}?offset=${offset}`, blob, sent => { progress.value = offset + sent; });
            failures = 0;
        } catch (error) {
            if (error.status === 403) state.csrf = (await api('/api/me')).csrf_token;
            if (++failures > 2) throw error;
            upload = await api(target);
        }
        progress.value = upload.received;
    }
    await api(`${target}/finish`, {method: 'POST'});
    writeResume(key, null);
}

async function importMedia(files) {
    if (!state.project || state.importing || files.length === 0) return;
    state.importing = true;
    setControls();
    let count = 0;
    const errors = [];
    try {
        for (const file of files) {
            try {
                await uploadFile(file, $('#source-license').value.trim());
                count++;
            } catch (error) {
                errors.push(`${file.name}: ${error.message}`);
            }
        }
        $('#jobs-details').open = count > 0 || $('#jobs-details').open;
        await refreshJobs();
        if (errors.length) notice(`${errors.join('. ')}${count ? ` · ${count} queued` : ''}`, true);
        else notice(`${count} ${count === 1 ? 'file' : 'files'} queued for inspection`);
    } finally {
        state.importing = false;
        $('#import-progress').hidden = true;
        $('#media-picker').value = '';
        setControls();
    }
}

const headerActions = {
    'new-project': showNewProject, 'show-revisions': showRevisions, 'show-review': showReview,
    'undo-edit': () => restoreRevision(state.undo.at(-1), 'undo'),
    'redo-edit': () => restoreRevision(state.redo.at(-1), 'redo'),
    'add-track': showAddTrack, 'add-caption': showCaption, 'add-marker': () => showMarker(),
    'split-clip': splitSelection, 'delete-clip': deleteSelection,
    'show-ripple-trim': showRippleTrim, 'show-ripple-delete': showRippleDelete,
    'show-speed-sections': showSpeedSections,
    'render-preview': showPreviewSettings, 'show-export': showExport,
    'import-otio': showOtioImport, 'telemetry-import': showTelemetry,
    'add-live-title': () => saveTimeline('Add title to composition', timeline => {
        const end = timelineEnd();
        if (!end) throw new Error('Add a clip before placing a title.');
        const start = Math.min(state.playhead, Math.max(0, end - 100));
        const composition = timeline.composition ||= {schema_version: 1, overlays: [], transforms: {}};
        composition.overlays.push({id: uid(), kind: 'text', text: 'New title',
            start_ms: start, end_ms: Math.min(end, start + 2300), animation: 'rise'});
    }),
};

document.addEventListener('click', async event => {
    if (!(event.target instanceof Element)) return;
    const button = event.target.closest('button');
    try {
        if (!button) {
            const lane = event.target.closest('.edit-lane');
            if (lane && state.project) {
                const next = timelinePosition(event, lane);
                setPlayhead(snapped(next, state.project.timeline));
            }
            return;
        }
        if (button.disabled) return;
        if (headerActions[button.id]) {
            await headerActions[button.id]();
            return;
        }
        const action = button.dataset;
        if (action.inspector) {
            selectInspector(action.inspector);
        }
        if (action.view) {
            state.view = action.view;
            renderPreview();
            setPlayhead(state.playhead);
        }
        if (action.asset) inspectAsset(action.asset);
        if (action.append) await appendAsset(assetById(action.append));
        if (action.proxy) {
            const asset = assetById(action.proxy);
            if (asset?.kind === 'video') showDialog('Create editing proxy', dialogForm('proxy-settings',
                `<input name="asset" type="hidden" value="${escapeHTML(asset.id)}">
                <label>Longest edge <select class="field" name="resolution">
                  <option value="360">360 px</option><option value="540" selected>540 px</option>
                  <option value="720">720 px</option><option value="1080">1080 px</option>
                </select></label><p class="edit-muted">Draft live playback can use the verified proxy. Exports use the original.</p>`, 'Queue proxy'));
        }
        if (action.removeLiveLayer) await saveTimeline('Remove composition layer', timeline => {
            if (timeline.composition) timeline.composition.overlays = timeline.composition.overlays.filter(
                layer => layer.id !== action.removeLiveLayer);
        });
        if (action.item) selectItem(action.forTrack, action.item);
        if (action.selectTrack) selectItem(action.selectTrack, null, false);
        if (action.trackOptions) showTrackOptions(action.trackOptions);
        if (action.trackAction) await trackAction(action.forTrack, action.trackAction);
        if (action.toggleTrack) {
            const track = projectTrack(state.project.timeline, action.forTrack);
            if (track.locked && action.toggleTrack !== 'locked') throw new Error('Unlock the track first.');
            await saveTimeline('Change track settings', timeline => {
                const current = projectTrack(timeline, action.forTrack);
                current[action.toggleTrack] = !current[action.toggleTrack];
            });
        }
        if (action.marker) {
            const marker = state.project.timeline.markers.find(item => item.id === action.marker);
            if (marker) {
                setPlayhead(marker.time_ms);
                showMarker(marker);
            }
        }
        if (action.removeMarker) {
            await saveTimeline('Remove marker', timeline => {
                timeline.markers = timeline.markers.filter(item => item.id !== action.removeMarker);
            });
            dialog.close();
        }
        if (action.restore !== undefined) {
            await restoreRevision(Number(action.restore));
            dialog.close();
        }
        if (action.reviewFrame !== undefined) {
            dialog.close();
            setPlayhead(Number(action.reviewFrame));
            $('#scrubber').focus();
        }
        if (action.resolveNote) {
            await api(projectPath(`/review/${encodeURIComponent(action.resolveNote)}/resolve`), {method: 'POST'});
            await showReview();
        }
        if (action.diffRevision !== undefined) await showRevisionDiff(Number(action.diffRevision));
        if (action.watch) watchJob(state.jobs.find(job => job.id === action.watch));
        if (action.reviewExport) {
            const job = state.jobs.find(item => item.id === action.reviewExport && item.revision === state.project.revision);
            if (!job) throw new Error('Render the current revision before requesting a review.');
            const critic = state.capabilities?.optional?.editor_critic?.configured;
            showDialog('Review the final export', dialogForm('verify-export',
                `<input type="hidden" name="job" value="${escapeHTML(job.id)}">
                 <label class="edit-check"><input type="checkbox" name="repair-gaps" ${['mlt', 'hyperframes'].includes(job.result?.backend) ? 'disabled' : ''}> Prepare a verified draft that closes empty dark gaps</label>
                 ${critic ? '<label class="edit-check"><input type="checkbox" name="critic"> Request local model review of decoded output frames</label>' : ''}`,
                'Queue review'));
        }
        if (action.applyRepair && !state.saving) {
            const revision = state.project.revision;
            state.saving = true;
            try {
                const updated = await api(projectPath(`/jobs/${encodeURIComponent(action.applyRepair)}/apply-review`),
                    {method: 'POST', body: {expected_revision: revision}});
                state.undo.push(revision);
                state.redo = [];
                mergeProject(updated);
                renderWorkspace();
            } finally {
                state.saving = false;
                setControls();
            }
        }
        if (action.jobAction) {
            await api(projectPath(`/jobs/${encodeURIComponent(action.job)}/${action.jobAction}`), {method: 'POST'});
            await refreshJobs();
        }
        if (action.applyJob) await applyJob(state.jobs.find(job => job.id === action.applyJob));
        if (action.highlight !== undefined) {
            const job = state.jobs.find(item => item.id === action.job);
            const range = job.result.highlights[Number(action.highlight)];
            inspectAsset(range.asset_id ?? job.asset_id, range.source_start_ms);
        }
        if (action.captionsFormat) captions(action.captionsFormat);
        if (action.exportOtio !== undefined) {
            await enqueueJob('interchange');
            dialog.close();
        }
    } catch (error) {
        report(error);
    }
});

document.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.id || form.id === 'media-import') return;
    event.preventDefault();
    if (form.dataset.busy) return;
    form.dataset.busy = 'true';
    try {
        if (dialog.contains(form)) {
            dialogContent.querySelector('[role="alert"]').hidden = true;
            await submitDialog(form);
        } else if (form.id === 'workflow-form') {
            await runWorkflow(form);
        } else if (form.id === 'skill-search') {
            await searchSkills(form);
        } else {
            await saveProperties(form);
        }
    } catch (error) {
        report(error);
    } finally {
        delete form.dataset.busy;
    }
});

$('#media-import').addEventListener('submit', event => event.preventDefault());
$('#project-select').addEventListener('change', event => openProject(event.target.value).catch(report));
$('#media-picker').addEventListener('change', event => importMedia([...event.target.files]).catch(report));
const pickLabel = $('#media-picker-label');
pickLabel.addEventListener('dragover', event => {
    if (!$('#media-picker').disabled && event.dataTransfer?.types.includes('Files')) {
        event.preventDefault();
        pickLabel.classList.add('drag-over');
    }
});
pickLabel.addEventListener('dragleave', () => pickLabel.classList.remove('drag-over'));
pickLabel.addEventListener('drop', event => {
    event.preventDefault();
    pickLabel.classList.remove('drag-over');
    if (!$('#media-picker').disabled) importMedia([...event.dataTransfer.files]).catch(report);
});
$('#timeline-zoom').addEventListener('input', renderTimeline);
$('#scrubber').addEventListener('input', event => setPlayhead(Number(event.target.value)));
$('#diagnostics-details').addEventListener('toggle', event => { if (event.target.open) renderDiagnostics(); });

$('#inspector-content').addEventListener('change', event => {
    if (event.target.form?.id === 'workflow-form') {
        if (event.target.name === 'kind') syncWorkflow(event.target.form);
        if (event.target.name === 'workflow_preset') applyWorkflowPreset(event.target.form);
    }
    if (event.target.id !== 'profile-preset' || !event.target.value) return;
    const [width, height] = event.target.value.split(',');
    event.target.form.elements.width.value = width;
    event.target.form.elements.height.value = height;
});
dialogContent.addEventListener('change', event => {
    if (event.target.form?.id === 'export-project' && event.target.name === 'backend') {
        const lane = event.target.form.querySelector('[data-gpu-lane]');
        if (lane) {
            lane.hidden = event.target.value !== 'vaapi';
            lane.querySelector('select').disabled = lane.hidden;
        }
    }
    if (event.target.form?.id !== 'otio-import' || event.target.name !== 'document') return;
    const form = event.target.form;
    delete form.dataset.referencesReady;
    prepareOtioForm(form).catch(report);
});

$('#job-list').addEventListener('input', event => {
    if (event.target.matches('[data-transcript-search]')) filterTranscript(event.target);
});

for (const kind of ['video', 'audio']) {
    const player = $(`#source-${kind}`);
    player.addEventListener('loadedmetadata', seekSource);
    player.addEventListener('timeupdate', () => {
        if (state.view !== 'source' || player.hidden || player.paused) return;
        const clip = selection().clip;
        const time = player.currentTime * 1000;
        if (clip?.asset_id === state.assetId) {
            setPlayhead(clip.start_ms + (time - clip.source_in_ms) / clip.speed, false);
            if (time >= clip.source_out_ms && player.currentTime < player.duration) player.pause();
        } else setPlayhead(time, false);
    });
}
$('#render-video').addEventListener('loadedmetadata', seekRendered);
$('#render-video').addEventListener('timeupdate', event => {
    if (state.view === 'source' || liveView() || event.target.paused) return;
    const job = state.jobs.find(item => item.id === state.renderId);
    setPlayhead(event.target.currentTime * 1000 + (job?.result?.range?.start_ms ?? job?.result?.start_ms ?? 0), false);
});

const target = $('#timeline-scroll');
let drag;
target.addEventListener('dragstart', event => {
    const item = event.target.closest('[data-item][draggable=true]');
    if (!item || !event.dataTransfer) return;
    const track = projectTrack(state.project.timeline, item.dataset.forTrack);
    const itemData = [...track.clips, ...track.cues].find(row => row.id === item.dataset.item);
    drag = {track, itemData, delta: timelinePosition(event, item.parentElement) - itemData.start_ms};
    event.dataTransfer.setData('text/plain', itemData.id);
    event.dataTransfer.effectAllowed = 'move';
});
target.addEventListener('dragend', () => { drag = null; });
target.addEventListener('dragover', event => {
    const lane = event.target.closest('[data-lane][aria-disabled=false]');
    if (!drag || !lane) return;
    const track = projectTrack(state.project.timeline, lane.dataset.lane);
    if (track.kind !== drag.track.kind) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
});
target.addEventListener('drop', async event => {
    const lane = event.target.closest('[data-lane][aria-disabled=false]');
    const moving = drag;
    drag = null;
    if (!moving || !lane) return;
    const destination = projectTrack(state.project.timeline, lane.dataset.lane);
    if (destination.kind !== moving.track.kind) return;
    event.preventDefault();
    try {
        const start = Math.max(0, timelinePosition(event, lane) - moving.delta);
        const field = 'text' in moving.itemData ? 'cues' : 'clips';
        await saveTimeline(field === 'cues' ? 'Move caption' : 'Move clip', timeline => {
            const source = projectTrack(timeline, moving.track.id);
            const dest = projectTrack(timeline, destination.id);
            const item = source[field].find(row => row.id === moving.itemData.id);
            const next = snapped(start, timeline, item.id);
            if (field === 'cues') item.end_ms += next - item.start_ms;
            item.start_ms = next;
            source[field] = source[field].filter(row => row.id !== item.id);
            dest[field].push(item);
        });
        selectItem(destination.id, moving.itemData.id);
        target.querySelector(`[data-item="${moving.itemData.id}"]`)?.focus();
    } catch (error) {
        report(error);
    }
});

$('.edit-timeline').addEventListener('keydown', event => {
    if (liveView()) live?.keyboard(event);
    if (event.defaultPrevented) return;
    if (event.target.matches('input, textarea, select') || event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key === 'Delete' && !$('#delete-clip').disabled) {
        event.preventDefault();
        deleteSelection().catch(report);
    }
    if (event.key.toLowerCase() === 's' && !$('#split-clip').disabled) {
        event.preventDefault();
        splitSelection().catch(report);
    }
});

async function initialize() {
    try {
        const user = await api('/api/me');
        state.csrf = user.csrf_token;
        if (!['producer', 'owner'].includes(user.role)) {
            $('#edit-workspace').hidden = true;
            $('#sign-in-needed').hidden = false;
            $('#sign-in-needed h2').textContent = 'A producer or owner account is required to edit';
            $('#new-project').disabled = true;
            return;
        }
        state.projects = await api(`${base}/projects`);
        api(`${base}/capabilities`).then(setCapabilities).catch(() => {});
        renderWorkspace();
        const requested = new URL(window.location.href).searchParams.get('project');
        const first = state.projects.find(project => project.id === requested) || state.projects[0];
        if (first) await openProject(first.id);
        setInterval(() => {
            if (!document.hidden) refreshJobs().catch(error => {
                if (error.status === 401) notice('Your session expired. Sign in again to continue.', true);
            });
        }, 2500);
    } catch (error) {
        if (error.status !== 401) {
            report(error);
            return;
        }
        $('#edit-workspace').hidden = true;
        $('#sign-in-needed').hidden = false;
        $('#new-project').disabled = true;
    }
}

renderWorkspace();
initialize();
$('#editing-skills-workbench').addEventListener('toggle', async event => {
    if (!event.target.open) return;
    try {
        const settings = await import('./editing-skills.js');
        skillWorkbench ||= settings.editingSkills({
            request: api, project: () => state.project, capabilities: () => state.capabilities,
            refresh: () => refreshJobs().catch(report),
            livePreview: async next => {
                if (live?.snapshot()?.document.draft && !live.snapshot().document.skillDraft)
                    throw new Error('Review or reject the current timeline draft first.');
                state.view = 'live';
                renderPreview();
                await openLive();
                if (!live?.showDraft({...next, skillDraft: true}))
                    throw new Error('This skill draft targets a different project revision.');
                $('#live-view').scrollIntoView({block: 'nearest'});
            },
            closePreview: () => {
                if (live?.snapshot()?.document.skillDraft) live.restoreSaved();
            },
            commit: updated => {
                if (updated.id !== state.project?.id || updated.revision <= state.project.revision) return;
                state.undo.push(state.project.revision);
                state.redo = [];
                mergeProject(updated);
                renderWorkspace();
            },
        });
        await skillWorkbench.show();
        await skillWorkbench.refresh(state.jobs);
    } catch (error) { report(error); }
});
window.addEventListener('pageshow', event => {
    if (event.persisted && liveView()) renderPreview();
});
