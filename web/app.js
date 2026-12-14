import {presenterEditor} from './presenter-editor.js';
import {animeStudio} from './anime.js';
import {gallery, skillGallery, stopGalleryHover, updateGallerySamples} from './gallery.js';
import {motionEntries, routes, visualEntries} from './gallery-registry.js';

const pages=[['Home','⌂'],['Dashboard','▦'],['Ideas','✳'],['Projects','▤'],['Explainers','✦'],['Anime Creation','✧'],['AI Video Editor','◧'],['Voice Lab','♫'],['Preview','◫'],['Review','◉'],['Queue','≋'],['Facts','◇'],['Publish','↗'],['Settings','⚙'],['Presenter Studio','◉']];
const seedIdeas=[{id:1,title:'How attention layers pass information',hook:'A visual walkthrough of local and global attention.',status:'ready',votes:8,tag:'Architecture'},{id:2,title:'Why small models are useful',hook:'A practical look at iteration speed and control.',status:'developing',votes:5,tag:'Explainer'},{id:3,title:'From text to tokens',hook:'Show a synthetic recruitment sentence becoming vectors.',status:'inbox',votes:3,tag:'Basics'}];
const store={get(k,f){try{return JSON.parse(localStorage.getItem('sm:'+k))??f}catch{return f}},set(k,v){localStorage.setItem('sm:'+k,JSON.stringify(v))}};
let state={page:'Home',theme:store.get('theme','indigo'),ideas:store.get('ideas',seedIdeas),frame:0,portrait:false,played:store.get('played',false),votes:store.get('votes',[]),toastTimer:null,authRequired:false,user:null,csrf:null,projects:[]};
const app=document.querySelector('#app');
const anime = animeStudio({app, api, esc, isActive: () => state.user && state.page === 'Anime Creation',
    notify: toast, renderApp: render});
const presenter = presenterEditor({app, api, esc, active: () => state.user && state.page === 'Presenter Studio',
    notify: toast, renderApp: render, setProfiles: profiles => { state.presenterProfiles = profiles; }});
