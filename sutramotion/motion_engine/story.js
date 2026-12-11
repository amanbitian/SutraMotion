/* Original Story Studio images and timed actor motion in the offline renderer. */
window.prepareMotion = async (scene) => {
    const {width, height, frames, marks, seed, story} = scene;
    const canvas = document.querySelector('canvas');
    canvas.width = width;
    canvas.height = height;
    const output = canvas.getContext('2d', {alpha:false});
    const factor = story.mode === 'pixel' ? 5 : 1;
    const layer = factor === 1 ? canvas : document.createElement('canvas');
    layer.width = width / factor;
    layer.height = height / factor;
    const ctx = layer.getContext('2d', {alpha:false});
    const w = layer.width, h = layer.height;
    const image = async (url) => {
        const item = new Image();
        item.src = url;
        await item.decode();
        return item;
    };
    const background = await image(story.background);
    const actors = await Promise.all(story.actors.map(async actor => ({...actor, image:await image(actor.image)})));
    output.imageSmoothingEnabled = factor === 1;
    const specks = Array.from({length:16}, (_, index) => ({
        x:(Math.imul(seed + index, 1103515245) >>> 0)/2**32,
        y:(Math.imul(seed + 73 + index, 2246822519) >>> 0)/2**32,
    }));

    function paint(frame) {
        if (!Number.isInteger(frame) || frame < 0 || frame >= frames) throw new Error('Frame is outside this story scene');
        const t = frame / 30;
        const poseTime = factor === 1 ? t : Math.floor(t * 10) / 10;
        const zoom = 1 + .045 * frame / Math.max(1, frames - 1);
        ctx.drawImage(background, w*(1-zoom)/2, h*(1-zoom)/2, w*zoom, h*zoom);
        const speaking = story.lines.find(line => frame >= line.start && frame < line.end)?.actor;
        for (const [index, actor] of actors.entries()) {
            const portraitHeight = Math.min(h * (story.close ? .68 : .56), w * (actors.length === 1 ? 1 : .66));
            const portraitWidth = portraitHeight * actor.image.width / actor.image.height;
            const center = actors.length === 1 ? .5 : index === 0 ? .28 : .72;
            const talking = speaking === actor.id;
            const lift = talking ? Math.abs(Math.sin(poseTime*9))*.011 : 0;
            const sway = Math.sin(poseTime*2+index)*.005;
            const base = h*(h>w ? .83 : .94);
            ctx.drawImage(actor.image, w*(center+sway)-portraitWidth/2, base-portraitHeight-h*lift,
                          portraitWidth, portraitHeight);
        }
        ctx.fillStyle = story.setting === 'forest' ? '#fff2b7' : '#f8eafd';
        for (const [index, speck] of specks.entries()) {
            const x = ((speck.x + .015*t) % 1)*w;
            const y = ((speck.y + .027*t) % 1)*h;
            ctx.globalAlpha = .10 + .16*Math.abs(Math.sin(t+index));
            ctx.fillRect(x, y, Math.max(1,w/480), Math.max(1,w/480));
        }
        ctx.globalAlpha = 1;
        if (layer !== canvas) output.drawImage(layer, 0, 0, width, height);
    }

    window.drawMotion = (frame, type = 'image/png') => {
        paint(frame);
        return canvas.toDataURL(type,.91).split(',')[1];
    };
    return {frames, cueFrames:marks, storyMode:story.mode, actors:actors.length};
};
