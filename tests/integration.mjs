import assert from 'node:assert/strict';
import fs from 'node:fs';
import {reserveCooldown,pruneCooldowns} from '../packs/HollowMidnight_BP/scripts/logic.js';
const text=name=>fs.readFileSync(`packs/HollowMidnight_BP/scripts/${name}.js`,'utf8').replace(/^import .*;\s*$/gm,'').replace(/export function/g,'function');
function stack(type, amount=1){return {typeId:type,amount,clone(){return stack(type,amount)},isStackableWith(o){return this.typeId===o.typeId}};}
function worldFixture(type){
 const callbacks={},intervals=[],timers=[],entities=new Map(),log=[];
 const world={afterEvents:new Proxy({}, {get(_t,k){return {subscribe(fn){(callbacks[k]??=[]).push(fn)}}}}),getAllPlayers:()=>[p],getEntity:id=>entities.get(id)};
 const system={currentTick:100,runInterval:(f,t)=>intervals.push({f,t}),runTimeout:(f,t)=>timers.push({f,t})};
 const inventory={items:[stack('minecraft:apple',2),stack('minecraft:stone',3),stack('minecraft:shears')],emptySlotsCount:10,getItem(i){return this.items[i]},swapItems(a,b){[this.items[a],this.items[b]]=[this.items[b],this.items[a]]},addItem() {}};
 const p={id:'player',typeId:'minecraft:player',isSprinting:true,isSneaking:false,isOnGround:true,isInWater:false,selectedSlotIndex:0,location:{x:0,y:64,z:0},getComponent:()=>({container:inventory}),getViewDirection:()=>({x:1,y:0,z:0}),getEffect:()=>undefined,addEffect(){},removeEffect:()=>false,applyImpulse(){},applyDamage(){return true}};
 const health={currentValue:3,effectiveMax:20,setCurrentValue(v){log.push(['heal',v]);return true}};
 const mob={id:'boss',isValid:true,typeId:'horror:'+type,location:{x:1,y:64,z:0},getComponent:()=>health,getEffect:()=>undefined,addEffect(){},removeEffect:()=>false,hasTag:()=>false,addTag(){},applyDamage(v){log.push(['damage',v]);return true},applyImpulse(){},setOnFire:()=>true};
 const dim={id:'minecraft:overworld',getEntities(q){if(q.type)return [...entities.values()].filter(e=>e.isValid && e.typeId===q.type);return [mob]},getPlayers:()=>[p],getBlock:({y})=>({isAir:y>=64,isLiquid:false}),spawnEntity(typeId,location){const props=new Map();const e={id:'echo',typeId,isValid:true,dimension:dim,location,setDynamicProperty(k,v){props.set(k,v)},getDynamicProperty(k){return props.get(k)},remove(){this.isValid=false;log.push(['removed',this.id])}};entities.set(e.id,e);return e}};
 p.dimension=mob.dimension=dim;entities.set(mob.id,mob);
 const ability=new Function('system','world','reserveCooldown','pruneCooldowns',text('abilities')+'\nreturn {ready,suppress};')(system,world,reserveCooldown,pruneCooldowns);
 const stitches=new Function('system','world',text('stitches')+'\nreturn {recordSwap,restoreSwap};')(system,world);
 const advanced=new Function('system','world','ready','recordSwap',text('advanced_abilities')+'\nreturn {cancelTrap};')(system,world,ability.ready,stitches.recordSwap);
 class ItemStack{constructor(id){this.typeId=id}}
 new Function('system','world','ItemStack','ready','suppress','cancelTrap','restoreSwap',text('encounters'))(system,world,ItemStack,ability.ready,ability.suppress,advanced.cancelTrap,stitches.restoreSwap);
 const emit=(name,data)=>{for(const fn of callbacks[name]??[])fn(data)};
 // abilities.js: interval[0], stitches: interval[1], advanced trap: interval[2], advanced contexts: interval[3]
 return {system,world,p,mob,health,dim,entities,log,inventory,intervals,timers,ability,emit};
}
// Real shared lock: counterplay extends an existing lock, it does not bypass it.
{const h=worldFixture('clown');assert(h.ability.ready(h.mob,()=>true));h.p.selectedSlotIndex=2;h.emit('entityHitEntity',{damagingEntity:h.p,hitEntity:h.mob});h.system.currentTick=339;assert.equal(h.ability.ready(h.mob,()=>true),false);h.system.currentTick=340;assert.equal(h.ability.ready(h.mob,()=>true),true)}
// Spawned echo links to its actual owner; damage obeys the owner's 12-second lock.
{const h=worldFixture('bellkeeper');h.intervals[3].f();const echo=h.entities.get('echo');assert(echo);assert.equal(echo.getDynamicProperty('horror:bell_owner'),'boss');h.emit('entityHurt',{hurtEntity:echo,damageSource:{damagingEntity:h.p}});assert.equal(h.log.filter(x=>x[0]==='damage').length,0);h.system.currentTick+=240;h.emit('entityHurt',{hurtEntity:echo,damageSource:{damagingEntity:h.p}});assert.deepEqual(h.log.find(x=>x[0]==='damage'),['damage',2])}
// Real event subscribers cooperate: ringing near the echo must not also heal its wounded owner.
{const h=worldFixture('bellkeeper');h.intervals[3].f();const echo=h.entities.get('echo');h.emit('playerInteractWithBlock',{player:h.p,isFirstEvent:true,block:{typeId:'minecraft:bell'}});assert.equal(echo.isValid,false);assert(!h.log.some(x=>x[0]==='heal'));assert.equal(h.ability.ready(h.mob,()=>true),false)}
// Real seamstress swap -> shears restore with the original stacks unchanged.
{const h=worldFixture('seamstress');h.intervals[3].f();assert.equal(h.inventory.items[0].typeId,'minecraft:stone');assert.equal(h.inventory.items[1].typeId,'minecraft:apple');h.p.selectedSlotIndex=2;h.emit('entityHitEntity',{damagingEntity:h.p,hitEntity:h.mob});assert.equal(h.inventory.items[0].typeId,'minecraft:apple');assert.equal(h.inventory.items[1].typeId,'minecraft:stone')}
console.log('OK: real shared cooldowns, linked echo and inventory counterplay across modules (mock APIs only)');
