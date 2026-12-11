// Trusted, offline renderer. Usage: node render.cjs input.json scene.mp4 ffmpeg.
const fs = require('node:fs');
const path = require('node:path');
const {once} = require('node:events');
const {createHash} = require('node:crypto');
const {spawn} = require('node:child_process');

function browserDriver() {
    const candidates = [process.env.SUTRAMOTION_PLAYWRIGHT_MODULE,
        path.join(__dirname,'../nodes/three_film/node_modules/playwright-core'), 'playwright-core'].filter(Boolean);
    for (const name of candidates) {
        try { return require(name).chromium; }
        catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
    }
    throw new Error('Install the existing Three.js renderer dependencies to enable Programmable Motion.');
}

async function launch(chromium, cpu) {
    const candidates = process.env.SUTRAMOTION_CHROMIUM ? [{executablePath:process.env.SUTRAMOTION_CHROMIUM}]
        : [{channel:'chromium'},{channel:'chrome'},{channel:'msedge'}];
    const args=['--disable-background-networking','--disable-background-timer-throttling',
        '--disable-component-update','--disable-sync','--no-first-run','--disable-features=MediaRouter'];
    if(cpu) args.push('--disable-gpu','--disable-accelerated-2d-canvas');
    let failure;
    for(const options of candidates) {
        try { return await chromium.launch({headless:true,args,timeout:12000,...options}); }
        catch(error) { failure=error; }
    }
    throw new Error('Chromium could not start: '+failure.message.split('\n')[0]);
}

async function render(cpu) {
    const [input, output, ffmpeg] = process.argv.slice(2);
    const scene=JSON.parse(fs.readFileSync(input,'utf8'));
    const browser=await launch(browserDriver(),cpu);
    let encoder;
    try {
        const context=await browser.newContext({viewport:{width:scene.width,height:scene.height},
            offline:true, serviceWorkers:'block', acceptDownloads:false});
        let requests=0;
        await context.route('**/*',request=>{ requests++; return request.abort(); });
        const page=await context.newPage();
        const errors=[];
        page.on('pageerror',error=>errors.push(error.message));
        await page.setContent('<meta charset="utf-8"><canvas></canvas>');
        const script = scene.story ? 'story.js' : 'scene.js';
        await page.addScriptTag({content:fs.readFileSync(path.join(__dirname,script),'utf8')});
        const qa=await page.evaluate(data=>window.prepareMotion(data),scene);
        const samples=[...new Set([0,.25,.5,.75,1].map(x=>Math.round((scene.frames-1)*x)).concat(scene.marks))].sort((a,b)=>a-b);
        const captures=await page.evaluate(frames=>frames.map(frame=>window.drawMotion(frame)),samples);
        const replay=await page.evaluate(frame=>window.drawMotion(frame),samples[0]);
        if (requests || errors.length || replay !== captures[0] || captures.some(value=>value.length<128)) {
            throw new Error('Programmable Motion frame verification failed.');
        }
        qa.samples=samples.map((frame,i)=>({frame,sha256:createHash('sha256').update(Buffer.from(captures[i],'base64')).digest('hex')}));
        if (new Set(qa.samples.map(image=>image.sha256)).size < 2 && scene.frames>30 && scene.marks.some(frame=>frame>0)) {
            throw new Error('The expected narration cue produced no visible change.');
        }
        qa.deterministicSeek=true;
        encoder=spawn(ffmpeg,['-v','error','-y','-f','image2pipe','-framerate','30','-c:v','mjpeg','-i','pipe:0',
            '-vf','scale=in_range=full:out_range=limited,format=yuv420p','-an','-frames:v',String(scene.frames),
            '-c:v','libx264','-profile:v','high','-preset','veryfast','-crf','18','-g','30','-threads','3',
            '-movflags','+faststart',output],{windowsHide:true,stdio:['pipe','ignore','inherit']});
        const done=once(encoder,'close');
        done.catch(()=>{});
        encoder.stdin.on('error',()=>{});
        for(let first=0;first<scene.frames;first+=4) {
            if(encoder.exitCode!==null || requests || errors.length) throw new Error('Motion rendering stopped unexpectedly');
            const frames=await page.evaluate(({first,last})=>Array.from({length:last-first},(_,i)=>
                window.drawMotion(first+i,'image/jpeg')),{first,last:Math.min(first+4,scene.frames)});
            const batch = Buffer.concat(frames.map(frame => Buffer.from(frame, 'base64')));
            await new Promise((resolve, reject) => {
                encoder.stdin.write(batch, error => error ? reject(error) : resolve());
            });
        }
        encoder.stdin.end();
        const [code]=await done;
        if(code || requests || errors.length) throw new Error('The motion scene failed media or browser checks');
        fs.writeFileSync(output.replace(/\.mp4$/,'.png'),Buffer.from(captures.at(-1),'base64'));
        fs.writeFileSync(output.replace(/\.mp4$/,'.qa.json'),JSON.stringify({
            ...qa, blockedRequests:requests, browser:browser.version(), mode:cpu?'cpu':'browser_auto',
        },null,2));
    } finally {
        if(encoder && encoder.exitCode===null) encoder.kill();
        await browser.close();
    }
}

render(process.argv[5]==='cpu').catch(error=>{console.error(error.message);process.exitCode=1;});
