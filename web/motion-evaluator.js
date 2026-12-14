// Shared by the live monitor and the isolated HyperFrames document.
export const MotionEvaluator = (() => {
    const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
    const lerp = (a, b, u) => a + (b - a) * u;
    const curves = {'ease-in': [.42, 0, 1, 1], 'ease-out': [0, 0, .58, 1], 'ease-in-out': [.42, 0, .58, 1]};
    const cubic = (t, a, b) => 3 * (1 - t) ** 2 * t * a + 3 * (1 - t) * t ** 2 * b + t ** 3;

    function ease(key, u) {
        if (u === 0 || u === 1 || key.ease === 'linear') return u;
        if (key.ease === 'hold') return 0;
        if (key.ease === 'spring') return 1 - Math.exp(-7 * u) * Math.cos(11 * u);
        const points = key.bezier || curves[key.ease];
        if (!points) return u;
        let lower = 0, upper = 1;
        for (let count = 0; count < 24; count++) {
            const t = (lower + upper) / 2;
            if (cubic(t, points[0], points[2]) < u) lower = t;
            else upper = t;
        }
        return cubic((lower + upper) / 2, points[1], points[3]);
    }

    function sample(keys, time) {
        if (time <= keys[0].time_ms) return keys[0].value;
        if (time >= keys.at(-1).time_ms) return keys.at(-1).value;
        let start = 0, end = keys.length - 1;
        while (end - start > 1) {
            const middle = (start + end) >> 1;
            if (keys[middle].time_ms <= time) start = middle;
            else end = middle;
        }
        const a = keys[start], b = keys[end];
        if (time === a.time_ms) return a.value;
        const ratio = ease(a, (time - a.time_ms) / (b.time_ms - a.time_ms));
        if (typeof a.value === 'string') {
            const channels = [1, 3, 5].map(i => Math.round(clamp(lerp(
                parseInt(a.value.slice(i, i + 2), 16), parseInt(b.value.slice(i, i + 2), 16), ratio), 0, 255)));
            return `#${channels.map(n => n.toString(16).padStart(2, '0')).join('')}`;
        }
        if (Array.isArray(a.value)) return a.value.map((value, index) => lerp(value, b.value[index], clamp(ratio)));
        return lerp(a.value, b.value, ratio);
    }

    function compile(document) {
        const trackMap = new Map(), transitions = new Map(), ducks = new Map();
        for (const track of document?.tracks || []) {
            if (!trackMap.has(track.target)) trackMap.set(track.target, {});
            trackMap.get(track.target)[track.property] = track.keys;
        }
        for (const transition of document?.transitions || []) {
            transitions.set(transition.outgoing, transition);
            transitions.set(transition.incoming, transition);
        }
        for (const duck of document?.ducks || []) {
            if (!ducks.has(duck.target)) ducks.set(duck.target, []);
            ducks.get(duck.target).push(duck);
        }
        function properties(id, time) {
            const tracks = trackMap.get(id);
            return tracks ? Object.fromEntries(Object.entries(tracks).map(([key, keys]) => [key, sample(keys, time)])) : {};
        }
        function gain(id, time) {
            const keys = trackMap.get(id)?.gain;
            let value = keys ? sample(keys, time) : 1;
            for (const duck of ducks.get(id) || []) {
                if (time >= duck.start_ms && time < duck.end_ms) {
                    const ratio = duck.ramp_ms ? clamp(Math.min(time - duck.start_ms, duck.end_ms - time) / duck.ramp_ms) : 1;
                    value *= lerp(1, duck.gain, ratio);
                }
            }
            return value;
        }
        return {properties, gain, transitions, effects: document?.effects || {},
            camera: trackMap.has('__camera') || Object.values(document?.effects || {}).some(effect => effect.parallax),
            animated: id => trackMap.has(id)};
    }

    function transitionAt(transition, id, time) {
        const incoming = id === transition.incoming;
        const p = transition.duration_ms ? clamp((time - transition.start_ms) / transition.duration_ms) : 1;
        const direction = {left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1]}[transition.direction];
        const remaining = 1 - p;
        if (transition.kind === 'dissolve') return incoming ? {opacity: p} : {};
        if (transition.kind === 'fade') return {opacity: incoming ? clamp(p * 2 - 1) : clamp(1 - p * 2)};
        if (transition.kind === 'slide' || transition.kind === 'push') {
            if (incoming || transition.kind === 'push') {
                const offset = incoming ? -remaining : p;
                return {x: direction[0] * offset, y: direction[1] * offset};
            }
        }
        if (incoming && transition.kind === 'wipe') {
            const edges = {left: [0, remaining, 0, 0], right: [0, 0, 0, remaining], up: [0, 0, remaining, 0], down: [remaining, 0, 0, 0]};
            return {clip: inset(edges[transition.direction])};
        }
        if (incoming && transition.kind === 'zoom') return {opacity: p, scale: lerp(.65, 1, p)};
        if (incoming && transition.kind === 'blur') return {opacity: p, blur: 12 * remaining};
        if (incoming && transition.kind === 'mask-reveal') return {clip: `circle(${p * 72}% at center)`};
        if (incoming && transition.kind === 'geometric') {
            return {clip: `polygon(50% ${50 - p * 100}%, ${50 + p * 100}% 50%, 50% ${50 + p * 100}%, ${50 - p * 100}% 50%)`};
        }
        return {};
    }

    function inset(values) { return `inset(${values.map(value => `${100 * value}%`).join(' ')})`; }
    function maskClip(shape, radius, progress) {
        if (shape === 'diamond') {
            const edge = 50 * progress;
            return `polygon(50% ${50 - edge}%, ${50 + edge}% 50%, 50% ${50 + edge}%, ${50 - edge}% 50%)`;
        }
        if (shape === 'ellipse') return `ellipse(${50 * progress}% ${50 * progress}% at center)`;
        return `inset(${50 * (1 - progress)}% round ${radius * 100}%)`;
    }

    function fade(clip, time) {
        if (!clip) return 1;
        const elapsed = time - clip.start_ms;
        const duration = (clip.source_out_ms - clip.source_in_ms) / clip.speed;
        return clamp(Math.min(clip.fade_in_ms ? elapsed / clip.fade_in_ms : 1,
            clip.fade_out_ms ? (duration - elapsed) / clip.fade_out_ms : 1));
    }

    const artwork = new WeakMap();
    function component(el, time, progress) {
        let items = artwork.get(el);
        if (!items) {
            items = [...el.querySelectorAll('[data-motion-word],[data-motion-part],[data-motion-bar],[data-motion-line],[data-motion-counter]')];
            artwork.set(el, items);
        }
        const highlight = items.filter(item => item.dataset.motionWordMode === 'subtitle-highlight' &&
            time >= Number(item.dataset.motionWord)).at(-1);
        for (const item of items) {
            const {motionWord, motionPart, motionBar, motionLine, motionCounter} = item.dataset;
            if (motionWord !== undefined) {
                const elapsed = time - Number(motionWord);
                if (item.dataset.motionWordMode === 'subtitle-highlight') item.style.opacity = item === highlight ? '1' : '.4';
                else if (item.dataset.motionWordMode === 'kinetic-type') {
                    item.style.opacity = String(clamp(elapsed / 90));
                    item.style.transform = `translateY(${(1 - clamp(elapsed / 180)) ** 2 * 12}px)`;
                } else item.style.opacity = elapsed >= 0 ? '1' : '0';
            }
            if (motionPart !== undefined) item.style.opacity = String(clamp((progress - Number(motionPart)) * 8));
            if (motionBar !== undefined) item.style.clipPath = `inset(${100 * (1 - progress)}% 0 0 0)`;
            if (motionLine !== undefined) item.style.strokeDasharray = `${progress} 1`;
            if (motionCounter !== undefined) item.textContent = String(Number((Number(motionCounter) * progress).toFixed(2)));
        }
    }

    function layer(state, record, element, art, time, dimensions) {
        const effect = state.effects[record.id], tracks = state.animated(record.id);
        const transition = state.transitions.get(record.id);
        if (!(effect || tracks || transition || record.kind === 'component')) return;
        const v = state.properties(record.id, time);
        const t = transition ? transitionAt(transition, record.id, time) : {};
        const {width, height} = dimensions;
        const camera = effect?.parallax ? state.properties('__camera', time) : {};
        const x = (v.x || 0) + (t.x || 0) - (camera.x || 0) * (effect?.parallax || 0);
        const y = (v.y || 0) + (t.y || 0) - (camera.y || 0) * (effect?.parallax || 0);
        const style = element.style;
        if ('x' in v || 'y' in v || transition || effect?.parallax) style.translate = `${x * width}px ${y * height}px`;
        if ('rotation' in v) style.rotate = `${v.rotation}deg`;
        if ('scale' in v || transition) style.scale = String(clamp((v.scale ?? 1) * (t.scale ?? 1), .05, 4));
        if ('anchor_x' in v || 'anchor_y' in v) style.transformOrigin = `${(v.anchor_x ?? .5) * 100}% ${(v.anchor_y ?? .5) * 100}%`;
        if ('opacity' in v || transition) style.opacity = String((record.opacity ?? 1) * fade(record.clip, time) * clamp(v.opacity ?? 1) * (t.opacity ?? 1));
        if (v.color && art) {
            if (record.kind === 'shape') art.style.backgroundColor = v.color;
            else art.style.color = v.color;
            art.style.setProperty('--motion-color', v.color);
        }
        if (effect) style.mixBlendMode = effect.blend;
        if (effect || transition) {
            let velocity = 0;
            if (effect?.motion_blur) {
                const halfFrame = 500 / dimensions.fps;
                const before = state.properties(record.id, time - halfFrame);
                const after = state.properties(record.id, time + halfFrame);
                velocity = Math.hypot(((after.x || 0) - (before.x || 0)) * width, ((after.y || 0) - (before.y || 0)) * height);
            }
            const blur = Math.min(12, (t.blur || 0) + Math.min(8, velocity * (effect?.motion_blur || 0)));
            const filters = [effect?.shadow && 'drop-shadow(0 5px 10px #0008)', effect && `brightness(${effect.brightness}) saturate(${effect.saturation})`,
                blur && `blur(${blur}px)`].filter(Boolean);
            style.filter = filters.join(' ');
        }
        const mask = effect?.mask !== 'none' && effect?.mask || ('mask' in v ? 'ellipse' : null);
        if (t.clip || mask || v.crop) style.clipPath = t.clip || (v.crop ? inset(v.crop) : maskClip(mask, effect?.radius ?? 0, clamp(v.mask ?? 1)));
        if (record.kind === 'component' && art) component(art, time, clamp(v.progress ?? 1));
    }

    function camera(state, element, background, time, dimensions) {
        const v = state.properties('__camera', time);
        element.style.transform = state.camera
            ? `translate(${(v.x || 0) * dimensions.width}px,${(v.y || 0) * dimensions.height}px) rotate(${v.rotation || 0}deg) scale(${v.scale ?? 1})` : '';
        const value = state.properties('__background', time).color;
        if (value) background.style.backgroundColor = value;
    }
    return {compile, sample, ease, layer, camera};
})();
