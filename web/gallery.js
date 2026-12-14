import {skillEntries} from './gallery-registry.js';

const escape = (value = '') => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const local = url => typeof url === 'string' &&
    /^\/(assets|api\/(media|cinematic|story-studio|ai-editor))\//.test(url) ? url : '';
const favoritesKey = 'sm:gallery-favorites-v1';
let favorites;
try { favorites = new Set(JSON.parse(localStorage.getItem(favoritesKey)) || []); }
catch { favorites = new Set(); }

function media(sample, fallback = 'Preview unavailable') {
    return `<span class="gallery-media"><span class="gallery-fallback">${escape(fallback)}</span>
        ${local(sample?.image) ? `<img src="${escape(sample.image)}" loading="lazy" decoding="async" width="480" height="270" alt="">` : ''}
    </span>`;
}

export function galleryThumbnail(image, fallback) {
    return `<span class="gallery-thumbnail" aria-hidden="true">${media({image}, fallback)}</span>`;
}

function tile(item, {name, value, scope, favorite}) {
    const sample = item.samples?.[0];
    const mark = scope + '/' + item.id;
    const title = escape(item.name);
    const content = `${media(sample, item.fallback || (sample ? 'Preview unavailable' : ''))}
        <span class="gallery-caption"><strong>${title}</strong>
        ${item.description ? `<small>${escape(item.description)}</small>` : ''}
        ${item.status ? `<small class="gallery-status">${escape(item.status)}</small>` : ''}
        ${sample ? `<small class="gallery-source">${escape(sample.label)}</small>` : ''}
        </span>`;
    return `<article class="gallery-tile" data-gallery-id="${escape(item.id)}" data-title="${title}"
        data-search="${escape([item.name, item.description, item.category, item.status].filter(Boolean).join(' ').toLowerCase())}"
        data-category="${escape(item.category)}" data-samples="${escape(JSON.stringify(item.samples || []))}">
        ${name ? `<label class="gallery-choice"><input type="radio" name="${escape(name)}" value="${escape(item.id)}"
            ${value === item.id ? 'checked' : ''} aria-label="${title}">${content}</label>` : content}
        ${sample || favorite || item.action ? `<div class="gallery-actions">
            ${item.action ? `<button class="gallery-tool" type="button" data-action="${escape(item.action.id)}"
                aria-label="${escape(item.action.label)} for ${title}">${escape(item.action.label)}</button>` : ''}
            ${sample ? `<button class="gallery-tool" type="button" data-gallery-preview aria-label="Preview ${title}">Preview</button>` : ''}
            ${favorite ? `<button class="gallery-tool" type="button" data-gallery-favorite="${escape(mark)}"
                aria-label="Favorite ${title}" aria-pressed="${favorites.has(mark)}"><span aria-hidden="true">★</span></button>` : ''}
        </div>` : ''}
    </article>`;
}

export function gallery(entries, {name, value, scope = name, label, filter = true, favorite = false} = {}) {
    if (!entries.length) return '<p class="subtle">No items available.</p>';
    const categories = [...new Set(entries.map(item => item.category).filter(Boolean))].sort();
    return `<section class="gallery" data-gallery aria-label="${escape(label)}">
        ${filter ? `<div class="gallery-filters">
            <label>Search <input class="field" type="search" data-gallery-search placeholder="Search ${escape(label.toLowerCase())}"></label>
            ${categories.length > 1 ? `<label>Category <select class="field" data-gallery-category><option value="">All categories</option>
                ${categories.map(category => `<option>${escape(category)}</option>`).join('')}</select></label>` : ''}
            ${favorite ? '<label class="gallery-filter-check"><input type="checkbox" data-gallery-favorites-only> Favorites</label>' : ''}
        </div>` : ''}
        <div class="gallery-grid">${entries.map(item => tile(item, {name, value, scope, favorite})).join('')}</div>
        <p class="subtle" data-gallery-empty role="status" hidden>No matching items.</p>
    </section>`;
}

