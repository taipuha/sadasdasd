import assert from 'node:assert/strict';
import fs from 'node:fs';
const code=fs.readFileSync('packs/HollowMidnight_BP/scripts/encounters.js','utf8').replace(/^import .*;\s*$/gm,'');
function harness(type){
 const actions=[],events={},intervals=[],later=[],all=new Map();
 const sys={currentTick:100,runInterval:(f,n)=>intervals.push({f,n}),runTimeout:f=>later.push(f)};
 const signal=name=>({subscribe:f=>events[name]=f});
 const world={afterEvents:Object.fromEntries(['entityHitEntity','playerBreakBlock','playerPlaceBlock','entityHurt','playerInteractWithBlock','playerInteractWithEntity','playerLeave','leverAction'].map(n=>[n,signal(n)])),getAllPlayers:()=>[p],getEntity:id=>all.get(id)};
 let held='minecraft:shears',fx=new Set(['invisibility','weakness','regeneration','darkness']),restore=false,cancel=false;
 const inv={emptySlotsCount:2,getItem:()=>({typeId:held}),addItem:item=>{actions.push(['add',item.typeId])}};
 const p={id:'p',typeId:'minecraft:player',location:{x:0,y:64,z:0},selectedSlotIndex:0,getComponent:()=>({container:inv}),getEffect:id=>fx.has(id)?{}:undefined,removeEffect:id=>{actions.push(['removePlayerEffect',id]);return fx.delete(id)},applyDamage:n=>{actions.push(['playerDamage',n]);return true},applyImpulse:v=>actions.push(['playerImpulse',v]),addEffect:(...a)=>actions.push(['playerEffect',...a])};
 const mob={id:'m',isValid:true,typeId:'horror:'+type,location:{x:6,y:64,z:0},getEffect:id=>fx.has(id)?{}:undefined,removeEffect:id=>{actions.push(['removeMobEffect',id]);return fx.delete(id)},setOnFire:n=>{actions.push(['setFire',n]);return true},applyImpulse:v=>actions.push(['mobImpulse',v]),applyDamage:n=>{actions.push(['mobDamage',n]);return true}};
 const echo={id:'echo',typeId:'horror:bell_echo',isValid:true,location:{x:6,y:64,z:0},getDynamicProperty:()=>mob.id,remove:()=>actions.push(['echoRemove'])};
 const item={id:'item',typeId:'minecraft:item',isInWater:true,location:{x:2,y:64,z:0},applyImpulse:v=>actions.push(['itemImpulse',v])};
 const dim={id:'minecraft:overworld',getBlock:({y})=>({isAir:y>=64,isLiquid:false}),getEntities:opts=>opts.type===mob.typeId?[mob]:opts.type==='horror:bell_echo'?[echo]:opts.type==='minecraft:item'?[item]:[],getPlayers:()=>[p],spawnEntity:(id,loc)=>{actions.push(['spawn',id,loc]);return {isValid:true,remove:()=>actions.push(['decoyRemove'])}}};
 p.dimension=mob.dimension=echo.dimension=dim;all.set(mob.id,mob);
 const ready=(m,f)=>{actions.push(['ready',m.id]);return f()}, suppress=(m,t)=>actions.push(['suppress',m.id,t]);
 const restored=()=>restore,canceled=()=>cancel;
 class ItemStack{constructor(id){this.typeId=id}}
 const result=new Function('system','world','ItemStack','ready','suppress','cancelTrap','restoreSwap',code+'\nreturn {tethers,noise,counterLocks};')(sys,world,ItemStack,ready,suppress,canceled,restored);
 return {events,intervals,later,actions,p,mob,echo,item,dim,sys,result,setHeld:x=>held=x,setEffects:x=>fx=new Set(x),setRestore:x=>restore=x,setCancel:x=>cancel=x};
}
const saw=(h,name)=>assert(h.actions.some(a=>a[0]===name),`${name}: ${JSON.stringify(h.actions)}`);
// CL10 counterplay and independent 20s anti-spam.
{const h=harness('clown');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'suppress');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});assert.equal(h.actions.filter(a=>a[0]==='suppress').length,1)}
// CL11 multi-tick tether, including timeout; non-pumpkins must not arm it.
{const h=harness('clown');const ev=id=>h.events.playerBreakBlock({player:h.p,block:{location:{x:1,y:64,z:0}},brokenBlockPermutation:{type:{id}}});ev('minecraft:stone');assert.equal(h.result.tethers.size,0);ev('minecraft:pumpkin');assert.equal(h.result.tethers.size,1);h.intervals.find(i=>i.n===20).f();saw(h,'playerImpulse');h.sys.currentTick+=121;h.intervals.find(i=>i.n===20).f();assert.equal(h.result.tethers.size,0)}
// CL12 safe decoy creation and trap on hitting it.
{const h=harness('clown');h.events.playerPlaceBlock({player:h.p,block:{typeId:'minecraft:red_carpet'}});saw(h,'spawn');const decoy={typeId:'horror:clown_decoy',remove:()=>h.actions.push(['remove'])};h.setHeld('minecraft:stone');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:decoy});saw(h,'playerDamage');saw(h,'remove')}
// CL14: shears disarm the decoy without damage.
{const h=harness('clown');const decoy={typeId:'horror:clown_decoy',remove:()=>h.actions.push(['remove'])};h.events.entityHitEntity({damagingEntity:h.p,hitEntity:decoy});saw(h,'remove');assert(!h.actions.some(a=>a[0]==='playerDamage'))}
// CL13: delayed lever revert happens only if the permutation is unchanged.
{const h=harness('clown');let applied=0;const perm={getState:()=>true,withState:(key,value)=>{assert.equal(key,'open_bit');assert.equal(value,false);return {}}};const block={typeId:'minecraft:lever',dimension:h.dim,location:{x:0,y:64,z:0},permutation:perm,setPermutation:()=>applied++};h.dim.getBlock=()=>block;h.events.leverAction({player:h.p,block,isPowered:true});assert.equal(h.later.length,1);h.later.shift()();assert.equal(applied,1);h.events.leverAction({player:h.p,block,isPowered:true});block.permutation={};h.later.shift()();assert.equal(applied,1);}
// H1-13: an observed switch can draw the bellkeeper into a safe position.
{const h=harness('bellkeeper');h.mob.teleport=()=>h.actions.push(['teleport']);const block={typeId:'minecraft:lever',dimension:h.dim,location:{x:0,y:64,z:0},permutation:{getState:()=>true}};h.events.leverAction({player:h.p,block,isPowered:true});saw(h,'teleport')}
// No player / off / non-lever should ever mutate redstone.
{const h=harness('clown');const block={typeId:'minecraft:lever',dimension:h.dim,location:{x:0,y:64,z:0},permutation:{getState:()=>true}};h.events.leverAction({player:undefined,block,isPowered:true});h.events.leverAction({player:h.p,block,isPowered:false});assert.equal(h.later.length,0)}
// The bellkeeper must not teleport if the landing has no solid floor.
{const h=harness('bellkeeper');h.dim.getBlock=()=>({isAir:true,isLiquid:false});h.mob.teleport=()=>h.actions.push(['teleport']);const block={typeId:'minecraft:lever',dimension:h.dim,location:{x:0,y:64,z:0},permutation:{getState:()=>true}};h.events.leverAction({player:h.p,block,isPowered:true});assert(!h.actions.some(a=>a[0]==='teleport'))}
// H1-10 three mining events in window expose an invisible player.
{const h=harness('bellkeeper');const f=()=>h.events.playerBreakBlock({player:h.p,block:{location:{x:0,y:64,z:0}},brokenBlockPermutation:{type:{id:'minecraft:stone'}}});f();f();assert(!h.actions.some(a=>a[0]==='removePlayerEffect'));f();saw(h,'removePlayerEffect');assert.equal(h.result.noise.size,0)}
// H1-11 echo transfers damage only to its linked owner; H1-12 ringing dismisses it.
{const h=harness('bellkeeper');h.events.entityHurt({hurtEntity:h.echo,damageSource:{damagingEntity:h.p}});saw(h,'mobDamage');h.events.playerInteractWithBlock({isFirstEvent:true,player:h.p,block:{typeId:'minecraft:bell'}});saw(h,'echoRemove');saw(h,'suppress')}
// H2-09 counter-reveal, H2-10 item attraction and H2-11 seed lure.
{const h=harness('reed');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'removeMobEffect');saw(h,'suppress')}
{const h=harness('reed');h.events.playerInteractWithBlock({isFirstEvent:true,player:h.p,block:{typeId:'minecraft:grass_block'},beforeItemStack:{typeId:'minecraft:bone_meal'}});saw(h,'itemImpulse');h.setHeld('minecraft:wheat_seeds');h.intervals.find(i=>i.n===100).f();saw(h,'mobImpulse')}
// H3-07: a successful light-block interaction can clear darkness.
{const h=harness('moth');h.events.playerInteractWithBlock({isFirstEvent:true,player:h.p,block:{typeId:'minecraft:lantern'}});saw(h,'removePlayerEffect');assert.equal(h.actions.find(a=>a[0]==='removePlayerEffect')[1],'darkness')}
// H3-09 bottle loot, H3-10 torch counter, H3-11 projectile cloud.
{const h=harness('moth');h.setHeld('minecraft:glass_bottle');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'add')}
{const h=harness('moth');h.setHeld('minecraft:torch');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'setFire');h.events.entityHurt({hurtEntity:h.mob,damageSource:{cause:'projectile'}});saw(h,'playerEffect')}
// H4-09 moves a boat, H4-10 moves waterlogged drops, H4-11 sponge removes regeneration.
{const h=harness('dredge');const boat={typeId:'minecraft:oak_boat',isInWater:true,location:{x:0,y:64,z:0},applyImpulse:v=>h.actions.push(['boatImpulse',v])};h.events.playerInteractWithEntity({player:h.p,target:boat});saw(h,'boatImpulse');h.events.playerInteractWithBlock({isFirstEvent:true,player:h.p,block:{typeId:'minecraft:air'},beforeItemStack:{typeId:'minecraft:bucket'},itemStack:{typeId:'minecraft:water_bucket'}});saw(h,'itemImpulse');h.setHeld('minecraft:sponge');h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'removeMobEffect')}
// H5 counters are prioritized: restoration, trap disarm, then cleanse.
{const h=harness('seamstress');h.setRestore(true);h.setCancel(true);h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});assert(!h.actions.some(a=>a[0]==='removePlayerEffect'));h.setRestore(false);h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});assert(!h.actions.some(a=>a[0]==='removePlayerEffect'));h.setCancel(false);h.events.entityHitEntity({damagingEntity:h.p,hitEntity:h.mob});saw(h,'removePlayerEffect')}
// Actual stitches module: exact-match restoration uses swap only; changed or expired stacks remain untouched.
{
 const raw=fs.readFileSync('packs/HollowMidnight_BP/scripts/stitches.js','utf8').replace(/^import .*;\s*$/gm,'').replace(/export function/g,'function');
 const sys={currentTick:0,runInterval:()=>{}},world={afterEvents:{playerLeave:{subscribe:()=>{}}}};
 const {recordSwap,restoreSwap}=new Function('system','world',raw+'\nreturn {recordSwap,restoreSwap};')(sys,world);
 const stack=(type,amount)=>({typeId:type,amount,clone(){return stack(type,amount)},isStackableWith(o){return o.typeId===type}});
 let items=[stack('a',2),stack('b',3)];let swaps=0;
 const inv={getItem:i=>items[i],swapItems:(a,b)=>{[items[a],items[b]]=[items[b],items[a]];swaps++}};
 const p={id:'p',getComponent:()=>({container:inv})};const first=items[0],second=items[1];inv.swapItems(0,1,inv);recordSwap(p,'owner',0,1,first,second);assert.equal(restoreSwap(p,'wrong'),false);assert.equal(restoreSwap(p,'owner'),true);assert.equal(items[0].typeId,'a');assert.equal(swaps,2);
 inv.swapItems(0,1,inv);recordSwap(p,'owner',0,1,first,second);items[0]=stack('b',4);assert.equal(restoreSwap(p,'owner'),false);assert.equal(swaps,3);
 items[0]=stack('b',3);sys.currentTick=601;assert.equal(restoreSwap(p,'owner'),false);
 // Non-stackable items are conservatively left in place.
 sys.currentTick=700;const unique={typeId:'sword',amount:1,clone(){return this},isStackableWith(){return false}};
 items=[unique,stack('stone',1)];const ua=items[0],ub=items[1];inv.swapItems(0,1,inv);recordSwap(p,'owner',0,1,ua,ub);const before=swaps;assert.equal(restoreSwap(p,'owner'),false);assert.equal(swaps,before);
}
console.log('OK: 22 encounter paths, counter priority, tether expiry and safe inventory restoration (mock APIs only)');
