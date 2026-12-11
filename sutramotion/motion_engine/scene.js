/* Trusted Canvas code. The runtime accepts scene data only. */
window.prepareMotion = async (scene) => {
    const {style, direction, component, width, height, bounds, marks} = scene;
    const {design, palette: p} = style;
    const [left, top, right, bottom] = bounds;
    const w = right - left, h = bottom - top;
    const canvas = document.querySelector('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d', {alpha:false});
    let sprite = null;
    let art = null;
    if (scene.sprite) {
        sprite = new Image();
        sprite.src = scene.sprite.image;
        await sprite.decode();
    }
    if (scene.art) {
        art = new Image();
        art.src = scene.art.image;
        await art.decode();
    }
    const mono = ['terminal','pixel'].includes(design);
    const font = mono ? 'monospace' : design === 'paper' ? 'serif' : 'sans-serif';
    const clamp = (x, low, high) => Math.min(high, Math.max(low,x));
    const rounded = (x, y, w, h, radius, fill) => {
        ctx.beginPath();
        ctx.roundRect(x,y,w,h,Math.min(radius,w/2,h/2));
        ctx.fillStyle = fill;
        ctx.fill();
    };
    function path(points, color, width = 2) {
        ctx.beginPath();
        points.forEach(([x,y], i) => i ? ctx.lineTo(x,y) : ctx.moveTo(x,y));
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.stroke();
    }
    function orb(x,y,r,color) {
        ctx.beginPath();
        ctx.arc(x,y,r,0,Math.PI*2);
        ctx.fillStyle = color;
        ctx.fill();
    }
    function textLayout(text,maxWidth,maxHeight,limit,bold=true) {
        const words = text.split(/\s+/);
        for (let size=Math.floor(limit); size>=12; size-=1) {
            const css = `${bold ? '700' : '400'} ${size}px ${font}`;
            ctx.font = css;
            const lines = [];
            let line = '';
            for (const word of words) {
                if (line && ctx.measureText(line + ' ' + word).width > maxWidth) {
                    lines.push(line);
                    line = word;
                } else {
                    line += (line ? ' ' : '') + word;
                }
            }
            if (line) lines.push(line);
            if (lines.length*size*1.23 <= maxHeight && lines.every(item => ctx.measureText(item).width <= maxWidth)) {
                return {lines, css, size};
            }
        }
        throw new Error('Motion text does not fit the safe area. Shorten the title or labels.');
    }
    function write(layout,x,y,color,align='left') {
        ctx.font=layout.css;
        ctx.textAlign=align;
        ctx.textBaseline='top';
        ctx.fillStyle=color;
        layout.lines.forEach((line,i) => ctx.fillText(line,x,y+i*layout.size*1.23));
    }
    let seed = scene.seed;
    const random = () => {
        seed = (Math.imul(1664525,seed) + 1013904223) >>> 0;
        return seed / 4294967296;
    };
    const particles = Array.from({length:direction.complexity*20}, () => ({
        x:random(), y:random(), z:random(), s:0.12+random()*0.25, phase:random()*Math.PI*2,
    }));
    const count = component.labels.length;
    const titleY = top+h*.09;
    const title = textLayout(scene.title,w*.92,h*.19,Math.min(w*.075,h*.105));
    const tag = textLayout(style.name.toUpperCase(),w*.9,h*.06,Math.min(w*.027,h*.04,27));
    const draft = scene.draft ? textLayout('DRAFT',w*.25,h*.06,Math.min(w*.027,h*.04,25)) : null;
    const field = {x:left+w*.05,y:top+h*.34,w:w*.9,h:h*.56};
    const isBars = component.component === 'bars';
    const columns = count===1 ? 1 : (width>height || count<5 ? Math.min(3,count) : 2);
    const rows = Math.ceil(count/columns);
    const cellW = field.w/columns, cellH = field.h/rows;
    const cellLabels = isBars ? [] : component.labels.map(label =>
        textLayout(label,cellW*.77,cellH*.42,Math.min(cellW*.16,cellH*.22,42)));
    const barLabels = isBars
        ? component.labels.map(label=>textLayout(label,field.w/count*.88,field.h*.22,Math.min(30,field.w/count*.16))) : [];
    const cells = cellLabels.map((_, i) => {
        const row = Math.floor(i/columns);
        const rowCount = Math.min(columns,count-row*columns);
        return [field.x+((columns-rowCount)/2+(i%columns)+.5)*cellW,field.y+(row+.5)*cellH];
    });
    const connections = ['flow','timeline','domino'].includes(component.component) ? cells.slice(1) : [];
    const padding = w*.036;
    function background(t) {
        ctx.fillStyle=p.background;
        ctx.fillRect(0,0,width,height);
        if (design==='terminal' || design==='pixel' || design==='isometric') {
            const step = design==='pixel' ? 48 : 56;
            ctx.globalAlpha=design==='terminal' ? .12 : .18;
            for (let x=0;x<width;x+=step) {
                path([[x,0],[x+(design==='isometric' ? width*.4 : 0),height]],p.accent);
            }
            for (let y=0;y<height;y+=step) {
                path([[0,y],[width,y+(design==='isometric' ? height*.16 : 0)]],p.secondary);
            }
            ctx.globalAlpha=1;
        }
        if (design==='paper' || design==='crayon') {
            ctx.globalAlpha=.22;
            for(let i=0;i<5;i++) {
                ctx.beginPath(); ctx.moveTo(0,height*(.73+i*.052));
                for(let j=0;j<=10;j++) {
                    const x=j*width/10;
                    const wave=Math.sin(j*.8+i+t*.4*direction.physics)*height*.033;
                    ctx.lineTo(x,height*(.73+i*.052)+wave);
                }
                ctx.lineTo(width,height); ctx.lineTo(0,height); ctx.fillStyle=i%2?p.secondary:p.accent; ctx.fill();
            }
            ctx.globalAlpha=1;
        }
        if (design==='micro') {
            for (const a of particles.slice(0,18)) {
                const x=(a.x+.016*t*a.s)%1*width;
                const y=((a.y+.013*Math.sin(t+a.phase)+1)%1)*height;
                ctx.globalAlpha=.15;
                orb(x,y,30+120*a.z,p.surface);
                ctx.globalAlpha=.18;
                orb(x,y,12+55*a.z,p.accent);
            }
            ctx.globalAlpha=1;
        }
        if (direction.effects==='scanlines' || design==='terminal') {
            ctx.fillStyle='rgba(0,0,0,.12)';
            for(let y=0;y<height;y+=6) ctx.fillRect(0,y,width,2);
        }
        if (['sparks','dust','paper'].includes(direction.effects) || design==='paper') {
            for (const a of particles) {
                const x=((a.x+.06*t*a.s*direction.intensity)%1)*width;
                const roll=(a.y+t*a.s*direction.physics)%2;
                const y=(roll>1 ? 2-roll : roll)*height;
                ctx.globalAlpha=.15+a.z*.27;
                ctx.fillStyle=a.z>.5?p.accent:p.secondary;
                const side=direction.effects==='paper'||design==='paper'?11:4;
                if(design==='paper') {
                    ctx.save();ctx.translate(x,y);ctx.rotate(t*a.s+a.phase);
                    ctx.fillRect(-side/2,-side/2,side,side*.65);ctx.restore();
                } else ctx.fillRect(x,y,side,side);
            }
            ctx.globalAlpha=1;
        }
    }
    let staticBackground;
    if (['terminal','pixel','isometric'].includes(design) && ['none','scanlines'].includes(direction.effects)) {
        background(0);
        staticBackground = document.createElement('canvas');
        staticBackground.width = width;
        staticBackground.height = height;
        staticBackground.getContext('2d', {alpha:false}).drawImage(canvas, 0, 0);
    }
    function card(x,y,w,h,active) {
        const edge=active?p.accent:p.secondary;
        if(design==='pixel' || design==='terminal') {
            ctx.fillStyle=edge;ctx.fillRect(x,y,w,h);
            ctx.fillStyle=p.surface;ctx.fillRect(x+3,y+3,w-6,h-6);
        } else if(design==='isometric') {
            ctx.fillStyle=edge;
            ctx.beginPath();ctx.moveTo(x,y+h);ctx.lineTo(x+11,y+h+13);
            ctx.lineTo(x+w+11,y+h+13);ctx.lineTo(x+w+11,y+13);ctx.lineTo(x+w,y);ctx.lineTo(x+w,y+h);
            ctx.closePath();ctx.fill();
            rounded(x,y,w,h,4,p.surface);
        } else {
            ctx.shadowColor=design==='paper'?'#42251960':'transparent';
            ctx.shadowOffsetY=design==='paper'?10:0;
            rounded(x,y,w,h,design==='micro'?h/3:12,p.surface);
            ctx.shadowColor='transparent';ctx.shadowOffsetY=0;
            if (design==='crayon') {
                for (let i=0;i<3;i++) path([[x+6,y+h-i*4],[x+w*.46,y+h-4+i],[x+w-9,y+h-i*2]],edge,2);
            } else rounded(x+10,y+12,Math.max(4,w*.045),h-24,3,edge);
        }
    }
    function graph(frame,t) {
        const phase = direction.camera==='still' ? 0 : Math.sin(t*.6)*direction.intensity;
        const revealed=marks.map(value=>frame>=value);
        if (isBars) {
            const max = component.values.length ? Math.max(1,...component.values) : count;
            component.labels.forEach((_,i)=>{
                const bw=field.w/count;
                const value=component.values.length ? component.values[i] : 0;
                const progress=revealed[i]?clamp((frame-marks[i]+1)/12,0,1):0;
                const rise=field.h*.64*(value/max)*progress;
                const x=field.x+i*bw;
                rounded(x+bw*.19,field.y+field.h*.65-Math.max(2,rise),bw*.62,Math.max(2,rise),4,i%2?p.secondary:p.accent);
                write(barLabels[i],x+bw/2,field.y+field.h*.72,p.ink,'center');
            });
            return;
        }
        connections.forEach((xy,i)=>path([cells[i],xy],revealed[i+1]?p.accent:p.secondary,Math.max(2,w*.003)));
        if (component.component==='orbit' || component.component==='pendulum') {
            const x=field.x+field.w*.5, y=field.y+field.h*.47;
            const range=Math.min(field.w,field.h)*.39;
            const angle=component.component==='pendulum'?Math.PI/2+Math.sin(t*2.4)*direction.physics:Math.PI*t*.67;
            const px=x+range*Math.cos(angle),py=y+range*Math.sin(angle);
            ctx.globalAlpha=.55;
            path([[x,y],[px,py]],p.secondary,3);
            orb(px,py,Math.min(28,w*.028),p.accent);
            ctx.globalAlpha=1;
        }
        const drift=direction.camera==='drift'?phase*Math.min(cellW*.035,12):0;
        const push=direction.camera==='push'?clamp(t/5,0,1)*direction.intensity:0;
        const cw=cellW*(.8+.035*push), ch=cellH*.68;
        cells.forEach(([cx,cy],i)=>{
            const active=revealed[i];
            const reaction=active&&component.component==='domino'?Math.sin(Math.min(8,Math.max(0,frame-marks[i]))*.36)*direction.physics*9:0;
            card(cx+drift-cw/2,cy-ch/2+reaction,cw,ch,active);
            write(cellLabels[i],cx+drift,cy-cellLabels[i].lines.length*cellLabels[i].size*.615+reaction,p.ink,'center');
        });
    }
    function paint(frame) {
        if(!Number.isInteger(frame)||frame<0||frame>=scene.frames) throw new Error('Frame is outside this motion scene');
        const t=(design==='pixel'?Math.floor(frame/3)*3:frame)*direction.pace/30;
        if (staticBackground) ctx.drawImage(staticBackground, 0, 0);
        else background(t);
        if (art) {
            const zoom=Math.max(w/art.width,h/art.height);
            ctx.save();ctx.beginPath();ctx.rect(left,top,w,h);ctx.clip();ctx.globalAlpha=.45;
            ctx.drawImage(art,left+(w-art.width*zoom)/2,top+(h-art.height*zoom)/2,art.width*zoom,art.height*zoom);
            ctx.restore();
        }
        const open=direction.transition==='reveal'?clamp((frame+2)/10,.25,1):1;
        ctx.globalAlpha=open*.82;
        rounded(left,top,w,h,design==='terminal'?6:20,p.background);
        ctx.globalAlpha=1;
        write(tag,left+padding,top+h*.027,p.accent);
        write(title,left+padding,titleY,p.ink);
        path([[left+padding,top+h*.31],[right-padding,top+h*.31]],p.accent,3);
        if (sprite && frame >= scene.sprite.start) {
            const ms = (frame-scene.sprite.start)*1000/30;
            const tile = scene.sprite.frames.find(item=>item[4]>ms);
            if (tile) {
                const [x,y,sw,sh] = tile;
                const scale = Math.min(w*.22/sw,h*.22/sh);
                ctx.save();
                ctx.imageSmoothingEnabled = false;
                ctx.drawImage(sprite,x,y,sw,sh,right-w*.28,top+h*.40,sw*scale,sh*scale);
                ctx.restore();
            }
        }
        graph(frame,t);
        if (scene.physics) {
            ctx.globalAlpha=.7;
            const side=Math.max(6,w*.017);
            scene.physics.tracks[frame].forEach(([x,y,rotation],index)=>{
                ctx.save();
                ctx.translate(left+x*w,top+h*.23+y*h*.28);
                ctx.rotate(rotation);
                ctx.fillStyle=index%2?p.accent:p.secondary;
                ctx.fillRect(-side/2,-side/2,side,side*.68);
                ctx.restore();
            });
            ctx.globalAlpha=1;
        }
        if (draft) {
            write(draft,right-padding,bottom-h*.048,p.secondary,'right');
        }
    }
    window.drawMotion=(frame,type='image/png')=>{
        paint(frame);
        return canvas.toDataURL(type,.91).split(',')[1];
    };
    return {titleLines:title.lines.length, labels:count, textFit:true, safeArea:bounds,
        frames:scene.frames, cueFrames:marks};
};