export function skillGallery(...areas) {
    return `<details class="card gallery-skills"><summary>Visual editing workflows</summary>
        ${gallery(skillEntries(...areas), {label: 'Editing workflows', scope: 'skills', favorite: true})}</details>`;
}

function filter(root) {
    const query = root.querySelector('[data-gallery-search]')?.value.trim().toLowerCase() || '';
    const category = root.querySelector('[data-gallery-category]')?.value;
    const onlyFavorites = root.querySelector('[data-gallery-favorites-only]')?.checked;
    let count = 0;
    root.querySelectorAll('.gallery-tile').forEach(card => {
        const mark = card.querySelector('[data-gallery-favorite]')?.dataset.galleryFavorite;
        card.hidden = (category && category !== card.dataset.category) ||
            (onlyFavorites && !favorites.has(mark)) || !card.dataset.search.includes(query);
        if (!card.hidden) count++;
    });
    root.querySelector('[data-gallery-empty]').hidden = count > 0;
    updateTabStops(root);
}

function updateTabStops(root) {
    const radios = [...root.querySelectorAll('.gallery-choice input')];
    const visible = radios.filter(radio => !radio.closest('[hidden]'));
    const first = visible.find(radio => radio.checked) || visible[0];
    radios.forEach(radio => { radio.tabIndex = radio === first ? 0 : -1; });
}

export function updateGallerySamples(root, entries) {
    if (!root) return;
    stopGalleryHover();
    const lookup = new Map(entries.map(item => [item.id, item.samples]));
    for (const card of root.querySelectorAll('.gallery-tile')) {
        const samples = lookup.get(card.dataset.galleryId);
        if (!samples?.length || card.dataset.samples === JSON.stringify(samples)) continue;
        card.dataset.samples = JSON.stringify(samples);
        card.querySelector('.gallery-media').outerHTML = media(samples[0]);
        card.querySelector('.gallery-source').textContent = samples[0].label;
    }
}

const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const canHover = matchMedia('(hover: hover) and (pointer: fine)');
let hoverCard, hoverTimer, hoverVideo;

function releaseVideo(video) {
    if (!video) return;
    video.pause();
    video.removeAttribute('src');
    video.load();
    video.remove();
}

export function stopGalleryHover() {
    clearTimeout(hoverTimer);
    releaseVideo(hoverVideo);
    hoverVideo = null;
    hoverCard = null;
}

function startHover(card) {
    if (reduced.matches || !canHover.matches) return;
    const source = local(JSON.parse(card.dataset.samples)[0]?.video);
    if (!source) return;
    stopGalleryHover();
    hoverCard = card;
    hoverTimer = setTimeout(() => {
        if (!card.isConnected || !card.matches(':hover') || reduced.matches) return;
        const video = document.createElement('video');
        hoverVideo = video;
        video.className = 'gallery-hover';
        video.muted = video.loop = video.playsInline = true;
        video.setAttribute('aria-hidden', 'true');
        video.addEventListener('playing', () => video.classList.add('gallery-playing'), {once: true});
        card.querySelector('.gallery-media').append(video);
        video.src = source;
        video.play().catch(() => {});
    }, 450);
}

