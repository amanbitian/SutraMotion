import {MotionEvaluator} from './motion-evaluator.js';

const MEDIA_LIMIT = 8;
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const mediaLayer = layer => Boolean(layer.asset_id) && ['video', 'audio', 'image'].includes(layer.kind);
const frameAt = (ms, fps) => Math.ceil(ms * fps / 1000);
const timeAt = (frame, fps) => frame * 1000 / fps;

export function sourceTime(layer, time) {
    const clip = layer.clip;
    return clamp(clip.source_in_ms + (time - clip.start_ms) * clip.speed,
        clip.source_in_ms, Math.max(clip.source_in_ms, clip.source_out_ms - .05));
}

function fade(clip, time) {
    const elapsed = time - clip.start_ms;
    const duration = (clip.source_out_ms - clip.source_in_ms) / clip.speed;
    return clamp(Math.min(clip.fade_in_ms ? elapsed / clip.fade_in_ms : 1,
        clip.fade_out_ms ? (duration - elapsed) / clip.fade_out_ms : 1), 0, 1);
}

export function compositionPlayer({request, projectPath, getTime, onTime, getScene, onReload, onCompare}) {
    const get = id => document.getElementById(id);
    const stage = get('live-canvas');
    const camera = document.createElement('div');
    Object.assign(camera.style, {position: 'absolute', inset: '0'});
    stage.append(camera);
    const viewport = get('live-viewport');
    const controls = get('live-controls');
    const status = get('live-status');
    const layers = new Map();
    const nodes = new Map();
    let orderedLayers = [], mediaLayers = [];
    let documentState, savedDraftBase, signal, projectId, frameRequest, lastTick, context, playing = false, active = false;
    let motionState;
    let lastReported, displayed = [0, 0], notice = '', updated = 0, rawTime = 0, activation = 0;

    function release(node) {
        node.audioSource?.disconnect();
        node.gain?.disconnect();
        if (node.element instanceof HTMLMediaElement) {
            node.element.pause();
            node.element.removeAttribute('src');
            node.element.load();
        } else if (node.element instanceof HTMLImageElement) node.element.removeAttribute('src');
        node.element.remove();
    }

    function pause() {
        playing = false;
        cancelAnimationFrame(frameRequest);
        for (const {element} of nodes.values()) if (element instanceof HTMLMediaElement) element.pause();
        get('live-play').textContent = 'Play';
        onCompare({time: getTime(), playing: false, rate: 1});
    }

    function close() {
        active = false;
        activation++;
        signal?.abort();
        signal = null;
        pause();
        observer.disconnect();
        for (const node of nodes.values()) release(node);
        nodes.clear();
        layers.clear();
        orderedLayers = [];
        mediaLayers = [];
        documentState = null;
        savedDraftBase = null;
        if (context) context.close().catch(() => {});
        context = null;
        lastReported = '';
        controls.hidden = true;
    }

    function fit() {
        if (!documentState || !active) return;
        const {width, height} = documentState.profile;
        const cap = Number(get('live-size').value);
        const scale = Math.min(viewport.clientWidth / width, viewport.clientHeight / height, cap / Math.max(width, height));
        const safe = get('live-safe');
        stage.style.width = `${width}px`;
        stage.style.height = `${height}px`;
        stage.style.setProperty('--live-caption-size', `${documentState.caption_size}px`);
        stage.style.setProperty('--preview-scale', scale);
        safe.style.width = `${width * scale * .9}px`;
        safe.style.height = `${height * scale * .9}px`;
        displayed = [Math.round(width * scale), Math.round(height * scale)];
    }
    const observer = new ResizeObserver(() => {
        fit();
        if (active && !playing) draw(getTime());
    });

    function range() {
        const end = documentState.duration_frames;
        const fps = documentState.profile.fps;
        const scope = get('live-scope').value;
        const selection = scope === 'scene' ? getScene() : scope === 'range'
            ? [Number(get('live-in').value) * 1000, Number(get('live-out').value) * 1000] : null;
        if (!selection || !selection.every(Number.isFinite) || selection[1] <= selection[0]) return [0, end];
        const start = clamp(frameAt(selection[0], fps), 0, Math.max(0, end - 1));
        return [start, clamp(frameAt(selection[1], fps), start + 1, end)];
    }

    function setMessage(value) {
        if (status.textContent !== value) status.textContent = value;
    }

    function source(layer, asset) {
        const root = projectPath(`/assets/${encodeURIComponent(layer.asset_id)}`);
        const quality = get('live-quality').value;
        const cap = Number(get('live-size').value);
        const use = layer.kind === 'video' && (quality === 'draft' ||
            (quality === 'auto' && (Math.max(documentState.profile.width, documentState.profile.height) > cap || updated > 12)));
        const proxy = use && [...asset.proxies].sort((a, b) => b - a).find(size => size <= cap);
        return proxy ? [root + `/proxy/${proxy}/video`, proxy] : [root + '/media', null];
    }

    function make(layer, src, proxy, visible) {
        const tag = mediaLayer(layer) ? {image: 'img', video: 'video', audio: 'audio'}[layer.kind] : 'div';
        const element = document.createElement(tag);
        element.className = 'live-layer';
        element.dataset.liveId = layer.id;
        element.dataset.liveKind = layer.kind;
        if (layer.parent_id) element.dataset.liveParent = layer.parent_id;
        if (element instanceof HTMLMediaElement) {
            element.preload = visible ? 'auto' : 'metadata';
            element.muted = true;
            if (tag === 'video') element.playsInline = true;
            element.setAttribute('aria-hidden', 'true');
        }
        if (tag === 'img') element.alt = '';
        if (src) element.src = src;
        let art;
        if (tag === 'div') {
            art = document.createElement('div');
            art.className = layer.kind === 'composition' ? 'group-art' : layer.kind === 'caption' ? 'art caption' : 'art';
            art.style.cssText = layer.art_style || '';
            if (layer.kind === 'caption' && !art.style.fontSize) art.style.fontSize = 'var(--live-caption-size)';
            if (layer.svg) {
                // The compiler emits only its allowlisted SVG primitives.
                art.innerHTML = layer.svg;
            } else if (layer.image_asset_id) {
                const image = document.createElement('img');
                image.alt = '';
                image.src = projectPath(`/assets/${encodeURIComponent(layer.image_asset_id)}/media`);
                Object.assign(image.style, {width: '100%', height: '100%', objectFit: 'contain'});
                art.append(image);
            } else art.textContent = layer.text ?? layer.layer?.text ?? '';
            element.append(art);
        }
        const node = {element, art, src, proxy, layer, failed: false};
        element.addEventListener('error', () => {
            node.failed = true;
            if (active && !playing) draw(getTime());
        });
        for (const event of ['loadeddata', 'seeked']) element.addEventListener(event, () => {
            if (active && !playing) draw(getTime());
        });
        return node;
    }

    function attach(layer, src, proxy, visible) {
        let node = nodes.get(layer.id);
        if (node && (node.src !== src || (!src && node.layer !== layer))) {
            release(node);
            nodes.delete(layer.id);
            node = null;
        }
        if (!node) {
            node = make(layer, src, proxy, visible);
            nodes.set(layer.id, node);
        }
        node.layer = layer;
        const parent = layer.parent_id ? nodes.get(layer.parent_id)?.art : camera;
        if (parent && node.element.parentNode !== parent) parent.append(node.element);
        return node;
    }

    function settle(node, layer, time, rate, move, visible, asset, issues) {
        const el = node.element;
        if (!(el instanceof HTMLMediaElement) || node.failed) return true;
        if (!visible) {
            el.pause();
            return true;
        }
        if (el.preload !== 'auto') el.preload = 'auto';
        const fps = documentState.profile.fps;
        const at = sourceTime(layer, time) / 1000;
        const desired = Number.isFinite(el.duration) ? Math.min(at, Math.max(0, el.duration - .001)) : at;
        const drift = Math.abs(el.currentTime - desired);
        if (el.readyState >= 1 && drift > (move && !el.paused ? Math.max(.11, 2 / fps) : .001) && !el.seeking) {
            el.currentTime = desired;
        }
        el.playbackRate = Math.abs(rate) * layer.clip.speed;
        const audio = layer.audio_stream === 0 && (asset.audio_streams === 1 || node.proxy);
        if (layer.audio_stream !== null && layer.clip.gain && asset.audio_streams && !audio) {
            issues.add('Select a single-stream source or stream-one proxy for live audio.');
        }
        const {start_ms, source_in_ms, source_out_ms, speed} = layer.clip;
        const remaining = start_ms + (source_out_ms - source_in_ms) / speed - time;
        const gain = audio && rate > 0 && time >= start_ms && remaining > 0 ?
            layer.clip.gain * fade(layer.clip, time) * motionState.gain(layer.id, time) : 0;
        if (gain && context && !node.gain) {
            node.gain = context.createGain();
            node.audioSource = context.createMediaElementSource(el);
            node.audioSource.connect(node.gain).connect(context.destination);
        }
        if (node.gain) {
            const now = context.currentTime;
            const amount = node.gain.gain;
            amount.cancelScheduledValues(now);
            amount.setValueAtTime(gain, now);
            if (move && gain) {
                const mediaRemaining = (source_out_ms / 1000 - el.currentTime) / el.playbackRate;
                const cutoff = Math.max(0, Math.min(remaining / (1000 * rate), mediaRemaining));
                if (cutoff < .15) amount.setValueAtTime(0, now + cutoff);
            }
        } else el.volume = Math.min(1, gain);
        el.muted = gain === 0;
        return el.readyState >= 2 && !el.seeking;
    }

    function draw(ms, move = false) {
        if (!active || !documentState) return false;
        const {fps} = documentState.profile;
        const frame = clamp(Math.floor((ms + .500001) * fps / 1000), 0, Math.max(0, documentState.duration_frames - 1));
        const time = timeAt(frame, fps);
        const clock = move ? ms : time;
        const rate = Number(get('live-rate').value);
        MotionEvaluator.camera(motionState, camera, stage, time, documentState.profile);
        const issues = new Set(documentState.warnings);
        const wanted = new Set();
        const running = [];
        let activeMedia = 0;
        for (const layer of mediaLayers) {
            if (layer.frames[0] <= frame && frame < layer.frames[1] && ++activeMedia === MEDIA_LIMIT) break;
        }
        let waiting = false, mediaCount = 0, warmed = false, usingProxy = null, dropped = 0;
        for (const layer of orderedLayers) {
            const [first, last] = layer.frames;
            const visible = first <= frame && frame < last;
            const media = mediaLayer(layer);
            const nearby = media && !visible && first > frame && first <= frame + fps;
            if (!visible && !nearby) continue;
            const asset = media && documentState.assets[layer.asset_id];
            if (media && (!asset?.available || (nearby ? warmed || activeMedia >= MEDIA_LIMIT : ++mediaCount > MEDIA_LIMIT))) {
                if (visible) issues.add(asset?.available ? 'Preview layer limit reached (8 media layers).' : `Missing original · ${asset?.name || layer.asset_id}`);
                continue;
            }
            if (layer.parent_id && !wanted.has(layer.parent_id)) continue;
            const [src, proxy] = media ? source(layer, asset) : [null, null];
            const node = attach(layer, src, proxy, visible);
            if (nearby) warmed = true;
            wanted.add(layer.id);
            const {element, art} = node;
            element.hidden = !visible || layer.kind === 'audio' || node.failed;
            if (node.failed && visible) issues.add(`Could not decode ${asset?.name || layer.id}. Try a verified proxy or check the original.`);
            if (node.styled !== layer || node.motion !== motionState) {
                element.style.cssText = layer.style || '';
                if (art) {
                    art.style.cssText = layer.art_style || '';
                    if (layer.kind === 'caption' && !art.style.fontSize) art.style.fontSize = 'var(--live-caption-size)';
                }
                node.styled = layer;
                node.motion = motionState;
            }
            if (layer.clip && layer.kind !== 'audio') {
                element.style.opacity = layer.opacity * fade(layer.clip, time);
            }
            if (art && layer.animation !== 'none') {
                const start = layer.animation_start ?? first;
                const ratio = start < last ? clamp((time - timeAt(start, fps)) / Math.min(400, timeAt(last - start, fps)), 0, 1) : 0;
                art.style.opacity = ratio;
                art.style.transform = layer.animation === 'rise' ? `translateY(${24 * (1-ratio)}px)` : '';
            }
            MotionEvaluator.layer(motionState, layer, element, art, time, documentState.profile);
            if (media) {
                if (!settle(node, layer, rate < 0 ? time : clock, rate, move && rate > 0, visible, asset, issues)) waiting = true;
                if (visible && !node.failed && element instanceof HTMLMediaElement) running.push(element);
                if (visible && node.proxy) usingProxy = node.proxy;
                dropped += element.getVideoPlaybackQuality?.().droppedVideoFrames || 0;
                if (visible && element instanceof HTMLImageElement && !node.failed && !element.complete) waiting = true;
            }
        }
        for (const [id, node] of nodes) if (!wanted.has(id)) {
            release(node);
            nodes.delete(id);
        }
        for (const el of running) {
            if (!move || rate < 0 || waiting) el.pause();
            else if (el.paused) el.play().catch(() => {});
        }
        updated = dropped;
        const message = issues.size ? [...issues].join(' ') : notice || (waiting ? 'Buffering source media…' : 'Live composition');
        setMessage(message);
        const readout = `${documentState.draft ? 'Draft from r' : 'Revision '}${documentState.revision} · Frame ${frame + 1}/${documentState.duration_frames}` +
            ` · ${displayed.join('×')} preview · ${usingProxy ? `${usingProxy}px proxy` : 'Original media'} · ${dropped} dropped`;
        if (readout !== lastReported) get('live-readout').textContent = lastReported = readout;
        stage.dataset.frame = String(frame);
        onCompare({time: ms, playing: move && rate > 0 && !waiting, rate});
        return waiting;
    }

    function tick(now) {
        if (!playing || !active) return;
        const fps = documentState.profile.fps;
        const [start, end] = range();
        const rate = Number(get('live-rate').value);
        const waiting = draw(rawTime, true);
        if (!waiting && lastTick) rawTime += Math.min(now - lastTick, 100) * rate;
        lastTick = now;
        if (rawTime >= timeAt(end, fps) || rawTime < timeAt(start, fps)) {
            if (get('live-loop').checked) rawTime = timeAt(rate < 0 ? Math.max(start, end - 1) : start, fps);
            else {
                rawTime = timeAt(rate < 0 ? start : Math.max(start, end - 1), fps);
                onTime(rawTime);
                pause();
                draw(rawTime);
                return;
            }
        }
        onTime(rawTime);
        frameRequest = requestAnimationFrame(tick);
    }

    function seek(ms) {
        rawTime = ms;
        lastTick = 0;
        draw(ms, playing);
    }

    function play() {
        if (playing) {
            pause();
            draw(getTime());
            return;
        }
        if (!documentState?.duration_frames) return;
        context ||= typeof AudioContext === 'function' ? new AudioContext() : null;
        context?.resume().catch(() => {});
        const [start, end] = range();
        const fps = documentState.profile.fps;
        const current = getTime();
        const reverse = Number(get('live-rate').value) < 0;
        rawTime = current < timeAt(start, fps) || (!reverse && current >= timeAt(end - 1, fps))
            ? timeAt(start, fps) : reverse && (current <= timeAt(start, fps) || current >= timeAt(end, fps))
                ? timeAt(Math.max(start, end - 1), fps) : current;
        lastTick = 0;
        playing = true;
        get('live-play').textContent = 'Pause';
        // Start within the user gesture for browsers that gate audio.
        draw(rawTime, true);
        frameRequest = requestAnimationFrame(tick);
    }

    function step(direction) {
        if (!documentState?.duration_frames) return;
        pause();
        const fps = documentState.profile.fps;
        const ms = timeAt(clamp(Math.round(getTime() * fps / 1000) + direction, 0, documentState.duration_frames - 1), fps);
        onTime(ms);
        seek(ms);
    }

    async function load(project, force = false) {
        if (!project) return;
        if (projectId !== project.id) {
            close();
            projectId = project.id;
            get('live-scope').value = 'timeline';
            get('live-in').value = '0';
            get('live-out').value = '0';
            get('live-range').hidden = true;
        }
        active = true;
        controls.hidden = false;
        observer.observe(viewport);
        if (savedDraftBase && documentState.revision !== project.revision) restoreSaved();
        if (savedDraftBase && force) return;
        if (documentState?.revision === project.revision && !force) { draw(getTime()); return; }
        if (signal?.revision === project.revision && !force) return signal.pending;
        signal?.abort();
        const controller = new AbortController();
        controller.revision = project.revision;
        signal = controller;
        const token = activation;
        const base = documentState?.revision;
        const query = new URLSearchParams({revision: String(project.revision)});
        if (base !== undefined) query.set('since', String(base));
        if (!documentState) setMessage('Opening live composition…');

        async function fetchProjection() {
            try {
                const next = await request(projectPath('/live?' + query, project.id), {signal: controller.signal});
                if (!active || activation !== token || controller.signal.aborted || next.revision !== project.revision) return;
                if (next.base_revision !== (base ?? null)) throw new Error('Live preview patch does not match its local revision.');
                for (const id of next.remove) layers.delete(id);
                for (const layer of next.upsert) layers.set(layer.id, layer);
                setProjection(next);
                notice = '';
                get('live-reload').hidden = true;
                if (Number(get('live-out').value) === 0) get('live-out').value = (next.duration_ms / 1000).toFixed(3);
                seek(getTime());
            } catch (error) {
                if (controller.signal.aborted || !active) return;
                pause();
                notice = error.message;
                setMessage(notice);
                get('live-reload').hidden = false;
            } finally {
                if (signal === controller) signal = null;
            }
        }
        controller.pending = fetchProjection();
        return controller.pending;
    }

    function setProjection(next) {
        documentState = next;
        orderedLayers = [...layers.values()].sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
        mediaLayers = orderedLayers.filter(layer => mediaLayer(layer) && next.assets[layer.asset_id]?.available);
        motionState = MotionEvaluator.compile(next.motion);
        stage.style.backgroundColor = next.background;
        fit();
    }

    function replaceProjection(next) {
        const before = new Map(layers);
        layers.clear();
        for (const layer of next.upsert) {
            const prior = before.get(layer.id);
            layers.set(layer.id, prior && JSON.stringify(prior) === JSON.stringify(layer) ? prior : layer);
        }
        setProjection(next);
        seek(getTime());
    }

    function restoreSaved() {
        if (!savedDraftBase) return;
        const before = savedDraftBase;
        savedDraftBase = null;
        replaceProjection(before);
    }

    function showDraft(next) {
        if (!active || documentState?.revision !== next.revision || projectId !== next.project_id) return false;
        pause();
        savedDraftBase ||= {...documentState, upsert: [...layers.values()]};
        replaceProjection({...next, draft: true});
        return true;
    }

    const keyboard = event => {
        if (!active || event.altKey || event.ctrlKey || event.metaKey ||
            event.target.closest('button,input,select,textarea,[contenteditable="true"]')) return;
        if (event.code === 'Space' || ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
            event.preventDefault();
            if (event.code === 'Space') play();
            else step(event.key === 'ArrowLeft' ? -1 : 1);
        }
    };
    viewport.addEventListener('keydown', keyboard);
    get('live-play').addEventListener('click', play);
    get('live-back').addEventListener('click', () => step(-1));
    get('live-forward').addEventListener('click', () => step(1));
    get('live-reload').addEventListener('click', onReload);
    get('live-guides').addEventListener('change', event => { get('live-safe').hidden = !event.target.checked; });
    get('live-scope').addEventListener('change', event => { get('live-range').hidden = event.target.value !== 'range'; });
    for (const id of ['live-quality', 'live-size']) get(id).addEventListener('change', () => { fit(); seek(getTime()); });
    get('live-fullscreen').addEventListener('click', async () => {
        try {
            if (document.fullscreenElement) await document.exitFullscreen();
            else await viewport.closest('.edit-viewer').requestFullscreen();
        } catch { setMessage('Fullscreen is unavailable.'); }
    });
    document.addEventListener('visibilitychange', () => { if (active && document.hidden) pause(); });
    window.addEventListener('pagehide', close);
    return {load, close, seek, keyboard, pause, showDraft, restoreSaved, isActive: () => active,
        snapshot: () => documentState && {document: documentState, layers: [...layers.values()]}};
}
