const assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
const {test} = require('node:test');

test('keyframe evaluator is independent of evaluation order and covers every transition', async () => {
    const {MotionEvaluator: motion} = await import('../web/motion-evaluator.js');
    const keys = [{time_ms: 100, value: 0, ease: 'hold'}, {time_ms: 200, value: 1, ease: 'bezier',
        bezier: [.2,.5,.8,.5]}, {time_ms: 300, value: 2, ease: 'linear'}];
    assert.equal(motion.sample(keys, 50), 0);
    assert.equal(motion.sample(keys, 199.9), 0);
    assert.equal(motion.sample(keys, 200), 1);
    assert.equal(motion.sample(keys, 800), 2);
    const times = [145, 275, 77, 250, 900, 199];
    const forward = times.map(time => motion.sample(keys, time));
    assert.deepEqual(times.reverse().map(time => motion.sample(keys, time)).reverse(), forward);
    assert.equal(motion.sample([{time_ms: 0, value: '#000000', ease: 'linear'},
        {time_ms: 100, value: '#ffffff'}], 50), '#808080');
    for (const kind of ['cut', 'dissolve', 'fade', 'slide', 'wipe', 'zoom', 'blur', 'push','mask-reveal','geometric']) {
        const state = motion.compile({transitions: [{kind, outgoing: 'a', incoming: 'b', start_ms: 400,
            duration_ms: kind === 'cut' ? 0 : 200, direction: 'left'}]});
        const element = {style: {}};
        motion.layer(state, {id: 'b', opacity: 1}, element, null, 500, {width: 320, height: 180, fps: 25});
        assert.equal(Number.isFinite(Number(element.style.opacity)), true, kind);
        assert.ok(!JSON.stringify(element.style).includes('NaN'), kind);
        if (kind !== 'cut') assert.notEqual(JSON.stringify(element.style), '{}', kind);
    }
});

test('measure a bounded keyframe workload', async () => {
    const {MotionEvaluator: motion} = await import('../web/motion-evaluator.js');
    const ids = Array.from({length: 64}, (_, index) => `layer${index}`);
    const state = motion.compile({tracks: ids.map(target => ({target, property: 'x',
        keys: Array.from({length: 16}, (_, i) => ({time_ms: i * 80, value: i / 16, ease: 'ease-in-out'}))}))});
    const draws = [];
    for (let frame = 0; frame < 360; frame++) {
        const at = performance.now(), time = 32.27 * frame % 1210;
        for (const id of ids) assert.ok(Number.isFinite(state.properties(id, time).x));
        draws.push(performance.now() - at);
    }
    draws.sort((a, b) => a - b);
    process.stdout.write(`MOTION_EVAL ${JSON.stringify({tracks: 64, keys: 1024, frames: 360,
        medianMs: draws[180], p95Ms: draws[342]})}\n`);
});
