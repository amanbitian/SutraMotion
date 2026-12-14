// Presentation metadata only. Form values and renderer versions come from the existing catalogs.
export const galleryVersion = 1;
const base = `/assets/gallery/v${galleryVersion}/`;

function engineSample(name, label) {
    return {image: base + name + '.webp', video: base + name + '.mp4', label};
}

const visualCategories = {
    swiss: 'Editorial', whiteboard: 'Illustrated', neon: 'Technical', soft_shapes: 'Illustrated',
    ink: 'Editorial', blueprint: 'Technical', paper_cut: 'Illustrated', pixel: 'Retro',
    platformer: 'Retro', math_dark: 'Technical',
};

export function visualEntries(catalog, renderer = 'threejs', enhanced = false) {
    return Object.entries(catalog).map(([id, item]) => {
        const classic = engineSample('classic-' + id, 'Classic engine sample');
        const legacy = engineSample('threejs-' + id + '-legacy', 'Three.js standard sample');
        const upgrade = engineSample('threejs-' + id + '-enhanced', 'Three.js enhanced sample');
        const primary = renderer === 'threejs' ? (enhanced ? upgrade : legacy) : classic;
        return {id, ...item, category: visualCategories[id],
            samples: [primary, ...[classic, legacy, upgrade].filter(sample => sample !== primary)]};
    });
}

export function motionEntries(styles) {
    return styles.map(style => ({
        ...style, category: ({
            crt_terminal: 'Retro', pixel_science: 'Retro', paper_physics: 'Illustrated',
            crayon_sketch: 'Illustrated', isometric_simulation: 'Technical', micro_world: 'Technical',
        })[style.id],
        samples: [
            engineSample(`programmable-${style.id}-${style.version}`, 'Programmable Motion engine sample'),
            {image: `/assets/motion/${style.id}.webp`, label: 'Curated cover'},
        ],
    }));
}

export const routes = [
    {id: 'threejs', name: 'Three.js animated workflow', description: 'Three-dimensional diagrams, narration, and captions.',
        samples: [engineSample('threejs-neon-legacy', 'Three.js standard sample'),
            engineSample('threejs-neon-enhanced', 'Three.js enhanced sample')]},
    {id: 'classic', name: 'Classic SutraMotion', description: 'Storyboard-led animation with the existing 2D renderer.',
        samples: [engineSample('classic-paper_cut', 'Classic engine sample')]},
    {id: 'programmable', name: 'Programmable Motion', description: 'Motion systems timed to narration cues.',
        samples: motionEntries([{id: 'isometric_simulation', version: '1.0.0'}])[0].samples},
];

const skills = [
    ['education', 'Educational explainers', 'Explainers', 'Implemented', 'Create a narrated storyboard with animated diagrams.',
        engineSample('classic-swiss', 'Classic engine sample')],
    ['science', 'Scientific diagrams', 'Explainers', 'Implemented', 'Illustrate scientific ideas with labeled 3D diagrams.',
        engineSample('threejs-blueprint-legacy', 'Three.js standard sample')],
    ['cinematic', 'Cinematic shot planning', 'Cinematic Studio', 'Experimental', 'Plan shots and review results from available local providers.'],
    ['fpv', 'FPV flight edits', 'AI Video Editor', 'Experimental', 'Work with flight telemetry, stabilization, and speed changes.'],
    ['podcast', 'Podcast packages', 'Presenter Studio', 'Planned', 'An episode workflow for speaker switching and show packaging.'],
    ['anime', 'Anime episodes', 'Anime Creation', 'Experimental', 'Develop stories, storyboards, and episodes with available providers.'],
    ['story', 'Reviewed story packages', 'Story Studio', 'Implemented', 'Create source-reviewed stories and track production evidence.'],
    ['demo', 'Software demonstrations', 'AI Video Editor', 'Implemented', 'Arrange screen recordings and add annotations, narration, and captions.'],
    ['compositions', 'HTML motion graphics', 'AI Video Editor', 'Experimental',
        'Render titles, animated captions, and layered diagrams with the optional HyperFrames backend.',
        {image: '/assets/hyperframes/diagram.webp', video: '/assets/hyperframes/diagram.mp4',
            label: 'HyperFrames engine sample'}],
    ['captions', 'Captioned presenter videos', 'Presenter Studio', 'Implemented', 'Compose presenter scenes, script narration, and preview individual scenes.'],
    ['multicam', 'Multicamera editing', 'AI Video Editor', 'Planned', 'A guided workflow for synchronized camera angles and live switching.'],
];

export function skillEntries(...areas) {
    return skills.filter(skill => !areas.length || areas.includes(skill[2])).map(
        ([id, name, category, status, description, sample]) =>
            ({id, name, category, status, description,
                samples: [sample || {image: base + 'workflows/' + id + '.webp', label: 'Illustrative cover'}]}));
}
