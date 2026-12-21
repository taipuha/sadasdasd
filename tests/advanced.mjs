import assert from 'node:assert/strict';
import fs from 'node:fs';
const raw=fs.readFileSync('packs/HollowMidnight_BP/scripts/advanced_abilities.js','utf8').replace(/^import .*;\s*$/gm,'').replace(/export function/g,'function');
function setup(type) {
  const events={}, intervals=[], actions=[], traps=[];
  const signal=name=>({subscribe:f=>events[name]=f});
  let lowHealth=false, twoPlayers=false;
  const sys={currentTick:100,runInterval:f=>intervals.push(f),runTimeout:f=>{}};
  const world={afterEvents:Object.fromEntries(['entityHurt','playerBreakBlock','playerPlaceBlock','itemUse','playerInteractWithBlock'].map(n=>[n,signal(n)])),getAllPlayers:()=>[p]};
  const hp={get currentValue(){return lowHealth?3:10},effectiveMax:20,setCurrentValue(v){actions.push(['heal',v]);return true}};
  const m={id:'mob',typeId:'horror:'+type,location:{x:1,y:64,z:0},isValid:true,dimension:null,addEffect:(...a)=>actions.push(['mobEffect',...a]),applyImpulse:v=>actions.push(['mobImpulse',v]),teleport:v=>actions.push(['teleport',v]),getComponent:()=>hp,hasTag:()=>false,addTag:t=>actions.push(['tag',t]),getEffect:id=>['slowness','blindness'].includes(id)?{}:undefined,removeEffect:id=>{actions.push(['mobRemove',id]);return true},extinguishFire:()=>{actions.push(['extinguish']);return true}};
  const ally={...m,id:'ally',typeId:'horror:reed',applyImpulse:v=>actions.push(['allyImpulse',v])};
  const inv={getItem:()=>({typeId:'minecraft:stone'}),swapItems:()=>actions.push(['swap'])};
  const p={id:'p',typeId:'minecraft:player',location:{x:0,y:64,z:0},dimension:null,isSprinting:false,isSneaking:false,isOnGround:true,isInWater:false,selectedSlotIndex:0,getViewDirection:()=>({x:1,y:0,z:0}),getComponent:()=>({container:inv}),getEffect:id=>['night_vision','regeneration','speed'].includes(id)?{}:undefined,removeEffect:id=>{actions.push(['playerRemove',id]);return true},addEffect:(...a)=>actions.push(['playerEffect',...a]),applyDamage:n=>{actions.push(['damage',n]);return true},applyImpulse:v=>actions.push(['playerImpulse',v]),clearVelocity:()=>actions.push(['clear']),setOnFire:()=>{actions.push(['fire']);return true}};
  const p2={...p,id:'p2'};
  const dim={getEntities:opts=>opts.type?(opts.type===m.typeId?[m]:[]):[m,ally],getPlayers:()=>twoPlayers?[p,p2]:[p],getBlock:({y})=>({isAir:y>=64,isLiquid:false}),spawnParticle:()=>actions.push(['particles']),spawnEntity:id=>{actions.push(['spawn',id]);return {isValid:true,remove(){},setDynamicProperty(){}}}};
  m.dimension=dim;p.dimension=dim;
  const ready=(mob,action)=>{actions.push(['ready',mob.id]);return action()};
  const result=new Function('system','world','ready','recordSwap',raw+'\nreturn {traps};')(sys,world,ready,()=>{});
  return {events,intervals,actions,m,p,ally,dim,result,low:()=>{lowHealth=true},two:()=>{twoPlayers=true}};
}
function did(actions,name){assert(actions.some(x=>x[0]===name),`expected ${name}: ${JSON.stringify(actions)}`)}
const types=['clown','bellkeeper','reed','moth','dredge','seamstress'];
const hurtExpected=['playerImpulse','damage','mobImpulse','mobImpulse','mobEffect','fire'];
for(let i=0;i<6;i++){const h=setup(types[i]);h.events.entityHurt({hurtEntity:h.m,damageSource:{damagingEntity:h.p}});did(h.actions,hurtExpected[i]);}
const breaks=['minecraft:glass','minecraft:diamond_ore','minecraft:oak_leaves','minecraft:torch','minecraft:clay','minecraft:white_wool'];
for(let i=0;i<6;i++){
 const h=setup(types[i]);h.events.playerBreakBlock({player:h.p,block:{location:{x:0,y:63,z:0}},brokenBlockPermutation:{type:{id:breaks[i]}}});
 if(i===1)did(h.actions,'allyImpulse'); else {assert.equal(h.result.traps.size,1);h.intervals[0]();assert.equal(h.result.traps.size,0);}
}
const places=['minecraft:white_wool','minecraft:torch','minecraft:moss_block','minecraft:campfire','minecraft:dirt','minecraft:white_wool'];
const placeExpected=['mobImpulse','particles','teleport','extinguishBlock','playerEffect','heal'];
for(let i=0;i<6;i++){const h=setup(types[i]);h.events.playerPlaceBlock({player:h.p,block:{typeId:places[i],location:{x:0,y:63,z:0},permutation:{getState:()=>false,withState:()=>({})},setPermutation:()=>h.actions.push(['extinguishBlock'])}});did(h.actions,placeExpected[i]);}
const items=[['clown','minecraft:bow','clear'],['bellkeeper','minecraft:bow','playerEffect'],['reed','minecraft:potion','playerEffect'],['moth','minecraft:potion','playerRemove'],['dredge','minecraft:bread','playerEffect'],['seamstress','minecraft:bow','playerImpulse'],['clown','minecraft:potion','mobEffect']];
for(const [type,item,want] of items){const h=setup(type);h.events.itemUse({source:h.p,itemStack:{typeId:item}});did(h.actions,want);}
const interactions=[['clown','minecraft:chest','teleport'],['bellkeeper','minecraft:bell','heal'],['reed','minecraft:vine','mobRemove'],['dredge','minecraft:stone','extinguish'],['seamstress','minecraft:oak_door','playerRemove']];
for(const [type,block,want] of interactions){const h=setup(type);h.events.playerInteractWithBlock({player:h.p,isFirstEvent:true,block:{typeId:block},beforeItemStack:{typeId:'minecraft:water_bucket'}});did(h.actions,want);}
const contexts=[['clown','playerImpulse'],['bellkeeper','playerImpulse'],['bellkeeper','spawn'],['reed','clear'],['moth','playerImpulse'],['dredge','playerImpulse'],['seamstress','swap']];
for(let i=0;i<contexts.length;i++){
 const [type,want]=contexts[i],h=setup(type);
 if(i===0 || i===6)h.p.isSprinting=true;
 if(i===1)h.two();if(i===2)h.low();if(i===3)h.p.isSneaking=true;if(i===4)h.p.isOnGround=false;if(i===5)h.p.isInWater=true;
 h.intervals[1]();did(h.actions,want);
}
// Traps expire without touching the world; unrelated block events do not arm them.
{const h=setup('clown');h.events.playerBreakBlock({player:h.p,block:{location:{x:0,y:63,z:0}},brokenBlockPermutation:{type:{id:'minecraft:stone'}}});assert.equal(h.result.traps.size,0);}
console.log('OK: 37 advanced branches and trap triggers on mock APIs');
