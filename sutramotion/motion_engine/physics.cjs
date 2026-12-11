// Precompute a small fixed-step rigid-body scene with the pinned Rapier build.
const fs = require('node:fs');
const RAPIER = require('@dimforge/rapier2d-deterministic-compat');

async function simulate() {
    const [source, output] = process.argv.slice(2);
    const plan = JSON.parse(fs.readFileSync(source, 'utf8'));
    await RAPIER.init();
    const strength = plan.direction.physics;
    const world = new RAPIER.World({x:0,y:5+10*strength});
    world.timestep = 1/60;
    const bounds = [
        [5,5.3,5,.3], [-.2,2.5,.2,3], [10.2,2.5,.2,3],
    ];
    for(const [x,y,w,h] of bounds) {
        world.createCollider(RAPIER.ColliderDesc.cuboid(w,h).setTranslation(x,y).setRestitution(.53));
    }
    let seed = plan.seed;
    function random() {
        seed = (Math.imul(seed,1664525)+1013904223)>>>0;
        return seed/4294967296;
    }
    const bodies=[];
    const count = plan.direction.complexity*3;
    for(let i=0;i<count;i++) {
        const x = 0.65+i*(8.7/Math.max(1,count-1));
        const y = .7+random()*2;
        const body=world.createRigidBody(RAPIER.RigidBodyDesc.dynamic()
            .setTranslation(x,y).setLinvel((random()-.5)*strength*3,-1).setAngvel(random()*4-2));
        world.createCollider(RAPIER.ColliderDesc.cuboid(.15,.11)
            .setRestitution(.44).setFriction(.65),body);
        bodies.push(body);
    }
    const tracks = [];
    try {
        for(let frame=0;frame<plan.frames;frame++) {
            tracks.push(bodies.map(body=>{
                const {x,y}=body.translation();
                return [Math.round(x*1000)/10000,Math.round(y*1000)/5000,
                        Math.round(body.rotation()*1000)/1000];
            }));
            world.step();
            world.step();
        }
        fs.writeFileSync(output,JSON.stringify({solver:'rapier2d',version:'0.21.0',timestepHz:60,tracks}));
    } finally {world.free();}
}
simulate().catch(error=>{console.error(error.message);process.exitCode=1;});
