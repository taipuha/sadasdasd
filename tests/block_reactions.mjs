import assert from 'node:assert/strict';
import fs from 'node:fs';
const code=fs.readFileSync('packs/HollowMidnight_BP/scripts/block_reactions.js','utf8').replace(/^import .*;\s*$/gm,'');
const handlers={}; let found=true, effects=[], locks=0;
const world={afterEvents:Object.fromEntries(['playerBreakBlock','playerPlaceBlock'].map(x=>[x,{subscribe:f=>handlers[x]=f}]))};
const mob={addEffect:(...a)=>effects.push(['mob',...a])};
const player={location:{x:0,y:0,z:0},dimension:{getEntities:q=>found?[mob]:[]},addEffect:(...a)=>effects.push(['player',...a])};
new Function('world','ready',code)(world, (m,f)=>{locks++;return f()});
const rows=[['break','crafting_table','player','blindness'],['break','stone','player','mining_fatigue'],['break','oak_log','player','slowness'],['break','bookshelf','player','darkness'],['break','gravel','player','hunger'],['break','barrel','player','weakness'],['place','cobweb','mob','speed'],['place','iron_block','mob','resistance'],['place','hay_block','mob','regeneration'],['place','lantern','mob','slow_falling'],['place','sand','player','slowness'],['place','barrel','player','mining_fatigue']];
function fire(kind,id){if(kind==='break')handlers.playerBreakBlock({player,brokenBlockPermutation:{type:{id:'minecraft:'+id}}});else handlers.playerPlaceBlock({player,block:{typeId:'minecraft:'+id}})}
for(const [kind,id,target,effect] of rows){effects=[];fire(kind,id);assert.equal(effects.length,1,id);assert.equal(effects[0][0],target);assert.equal(effects[0][1],effect)}
const before=locks;fire('break','diamond_block');found=false;fire('place','sand');assert.equal(locks,before);
console.log('OK: 12 block-reaction paths and no-op guards (mock APIs only)');
