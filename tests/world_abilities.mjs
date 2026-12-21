import assert from 'node:assert/strict';
import fs from 'node:fs';
const code=fs.readFileSync('packs/HollowMidnight_BP/scripts/world_abilities.js','utf8').replace(/^import .*;\s*$/gm,'');
function harness(type) {
 const events={}, timers=[], calls=[]; let fluidType='Water', fill=3, held='minecraft:ender_pearl', cooldown=0;
 const world={afterEvents:Object.fromEntries(['playerInteractWithBlock','entityHurt','projectileHitEntity'].map(k=>[k,{subscribe:f=>events[k]=f}])),getAllPlayers:()=>[p]};
 const system={currentTick:0,runInterval:f=>timers.push(f)};
 const mob={id:'mob',typeId:`horror:${type}`,isValid:true,location:{x:0,y:0,z:0},clearVelocity:()=>calls.push('clear'),applyImpulse:()=>calls.push('impulse')};
 const health={currentValue:10,effectiveMax:20,setCurrentValue:n=>{calls.push(['health',n]);return true}};mob.getComponent=()=>health;
 const dim={getEntities:({type:t})=>t===mob.typeId?[mob]:[]};
 const p={id:'player',typeId:'minecraft:player',dimension:dim,location:{x:0,y:0,z:0},isSprinting:true,selectedSlotIndex:0,getEffect:()=>true,removeEffect:id=>calls.push(['remove',id]),getComponent:()=>({container:{getItem:()=>({typeId:held})}}),getItemCooldown:()=>cooldown,startItemCooldown:(id,n)=>calls.push(['cooldown',id,n])};
 const block={typeId:'minecraft:cake',getComponent:()=>({getFluidType:()=>fluidType}),permutation:{getState:()=>fill,withState:(k,n)=>({key:k,value:n})},setPermutation:x=>calls.push(['state',x])};
 const ready=(m,f)=>f();new Function('world','system','ready',code)(world,system,ready);
 return {events,timers,calls,mob,p,block,health,setFluid:s=>fluidType=s,setFill:n=>fill=n,setHeld:s=>held=s,setCooldown:n=>cooldown=n};
}
const interact=(h,item)=>h.events.playerInteractWithBlock({isFirstEvent:true,player:h.p,block:h.block,beforeItemStack:{typeId:item}});
{const h=harness('clown');interact(h,'minecraft:air');assert.deepEqual(h.calls[0],['state',{key:'bite_counter',value:4}]);h.calls.length=0;h.setFill(6);interact(h,'minecraft:air');assert.equal(h.calls.length,0)}
{const h=harness('reed');h.block.typeId='minecraft:stone';interact(h,'minecraft:water_bucket');assert.deepEqual(h.calls,[['remove','poison']]);interact(h,'minecraft:water_bucket');assert.equal(h.calls.length,1)}
{const h=harness('reed');h.block.typeId='minecraft:wheat';interact(h,'minecraft:bone_meal');assert.deepEqual(h.calls[0],['state',{key:'growth',value:2}]);h.calls.length=0;h.setFill(0);interact(h,'minecraft:bone_meal');assert.equal(h.calls.length,0)}
{const h=harness('dredge');h.block.typeId='minecraft:cauldron';h.setFluid('Potion');interact(h,'minecraft:air');assert.equal(h.calls.length,0);h.setFluid('Water');interact(h,'minecraft:air');assert.deepEqual(h.calls[0],['state',{key:'fill_level',value:2}]);h.calls.length=0;h.setFill(1);interact(h,'minecraft:air');assert.equal(h.calls.length,0)}
{const h=harness('bellkeeper');const fire=projectile=>h.events.entityHurt({hurtEntity:h.mob,damage:15,damageSource:{damagingProjectile:{typeId:projectile}}});fire('minecraft:snowball');assert.equal(h.calls.length,0);fire('minecraft:arrow');assert.deepEqual(h.calls,[['health',20]]);h.health.currentValue=0;fire('minecraft:arrow');assert.equal(h.calls.length,1)}
{const h=harness('moth');const fire=id=>h.events.projectileHitEntity({source:h.p,projectile:{typeId:id},getEntityHit:()=>({entity:h.mob})});fire('minecraft:arrow');assert.equal(h.calls.length,0);fire('minecraft:snowball');assert.deepEqual(h.calls,['clear','impulse'])}
{const h=harness('seamstress');h.setCooldown(120);h.timers[0]();assert.equal(h.calls.length,0);h.setCooldown(0);h.timers[0]();assert.deepEqual(h.calls,[['cooldown','ender_pearl',100]])}
console.log('OK: 7 world ability paths and negative guards (mock APIs only)');