let previewDialog;
function openPreview(card, trigger) {
    const samples = JSON.parse(card.dataset.samples);
    if (!samples.length) return;
    stopGalleryHover();
    const dialog = document.createElement('dialog');
    previewDialog = dialog;
    dialog.className = 'gallery-dialog card';
    dialog.setAttribute('aria-labelledby', 'gallery-preview-title');
    dialog.innerHTML = `<header class="gallery-dialog-head"><h2 id="gallery-preview-title">${escape(card.dataset.title)}</h2>
        <button class="btn" type="button" autofocus>Close</button></header>
        ${samples.length > 1 ? `<label>Preview source <select class="field">${samples.map((sample, index) =>
            `<option value="${index}">${escape(sample.label)}</option>`).join('')}</select></label>` : ''}
        <div data-gallery-view></div>`;
    const view = dialog.querySelector('[data-gallery-view]');
    const show = sample => {
        releaseVideo(view.querySelector('video'));
        view.innerHTML = `${media(sample)}<p class="subtle">${escape(sample.label)}</p>
            ${local(sample.video) ? '<button class="btn" type="button" data-play>Play muted sample</button>' : ''}`;
        const play = view.querySelector('[data-play]');
        play?.addEventListener('click', () => {
            const video = document.createElement('video');
            video.controls = video.muted = video.playsInline = true;
            video.setAttribute('aria-label', sample.label);
            video.addEventListener('error', () => {
                video.remove();
                view.querySelector('.gallery-media').hidden = false;
                play.textContent = 'Motion unavailable · retry';
                play.hidden = false;
                play.focus();
            }, {once: true});
            view.querySelector('.gallery-media').hidden = true;
            play.hidden = true;
            view.prepend(video);
            video.src = sample.video;
            video.play().catch(() => {});
            video.focus();
        });
    };
    show(samples[0]);
    dialog.querySelector('select')?.addEventListener('change', event => show(samples[Number(event.target.value)]));
    dialog.querySelector('header button').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {
        releaseVideo(view.querySelector('video'));
        dialog.remove();
        previewDialog = null;
        if (trigger.isConnected) trigger.focus();
    }, {once: true});
    document.body.append(dialog);
    dialog.showModal();
}

document.addEventListener('error', event => {
    if (event.target.matches?.('.gallery-media img')) event.target.hidden = true;
}, true);
document.addEventListener('pointerover', event => {
    const card = event.target.closest?.('.gallery-tile');
    if (!previewDialog && event.pointerType === 'mouse' && card && !card.contains(event.relatedTarget)) startHover(card);
});
document.addEventListener('pointerout', event => {
    if (hoverCard?.contains(event.target) && !hoverCard.contains(event.relatedTarget)) stopGalleryHover();
});
document.addEventListener('visibilitychange', () => { if (document.hidden) stopGalleryHover(); });
reduced.addEventListener('change', stopGalleryHover);
document.addEventListener('change', event => {
    const root = event.target.closest?.('[data-gallery]');
    if (root && event.target.matches('.gallery-choice input')) updateTabStops(root);
});
document.addEventListener('click', event => {
    const preview = event.target.closest?.('[data-gallery-preview]');
    if (preview) openPreview(preview.closest('.gallery-tile'), preview);
    const button = event.target.closest?.('[data-gallery-favorite]');
    if (!button) return;
    const mark = button.dataset.galleryFavorite;
    if (favorites.has(mark)) favorites.delete(mark);
    else favorites.add(mark);
    try { localStorage.setItem(favoritesKey, JSON.stringify([...favorites])); } catch {}
    document.querySelectorAll('[data-gallery-favorite]').forEach(toggle => {
        if (toggle.dataset.galleryFavorite !== mark) return;
        toggle.setAttribute('aria-pressed', String(favorites.has(mark)));
        filter(toggle.closest('[data-gallery]'));
    });
});
for (const [type, selector] of [['input', '[data-gallery-search]'],
    ['change', '[data-gallery-category], [data-gallery-favorites-only]']]) {
    document.addEventListener(type, event => {
        if (event.target.matches(selector)) filter(event.target.closest('[data-gallery]'));
    });
}
document.addEventListener('keydown', event => {
    const radio = event.target;
    if (!radio.matches?.('.gallery-choice input[type="radio"]')) return;
    const direction = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1,
        Home: 0, End: 0}[event.key];
    if (direction === undefined) return;
    const radios = [...radio.closest('[data-gallery]').querySelectorAll('.gallery-choice input')]
        .filter(item => item.name === radio.name && !item.closest('[hidden]') && !item.matches(':disabled'));
    if (!radios.length) return;
    event.preventDefault();
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? radios.length - 1 :
        (radios.indexOf(radio) + direction + radios.length) % radios.length;
    radios[index].focus();
    radios[index].click();
});
