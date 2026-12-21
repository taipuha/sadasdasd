import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chooseDifferent, reserveCooldown, pruneCooldowns } from '../packs/HollowMidnight_BP/scripts/logic.js';

for (let last = -1; last < 6; last++) {
  for (let i = 0; i < 100; i++) assert.notEqual(chooseDifferent(6, last, () => i / 100), last);
}
const locks = new Map();
assert.equal(reserveCooldown(locks, 'mob', 10, 20), true);
assert.equal(reserveCooldown(locks, 'mob', 29, 20), false);
assert.equal(reserveCooldown(locks, 'mob', 30, 20), true);
pruneCooldowns(locks, 50); assert.equal(locks.size, 0);
const listeners = {};
const world = { afterEvents: { entityHitEntity: { subscribe: f => listeners.hit = f }, playerLeave: { subscribe: f => listeners.leave = f } }, getAllPlayers: () => players };
const intervals = [];
const pending = [];
const system = { currentTick: 1, runInterval: f => intervals.push(f), runTimeout: f => pending.push(f) };
const code = fs.readFileSync('packs/HollowMidnight_BP/scripts/abilities.js', 'utf8').replace(/^import .*;\s*$/gm, '').replace(/export function/g, 'function');
const abilityApi = new Function('system', 'world', 'reserveCooldown', 'pruneCooldowns', code + '\nreturn {ready,suppress};')(system, world, reserveCooldown, pruneCooldowns);
const probe = {id:'probe',typeId:'horror:clown'};
system.currentTick=10; assert.equal(abilityApi.ready(probe,()=>true),true);
abilityApi.suppress(probe,400); system.currentTick=409; assert.equal(abilityApi.ready(probe,()=>true),false);
system.currentTick=410; assert.equal(abilityApi.ready(probe,()=>true),true); system.currentTick=1;
const effects = [];
const dimension = { getEntities: () => mobs, getBlock: ({y}) => ({ typeId: blockType, isAir: blockType === 'minecraft:air' }) };
const p = { id:'player', typeId:'minecraft:player', location: {x:0,y:64,z:0}, dimension, isSneaking:true, selectedSlotIndex:0, addEffect: id => effects.push(['player',id]) };
let players = [p], mobs = [], blockType = 'minecraft:grass_block';
const types = ['clown','bellkeeper','reed','moth','dredge','seamstress'];
const expected = ['levitation','mining_fatigue','poison','nausea','hunger','slot'];
function monster(type) { return { id:type, typeId:'horror:'+type, location:{x:1,y:64,z:1}, dimension, addEffect:id=>effects.push([type,id]) }; }
for (let i=0;i<types.length;i++) {
  const m=monster(types[i]); effects.length=0; p.selectedSlotIndex=0; system.currentTick += 300;
  listeners.hit({damagingEntity:m,hitEntity:p});
  if (expected[i] === 'slot') assert.equal(p.selectedSlotIndex,1); else assert.deepEqual(effects[0], ['player',expected[i]]);
  listeners.hit({damagingEntity:m,hitEntity:p});
  if (expected[i] === 'slot') assert.equal(p.selectedSlotIndex,1); else assert.equal(effects.length,1);
}
const originalRandom = Math.random; Math.random = () => 0.1;
const pulseExpect = ['speed','resistance','invisibility','slow_falling','regeneration','weakness'];
for (let i=0;i<types.length;i++) {
  system.currentTick += 300; effects.length=0;
  const m=monster(types[i]); mobs=[m];
  if (types[i] === 'bellkeeper') mobs.push(monster('ally'));
  blockType=types[i]==='moth'?'minecraft:air':types[i]==='dredge'?'minecraft:water':'minecraft:grass_block';
  intervals[0]();
  assert(effects.some(e=>e[1]===pulseExpect[i]), `missing proximity ${types[i]}`);
  const count=effects.length; intervals[0](); assert.equal(effects.length,count,`cooldown ${types[i]}`);
}
Math.random = originalRandom;
// Exercise all six event branches with a controlled API facade.
const ambientCode=fs.readFileSync('packs/HollowMidnight_BP/scripts/atmosphere.js','utf8').replace(/^import .*;\s*$/gm,'');
const {act}=new Function('system','world','chooseDifferent',ambientCode+'\nreturn { act };')(system,world,chooseDifferent);
const played=[], particles=[], commands=[], spawned=[];
const d={spawnParticle:(id)=>particles.push(id),getBlock:({y})=>({isAir:y>=64}),spawnEntity:(id)=>{spawned.push(id);return {teleport(){},isValid:true,remove(){}}}};
const player={location:{x:0,y:64,z:0},dimension:d,isValid:true,getHeadLocation:()=>({x:0,y:65.5,z:0}),getViewDirection:()=>({x:1,y:0,z:0}),getBlockFromViewDirection:()=>undefined,playSound:(id)=>played.push(id),runCommand:(s)=>commands.push(s)};
for(let i=0;i<6;i++) assert.equal(act(player,i),true,`ambient ${i}`);
assert.deepEqual(played,['horror.steps','horror.whisper']);
assert.deepEqual(particles,['horror:ash_motes','horror:ash_motes']);
assert.deepEqual(spawned,['horror:afterimage']);
assert(commands.some(c=>c.includes('push horror:midnight')));
while(pending.length) pending.shift()();
assert(played.includes('horror.rattle'));
assert(commands.filter(c=>c.includes('remove hollow_atmosphere')).length>=2);
player.getBlockFromViewDirection=()=>({}); assert.equal(act(player,3),false);
console.log('OK: distinct choices, cooldowns, 12 ability paths and six atmospheric branches (mock APIs only)');