async function api(path, options = {}, retried = false) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = {...(options.headers || {})};
    const body = options.body ? JSON.stringify(options.body) : undefined;
    if (body) headers['Content-Type'] = 'application/json';
    if (!['GET', 'HEAD'].includes(method) && state.csrf) headers['X-SutraMotion'] = state.csrf;
    const response = await fetch(path, {...options, body, method, headers, credentials: 'include'});
    const data = await response.json().catch(() => ({}));
    // A restarted server issues a new request token. Fetch it and send the request once more.
    if (response.status === 403 && data.detail === 'Invalid request token' && !retried) {
        state.csrf = (await api('/api/me')).csrf_token;
        return api(path, options, true);
    }
    if (!response.ok) throw new Error((Array.isArray(data.detail) ? data.detail.map(item => item.msg).join(', ')
        : data.detail) || data.message || `Request failed (${response.status})`);
    return data;
}
function esc(s=''){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function toast(msg){const old=document.querySelector('.toast');if(old)old.remove();const el=document.createElement('div');el.className='toast';el.textContent=msg;document.body.append(el);clearTimeout(state.toastTimer);state.toastTimer=setTimeout(()=>el.remove(),2600)}
function button(label,action,kind='btn'){return `<button class="${kind}" data-action="${esc(action)}">${label}</button>`}
function card(title,content,extra=''){return `<section class="card"><div class="card-head"><h2>${title}</h2>${extra}</div>${content}</section>`}
function heading(eyebrow,title,description,actions=''){return `<div class="heading-row"><div><div class="eyebrow">${eyebrow}</div><h1>${title}</h1><p>${description}</p></div><div class="actions">${actions}</div></div>`}
function home(){return `${heading('Studio overview','Good morning, Aman.','Your production desk is ready when you are.',button('＋ New idea','new-idea','btn primary')+button('Open project →','project','btn ghost'))}<div class="grid two"><div class="grid">${card('Production pipeline',`<div class="pipeline">${[['◉','Ideas','03 active'],['✎','Storyboards','01 draft'],['♫','Voice','Waiting'],['✧','Render','Paused'],['✓','Review','No bundles']].map(a=>`<div class="stage"><span class="ico">${a[0]}</span><strong>${a[1]}</strong><small>${a[2]}</small></div>`).join('')}</div>`)}${card('Active projects',`<div class="project-list"><div class="project-row"><div class="project-mark">✧</div><div class="grow"><strong>SutraMotion · Stories in Motion</strong><small>Storyboard · YouTube + Reel · Draft</small><div class="progress"><i style="width:28%"></i></div></div><span class="pill">28%</span></div><div class="project-row"><div class="project-mark">▶</div><div class="grow"><strong>Fixture Demo</strong><small>Ready to configure</small></div><span class="pill gray">New</span></div></div>`)}${card('Recent activity',`<div class="activity"><div class="activity-row"><i></i><span><b>Studio initialized</b> · SutraMotion workspace is ready<small>Just now</small></span></div><div class="activity-row"><i></i><span><b>Training protection active</b> · GPU services are paused<small>Current session</small></span></div></div>`)}</div><div class="grid">${card('Needs your attention',`<div class="needs"><div class="need"><i>◇</i><span>Verify checkpoint facts before any release.<small>Facts · SutraMotion</small></span></div><div class="need"><i>♫</i><span>Choose a voice after model training.<small>Voice Lab · Waiting on training</small></span></div><div class="need"><i>◉</i><span>Presenter artwork needs owner approval.<small>Rig · Placeholder</small></span></div></div>`)}${card('GPU lanes',`<div class="lane"><i class="gpu-dot"></i><div class="grow"><b>AI PRO R9700</b><small>Unavailable to SutraMotion</small></div><em>TRAINING</em></div><div class="lane"><i class="gpu-dot"></i><div class="grow"><b>RX 9070 XT</b><small>GPU discovery paused</small></div><em>PAUSED</em></div>`,`<span class="pill gray">Protected</span>`)}${card('Up next',`<div class="project-row"><div class="project-mark">01</div><div class="grow"><strong>Write your first idea</strong><small>Start with the hook; expand it later.</small></div>${button('Open','Ideas','btn')}</div>`)}</div></div>`}
function ideaBoard(){const cols=[['inbox','Inbox'],['developing','Developing'],['ready','Ready to make']];return `${heading('Idea board','Stories start here.','Collect hooks, shape the strongest ones, and turn them into projects.',button('＋ Add idea','new-idea','btn primary'))}<div class="idea-board">${cols.map(([key,label])=>`<section class="idea-col" data-status="${key}"><div class="col-title"><span>${label}</span><span class="pill gray">${state.ideas.filter(i=>i.status===key).length}</span></div>${state.ideas.filter(i=>i.status===key).map(i=>`<article class="idea-card"><strong>${esc(i.title)}</strong><p>${esc(i.hook)}</p><div class="idea-foot"><span class="tag">${esc(i.tag||'Story idea')}</span><span>${button(`↑ ${i.votes}`,'vote:'+i.id,'vote')} ${button('Move →','move:'+i.id,'vote')}</span></div></article>`).join('')||'<div class="empty">A good story can start with one sentence.</div>'}</section>`).join('')}</div><div style="height:15px"></div>${card('New story idea',`<form id="idea-form" class="form-row"><input name="title" class="field" placeholder="A clear, curious title…" required maxlength="160"><input name="hook" class="field" placeholder="What is the opening hook?" maxlength="500"> <button class="btn primary">Add to inbox</button></form>`)}`}
function projects(){return `${heading('Projects','Make the story.','Keep your script, facts, voice, and two output formats together.',button('＋ Create project','create-project','btn primary'))}<div class="grid two">${card('SutraMotion · Stories in Motion',`<div class="project-row"><div class="project-mark">✧</div><div class="grow"><strong>85-second explainer</strong><small>6 scenes · YouTube 16:9 · Reels 9:16</small><div class="progress"><i style="width:28%"></i></div></div><span class="pill">DRAFT</span></div><div class="timeline"><div class="timeline-track"></div><div class="timeline-labels"><span>Title</span><span>Scale</span><span>Tokens</span><span>Architecture</span><span>Training</span><span>Roadmap</span></div></div><p class="subtle">Build estimate appears after a verified plan and cache history exist.</p>${button('Edit storyboard →','Storyboard','btn primary')}`)}${card('Build setup',`<div class="needs"><div class="need"><i>1</i><span>Fact snapshot<small>Draft values; release blocked</small></span></div><div class="need"><i>2</i><span>Voice provider<small>Kokoro draft fallback selected in spec</small></span></div><div class="need"><i>3</i><span>Presenter rig<small>Placeholder, unapproved</small></span></div></div><p>${button('Review facts','Facts','btn')} ${button('Voice Lab','Voice Lab','btn')}</p>`)}</div><div style="height:16px"></div>${card('Storyboard scenes',`<table class="table"><thead><tr><th>Scene</th><th>Template</th><th>Voice</th><th>State</th></tr></thead><tbody>${[['01 · Introduction','TitleCard','Full','Needs facts'],['02 · Why small?','ModelScale','Corner','Needs facts'],['03 · Text to tokens','Tokenization','Off','Draft'],['04 · Architecture','TransformerStack','Off','Draft'],['05 · Training','TrainingLoop','Corner','Draft'],['06 · What’s next','Roadmap','Full','Planned']].map(r=>`<tr>${r.map(x=>`<td>${x}</td>`).join('')}</tr>`).join('')}</tbody></table>`)}`}
function storyboard(){const yaml=`scenes:\n  - id: architecture_01\n    title: Inside the architecture\n    template: TransformerStack\n    avatar:\n      mode: off\n    segments:\n      - id: s1\n        text: "Vectors flow through {{architecture.layer_count}} transformer layers."\n        cue: reveal_stack\n        tense: implemented\n      - id: s2\n        text: "Some layers use local attention; others look across the sequence."\n        cue: highlight_local\n        tense: concept\n      - id: s3\n        text: "Information can travel far through global attention."\n        cue: highlight_global\n        tense: concept\n    params:\n      total_layers: 30\n      local_layers: 24\n      global_layers: 6`;
return `${heading('Script room','Shape the storyboard.','Edit scenes in YAML, bind claims to approved facts, and check the script before building.',button('Check script','check-script','btn')+button('Save storyboard','save-storyboard','btn primary'))}<div class="grid two">${card('Storyboard YAML',`<textarea class="field field-area" id="yaml-editor">${esc(store.get('yaml',yaml))}</textarea><div class="subtle" style="margin-top:9px">Word budget · 72 / 212 target words · Storyboard draft is saved locally.</div>`)}<div class="grid">${card('Live lint',`<div class="needs"><div class="need"><i>!</i><span>Draft fact blocks release rendering.<small>architecture.layer_count · status: draft</small></span></div><div class="need"><i>✓</i><span>Required cue names are present.<small>reveal_stack → highlight_local → highlight_global</small></span></div><div class="need"><i>!</i><span>Fact evidence needs checkpoint verification.<small>Release remains disabled</small></span></div></div>`)}${card('Reel cut',`<p class="subtle">A hook + architecture scene + end card. Choose a hook variant after rendered previews are available.</p><div class="idea-card"><strong>Hook A</strong><p>“I trained my own language model. Here’s what’s inside.”</p></div><div class="idea-card"><strong>Hook B</strong><p>“What happens inside a language model?”</p></div>${button('Compare variants','preview','btn')}`)}</div></div>`}
function voice(){return `${heading('Voice lab','Find the right voice.','Compare takes, keep accepted narration pinned, and preview the pronunciation lexicon.',button('＋ Generate take','generate-take','btn primary'))}<div class="grid two">${card('Narration takes',`<table class="table"><thead><tr><th>Scene</th><th>Provider</th><th>Take</th><th>Status</th><th></th></tr></thead><tbody><tr><td>Architecture</td><td>kokoro</td><td>—</td><td><span class="pill gray">Not generated</span></td><td>${button('Generate','generate-take','btn')}</td></tr><tr><td>Introduction</td><td>kokoro</td><td>—</td><td><span class="pill gray">Not generated</span></td><td>${button('Generate','generate-take','btn')}</td></tr></tbody></table><p class="subtle">Takes generated with placeholder voices are draft-only. Open Voice Cloning in Presenter Studio to create or train a voice profile.</p>`)}${card('Pronunciation lexicon',`<div class="form-row"><input class="field" placeholder="Token (e.g. SwiGLU)"><input class="field" placeholder="Spoken as"></div><p class="subtle">Applied to narration only; captions preserve the written form.</p>${button('Preview pronunciation','preview-lexicon','btn')}`)}${card('Blind bake-off',`<p class="subtle">Bake-off providers and reference audio are not configured. Qwen3-TTS and GPU benchmarks are intentionally paused during training.</p>${button('Configure later','later','btn ghost')}`)}</div>`}
function preview(){return `${heading('Preview','Check the composition.','Review safe zones, caption placement, and scene cues before rendering.',button('YouTube 16:9','format-wide','btn')+button('Reel 9:16','format-tall','btn')+button('Build preview','build','btn primary'))}<div class="grid two"><div class="card"><div class="player ${state.portrait?'portrait':''}"><span class="player-label">${state.portrait?'REEL · 9:16':'YOUTUBE · 16:9'} · SAFE AREA</span><button class="play" data-action="play">▶</button><span class="player-caption">${state.portrait?'Global attention connects the sequence.':'Inside the architecture'}</span></div></div><div class="grid">${card('Cue timeline',`<div class="timeline"><div class="timeline-track"></div><div class="timeline-labels"><span>Reveal stack · 5.4 s</span><span>Local · 5.1 s</span><span>Global · 8.6 s</span></div></div><p class="subtle">Visual preview is a layout mock until the render pipeline is configured.</p>`)}${card('Format zones',`<div class="needs"><div class="need"><i>▰</i><span>Content box<small>Safe area with avatar space reserved</small></span></div><div class="need"><i>▰</i><span>Caption band<small>Portrait captions between 1150–1450 px</small></span></div><div class="need"><i>▰</i><span>Avatar band<small>Portrait presenter between 1450–1670 px</small></span></div></div>`)}</div></div>`}
function review(){return `${heading('Review','A clear frame. A clear decision.','Step through the cut, pin comments to moments, and approve only a release-ready bundle.',`<span class="pill gray">No bundle yet</span>`)}<div class="grid two"><div class="card"><div class="player ${state.portrait?'portrait':''}"><span class="player-label">FRAME ${String(state.frame).padStart(5,'0')} · DRAFT PREVIEW</span><button class="play" data-action="play">▶</button><span class="player-caption">No rendered video yet</span></div><div class="timeline-labels" style="margin-top:12px"><span>00:00:00:${state.frame}</span><span>00:00:24:00</span></div></div><div class="grid">${card('Frame controls',`<div class="stepper">${button('− 10f','step:-10')}${button('←','step:-1')}${button('Play / pause','play')}${button('→','step:1')}${button('+ 10f','step:10')}<span class="pill">${state.frame} / 720</span></div><p class="subtle">Keyboard: ←/→ frame · J/K/L playback. Approval requires a played-through release bundle.</p>`)}${card('Review comments',`<textarea id="comment" class="field" placeholder="Add a note on this frame…" rows="3"></textarea><p>${button('Pin comment to frame','comment','btn primary')}</p><div id="comments">${store.get('comments',[]).map(c=>`<div class="idea-card"><strong>Frame ${c.frame}</strong><p>${esc(c.text)}</p></div>`).join('')||'<div class="empty">Comments will appear here.</div>'}</div>${button('Approve bundle','approve','btn')}`)}</div></div>`}
function queue(){return `${heading('Production queue','Keep the work visible.','Track each stage and see why a render is waiting.',button('Refresh','refresh','btn'))}<div class="grid two">${card('Current jobs',`<div class="empty">No render jobs are running.</div><p class="subtle">The background worker is not started; media work stays out of the web process.</p>`)}${card('GPU lane status',`<div class="lane"><i class="gpu-dot"></i><div class="grow"><b>R9700 · TTS / align</b><small>Training active · lease service untouched</small></div><em>PAUSED</em></div><div class="lane"><i class="gpu-dot"></i><div class="grow"><b>9070 XT · draft / critic</b><small>Device discovery has not been requested</small></div><em>PAUSED</em></div><div class="training-note"><b>Training protection</b>SutraMotion does not inspect, claim, lease, or launch GPU workers in this build.</div>`)}${card('Build history',`<div class="empty">Build duration estimates appear after completed jobs create cache history.</div>`)}</div>`}
function facts(){return `${heading('Fact desk','Every claim has a source.','Verify values against your checkpoint before moving facts to approved.',button('Save fact review','save-facts','btn primary'))}<div class="card"><table class="table"><thead><tr><th>Fact</th><th>Value</th><th>Kind</th><th>Visibility</th><th>Status</th><th>Evidence</th></tr></thead><tbody>${[['model.name','Example model','concept','public','draft','Fixed'],['model.parameter_count','347.47 million','implemented','public','draft','Checkpoint weights'],['architecture.layer_count','30','implemented','public','draft','config.json'],['architecture.local_layers','24','implemented','public','draft','config.json'],['architecture.global_layers','6','implemented','public','draft','config.json'],['training.tokens_total','Pending','measured','public','draft','Training logs'],['context.target','Pending','target','public','draft','Roadmap']].map(r=>`<tr>${r.map((x,i)=>`<td>${i===4?`<span class="pill gray">${x}</span>`:x}</td>`).join('')}</tr>`).join('')}</tbody></table><p class="subtle">Values are examples from the reference brief, marked draft. Do not treat them as verified model facts.</p></div>`}
function publish(){return `${heading('Release desk','Ship with confidence.','Approvals bind to the exact video, captions, cover, and public manifest.',button('Check bundles','refresh','btn'))}<div class="grid two">${card('Bundles',`<div class="empty">No rendered bundles exist yet.</div><p class="subtle">Draft builds cannot be approved or published. Release bundles require verified facts, accepted takes, and an approved presenter rig.</p>`)}${card('Release gates',`<div class="needs">${['Approved public facts','Release-eligible voice take','Approved presenter rig','Blocking QC passed','Reviewer watched ≥ 98%','SHA256SUMS generated'].map((x,i)=>`<div class="need"><i>◷</i><span>${x}<small>${i<3?'Waiting for owner setup':'Waiting for rendered bundle'}</small></span></div>`).join('')}</div>`)}</div>`}
function settings(){return `${heading('Studio settings','Make the studio yours.','Brand, providers, team roles, and storage behavior.',button('Save settings','save-settings','btn primary'))}<div class="grid two">${card('Brand identity',`<div style="display:flex;align-items:center;gap:15px"><img src="../web/assets/emblem.png" style="width:64px;height:64px;object-fit:contain"/><div><strong>SutraMotion</strong><div class="subtle">Where Stories Come Alive</div></div></div><img src="../web/assets/banner.png" alt="SutraMotion Stories in Motion banner" style="width:100%;max-height:130px;object-fit:cover;object-position:center 55%;border-radius:8px;margin-top:12px"/><p class="subtle">Supplied SutraMotion emblem and banner. Theme switching uses the brand palette.</p><div class="actions">${button('Indigo theme','theme-indigo','btn')}${button('Parchment theme','theme-paper','btn')}</div>`)}${card('Provider setup',`<div class="needs"><div class="need"><i>♫</i><span>Kokoro draft voice<small>Provider environment not configured</small></span></div><div class="need"><i>⚙</i><span>GPU workers<small>Not touched during model training</small></span></div><div class="need"><i>◇</i><span>Local LLM endpoint<small>Optional · not connected</small></span></div></div>`)}${card('Team access',`<p class="subtle">Roles in the full app: Owner · Producer · Reviewer · Viewer. Authentication setup is required before LAN deployment.</p>`)}${card('Storage cleanup',`<p class="subtle">Cache is empty. Cleanup will require a dry run and respects pinned release bundles and accepted takes.</p>${button('Preview cleanup','gc','btn')}`)}</div>`}
function body(){if(state.user){const connected=liveBody();if(connected!==null)return connected}switch(state.page){case'Dashboard':return heading('Workspace','Dashboard','Sign in to the local studio to see your videos.');case'Anime Creation':return heading('Production','Story Studio','Sign in to create and view episodes.');case'Explainers':return heading('Production','Animated explainers','Sign in to the local studio to create a draft.');case'Home':return home();case'Ideas':return ideaBoard();case'Projects':case'Storyboard':return state.page==='Storyboard'?storyboard():projects();case'Voice Lab':return voice();case'Preview':return preview();case'Review':return review();case'Queue':return queue();case'Facts':return facts();case'Publish':return publish();default:return settings()}}
function login(){return `<div class="login-wrap"><form id="login-form" class="card login-card"><img src="../web/assets/emblem.png" alt="SutraMotion"/><div class="eyebrow">LOCAL PRODUCTION STUDIO</div><h1>Welcome back.</h1><p class="subtle">Sign in with your SutraMotion account.</p><label>Username or email<input name="username" class="field" autocomplete="username" required></label><label>Password<input name="password" type="password" class="field" autocomplete="current-password" required></label><button class="btn primary">Sign in</button><div class="subtle">Create the first owner with <code>sutramotion user add NAME --role owner</code>.</div></form></div>`}
function render(){stopGalleryHover();document.documentElement.dataset.theme=state.theme;if(state.authRequired){app.innerHTML=login();return}const mobile=['Home','Dashboard','Projects','Explainers','Anime Creation','AI Video Editor','Review','Queue','Presenter Studio'];const nav=(items,cls='')=>`<nav class="nav ${cls}">${items.map(([name,icon])=>name==='AI Video Editor'?`<a href="/ai-editor"><span class="ico" aria-hidden="true">${icon}</span>${name}</a>` : `<button class="${state.page===name?'active':''}" data-page="${name}"><span class="ico" aria-hidden="true">${icon}</span>${name}</button>`).join('')}</nav>`;app.innerHTML=`<div class="shell"><aside class="sidebar"><div class="brand"><img src="../web/assets/emblem.png" alt="SutraMotion emblem"><div><strong>SutraMotion</strong><small>Stories in motion</small></div></div><div><div class="nav-label">Workspace</div>${nav(pages.slice(0,5))}</div><div><div class="nav-label">Production</div>${nav(pages.slice(5,11))}</div><div><div class="nav-label">Manage</div>${nav(pages.slice(11))}</div><div class="side-bottom"><div class="training-note"><b>${state.gpus?.state==='enabled'?'GPU scheduling enabled':'Models run in Dual GPU Studio'}</b></div><div class="user"><div class="avatar">${esc((state.user?.name||'AP').slice(0,2).toUpperCase())}</div><span>${esc(state.user?.name||'Aman Pratap')}<small>${esc(state.user?.role||'Local demo')} · local studio</small></span></div></div>${nav(pages.filter(p=>mobile.includes(p[0])),'mobile-nav')}</aside><main class="main"><header class="topbar"><div class="crumb">Studio <span> / </span><b>${state.page}</b></div><div class="top-actions"><span class="pill gray hide-mobile">LOCAL WORKSPACE</span>${button('⌕','search','icon-btn')} ${button(state.theme==='indigo'?'◐':'☼','theme-toggle','icon-btn')}${state.user&&!state.user.no_login?button('↪','logout','icon-btn'):''}</div></header><div class="content">${body()}</div></main></div>`;}
function page(name) {
    state.page = name;
    render();
    if (state.user) refreshLive(name);
    window.scrollTo({top: 0, behavior: 'smooth'});
}
function saveIdeas(){store.set('ideas',state.ideas)}
app.addEventListener('click',async e=>{const p=e.target.closest('[data-page]');if(p){page(p.dataset.page);return}const b=e.target.closest('[data-action]');if(!b)return;const a=b.dataset.action;if(a==='new-idea'){document.querySelector('input[name=title]')?.focus()||page('Ideas');return}if(a==='project'||a==='create-project'){page('Projects');toast('Project workspace opened');return}if(a==='Storyboard'){page('Storyboard');return}if(a.startsWith('vote:')){const id=+a.split(':')[1];state.ideas=state.ideas.map(i=>i.id===id?{...i,votes:i.votes+1}:i);saveIdeas();render();return}if(a.startsWith('move:')){const id=+a.split(':')[1],i=state.ideas.find(x=>x.id===id);i.status=i.status==='inbox'?'developing':i.status==='developing'?'ready':'inbox';saveIdeas();render();return}if(a==='format-wide'||a==='format-tall'){state.portrait=a==='format-tall';render();return}if(a.startsWith('step:')){state.frame=Math.max(0,Math.min(720,state.frame+Number(a.split(':')[1])));render();return}if(a==='play'){state.played=true;store.set('played',true);toast('Playback preview started');return}if(a==='comment'){const t=document.querySelector('#comment').value.trim();if(!t)return toast('Write a comment first');const cs=store.get('comments',[]);cs.push({frame:state.frame,text:t});store.set('comments',cs);render();toast('Comment pinned to frame');return}if(a==='approve'){toast('No release bundle is available to approve');return}if(a==='check-script'){toast('Lint preview: draft facts block release rendering');return}if(a==='save-storyboard'){store.set('yaml',document.querySelector('#yaml-editor').value);toast('Storyboard saved in this browser');return}if(a==='new-idea'){page('Ideas');document.querySelector('input[name=title]')?.focus();return}if(a==='generate-take'){toast('Voice generation is waiting for provider setup');return}if(a==='theme-toggle'){state.theme=state.theme==='indigo'?'paper':'indigo';store.set('theme',state.theme);render();return}if(a==='theme-indigo'||a==='theme-paper'){state.theme=a==='theme-paper'?'paper':'indigo';store.set('theme',state.theme);render();return}if(a==='build'){toast('Build worker is not enabled');return}if(a==='later'){toast('Provider setup is postponed until training finishes');return}if(a==='gc'){toast('Dry run: no cache entries found');return}if(a==='refresh'){toast('Workspace refreshed');return}if(a==='search'){toast('Search is ready for connected project data');return}if(a==='save-facts'){toast('Draft facts retained; approval requires checkpoint review');return}if(a==='save-settings'){toast('Settings saved in this browser');return}if(a==='preview-lexicon'){toast('Add a word and pronunciation to preview it');return}if(a==='preview'){page('Preview')}});
app.addEventListener('submit',async e=>{if(e.target.id==='login-form'){e.preventDefault();const fd=new FormData(e.target);try{const result=await api('/api/login',{method:'POST',body:{username:fd.get('username'),password:fd.get('password')}});state.user=result.user;state.csrf=result.csrf_token;state.authRequired=false;render();refreshLive(state.page);toast('Signed in')}catch(err){toast(err.message)}return}if(e.target.id!=='idea-form')return;e.preventDefault();const fd=new FormData(e.target),title=String(fd.get('title')).trim();if(!title)return;try{if(state.user){await api('/api/ideas',{method:'POST',body:{title,hook:String(fd.get('hook')).trim()}});state.ideas=await api('/api/ideas')}else state.ideas.unshift({id:Date.now(),title,hook:String(fd.get('hook')).trim(),status:'inbox',votes:0,tag:'New idea'});saveIdeas();render();toast('Idea added to your inbox')}catch(err){toast(err.message)}});
window.addEventListener('keydown',e=>{if(state.page!=='Review'||['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName))return;if(state.user){const player=document.querySelector('#live-video');const key=e.key.toLowerCase();if(!player||!['arrowleft','arrowright','j','k','l'].includes(key))return;e.preventDefault();if(key==='k'){if(player.paused)player.play().catch(err=>toast(err.message));else player.pause()}else seekFrames({arrowleft:-1,arrowright:1,j:-10,l:10}[key]);return;}if(e.key==='ArrowLeft')state.frame=Math.max(0,state.frame-1);if(e.key==='ArrowRight')state.frame=Math.min(720,state.frame+1);if(e.key.toLowerCase()==='j')state.frame=Math.max(0,state.frame-10);if(e.key.toLowerCase()==='l')state.frame=Math.min(720,state.frame+10);if(e.key.toLowerCase()==='k')state.played=!state.played;if(['ArrowLeft','ArrowRight','j','k','l','J','K','L'].includes(e.key))render()});
render();
if(location.protocol!=='file:'){api('/api/me').then(user=>{state.user=user;state.csrf=user.csrf_token;state.authRequired=false;render();refreshLive(state.page)}).catch(()=>{state.authRequired=true;render()})}

function chapterGroups(scenes) {
    const groups = [];
    for (const scene of scenes) {
        const title = scene.chapter || '';
        if (groups.at(-1)?.title !== title) groups.push({title, scenes: []});
        groups.at(-1).scenes.push(scene);
    }
    return groups;
}

function filmEditor(story, producer, footage) {
    if (!story?.scenes?.length) return '';
    const groups = chapterGroups(story.scenes);
    const scene = story.scenes.find(item => item.id === state.filmEditScene) || story.scenes[0];
    const beats = scene.params?.visual_beats || [];
    const cueFields = (beat = {}, index) => `<fieldset class="film-cue">
        <legend>${index < beats.length ? 'Cue ' + (index + 1) : 'Add cue'}</legend>
        <label>Section<select class="field" data-cue="cue">
            <option value="establish" ${beat.cue === 'establish' ? 'selected' : ''}>Setup</option>
            <option value="explain" ${beat.cue !== 'establish' ? 'selected' : ''}>Explanation</option>
        </select></label>
        <label>Narration phrase<input class="field" data-cue="phrase" maxlength="160" value="${esc(beat.phrase || '')}"></label>
        <label>On-screen label<input class="field" data-cue="text" maxlength="64" value="${esc(beat.text || '')}"></label>
        <div class="form-row">
            <label>Fallback time (%)<input class="field" data-cue="at" type="number" min="0" max="99.9999" step="any" value="${(beat.at ?? .45) * 100}"></label>
            <label>Diagram progress (%)<input class="field" data-cue="focus" type="number" min="0" max="100" step="any"
                value="${beat.focus == null ? '' : beat.focus * 100}"></label>
        </div>
        <label><input type="checkbox" data-cue="sound" ${beat.sound ? 'checked' : ''}> Add sound at this cue</label>
    </fieldset>`;
    return `<details class="film-script" ${state.filmEditOpen ? 'open' : ''}><summary>Chapters and scene editor</summary>
        ${groups.map((group, i) => `<div class="project-row"><strong class="grow">${esc(group.title || 'Scenes')}
            <small>${group.scenes.length} scenes</small></strong>${producer && !footage && groups.length > 1
            ? `${i > 0 ? button('Move up', 'film-chapter-up:' + i) : ''}${i < groups.length - 1 ? button('Move down', 'film-chapter-down:' + i) : ''}` : ''}</div>`).join('')}
        <label>Scene<select class="field" id="film-editor-scene">${story.scenes.map(item => `<option value="${esc(item.id)}"
            ${item.id === scene.id ? 'selected' : ''}>${esc(item.title)}</option>`).join('')}</select></label>
        ${producer && !footage ? `<form id="film-edit" data-scene="${esc(scene.id)}">
            <label>Scene title<input class="field" name="title" maxlength="100" required value="${esc(scene.title)}"></label>
            <label>Chapter<input class="field" name="chapter" maxlength="100" value="${esc(scene.chapter || '')}"></label>
            ${scene.segments.map((segment, i) => `<label>${esc(segment.cue)} narration
                <textarea class="field" name="segment_${i}" rows="3" required>${esc(segment.text)}</textarea></label>`).join('')}
            ${scene.template === 'Explainer' ? `<details><summary>Speech and motion cues</summary>
                <p class="subtle">Type a phrase from the chosen narration section. Clear a label to remove its cue.</p>
                ${beats.map(cueFields).join('')}${beats.length < 8 ? cueFields({}, beats.length) : ''}</details>
                <label>Artwork placement<select class="field" name="artwork_layout">
                    <option value="">Full scene</option><option value="cutaway"
                        ${scene.params?.artwork_layout === 'cutaway' ? 'selected' : ''}>Short cutaway</option>
                </select></label>` : ''}
            <div class="actions"><button class="btn primary" value="preview">Save and preview scene</button>
                <button class="btn" value="save">Save scene</button></div>
        </form>` : scene.segments.map(segment => `<p>${esc(segment.text)}</p>`).join('')}</details>`;
}

async function saveFilmStory(story) {
    const route = '/api/projects/' + encodeURIComponent(state.filmId);
    await api(route + '/storyboard', {method: 'PUT', body: {storyboard: story, revision: state.filmStoryRevision}});
    return route;
}

function motionControls(prefix, direction = {}) {
    const select = (name, title, entries, selected) => `<label>${title}<select class="field" name="${prefix}_${name}">
        ${entries.map(([value, label]) => `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(label)}</option>`).join('')}
    </select></label>`;
    const designs = motionEntries(state.motionStyles || []);
    const current = direction.style?.id || 'auto';
    if (current !== 'auto' && !designs.some(style => style.id === current)) {
        designs.push({id: current, name: current, fallback: 'Preview unavailable'});
    }
    return `<fieldset><legend>Motion style</legend>${gallery(
        [{id: 'auto', name: 'Automatic', description: 'Select a style from the scene content.'}, ...designs],
        {name: prefix + '_style', value: current, scope: 'motion', label: 'Motion styles', favorite: true})}</fieldset>
        <div class="form-row">
        ${select('effects','Effects',[['none','None'],['sparks','Sparks'],['paper','Paper particles'],['dust','Dust'],['scanlines','Scanlines']],direction.effects || 'none')}
        ${select('camera','Camera',[['still','Still'],['push','Slow push'],['drift','Drift']],direction.camera || 'still')}
        ${select('transition','Transition',[['reveal','Reveal'],['cut','Cut']],direction.transition || 'reveal')}
        ${select('solver','Physics engine',[['procedural','Procedural'],['rapier','Rapier rigid bodies']],direction.solver || 'procedural')}
        <label>Intensity <input class="field" type="number" name="${prefix}_intensity" min="0" max="1" step=".05" value="${direction.intensity ?? .65}"></label>
        <label>Complexity <input class="field" type="number" name="${prefix}_complexity" min="1" max="5" value="${direction.complexity ?? 3}"></label>
        <label>Pacing <input class="field" type="number" name="${prefix}_pace" min=".5" max="2" step=".1" value="${direction.pace ?? 1}"></label>
        <label>Physics <input class="field" type="number" name="${prefix}_physics" min="0" max="1" step=".05" value="${direction.physics ?? .5}"></label>
        </div>`;
}

function motionDirection(fields, prefix) {
    const read = key => fields.get(prefix + '_' + key);
    const style = state.motionStyles?.find(item => item.id === read('style'));
    return {style:{id:read('style') || 'auto', version:style?.version || '1.0.0'},
        effects:read('effects'), camera:read('camera'), transition:read('transition'), solver:read('solver'),
        intensity:Number(read('intensity')), complexity:Number(read('complexity')),
        pace:Number(read('pace')), physics:Number(read('physics'))};
}

function motionProjectForm(selected) {
    const scenes = state.filmStoryboard?.scenes.filter(scene => scene.template === 'Explainer') || [];
    if (!scenes.length) return '';
    const manifest = state.filmMotion?.manifest;
    const scene = scenes.find(item => item.id === state.motionScene) || scenes[0];
    const direction = manifest?.overrides?.[scene.id]?.direction || manifest?.direction;
    const currentPlan = manifest?.overrides?.[scene.id]?.plan;
    return `<details ${manifest ? 'open' : ''}><summary>Programmable Motion settings</summary>
        <form id="motion-project" data-project="${esc(selected.id)}">
            <label><input type="checkbox" name="enabled" ${manifest ? 'checked' : ''}> Enable Programmable Motion</label>
            <label>Scene <select name="scene" class="field">${scenes.map(item => `<option value="${esc(item.id)}"
                ${item.id === scene.id ? 'selected' : ''}>${esc(item.title)}</option>`).join('')}</select></label>
            ${motionControls('motion', direction)}
            <label><input type="checkbox" name="scene_only" ${manifest?.overrides?.[scene.id]?.direction ? 'checked' : ''}> Apply style settings to this scene only</label>
            <label>Sprite asset ID <input class="field" name="sprite" pattern="[a-z][a-z0-9_]{0,47}" value="${esc(manifest?.overrides?.[scene.id]?.sprite || '')}"></label>
            <label>Sprite narration cue <select class="field" name="sprite_cue"><option value="">First spoken beat</option>
                ${[...new Set(scene.segments.map(segment => segment.cue))].map(cue =>
                    `<option value="${esc(cue)}" ${cue === manifest?.overrides?.[scene.id]?.sprite_cue ? 'selected' : ''}>${esc(cue)}</option>`).join('')}</select></label>
            <label>Render device <select name="motion_device" class="field"><option value="cpu">CPU only</option>
                <option value="auto" ${manifest?.device === 'auto' ? 'selected' : ''}>Browser automatic</option></select></label>
            <label><input type="checkbox" name="motion_review" ${manifest?.visual_review ? 'checked' : ''}> Require local vision review</label>
            <label>Animation direction <input class="field" name="instruction" maxlength="1000" placeholder="Show the signal states as a sequence"></label>
            ${currentPlan ? `<p>Current scene plan: ${esc(currentPlan.component)} · ${esc(currentPlan.labels.join(', '))}</p>` : ''}
            <div class="actions"><button class="btn" value="save">Save settings</button>
                <button class="btn" value="direct">Draft motion plan</button>
                <button class="btn primary" value="preview">Save and preview scene</button></div>
            <p role="status"></p>
        </form>
        </details>`;
}

function motionProduction() {
    const data = state.motionProduction;
    if (!data) return '';
    return card('Scheduled motion drafts', `<details><summary>Channel profiles and schedules</summary>
        <form id="motion-channel">
            <label>Channel ID <input class="field" name="channel" pattern="[a-z][a-z0-9_]{0,47}" placeholder="science_explainers" required></label>
            <label>Audience <input class="field" name="audience" maxlength="200" required></label>
            <label>Editorial direction <textarea class="field" name="instructions" maxlength="800"></textarea></label>
            <label>Required narration phrases, one per line <textarea class="field" name="required_phrases" maxlength="800"></textarea></label>
            <label>Forbidden narration phrases, one per line <textarea class="field" name="forbidden_phrases" maxlength="800"></textarea></label>
            <label>Topic backlog, one topic per line <textarea class="field" name="topics" maxlength="2400" required></textarea></label>
            ${data.suggestions?.length ? `<label>Ready ideas <select class="field" name="topic_suggestion">
                <option value="">Select an idea to add</option>${data.suggestions.map(item =>
                    `<option value="${esc(item.title)}">${esc(item.title)}</option>`).join('')}</select></label>` : ''}
            <label>Format <select class="field" name="format"><option value="youtube">YouTube</option><option value="reel">Reel</option></select></label>
            <label>Target seconds <input class="field" name="seconds" type="number" min="12" max="180" value="30"></label>
            ${motionControls('channel')}
            <button class="btn">Save channel version</button>
        </form>
        <form id="motion-schedule">
            <label>Channel version <select class="field" name="channel" required>
                <option value="">Select a saved profile</option>${data.channels.map(item =>
                    `<option value="${esc(item.id)}:${item.version}">${esc(item.id)} · v${item.version}</option>`).join('')}</select></label>
            <label>Minutes between drafts <input class="field" type="number" name="interval" min="10" max="10080" value="1440"></label>
            <button class="btn">Start draft schedule</button>
        </form>
        ${data.schedules.map(item => `<p>${esc(item.channel_id)} · v${item.channel_version} · ${item.position} queued
            ${item.stopped ? ' · stopped' : `<button class="btn" type="button" data-motion-stop="${esc(item.id)}">Stop schedule</button>`}</p>`).join('')}
    </details>`);
}

function coverEntry(item, name = item.title, description = '') {
    const image = state.projectCovers?.[item.id];
    return {id: item.id, name, description, fallback: 'Cover pending',
        samples: image ? [{image, label: 'Generated project cover'}] : []};
}

async function selectFilm(id, restoreFocus = false) {
    state.filmId = id;
    state.filmJob = null;
    state.filmBundleId = null;
    state.filmEditOpen = false;
    state.filmEditScene = null;
    state.filmProposal = null;
    await refreshLive('Explainers');
    if (restoreFocus) app.querySelector('[name="film_picker"]:checked')?.focus();
}

function explainerWorkspace(producer) {
    const catalog = state.filmCatalog;
    const selected = catalog?.projects.find(item => item.id === state.filmId);
    const savedStyles = catalog?.projects.filter(item => item.style_name && item.episode === 1) || [];
    const clonedVoices = (state.presenterProfiles || []).filter(p => p.kind === 'voice');
    const styles = visualEntries(catalog?.styles || {});
    const film = state.filmBundle;
    const status = state.filmStatus;
    const proposal = state.filmProposal?.project === selected?.id ? state.filmProposal : null;
    const edit = state.filmEdit?.project === selected?.id ? state.filmEdit : null;
    const summary = (title, scene) => `<section><h3>${title}</h3><strong>${esc(scene.title)}</strong>
        ${scene.segments.map(segment => `<p>${esc(segment.text)}</p>`).join('')}
        <p class="subtle">${esc([scene.params?.illustration, ...(scene.params?.cards || [])].filter(Boolean).join(' · '))}</p>
        ${scene.params?.math_diagram ? `<p class="subtle">3D diagram: ${esc(scene.params.math_diagram.kind)} · ${esc(
            [...scene.params.math_diagram.labels, ...(scene.params.math_diagram.details || [])].join(' · '))}</p>` : ''}</section>`;
    const selectedPanel = selected ? card(esc(selected.title), `
        <p class="subtle">${esc(catalog.styles[selected.style.preset]?.name || selected.style.preset)}
            · ${selected.episodes > 1 ? 'Episode ' + selected.episode + ' of ' + selected.episodes : 'Standalone film'}</p>
        ${selected.footage ? '<p class="subtle">Edited from original footage</p>' : ''}
        ${selected.source === 'pasted_script' ? '<p class="subtle">Created from your script</p>' : ''}
        <p class="subtle">Video route · ${state.filmMotion?.manifest ? 'Programmable Motion' : selected.renderer === 'threejs' ? 'Three.js animated workflow' : 'Classic SutraMotion'}</p>
        ${status ? `<div id="film-status" role="status">${jobStatus(status)}</div>` : tokenLine(selected.tokens)}
        ${film ? `<label>Watch a draft<select id="film-bundle" class="field">${state.filmBundles.map(item => `
            <option value="${esc(item.id)}" ${item.id === film.id ? 'selected' : ''}>${item.scene_preview ? 'Scene preview' : 'Full draft'}
            · ${esc(item.format === 'reel' ? 'Reel' : 'YouTube')} · ${esc(item.id.slice(0, 8))}</option>`).join('')}</select></label>
            <video class="film-video" controls playsinline src="${esc(film.files.video.url)}">
            ${film.files.captions_vtt ? `<track kind="captions" src="${esc(film.files.captions_vtt.url)}" srclang="en" label="English">` : ''}
            </video><p><a class="btn ghost" href="${esc(film.files.video.url)}" download>Download MP4</a></p>`
            : '<p class="subtle">Draft video will appear here when the worker finishes.</p>'}
        ${film?.chapters?.length ? `<nav class="actions" aria-label="Video chapters">${film.chapters.map(chapter =>
            button(esc(chapter.title), 'film-seek:' + chapter.start)).join('')}</nav>` : ''}
        ${film?.render_devices?.final_encode ? `<p class="subtle">Motion ${esc(film.render_devices.motion_graphics.toUpperCase())}
            · Final encoding ${esc(film.render_devices.final_encode.toUpperCase())}</p>` : ''}
        ${film?.stage_seconds?.scene_render != null ? `<p class="subtle">Scene rendering took ${esc(film.stage_seconds.scene_render)} s.
            Reused ${esc(film.visual_cache_hits)} scene renders.</p>` : ''}
        ${film?.warnings?.length ? `<details><summary>Render notes</summary><ul>${film.warnings.map(note =>
            `<li>${esc(note)}</li>`).join('')}</ul></details>` : ''}
        ${filmEditor(state.filmStoryboard, producer, selected.footage)}
        ${producer && !selected.footage ? motionProjectForm(selected) : ''}
        ${producer && state.filmStoryboard?.scenes?.length ? `
        <form id="film-revise">
            <label>Scene<select class="field" name="scene">${state.filmStoryboard.scenes.map(scene =>
                `<option value="${esc(scene.id)}" ${state.filmEditScene === scene.id ? 'selected' : ''}>${esc(scene.title)}</option>`).join('')}</select></label>
            <label>Revision<textarea class="field" name="instruction" rows="3" minlength="3" maxlength="1000"
                placeholder="Make the opening shorter and more upbeat" required>${esc(edit?.instruction || '')}</textarea></label>
            <div class="actions"><button class="btn primary" ${edit?.stage === 'working' ? 'disabled' : ''}>${
                edit?.stage === 'working' ? 'Working…' : 'Review AI edit'}</button>
                <label><input name="full" type="checkbox" ${edit?.full ? 'checked' : ''}> Rebuild full draft</label></div>
            <p id="film-revise-status" role="status" ${edit ? '' : 'hidden'}>${esc(editNote(edit))}</p>
        </form><p>${button('Preview selected scene', 'live-film-render:scene', 'btn ghost')}
        ${button('Render full draft', 'live-film-render', 'btn ghost')}
        ${catalog.comfyui && !selected.footage ? button('Generate scene artwork', 'live-film-art', 'btn ghost') : ''}</p>` : ''}
        ${proposal ? `<form id="film-apply"><h3>Proposed scene edit</h3><div class="grid two">
            ${summary('Current', proposal.before)}${summary('Proposed', proposal.scene)}</div>
            <button class="btn primary">${proposal.preview ? 'Apply and preview scene' : 'Apply and rebuild film'}</button>
            <button class="btn" type="submit" value="discard">Discard</button></form>` : ''}
    `) : card('Drafts', '<p class="subtle">Choose a film to preview or revise.</p>');
    const form = producer && catalog ? card('New explainer', `<form id="film-create">
        <fieldset><legend>Video creation route</legend>${gallery(routes,
            {name: 'renderer', value: 'threejs', label: 'Creation routes', filter: false})}</fieldset>
        <label><input type="checkbox" name="three_look" value="1.0.0"> Use enhanced Three.js visuals</label>
        <fieldset id="film-motion-settings" hidden disabled><legend>Programmable Motion settings</legend>
            ${motionControls('motion')}
            <label>Render device <select name="motion_device" class="field"><option value="cpu">CPU only</option><option value="auto">Browser automatic</option></select></label>
            <label><input type="checkbox" name="motion_review"> Require local vision review</label>
        </fieldset>
        <label>Start with<select id="film-source" name="source" class="field">
            <option value="idea">An idea</option><option value="script">Paste script</option>
        </select></label>
        <fieldset data-film-input="idea">
            <label>What should the video explain?<textarea class="field" name="idea" rows="4" minlength="5"
                maxlength="2400" placeholder="Explain why fireflies light up to a curious beginner" required></textarea></label>
        </fieldset>
        <fieldset data-film-input="script" hidden disabled>
            <label>Video title<input class="field" name="script_title" maxlength="100" required></label>
            <label>Narration script<textarea class="field" name="script" rows="9" maxlength="200000" required></textarea></label>
            <p class="subtle">Use ## for a chapter and ### for a scene title. Separate narration beats with blank lines.</p>
        </fieldset>
        <fieldset id="film-preset-gallery"><legend>Visual style</legend>${gallery(styles,
            {name: 'preset', value: styles[0]?.id, label: 'Visual styles', favorite: true})}</fieldset>
        <details><summary>Reuse a saved style</summary>${gallery(
            [{id: '', name: 'Use the selected preset'}, ...savedStyles.map(item => coverEntry(item, item.style_name, item.title))],
            {name: 'reuse_style', value: '', label: 'Saved styles', filter: savedStyles.length > 3})}</details>
        <div class="form-row">
            <label data-film-idea-only>Target seconds<input class="field" name="seconds" type="number" min="12" max="10800" value="30">
                <small class="subtle" id="film-length"></small></label>
            <label>Format<select class="field" name="format"><option value="youtube">YouTube · 16:9</option>
                <option value="reel">Reel · 9:16</option><option value="both">Both formats</option></select></label>
            <label data-film-idea-only>Episodes<input class="field" name="episodes" type="number" min="1" max="4" value="1"></label>
        </div>
        <div class="form-row">
            <label>Caption and cue timing<select class="field" name="align">
                <option value="whisperx">Match the narration (WhisperX)</option><option value="proportional">Fast draft timing</option>
            </select></label>
            <label>Final encoding<select class="field" name="video_device">
                <option value="auto">Automatic</option><option value="cpu">CPU only</option>
            </select></label>
        </div>
        <div class="form-row">
            <label>Narrator<select class="field" name="voice"><option value="am_michael">Michael</option>
                <option value="af_heart">Heart</option>
                ${clonedVoices.length ? `<optgroup label="Cloned voices">${clonedVoices.map(p =>
                    `<option value="${esc(p.id)}">${esc(p.name)}${p.version ? ' · version ' + esc(p.version) : ''}</option>`).join('')}</optgroup>` : ''}
                <option value="none">On-screen text only</option></select></label>
            <label>Sound<select class="field" name="audio"><option value="score">Music only</option>
                <option value="score_and_cues">Music and marked sound cues</option>
                <option value="cues">Marked sound cues only</option>
                <option value="voice">No added sound</option></select></label>
        </div>
        <label><input type="checkbox" name="character" checked> Include the animated guide</label>
        <details data-film-idea-only><summary>Edit existing footage</summary>
            <label>Presenter recording (MP4/MOV)<input class="field" type="file" name="footage" accept="video/mp4,video/quicktime"></label>
            <label>Screen recording (optional MP4/MOV)<input class="field" type="file" name="screen" accept="video/mp4,video/quicktime"></label>
            <p class="subtle">Use English speech, up to 2 minutes and 36 MB per file. Line up both recordings at the start.
                A footage edit is a single episode and keeps your original voice.</p>
        </details>
        <details><summary>Brand and media</summary>
            <label>Save the style as<input name="style_name" class="field" maxlength="64" placeholder="e.g. Night Science"></label>
            <div class="form-row"><label><input type="checkbox" name="custom_colors"> Set brand colors</label>
                <label>Background <input name="background" type="color" value="#11172b"></label>
                <label>Accent <input name="accent" type="color" value="#63e5cf"></label></div>
            <label>Style reference for colors<input class="field" type="file" name="style_reference" accept="image/png,image/jpeg,image/webp,video/mp4,video/quicktime"></label>
            <label>Photo<input class="field" type="file" name="photo" accept="image/png,image/jpeg,image/webp"></label>
            <label>Music<input class="field" type="file" name="music" accept=".wav,.mp3"></label>
            <p class="subtle">Up to 12 MB per file.</p>
        </details>
        <label><input type="checkbox" name="render_now" checked> Render a draft after creating the storyboard</label>
        <p id="film-create-status" role="status"></p><button class="btn primary">Create with local model</button>
    </form>`) : '';
    return heading('Production', 'Animated explainers', 'Turn an idea, script, or recording into a narrated film.',
        button('Refresh drafts', 'live-refresh'))
        + (producer ? modelCard() : '')
        + (producer ? motionProduction() : '')
        + (state.liveError ? `<p role="alert">${esc(state.liveError)}</p>` : '')
        + (status && !selected ? `<div id="film-status" role="status">${jobStatus(status)}</div>` : '')
        + skillGallery('Explainers')
        + `<div class="film-gallery-workspace">${card('Your films', gallery((catalog?.projects || []).map(item =>
            coverEntry(item, item.title, item.episodes > 1 ? 'Episode ' + item.episode : '')),
            {name: 'film_picker', value: state.filmId, label: 'Your films'}),
            selected ? '<button class="btn" type="button" data-film-clear>Clear selection</button>' : '')}
            ${selected ? selectedPanel : ''}${form}</div>`;
}

app.addEventListener('change', event => {
    if (['renderer', 'three_look', 'footage'].includes(event.target.name) && event.target.form?.id === 'film-create') {
        const form = event.target.form;
        const renderer = form.elements.renderer.value;
        const motion = form.querySelector('#film-motion-settings');
        const toggle = form.elements.three_look;
        const recorded = form.elements.footage.files.length > 0;
        toggle.disabled = toggle.closest('label').hidden = renderer !== 'threejs' || recorded;
        motion.hidden = renderer !== 'programmable';
        motion.disabled = motion.hidden;
        updateGallerySamples(form.querySelector('#film-preset-gallery'),
            visualEntries(state.filmCatalog.styles, recorded ? 'classic' : renderer, toggle.checked));
    }
    if (event.target.name === 'scene' && event.target.form?.id === 'motion-project') {
        state.motionScene = event.target.value;
        render();
    }
    if (event.target.id !== 'film-source') return;
    const form = event.target.form;
    const isScript = event.target.value === 'script';
    form.querySelectorAll('[data-film-input]').forEach(fieldset => {
        const disabled = fieldset.dataset.filmInput !== event.target.value;
        fieldset.hidden = disabled;
        fieldset.disabled = disabled;
    });
    form.querySelector('button.primary').textContent = isScript ? 'Create from your script' : 'Create with local model';
    form.querySelectorAll('[data-film-idea-only]').forEach(element => {
        element.hidden = isScript;
        element.querySelectorAll('input').forEach(input => { input.disabled = isScript; });
    });
});

app.addEventListener('click', async event => {
    if (event.target.closest('[data-film-clear]')) {
        selectFilm('');
        return;
    }
    const stop = event.target.closest('[data-motion-stop]');
    if (stop) {
        try {
            await api('/api/motion/production/schedules/' + encodeURIComponent(stop.dataset.motionStop) + '/stop', {method:'POST'});
            await refreshLive('Explainers');
        } catch (error) { toast(error.message); }
    }
});

app.addEventListener('change', event => {
    const input = event.target;
    if (input.name !== 'topic_suggestion' || input.form?.id !== 'motion-channel' || !input.value) return;
    const topics = input.form.elements.topics;
    const existing = topics.value.split('\n').map(line => line.trim()).filter(Boolean);
    if (existing.length < 8 && !existing.some(line => line.toLowerCase() === input.value.toLowerCase())) {
        topics.value = [...existing, input.value].join('\n');
    }
    input.value = '';
});

app.addEventListener('submit', async event => {
    const form = event.target;
    if (!['motion-project','motion-channel','motion-schedule'].includes(form.id)) return;
    event.preventDefault();
    const fields = new FormData(form);
    if (form.id !== 'motion-project') {
        const button = event.submitter;
        if (button) button.disabled = true;
        try {
            if (form.id === 'motion-channel') {
                const id = fields.get('channel');
                const latest = state.motionProduction.channels.find(item => item.id === id);
                await api('/api/motion/production/channels', {method:'POST',body:{
                    id, base_version:latest?.version || 0, audience:fields.get('audience'), instructions:fields.get('instructions'),
                    topics:fields.get('topics').split('\n').map(line => line.trim()).filter(Boolean),
                    required_phrases:fields.get('required_phrases').split('\n').map(line => line.trim()).filter(Boolean),
                    forbidden_phrases:fields.get('forbidden_phrases').split('\n').map(line => line.trim()).filter(Boolean),
                    format:fields.get('format'), seconds:Number(fields.get('seconds')),
                    motion:{direction:motionDirection(fields, 'channel')},
                }});
            } else {
                const [channel, version] = fields.get('channel').split(':');
                await api('/api/motion/production/schedules', {method:'POST',body:{
                    channel, version:Number(version), interval_minutes:Number(fields.get('interval')),
                }});
            }
            await refreshLive('Explainers');
            toast(form.id === 'motion-channel' ? 'Channel version saved' : 'Draft schedule started');
        } catch (error) { toast(error.message); }
        finally { if (button) button.disabled = false; }
        return;
    }
    const selected = state.filmCatalog.projects.find(item => item.id === form.dataset.project);
    const url = '/api/motion/projects/' + encodeURIComponent(selected.id);
    const scene = fields.get('scene');
    const selectedDirection = motionDirection(fields, 'motion');
    const previous = state.filmMotion;
    const manifest = {...previous?.manifest, enabled:fields.has('enabled'), device:fields.get('motion_device'),
        visual_review:fields.has('motion_review'),
        overrides:{...previous?.manifest?.overrides}};
    const action = event.submitter?.value;
    if (event.submitter) event.submitter.disabled = true;
    try {
        let automaticTiming = false;
        if (fields.has('scene_only')) {
            manifest.overrides[scene] = {...manifest.overrides[scene], direction:selectedDirection};
        } else {
            manifest.direction = selectedDirection;
            if (manifest.overrides[scene]) delete manifest.overrides[scene].direction;
        }
        manifest.overrides[scene] ||= {};
        manifest.overrides[scene].sprite = fields.get('sprite') || null;
        manifest.overrides[scene].sprite_cue = fields.get('sprite') ? fields.get('sprite_cue') || null : null;
        if (action === 'direct') {
            const draft = await api(url + '/direct', {method:'POST', body:{scene, direction:fields.get('instruction')}});
            manifest.overrides[scene] = {...manifest.overrides[scene], plan:draft.plan};
            manifest.enabled = true;
            automaticTiming = draft.timing === 'narration';
        }
        state.filmMotion = await api(url, {method:'PUT', body:{manifest, revision:previous?.revision || null}});
        if (action === 'preview') {
            const job = await api(url + '/preview', {method:'POST', body:{scene, format:selected.formats[0]}});
            state.filmJob = job.job_id;
        }
        if (state.page === 'Explainers') await refreshLive('Explainers');
        if (action === 'preview') toast('Motion scene preview queued');
        else toast(automaticTiming ? 'Motion plan saved with automatic narration timing' : 'Motion settings saved');
    } catch (error) { toast(error.message); }
    finally { if (event.submitter) event.submitter.disabled = false; }
});

function editNote(edit) {
    if (!edit) return '';
    if (edit.stage === 'working') return `The local model is rewriting this scene… ${
        Math.round((Date.now() - edit.started) / 1000)} s so far. Nothing changes until you apply it.`;
    if (edit.stage === 'ready') return 'The new version is ready below. Apply it or discard it.';
    if (edit.stage === 'applied') return 'Applied. The rebuild is queued; its progress shows at the top of this panel.';
    return 'The edit did not run: ' + edit.error;
}

setInterval(() => {
    const note = document.querySelector('#film-revise-status');
    if (note && state.filmEdit?.stage === 'working') note.textContent = editNote(state.filmEdit);
}, 1000);

function duration(seconds) {
    if (seconds < 90) return Math.max(1, Math.round(seconds)) + ' s';
    const minutes = Math.round(seconds / 60);
    return minutes < 60 ? minutes + ' min' : Math.floor(minutes / 60) + ' h ' + (minutes % 60) + ' min';
}

// Reels and Shorts are short; a YouTube video can run as long as you like.
app.addEventListener('input', event => {
    const form = event.target.form;
    if (form?.id !== 'film-create' || !['seconds', 'format'].includes(event.target.name)) return;
    const input = form.elements.seconds;
    const reel = form.elements.format.value !== 'youtube';
    input.max = reel ? 180 : 10800;
    form.querySelector('#film-length').textContent = reel ? 'A Reel runs up to 180 seconds.'
        : Number(input.value) >= 60 ? 'About ' + duration(Number(input.value)) + ' of video.' : '';
});

const STATUS = {running: ['Processing', ''], queued: ['Waiting', 'blue'], completed: ['Done', 'green'],
    failed: ['Failed', 'red'], quarantined: ['Failed', 'red'], cancelled: ['Stopped', 'gray'], interrupted: ['Stopped', 'gray']};

function statusPill(job) {
    const [label, tone] = STATUS[job.state] || [job.state, 'gray'];
    return `<span class="pill status ${tone} ${esc(job.state)}">${label}</span>`;
}

// Script, Narration, Animation and Export, each with a check, a spinner or a wait, and how far along it is.
function stageTracker(steps) {
    if (!steps?.length) return '';
    return `<ol class="stages">${steps.map(step => {
        const count = step.total > 1 ? `${step.done} of ${step.total}` : '';
        const note = step.state === 'completed' ? 'done' : step.state === 'running' ? 'about ' + duration(step.remaining) + ' left' : 'waiting';
        const mark = step.state === 'completed' ? '✓' : step.state === 'running' ? '<span class="spin"></span>' : '';
        return `<li class="stage-item ${esc(step.state)}"><span class="stage-mark">${mark}</span>
            <strong>${esc(step.name)}</strong><small>${[count, note].filter(Boolean).join(' · ')}</small></li>`;
    }).join('')}</ol>`;
}

function progressBar(steps, state) {
    if (!steps?.length) return state === 'running' ? '<div class="progress live busy"><i style="width:35%"></i></div>' : '';
    const share = steps.reduce((sum, step) => sum + (step.state === 'completed' ? 1 : step.total ? step.done / step.total : 0), 0) / steps.length;
    const percent = Math.round(share * 100);
    return `<div class="progress live ${state === 'running' ? 'busy' : ''}" role="progressbar" aria-valuemin="0" aria-valuemax="100"
        aria-valuenow="${percent}"><i style="width:${Math.max(percent, state === 'running' ? 4 : 0)}%"></i></div>
        <p class="subtle">${percent}% complete</p>`;
}

function jobStatus(job) {
    const eta = job.eta;
    let time = '';
    if (job.state === 'queued' && job.worker === false) {
        // Nothing is processing the queue, so a countdown would never finish.
        return `<p>${statusPill(job)} <strong>nothing is processing your films yet</strong>.</p>
            <p>${button('Start processing', 'film-start-worker', 'btn primary')}</p>
            <p class="subtle">This starts the background helper that makes your video. Queued films begin on their own.</p>${tokenLine(job.tokens)}`;
    }
    if (eta && eta.remaining === null) time = 'no time estimate yet';
    else if (eta?.starts_in) time = `starts in about ${duration(eta.starts_in)}, then takes about ${duration(eta.remaining)}`;
    else if (eta) time = `about ${duration(eta.remaining)} left`;
    const link = ['queued', 'running'].includes(job.state) ? ` · <a href="#" data-page="Queue">Open queue</a>` : '';
    return `<p>${statusPill(job)} ${time ? esc(time) : ''}${job.error ? ' · ' + esc(job.error) : ''}${link}</p>
        ${progressBar(eta?.steps, job.state)}${stageTracker(eta?.steps)}${tokenLine(job.tokens)}`;
}

function queueBoard(board, producer) {
    if (!board) return card('Queue', '<p>Loading…</p>');
    const workerOff = board.worker === false && (board.waiting.length || board.running.length);
    const when = job => !job.eta ? '' : job.eta.remaining === null ? 'no time estimate yet'
        : board.worker === false ? 'starts once processing is on'
        : job.eta.starts_in ? `starts in about ${duration(job.eta.starts_in)}, takes about ${duration(job.eta.remaining)}`
        : 'starts next';
    const alert = workerOff ? `<div class="queue-alert"><div><strong>Processing is off</strong>
        <p class="subtle">Nothing will start until the background helper runs.</p></div>
        ${producer ? button('Start processing', 'film-start-worker', 'btn primary') : ''}</div>` : '';
    const now = board.running.map(job => `<div class="now-card"><div class="now-head"><div class="grow"><strong class="film-title">${esc(job.title)}</strong>
            <p class="subtle">${esc(job.kind)} · ${esc(job.id.slice(0, 8))}</p></div>${statusPill(job)}
            ${producer ? button('Cancel', 'live-cancel:' + job.id) : ''}</div>
        ${progressBar(job.eta?.steps, 'running')}${stageTracker(job.eta?.steps)}
        <p class="subtle">${job.eta?.remaining != null ? 'about ' + duration(job.eta.remaining) + ' left' : 'no time estimate yet'}</p></div>`).join('')
        || `<div class="empty">${board.waiting.length ? 'Nothing is processing right now.' : 'The queue is empty.'}</div>`;
    const last = board.waiting.length;
    const next = board.waiting.map(job => `<div class="project-row queue-row"><span class="queue-pos">${job.position}</span>
        <div class="grow"><strong>${esc(job.title)}</strong><p class="subtle">${statusPill(job)} ${esc(when(job))}</p></div>
        ${producer ? `<div class="queue-actions">
            <button class="btn" data-action="live-move:up:${esc(job.id)}" title="Move earlier" aria-label="Move earlier" ${job.position === 1 ? 'disabled' : ''}>▲</button>
            <button class="btn" data-action="live-move:down:${esc(job.id)}" title="Move later" aria-label="Move later" ${job.position === last ? 'disabled' : ''}>▼</button>
            <button class="btn" data-action="live-move:top:${esc(job.id)}" ${job.position === 1 ? 'disabled' : ''}>Run next</button>
            ${button('Cancel', 'live-cancel:' + job.id)}</div>` : ''}</div>`).join('');
    const recent = board.recent.map(job => `<div class="project-row queue-row"><div class="grow"><strong>${esc(job.title)}</strong>
        <p class="subtle">${statusPill(job)} ${esc(job.finished_at ? new Date(job.finished_at).toLocaleString() : '')}${job.error ? ' · ' + esc(job.error.slice(-160)) : ''}</p></div>
        ${producer && ['failed', 'cancelled', 'interrupted', 'quarantined'].includes(job.state) ? button('Retry', 'live-retry:' + job.id) : ''}</div>`).join('');
    return alert + card('Now processing', now) + card('Up next', next || '<p class="subtle">Nothing is waiting.</p>',
        `<span class="pill gray">${last} waiting</span>`) + card('Recent', recent || '<p class="subtle">No finished jobs yet.</p>');
}

// What the language model read and wrote for one video, including its later AI edits.
function tokenLine(tokens) {
    if (!tokens) return '';
    const count = value => value.toLocaleString('en-US');
    return `<p class="subtle">Language model · ${count(tokens.input + tokens.output)} tokens (${count(tokens.input)} in,
        ${count(tokens.output)} out) · ${count(tokens.requests)} ${tokens.requests === 1 ? 'request' : 'requests'}</p>`;
}

// The picker redraws only itself, so choosing a model keeps what is typed in the other forms.
function modelCard() {
    const llm = state.llm;
    const option = item => `<option value="${esc(item.id)}" ${item.id === llm.model ? 'selected' : ''}>${esc(item.id)}</option>`;
    const group = (label, items) => items.length ? `<optgroup label="${label}">${items.map(option).join('')}</optgroup>` : '';
    let content = '<p class="subtle">Connecting to Dual GPU Studio…</p>';
    if (llm) {
        const loaded = llm.models.filter(item => item.loaded);
        const missing = !llm.models.some(item => item.id === llm.model);
        const note = !llm.connected ? llm.error
            : missing ? 'This model is not in Dual GPU Studio. Choose another.'
            : loaded.some(item => item.id === llm.model) ? 'Connected. This model is loaded.'
            : 'Connected. This model loads on first use, which can take a few minutes.';
        content = `<label>Model<select class="field" id="llm-model" ${llm.connected ? '' : 'disabled'}>
                ${missing ? option({id: llm.model}) : ''}
                ${group('Loaded now', loaded)}${group('Loads on first use', llm.models.filter(item => !item.loaded))}
            </select></label>
            <p class="subtle" role="status">${esc(note)}</p>
            <details ${llm.connected ? '' : 'open'}><summary>Dual GPU Studio address</summary>
                <input class="field" id="llm-url" value="${esc(llm.url)}" aria-label="Dual GPU Studio address">
                <button type="button" class="btn" id="llm-connect">Connect</button></details>`;
    }
    return `<div id="llm-card">${card('Local model · writes your scripts and edits', content)}</div>`;
}

function showModels() {
    const element = document.querySelector('#llm-card');
    if (element) element.outerHTML = modelCard();
}

async function loadModels(choice) {
    try {
        state.llm = await api('/api/llm', choice ? {method: 'PUT', body: choice} : {});
        if (choice) toast(state.llm.connected ? 'Saved' : state.llm.error);
    } catch (error) {
        toast(error.message);
    }
    showModels();
}

app.addEventListener('change', event => {
    if (event.target.id === 'llm-model') loadModels({url: state.llm.url, model: event.target.value});
});
app.addEventListener('click', event => {
    if (event.target.id !== 'llm-connect') return;
    loadModels({url: document.querySelector('#llm-url').value, model: state.llm.model});
});

async function filmMedia(file, limit) {
    if (!file?.size) return null;
    if (file.size > limit * 1024 ** 2) throw new Error(file.name + ' exceeds ' + limit + ' MB');
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(new Error('Could not read the selected file'));
        reader.readAsDataURL(file);
    });
}

app.addEventListener('submit', async event => {
    const form = event.target;
    if (!['film-create', 'film-revise', 'film-edit', 'film-apply'].includes(form.id)) return;
    event.preventDefault();
    const submit = form.querySelector('button[type="submit"], button');
    submit.disabled = true;
    const fields = new FormData(form);
    const status = form.querySelector('#film-create-status');
    const post = (path, body) => api(path, {method: 'POST', body});
    try {
        if (status) {
            const isScript = fields.get('source') === 'script';
            status.textContent = isScript ? 'Preparing scenes from your script…' : 'Writing the storyboard with the local model…';
            const preset = fields.get('preset');
            const style = fields.has('custom_colors')
                ? {preset, background: fields.get('background'), accent: fields.get('accent')}
                : {preset};
            const media = ['photo', 'music', 'style_reference', 'footage', 'screen'];
            if (fields.get('footage')?.size) status.textContent = 'Transcribing the recording locally and planning the cuts…';
            const files = await Promise.all(media.map(key => filmMedia(fields.get(key),
                ['footage', 'screen'].includes(key) ? 36 : 12)));
            const payload = {
                idea: fields.get(isScript ? 'script_title' : 'idea').trim(),
                script: isScript ? fields.get('script') : null,
                seconds: isScript ? 30 : Number(fields.get('seconds')),
                format: fields.get('format'), episodes: isScript ? 1 : Number(fields.get('episodes')),
                voice: fields.get('voice'), audio: fields.get('audio'), character: fields.has('character'),
                align: fields.get('align'), video_device: fields.get('video_device'), render_now: fields.has('render_now'),
                renderer: fields.get('renderer') === 'programmable' ? 'classic' : fields.get('renderer') || 'threejs',
                ...(fields.has('three_look') && !fields.get('footage')?.size ? {three_look: fields.get('three_look')} : {}),
                ...(fields.get('renderer') === 'programmable' ? {motion:{direction:motionDirection(fields, 'motion'),
                    device:fields.get('motion_device'), visual_review:fields.has('motion_review')}} : {}),
                reuse_style: fields.get('reuse_style') || null, style_name: fields.get('style_name'), style,
                ...Object.fromEntries(media.map((key, index) => [key, files[index]])),
            };
            const queued = payload.episodes === 1 && files.every(file => !file);
            const result = await post(queued ? '/api/explainers/local' : '/api/explainers', payload);
            const item = queued ? result : result.projects[0];
            state.filmId = item.id;
            state.filmJob = item.job_id;
            state.filmBundleId = null;
            state.filmProposal = null;
            toast(state.filmJob ? 'Draft queued' : 'Storyboard created');
        } else if (form.id === 'film-edit') {
            const story = structuredClone(state.filmStoryboard);
            const scene = story.scenes.find(item => item.id === form.dataset.scene);
            scene.title = fields.get('title').trim();
            scene.chapter = fields.get('chapter').trim() || null;
            scene.segments.forEach((segment, i) => { segment.text = fields.get('segment_' + i).trim(); });
            if (scene.template === 'Explainer') {
                if (fields.get('artwork_layout')) scene.params.artwork_layout = fields.get('artwork_layout');
                else delete scene.params.artwork_layout;
                scene.params.visual_beats = Array.from(form.querySelectorAll('.film-cue'), row => {
                    const get = key => row.querySelector('[data-cue="' + key + '"]');
                    return {cue: get('cue').value, phrase: get('phrase').value.trim() || null, text: get('text').value.trim(),
                        at: Number(get('at').value) / 100, sound: get('sound').checked,
                        focus: get('focus').value === '' ? null : Number(get('focus').value) / 100};
                }).filter(beat => beat.text).sort((a, b) => (a.cue === b.cue ? a.at - b.at :
                    a.cue === 'establish' ? -1 : 1));
            }
            const route = await saveFilmStory(story);
            state.filmEditOpen = true;
            state.filmEditScene = scene.id;
            if (event.submitter?.value === 'preview') {
                const film = state.filmCatalog.projects.find(item => item.id === state.filmId);
                const result = await post(route + '/builds', {formats: film.formats, scope: {preview: true, scene: scene.id}});
                state.filmJob = result.job_id;
                state.filmBundleId = null;
                toast('Scene saved and preview queued');
            } else toast('Scene saved');
        } else if (form.id === 'film-revise') {
            const project = state.filmId;
            const id = encodeURIComponent(project);
            const scene = encodeURIComponent(fields.get('scene'));
            const preview = !fields.has('full');
            const edit = {project, instruction: fields.get('instruction'), full: !preview, stage: 'working', started: Date.now()};
            state.filmEdit = edit;
            state.filmEditScene = fields.get('scene');
            state.filmProposal = null;
            render();
            try {
                const result = await post(`/api/explainers/${id}/scenes/${scene}/proposal`, {instruction: edit.instruction, preview});
                edit.stage = 'ready';
                state.filmProposal = {...result, project, preview};
            } catch (error) {
                Object.assign(edit, {stage: 'failed', error: error.message});
                toast(error.message);
            }
            if (state.page === 'Explainers' && state.filmId === project) {
                render();
                document.querySelector(edit.stage === 'ready' ? '#film-apply' : '#film-revise-status')
                    ?.scrollIntoView({behavior: 'smooth', block: 'nearest'});
            }
            return;
        } else {
            const pending = state.filmProposal;
            if (!pending || pending.project !== state.filmId) return;
            if (event.submitter?.value !== 'discard') {
                const endpoint = `/api/explainers/${encodeURIComponent(pending.project)}/scenes/${encodeURIComponent(pending.scene.id)}/apply`;
                const result = await post(endpoint, {scene: pending.scene, revision: pending.revision, preview: pending.preview});
                if (state.filmId !== pending.project) return;
                state.filmJob = result.job_id;
                state.filmBundleId = null;
                toast('Revised draft queued');
                if (state.filmEdit) state.filmEdit.stage = 'applied';
            } else state.filmEdit = null;
            state.filmProposal = null;
        }
        await refreshLive('Explainers');
    } catch (error) {
        if (status) status.textContent = error.message;
        else toast(error.message);
    } finally {
        submit.disabled = false;
    }
});

// Minutes and seconds, for a log where "12 min" is too coarse.
function exact(seconds) {
    if (!seconds) return '—';
    const total = Math.max(1, Math.round(seconds));
    if (total < 60) return total + ' s';
    if (total < 3600) return Math.floor(total / 60) + ' min ' + (total % 60) + ' s';
    return Math.floor(total / 3600) + ' h ' + Math.floor(total % 3600 / 60) + ' min';
}

function dashboard() {
    const data = state.dashboard;
    const header = heading('Workspace', 'Dashboard', 'Time and language-model tokens for every video.',
        button('Refresh', 'live-refresh')) + (state.liveError ? `<p role="alert">${esc(state.liveError)}</p>` : '');
    if (!data) return header + '<p class="subtle">Loading…</p>';
    const count = value => (value || 0).toLocaleString('en-US');
    const when = value => value ? new Date(value).toLocaleString() : '—';
    const tile = (label, value, note) => `<section class="card"><small class="subtle">${label}</small>
        <strong>${value}</strong><small class="subtle">${note}</small></section>`;
    const table = (headings, rows) => `<div class="table-scroll"><table class="table"><thead><tr>${headings.map(name =>
        `<th>${name}</th>`).join('')}</tr></thead><tbody>${rows.map(row =>
        `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    const totals = data.totals;
    const videos = data.videos.map(video => {
        const facts = [
            ['Status', video.state + (video.error ? ' · ' + video.error : '')],
            ['Formats', video.formats.join(', ')],
            ['Renderer', video.renderer === 'threejs' ? 'Three.js' : video.renderer],
            ['Scenes', video.scenes],
            ['Length asked for', video.requested_seconds && exact(video.requested_seconds)],
            ['File size', video.bytes && (video.bytes / 1024 ** 2).toFixed(1) + ' MB'],
            ['Animation drawn on', video.devices?.motion_graphics?.toUpperCase()],
            ['Final encoding on', video.devices?.final_encode?.toUpperCase()],
            ['Model', video.models.join(', ')],
            ['Time waiting on the model', video.model_seconds && exact(video.model_seconds)],
            ['Folder', video.folder],
        ].filter(([, value]) => value);
        return `<details class="card video-log"><summary>
            <span class="video-name"><strong>${esc(video.title)}</strong>
                <small class="subtle">${esc(video.type)} · ${esc(when(video.created))} · ${esc(video.state)}</small></span>
            <span><b>${exact(video.video_seconds)}</b><small class="subtle">video length</small></span>
            <span><b>${exact(video.making_seconds)}</b><small class="subtle">time to make</small></span>
            <span><b>${video.requests ? count(video.input + video.output) : '—'}</b><small class="subtle">tokens</small></span>
        </summary>
        <dl>${facts.map(([name, value]) => `<dt>${name}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
        ${video.steps?.length ? '<h3>Time by step, latest full build</h3>' + table(['Step', 'Took'],
            video.steps.map(step => [esc(step.name), exact(step.seconds)])) : ''}
        ${video.jobs.length ? '<h3>Runs</h3>' + table(['What', 'When', 'Result', 'Took'],
            video.jobs.map(job => [esc(job.what), esc(when(job.at)), esc(job.state), exact(job.seconds)])) : ''}
        ${video.requests ? `<h3>Model requests: ${count(video.requests)} · ${count(video.input)} tokens in,
            ${count(video.output)} out</h3>` + table(['When', 'For', 'In', 'Out', 'Took'], video.request_log.map(item =>
            [esc(when(item.at)), esc(item.task), count(item.input), count(item.output), exact(item.seconds)])) : ''}
        </details>`;
    }).join('');
    return header + `<div class="stats">
        ${tile('Videos', count(totals.videos), exact(totals.video_seconds) + ' of finished video')}
        ${tile('Tokens', count(totals.input + totals.output), count(totals.input) + ' in · ' + count(totals.output) + ' out')}
        ${tile('Model requests', count(totals.requests), exact(totals.model_seconds) + ' waiting on the model')}
        ${tile('Time making videos', exact(totals.making_seconds), 'all runs, including rebuilds')}
    </div><div class="grid">${videos || '<p class="subtle">No videos yet.</p>'}</div>`;
}

function presenterWorkspace(producer) {
    const section = presenter.section();
    const intro = heading('Studio', 'Presenter Studio', 'Create voices and avatars, then use them in presenter videos.');
    const error = state.liveError ? `<p role="alert">${esc(state.liveError)}</p>` : '';
    const tools = presenter.view(producer);
    const content = section === 'editor' ? tools + presenterVideoTools(producer)
        : tools + presenterProfiles(section === 'voice' ? 'voice' : 'presenter');
    return intro + presenter.switcher() + error + skillGallery('Presenter Studio')
        + `<div id="presenter-workspace" role="tabpanel" aria-labelledby="presenter-tab-${section}">${content}</div>`;
}

function presenterProfiles(kind) {
    const profiles = (state.presenterProfiles || []).filter(profile => profile.kind === kind);
    const rows = profiles.map(profile => `<tr>
        <td>${esc(profile.name)}</td><td>${esc(profile.version ?? 'None')}</td>
    </tr>`).join('');
    return card(kind === 'voice' ? 'Voice profiles' : 'Avatar profiles', rows ? `<table class="table">
        <thead><tr><th>Name</th><th>Active version</th></tr></thead><tbody>${rows}</tbody></table>`
        : '<p>No profiles loaded.</p>');
}

function presenterVideoTools(producer) {
    return (producer ? card('Compose an existing presenter video', `<form id="presenter-compose"><p class="subtle">Use a completed lip-synced render from the clone. Choose its placement on a solid-color background.</p><label>Presenter render <select class="field" name="asset_id" required>${(state.presenterRenders || []).map(item => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join('')}</select></label><label>Layout <select class="field" name="layout"><option value="bubble">Corner bubble</option><option value="side">Side by side</option><option value="full">Full screen</option></select></label><label>Background <input type="color" name="color" value="#21162e"></label><button class="btn primary" ${state.presenterRenders?.length ? '' : 'disabled'}>Queue composition</button></form>${state.compositionJob ? `<p>Composition: ${esc(state.compositionJob.state)} ${esc(state.compositionJob.error || '')}</p>${state.compositionJob.state === 'completed' ? `<video controls style="max-width:100%" src="/api/presenter-studio/compositions/${esc(state.compositionJob.id)}"></video><p><a href="/api/presenter-studio/compositions/${esc(state.compositionJob.id)}">Download video</a></p>` : ''}` : ''}`) : '') + (producer ? card('Personalised explainer batch', `<form id="presenter-batch"><p class="subtle">Create one narrated explainer per CSV row. Use column names like {{name}} in the title or script. Use the Video Editor batch controls for presenter videos.</p><label>Title template <input class="field" name="title" placeholder="A message for {{name}}" required maxlength="2400"></label><label>Script template <textarea class="field" name="script" placeholder="Hello {{name}}, welcome to {{company}}." required minlength="2" maxlength="50000"></textarea></label><label>CSV data <textarea class="field" name="csv" placeholder="name,company&#10;Asha,Acme" required maxlength="500000"></textarea></label><label>Format <select class="field" name="format"><option value="youtube">YouTube</option><option value="reel">Reel</option><option value="both">Both</option></select></label><button class="btn primary">Queue batch</button></form>`) + card('Document to video', `<form id="presenter-document"><p class="subtle">Extract text from a PDF, DOCX, TXT or Markdown file and draft a script using Dual GPU Studio. Review the result before queuing an explainer.</p><label>Document <input type="file" class="field" name="document" accept=".pdf,.docx,.txt,.md" required></label><label>Direction <input class="field" name="instruction" maxlength="1000" placeholder="Who is this video for?"></label><button class="btn primary">Draft script</button></form><form id="presenter-document-video" hidden><label>Title <input class="field" name="idea" maxlength="100" required></label><label>Script <textarea class="field" name="script" maxlength="20000" required></textarea></label><button class="btn primary">Queue explainer</button> <button class="btn" type="button" id="presenter-open-script">Open in presenter editor</button></form>`) : '');
}

function liveBody() {
    const project = state.liveProject || state.projects.find(p => p.id === state.projectId) || state.projects[0];
    const producer = ['owner', 'producer'].includes(state.user.role);
    const reviewer = state.user.role !== 'viewer';
    if (state.page === 'Explainers') return explainerWorkspace(producer);
    if (state.page === 'Dashboard') return dashboard();
    if (state.page === 'Presenter Studio') return presenterWorkspace(producer);
    if (state.page === 'Anime Creation') return anime.view(producer);
    const projectSelect = state.projects.length
        ? `<label>Project <select class="field" id="project-picker">${state.projects.map(p =>
            `<option value="${esc(p.id)}" ${p.id === project?.id ? 'selected' : ''}>${esc(p.title)}</option>`).join('')}</select></label>`
        : '<p class="subtle">No projects yet.</p>';
    const loadNote = state.liveError ? `<p role="alert">${esc(state.liveError)}</p>` : '';
    const refresh = button('Refresh', 'live-refresh');
    const build = producer ? button('Queue build', 'live-build', 'btn primary') : '';
    const title = project ? esc(project.title) : 'Choose a project';
    if (state.page === 'Home') {
        const active = state.projects.map(p => `<div class="project-row"><div class="grow"><strong>${esc(p.title)}</strong>
            <p>${esc(p.stage)} · ${esc(p.build_class)}</p></div>${button('Open', 'live-project:' + p.id)}</div>`).join('');
        const current = (state.jobs || []).filter(job => ['queued', 'running'].includes(job.state));
        return heading('Workspace', 'Studio overview', '', refresh)
            + loadNote + skillGallery() + card('Projects', active || '<p>No projects yet.</p>')
            + card('Active jobs', current.length ? current.map(j => `<strong>${esc(j.project_id)}</strong>${jobStatus(j)}`).join('') : '<p>No active jobs.</p>')
            + card('GPU lanes', state.gpus?.lanes.length
                ? state.gpus.lanes.map(lane => `<p>${esc(lane.name)} · ${esc(lane.state)}</p>`).join('')
                : '<p>No GPU lanes configured.</p>');
    }
    if (state.page === 'Settings') {
        const providers = state.liveProviders;
        const owner = state.user.role === 'owner';
        const choices = (name, values) => `<label>${name === 'tts' ? 'Narration' : 'Alignment'}
            <select class="field" name="${name}" ${owner ? '' : 'disabled'}>${values.map(value =>
                `<option ${providers[name].name === value ? 'selected' : ''} value="${value}">${value}</option>`).join('')}</select></label>`;
        return heading('Workspace', 'Settings', '', refresh) + projectSelect + loadNote
            + card('Providers', providers ? `<form id="provider-settings">
                ${choices('tts', ['kokoro', 'espeak', 'recorded', 'qwen3tts', 'voxcpm'])}
                <label>Cloned voice profile <select class="field" name="tts_voice" ${owner ? '' : 'disabled'}><option value="">Choose a profile</option>${(state.presenterProfiles || []).filter(p => p.kind === 'voice').map(p => `<option value="${esc(p.id)}" ${providers.tts.voice === p.id ? 'selected' : ''}>${esc(p.name)} · version ${esc(p.version)}</option>`).join('')}</select></label>
                ${choices('align', ['none', 'proportional', 'whisperx'])}
                ${owner ? '<button class="btn primary">Save providers</button>' : ''}</form>` : '<p>Choose a project.</p>')
            + (producer ? modelCard() : '');
    }
    if (state.page === 'Ideas' && producer) {
        const actions = state.ideas.map(item => `<div class="project-row"><strong class="grow">${esc(item.title)}</strong>
            ${button('Draft with AI', 'live-idea-draft:' + item.id)}${item.project_id ? '' : button('Create project', 'live-idea-convert:' + item.id)}</div>`).join('');
        const result = state.liveDraft ? card('Generated draft', `<pre>${esc(JSON.stringify(state.liveDraft, null, 2))}</pre>`) : '';
        return ideaBoard() + loadNote + (actions ? card('Draft and convert', actions) : '') + result;
    }
    if (state.page === 'Facts') {
        const list = (state.liveFacts?.facts || []).map(fact => `<div class="project-row"><div class="grow">
            <strong>${esc(fact.id)}</strong><p>${esc(fact.display)} · ${esc(fact.status)}</p></div>
            ${state.user.role === 'owner' && fact.status === 'draft' ? button('Approve', 'live-fact:' + fact.id) : ''}</div>`).join('');
        return heading('Claims', 'Fact desk', '', refresh) + projectSelect + loadNote
            + card('Fact snapshot', state.liveFacts ? `<p>${esc(state.liveFacts.snapshot_id)} · Checkpoint ${esc(state.liveFacts.checkpoint)}</p>${list}` : '<p>No facts loaded.</p>');
    }
    if (state.page === 'Projects') {
        return heading('Workspace', 'Projects', '', refresh + (producer ? button('New project', 'live-create-project') : ''))
            + loadNote + card('Production projects', gallery(state.projects.map(p => ({
                ...coverEntry(p, p.title, p.stage + ' · ' + p.formats.join(', ')),
                action: {id: 'live-project:' + p.id, label: 'Open storyboard'},
            })), {label: 'Production projects'}));
    }
    if (state.page === 'Storyboard') {
        if (!project) return card('Storyboard', loadNote + projectSelect);
        const issues = (state.liveIssues || []).map(i => `<li>${esc(i.code)} · ${esc(i.where)} · ${esc(i.message)}</li>`).join('');
        return heading('Script room', title, '', producer ? button('Check script', 'live-check') + button('Save', 'live-save') + build : '')
            + loadNote + projectSelect
            + card('Storyboard YAML', `<textarea id="live-yaml" class="field field-area" ${producer ? '' : 'readonly'}>${esc(state.liveYaml || '')}</textarea><ul>${issues}</ul>`);
    }
    if (state.page === 'Queue') {
        return heading('Production', 'Queue', '', refresh) + loadNote + queueBoard(state.board, producer)
            + card('GPU lanes', state.gpus?.lanes.length
                ? state.gpus.lanes.map(l => `<p>${esc(l.name)} · ${esc(l.state)}</p>`).join('')
                : '<p>No GPU lanes configured.</p>');
    }
    if (state.page === 'Voice Lab') {
        const segments = (state.liveStoryboard?.scenes || []).flatMap(s => s.segments.map(segment => `${s.id}/${segment.id}`));
        const rows = segments.map(key => {
            const values = state.liveTakes?.[key] || [];
            const takes = Array.isArray(values) ? values : [values];
            const player = takes.map(t => {
                const path = (t.path || '').split('/').map(encodeURIComponent).join('/');
                return `<div class="project-row"><div class="grow">Take ${esc(t.take)} · ${esc(t.provider)} ${t.accepted ? '· Accepted' : ''}
                    ${path.startsWith('build/') ? `<audio controls preload="none" src="/api/media/projects/${encodeURIComponent(project.id)}/${esc(path)}"></audio>` : ''}
                    </div>${producer && !t.accepted ? button('Accept', `live-accept:${key}:${t.take}`) : ''}</div>`;
            }).join('');
            return card(esc(key), (producer ? button('Queue retake', 'live-retake:' + key) : '') + player);
        }).join('');
        return heading('Narration', 'Voice Lab', '', refresh) + loadNote + projectSelect + rows;
    }
    if (['Preview', 'Review', 'Publish'].includes(state.page)) {
        const bundles = state.liveBundles || [];
        const current = bundles.find(b => b.id === state.bundleId) || bundles[0];
        const selection = bundles.length ? `<label>Bundle <select id="bundle-picker" class="field">${bundles.map(b =>
            `<option value="${esc(b.id)}" ${b.id === current.id ? 'selected' : ''}>${esc(b.title || b.format)} · ${esc(b.build_class)} · ${esc(b.id.slice(0, 8))}</option>`).join('')}</select></label>` : '';
        const assets = current?.files || {};
        const player = assets.video?.url ? `<video id="live-video" controls preload="metadata" style="width:100%" src="${esc(assets.video.url)}"></video>` : '<p>No video yet.</p>';
        const downloads = Object.entries(assets).map(([role, entry]) => {
            const filename = role === 'video' && current?.title ? `="${esc(current.title)}.mp4"` : '';
            return `<p><a href="${esc(entry.url)}" download${filename}>${esc(role === 'video' ? current?.title || 'Video' : role)}</a></p>`;
        }).join('');
        const approve = current?.build_class === 'release' && current.state === 'qc_passed' && reviewer
            ? '<button id="live-approval" class="btn primary" data-action="live-approve" disabled>Approve after watching</button>' : '';
        const publish = current?.state === 'approved' && producer ? button('Publish bundle', 'live-publish', 'btn primary') : '';
        const comments = (state.liveComments || []).map(item => `<div class="project-row"><p class="grow">Frame ${esc(item.frame)} · ${esc(item.body)}</p>
            ${item.resolved_at ? '<span>Resolved</span>' : reviewer ? button('Resolve', 'live-resolve:' + item.id) : ''}</div>`).join('');
        const reviewForm = state.page === 'Review' && current ? `<textarea class="field" id="live-comment" placeholder="Comment at this frame"></textarea>${button('Add comment', 'live-comment')}${comments}` : '';
        const navigation = state.page === 'Review' && assets.video?.url
            ? `<div>${button('Previous frame', 'live-step:-1')} ${button('Next frame', 'live-step:1')} <span id="live-frame">Frame 0</span></div>` : '';
        return heading('Production', esc(state.page), '', refresh + (state.page === 'Preview' ? build : ''))
            + loadNote + projectSelect + selection + card('Video', player + navigation + approve + publish)
            + card('Files', downloads || '<p>No files available.</p>') + (reviewForm ? card('Comments', reviewForm) : '');
    }
    return null;
}

async function refreshLive(pageName) {
    if (pageName === 'Anime Creation') return anime.load();
    if (['Explainers', 'Settings'].includes(pageName)) loadModels();
    try {
        state.liveError = '';
        const projectPages = ['Projects', 'Storyboard', 'Voice Lab', 'Preview', 'Review', 'Publish', 'Facts', 'Settings'];
        if (pageName === 'Explainers') {
            [state.filmCatalog, state.motionStyles, state.projectCovers] = await Promise.all([
                api('/api/explainers'), api('/api/motion/styles').then(data => data.styles).catch(() => []),
                api('/api/project-covers').then(data => data.covers).catch(() => ({})),
            ]);
            try { state.presenterProfiles = (await api('/api/presenter-studio/profiles')).profiles; } catch { state.presenterProfiles = []; }
            if (['owner','producer'].includes(state.user.role)) {
                state.motionProduction = await api('/api/motion/production').catch(() => null);
            }
            const selected = state.filmCatalog.projects.find(item => item.id === state.filmId);
            state.filmStoryboard = null;
            state.filmBundles = [];
            state.filmBundle = null;
            state.filmMotion = null;
            state.filmStatus = state.filmJob ? await api('/api/jobs/' + encodeURIComponent(state.filmJob)) : null;
            if (selected) {
                state.filmMotion = await api('/api/motion/projects/' + encodeURIComponent(selected.id)).catch(() => null);
                const route = '/api/projects/' + encodeURIComponent(selected.id);
                const [story, bundles, jobs] = await Promise.all([
                    api(route + '/storyboard?raw=true'), api(route + '/bundles'), api('/api/jobs'),
                ]);
                state.filmStoryboard = story.storyboard;
                state.filmStoryRevision = story.revision;
                state.filmBundles = bundles.filter(item => item.files.video);
                state.filmBundle = state.filmBundles.find(item => item.id === state.filmBundleId) || state.filmBundles[0];
                state.filmStatus = state.filmStatus ||
                    jobs.find(item => item.project_id === selected.id);
            }
        } else if (projectPages.includes(pageName)) {
            [state.projects, state.projectCovers] = await Promise.all([api('/api/projects'),
                pageName === 'Projects' ? api('/api/project-covers').then(data => data.covers).catch(() => ({}))
                    : Promise.resolve(state.projectCovers)]);
            const project = state.projects.find(p => p.id === state.projectId) || state.projects[0];
            state.liveProject = project;
            state.projectId = project?.id;
            if (project && pageName === 'Facts') {
                state.liveFacts = await api(`/api/projects/${encodeURIComponent(project.id)}/facts`);
            }
            if (project && pageName === 'Settings') {
                state.liveProviders = await api(`/api/projects/${encodeURIComponent(project.id)}/providers`);
                try { state.presenterProfiles = (await api('/api/presenter-studio/profiles')).profiles; } catch { state.presenterProfiles = []; }
            }
            if (project && ['Storyboard', 'Voice Lab'].includes(pageName)) {
                const story = await api(`/api/projects/${encodeURIComponent(project.id)}/storyboard?raw=true`);
                state.liveStoryboard = story.storyboard;
                if (pageName === 'Storyboard') state.liveYaml = story.yaml_text;
                if (pageName === 'Voice Lab') state.liveTakes = await api(`/api/projects/${encodeURIComponent(project.id)}/takes`);
            }
            if (project && ['Preview', 'Review', 'Publish'].includes(pageName)) {
                state.liveBundles = await api(`/api/projects/${encodeURIComponent(project.id)}/bundles`);
                const bundle = state.liveBundles.find(b => b.id === state.bundleId) || state.liveBundles[0];
                state.bundleId = bundle?.id;
                if (pageName === 'Review' && bundle) {
                    state.liveComments = await api('/api/comments?target_type=bundle&target_id=' + encodeURIComponent(bundle.id));
                }
            }
        } else if (pageName === 'Home') {
            [state.projects, state.jobs, state.gpus] = await Promise.all([api('/api/projects'), api('/api/jobs'), api('/api/gpus')]);
        } else if (pageName === 'Queue') {
            const [board, gpus] = await Promise.all([api('/api/queue'), api('/api/gpus')]);
            state.board = board;
            state.gpus = gpus;
        } else if (pageName === 'Presenter Studio') {
            state.presenterProfiles = (await api('/api/presenter-studio/profiles')).profiles;
            state.presenterRenders = (await api('/api/presenter-studio/renders')).renders;
            await presenter.refresh(state.presenterProfiles, state.presenterRenders);
        } else if (pageName === 'Dashboard') {
            state.dashboard = await api('/api/dashboard');
        } else if (pageName === 'Ideas') {
            state.ideas = (await api('/api/ideas')).map(i => ({...i, tag: ''}));
        }
    } catch (error) {
        state.liveError = error.message;
    }
    if (state.page === pageName) render();
}

const watched = new Map();
let recentVideoSample = null;
app.addEventListener('timeupdate', event => {
    const video = event.target;
    if (video.id !== 'live-video' || !Number.isFinite(video.duration) || video.duration <= 0) return;
    const ranges = watched.get(state.bundleId) || new Set();
    const now = video.currentTime;
    const frame = document.querySelector('#live-frame');
    if (frame) frame.textContent = 'Frame ' + Math.floor(now * 30);
    if (!video.seeking && !video.paused && video.playbackRate === 1 &&
        recentVideoSample?.video === video && now > recentVideoSample.time && now - recentVideoSample.time < 0.6) {
        for (let index = Math.ceil(recentVideoSample.time * 10); index < now * 10; index++) ranges.add(index);
    }
    recentVideoSample = {video, time: now};
    watched.set(state.bundleId, ranges);
    state.coverage = Math.min(1, ranges.size / Math.ceil(video.duration * 10));
    const approve = document.querySelector('#live-approval');
    if (approve) approve.disabled = state.coverage < 0.98;
}, true);
app.addEventListener('seeking', () => { recentVideoSample = null; }, true);
app.addEventListener('change', event => {
    if (event.target.id === 'film-editor-scene') {
        state.filmEditScene = event.target.value;
        state.filmEditOpen = true;
        render();
        return;
    }
    if (event.target.name === 'film_picker') {
        selectFilm(event.target.value, true);
        return;
    }
    if (event.target.id === 'film-bundle') {
        state.filmBundleId = event.target.value;
        state.filmBundle = state.filmBundles.find(item => item.id === state.filmBundleId);
        render();
        return;
    }
    if (event.target.id === 'project-picker') state.projectId = event.target.value;
    else if (event.target.id === 'bundle-picker') state.bundleId = event.target.value;
    else return;
    state.liveIssues = [];
    state.liveYaml = '';
    state.coverage = 0;
    refreshLive(state.page);
});
app.addEventListener('click', async event => {
    if (!state.user) return;
    const element = event.target.closest('[data-action]');
    if (!element) return;
    const [action, value, extra] = element.dataset.action.split(':');
    if (!action.startsWith('live-') && !action.startsWith('film-') && !['logout', 'vote', 'move'].includes(action)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const project = '/api/projects/' + encodeURIComponent(state.projectId || '');
    const post = (path, body = {}) => api(path, {method: 'POST', body});
    try {
        if (action === 'logout') {
            await post('/api/logout');
            state.user = null;
            state.csrf = null;
            state.authRequired = true;
            watched.clear();
            render();
            return;
        }
        switch (action) {
            case 'film-start-worker': {
                element.disabled = true;
                element.textContent = 'Starting…';
                try {
                    await post('/api/worker/start');
                    toast('Processing started');
                } finally { await refreshLive('Explainers'); }
                return;
            }
            case 'film-seek': {
                document.querySelector('video.film-video').currentTime = Number(value) / 30;
                return;
            }
            case 'film-chapter-up':
            case 'film-chapter-down': {
                const story = structuredClone(state.filmStoryboard);
                const groups = chapterGroups(story.scenes);
                const from = Number(value);
                const to = from + (action === 'film-chapter-up' ? -1 : 1);
                if (!groups[from] || !groups[to]) return;
                const [chapter] = groups.splice(from, 1);
                groups.splice(to, 0, chapter);
                story.scenes = groups.flatMap(group => group.scenes);
                await saveFilmStory(story);
                state.filmEditOpen = true;
                toast('Chapter order saved');
                break;
            }
            case 'live-film-art': {
                const id = encodeURIComponent(state.filmId);
                const scene = encodeURIComponent(document.querySelector('#film-revise [name="scene"]').value);
                const result = await post('/api/explainers/' + id + '/scenes/' + scene + '/artwork');
                state.filmJob = result.job_id;
                state.filmBundleId = null;
                toast('Scene artwork and preview queued');
                break;
            }
            case 'live-film-render': {
                const id = encodeURIComponent(state.filmId);
                const film = state.filmCatalog.projects.find(item => item.id === state.filmId);
                const scope = {preview: true};
                if (value === 'scene') scope.scene = document.querySelector('#film-revise [name="scene"]').value;
                const result = await post('/api/projects/' + id + '/builds', {formats: film.formats, scope});
                state.filmJob = result.job_id;
                state.filmBundleId = null;
                toast(scope.scene ? 'Scene preview queued' : 'Full draft queued');
                break;
            }
            case 'live-project':
                state.projectId = value;
                state.liveIssues = [];
                state.liveYaml = '';
                page('Storyboard');
                return;
            case 'live-create-project': {
                const title = window.prompt('Project title')?.trim();
                if (!title) return;
                const id = title.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
                if (!id) throw new Error('Use at least one letter or number in the title');
                await post('/api/projects', {id, title});
                break;
            }
            case 'live-save':
            case 'live-check': {
                const yaml_text = document.querySelector('#live-yaml').value;
                await api(project + '/storyboard', {method: 'PUT', body: {yaml_text}});
                if (action === 'live-check') {
                    const result = await post(project + '/check?draft=true');
                    state.liveIssues = result.issues;
                }
                toast(action === 'live-save' ? 'Storyboard saved' : 'Saved storyboard checked');
                break;
            }
            case 'live-build': {
                const formats = state.liveProject?.formats || ['youtube'];
                await post(project + '/builds', {formats});
                page('Queue');
                return;
            }
            case 'live-move':
                await post('/api/jobs/' + encodeURIComponent(extra) + '/move', {to: value});
                break;
            case 'live-cancel':
            case 'live-retry':
                await post('/api/jobs/' + encodeURIComponent(value) + '/' + action.slice(5));
                break;
            case 'live-retake':
                await post(project + '/segments/' + value + '/retake');
                page('Queue');
                return;
            case 'live-idea-draft': {
                const result = await post('/api/ideas/' + encodeURIComponent(value) + '/draft');
                state.liveDraft = result.storyboard;
                break;
            }
            case 'live-idea-convert': {
                const result = await post('/api/ideas/' + encodeURIComponent(value) + '/convert');
                state.projectId = result.project_id;
                page('Storyboard');
                return;
            }
            case 'live-fact':
                if (!window.confirm('Approve this fact against the displayed checkpoint?')) return;
                await post(project + '/facts/' + encodeURIComponent(value) + '/approve', {checkpoint: state.liveFacts.checkpoint});
                break;
            case 'live-accept':
                await post(project + '/segments/' + value + '/accept', {take: Number(extra)});
                break;
            case 'live-approve': {
                const bundle = state.liveBundles.find(b => b.id === state.bundleId);
                await post('/api/approvals', {bundle_id: bundle.id, format: bundle.format, played_through: state.coverage || 0});
                break;
            }
            case 'live-publish':
                await post('/api/bundles/' + encodeURIComponent(state.bundleId) + '/publish');
                break;
            case 'live-comment': {
                const body = document.querySelector('#live-comment').value.trim();
                if (!body) throw new Error('Write a comment first');
                const frame = Math.floor((document.querySelector('#live-video')?.currentTime || 0) * 30);
                await post('/api/comments', {target_type: 'bundle', target_id: state.bundleId, frame, body});
                break;
            }
            case 'live-resolve':
                await post('/api/comments/' + encodeURIComponent(value) + '/resolve');
                break;
            case 'live-step':
                seekFrames(Number(value));
                return;
            case 'vote':
                await post('/api/ideas/' + encodeURIComponent(value) + '/vote');
                break;
            case 'move': {
                const item = state.ideas.find(i => String(i.id) === value);
                const status = {inbox: 'developing', developing: 'ready', ready: 'inbox'}[item.status] || 'inbox';
                await api('/api/ideas/' + encodeURIComponent(value), {method: 'PATCH', body: {status}});
                break;
            }
        }
        await refreshLive(state.page);
    } catch (error) {
        toast(error.message);
    }
}, true);
function seekFrames(delta) {
    const player = document.querySelector('#live-video');
    if (!player || !Number.isFinite(player.duration)) return;
    player.pause();
    player.currentTime = Math.max(0, Math.min(player.duration, player.currentTime + delta / 30));
}
app.addEventListener('submit', async event => {
    if (event.target.id !== 'provider-settings') return;
    event.preventDefault();
    try {
        const body = Object.fromEntries(new FormData(event.target));
        state.liveProviders = await api('/api/projects/' + encodeURIComponent(state.projectId) + '/providers',
            {method: 'PUT', body});
        toast('Providers saved');
    } catch (error) {
        toast(error.message);
    }
});
let checkingFilm = false;
setInterval(async () => {
    if (!state.user) return;
    if (state.page === 'Queue') { await refreshLive('Queue'); return; }
    const id = state.filmJob || state.filmStatus?.id;
    if (checkingFilm || state.page !== 'Explainers' || !id || !['queued','running'].includes(state.filmStatus?.state)) return;
    checkingFilm = true;
    try {
        const job = await api('/api/jobs/' + encodeURIComponent(id));
        if (state.page !== 'Explainers' || id !== (state.filmJob || state.filmStatus?.id)) return;
        // The time left updates in place; the page redraws only on a new state and never under a form in use.
        const status = document.querySelector('#film-status');
        if (status) status.innerHTML = jobStatus(job);
        if (job.state !== state.filmStatus?.state
                && !document.activeElement?.closest('#film-revise, #film-edit, #film-create, #film-apply, #llm-card')) {
            await refreshLive('Explainers');
        }
    } catch (error) { toast(error.message); }
    finally { checkingFilm = false; }
}, 4000);

app.addEventListener('submit', async event => {
    if (event.target.id !== 'presenter-batch') return;
    event.preventDefault();
    const button = event.target.querySelector('button');
    button.disabled = true;
    try {
        const response = await api('/api/presenter-studio/batch', {method: 'POST', body: Object.fromEntries(new FormData(event.target))});
        toast(response.videos.length + ' videos queued. Open Queue to follow progress.');
        event.target.reset();
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
});

app.addEventListener('submit', async event => {
    const form = event.target;
    if (form.id !== 'presenter-document' && form.id !== 'presenter-document-video') return;
    event.preventDefault();
    const submit = form.querySelector('button'); submit.disabled = true;
    try {
        if (form.id === 'presenter-document') {
            const data = new FormData(form), file = data.get('document');
            if (file.size > 10000000) throw new Error('Choose a document smaller than 10 MB');
            const encoded = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(String(reader.result).split(',')[1]);
                reader.onerror = () => reject(new Error('Could not read the document'));
                reader.readAsDataURL(file);
            });
            const result = await api('/api/presenter-studio/document-script', {method:'POST', body:{name:file.name, data:encoded, instruction:data.get('instruction')}});
            const editor = document.querySelector('#presenter-document-video');
            editor.elements.idea.value = result.title; editor.elements.script.value = result.script; editor.hidden = false;
            toast('Script drafted. Review it before queuing.');
        } else {
            const data = new FormData(form);
            await api('/api/explainers/local', {method:'POST', body:{idea:data.get('idea'), script:data.get('script'), audio:'voice', voice:'am_michael', render_now:true}});
            toast('Explainer queued. Open Queue to follow progress.');
        }
    } catch (error) { toast(error.message); }
    finally { submit.disabled = false; }
});

app.addEventListener('submit', async event => {
    if (event.target.id !== 'presenter-compose') return;
    event.preventDefault();
    const submit = event.target.querySelector('button'); submit.disabled = true;
    try {
        const result = await api('/api/presenter-studio/compositions', {method:'POST', body:Object.fromEntries(new FormData(event.target))});
        state.compositionJob = {id: result.job_id, state: result.state}; render();
        toast('Composition queued. The worker will render the video.');
    } catch (error) { toast(error.message); submit.disabled = false; }
});
let checkingComposition = false;
setInterval(async () => {
    const job = state.compositionJob;
    if (checkingComposition || state.page !== 'Presenter Studio' || presenter.section() !== 'editor' || !job || !['queued','running'].includes(job.state)) return;
    checkingComposition = true;
    try { state.compositionJob = await api('/api/jobs/' + encodeURIComponent(job.id)); if (state.page === 'Presenter Studio' && presenter.section() === 'editor') render(); }
    catch (error) { toast(error.message); }
    finally { checkingComposition = false; }
}, 5000);

app.addEventListener('click', event => {
    if (event.target.id !== 'presenter-open-script') return;
    const form = event.target.form;
    if (!form.reportValidity()) return;
    try { presenter.loadScript(form.elements.idea.value, form.elements.script.value); }
    catch (error) { toast(error.message); }
});
