import { system, world, ItemStack } from '@minecraft/server';
import { ready, suppress } from './abilities.js';
import { cancelTrap } from './advanced_abilities.js';
import { restoreSwap } from './stitches.js';

const tethers=new Map(), counterLocks=new Map(), noise=new Map();
/** @param {import('@minecraft/server').Player} p @param {string} type */
function nearest(p,type,radius=8) { return p.dimension.getEntities({type,location:p.location,maxDistance:radius,closest:1})[0]; }
/** @param {import('@minecraft/server').Player} p */
function held(p) { return p.getComponent('minecraft:inventory')?.container?.getItem(p.selectedSlotIndex)?.typeId; }
/** @param {import('@minecraft/server').Entity} e */
function counterReady(e) {
  if ((counterLocks.get(e.id) ?? 0)>system.currentTick) return false;
  counterLocks.set(e.id,system.currentTick+400); return true;
}
function impulseTo(entity,from,to,power,y=0) {
  const x=to.x-from.x,z=to.z-from.z,d=Math.hypot(x,z)||1;
  entity.applyImpulse({x:x/d*power,y,z:z/d*power});
}
function safeSpot(dimension, loc) {
  const x=Math.floor(loc.x), y=Math.floor(loc.y), z=Math.floor(loc.z);
  const a=dimension.getBlock({x,y,z}),b=dimension.getBlock({x,y:y+1,z}),floor=dimension.getBlock({x,y:y-1,z});
  return a?.isAir && b?.isAir && floor && !floor.isAir && !floor.isLiquid ? {x:x+0.5,y,z:z+0.5} : undefined;
}
world.afterEvents.entityHitEntity.subscribe(({damagingEntity:p,hitEntity:mob})=>{
  if (p.typeId!=='minecraft:player') return;
  try {
    const player=/** @type {import('@minecraft/server').Player} */(p), item=held(player);
    if (mob.typeId==='horror:clown_decoy') {
      if (item==='minecraft:shears') { mob.remove(); return; } // CL14: safe disarming
      p.applyDamage(2); mob.remove(); return; // CL12
    }
    if (mob.typeId==='horror:clown' && item==='minecraft:shears' && counterReady(mob)) { // CL10
      suppress(mob,200); return;
    }
    if (mob.typeId==='horror:reed' && item==='minecraft:shears' && mob.getEffect('invisibility') && counterReady(mob)) { // H2-09
      mob.removeEffect('invisibility'); suppress(mob,200); return;
    }
    if (mob.typeId==='horror:moth' && item==='minecraft:glass_bottle') { // H3-09
      const inv=player.getComponent('minecraft:inventory')?.container;
      if (inv && inv.emptySlotsCount>0 && counterReady(mob)) inv.addItem(new ItemStack('minecraft:glowstone_dust',1));
      return;
    }
    if (mob.typeId==='horror:moth' && item==='minecraft:torch' && counterReady(mob)) { mob.setOnFire(2); return; } // H3-10
    if (mob.typeId==='horror:dredge' && item==='minecraft:sponge' && mob.getEffect('regeneration') && counterReady(mob)) { mob.removeEffect('regeneration'); return; } // H4-11
    if (mob.typeId==='horror:seamstress' && item==='minecraft:shears') {
      // Only one result per hit: restore safely, else disarm, else cleanse.
      if (restoreSwap(player,mob.id)) return; // H5-10
      if (cancelTrap(mob.id)) return; // H5-11
      if (player.getEffect('weakness') && counterReady(mob)) player.removeEffect('weakness'); // H5-09
    }
  } catch(e) { console.warn(`[Horror counterplay] ${e}`); }
});

world.afterEvents.playerBreakBlock.subscribe(({player:p,block,brokenBlockPermutation})=>{
  try {
    const id=brokenBlockPermutation.type.id;
    const clown=nearest(p,'horror:clown');
    if (id==='minecraft:pumpkin' && clown && (tethers.size<16 || tethers.has(clown.id))) ready(clown,()=>{ // CL11
      const l=block.location;
      tethers.set(clown.id,{dimension:p.dimension,anchor:{x:l.x+0.5,y:l.y+0.5,z:l.z+0.5},end:system.currentTick+120});
      return true;
    });
    const bell=nearest(p,'horror:bellkeeper',10);
    if (!bell) return;
    let n=noise.get(p.id);
    if (!n || n.end<=system.currentTick || n.dimension!==p.dimension.id) n={count:0,end:system.currentTick+600,dimension:p.dimension.id};
    n.count++;noise.set(p.id,n);
    if (n.count>=3 && p.getEffect('invisibility')) { // H1-10: accumulated noise exposes invisibility
      if (ready(bell,()=>p.removeEffect('invisibility'))) noise.delete(p.id);
    }
  } catch(e) { console.warn(`[Horror tracking] ${e}`); }
});
world.afterEvents.playerPlaceBlock.subscribe(({player:p,block})=>{
  try {
    if (block.typeId!=='minecraft:red_carpet') return;
    const mob=nearest(p,'horror:clown'); if (!mob) return;
    const dest=safeSpot(p.dimension,{x:p.location.x+2,y:p.location.y,z:p.location.z});
    if (!dest) return;
    ready(mob,()=>{ // CL12
      const decoy=p.dimension.spawnEntity('horror:clown_decoy',dest);
      system.runTimeout(()=>{try{if(decoy.isValid)decoy.remove()}catch{}},240);
      return true;
    });
  } catch(e) { console.warn(`[Horror decoy] ${e}`); }
});
world.afterEvents.entityHurt.subscribe(({hurtEntity:entity,damageSource})=>{
  try {
    if (entity.typeId==='horror:bell_echo' && damageSource.damagingEntity?.typeId==='minecraft:player') { // H1-11
      const ownerId=entity.getDynamicProperty('horror:bell_owner');
      const owner=typeof ownerId==='string'?world.getEntity(ownerId):undefined;
      if (owner?.isValid && owner.typeId==='horror:bellkeeper' && owner.dimension.id===entity.dimension.id && Math.hypot(owner.location.x-entity.location.x,owner.location.y-entity.location.y,owner.location.z-entity.location.z)<=12)
        ready(owner,()=>owner.applyDamage(2));
    }
    if (entity.typeId==='horror:moth' && damageSource.cause==='projectile' && damageSource.damagingProjectile?.typeId!=='minecraft:snowball') { // H3-11
      const players=entity.dimension.getPlayers({location:entity.location,maxDistance:5,closest:4});
      if (players.length) ready(entity,()=>{ for(const p of players) p.addEffect('darkness',80,{showParticles:false}); return true; });
    }
  } catch(e) { console.warn(`[Horror retaliation] ${e}`); }
});
world.afterEvents.playerInteractWithBlock.subscribe(e=>{
  if (!e.isFirstEvent) return;
  try {
    const p=e.player, block=e.block;
    // H3-07: light can clear the moth's shadow without waiting for its
    // normal offensive cooldown; the counterplay has its own rate limit.
    if ((block.typeId.includes('lantern') || block.typeId.includes('campfire')) && p.getEffect('darkness')) {
      const moth=nearest(p,'horror:moth');
      if (moth && counterReady(moth)) p.removeEffect('darkness');
    }
    if (block.typeId==='minecraft:bell') { // H1-12: ringing dismisses the linked echo and silences its master
      const echoes=p.dimension.getEntities({type:'horror:bell_echo',location:p.location,maxDistance:8,closest:4});
      for(const echo of echoes) {
        const id=echo.getDynamicProperty('horror:bell_owner');
        const owner=typeof id==='string'?world.getEntity(id):undefined;
        if (owner?.isValid && owner.typeId==='horror:bellkeeper' && owner.dimension.id===p.dimension.id && counterReady(owner)) {
          echo.remove(); suppress(owner,200); break;
        }
      }
    }
    if (e.beforeItemStack?.typeId==='minecraft:bone_meal' && ['minecraft:grass_block','minecraft:moss_block'].includes(block.typeId)) { // H2-10
      const reed=nearest(p,'horror:reed'); if (!reed) return;
      const items=p.dimension.getEntities({type:'minecraft:item',location:reed.location,maxDistance:4,closest:6});
      if(items.length) ready(reed,()=>{for(const item of items)impulseTo(item,item.location,reed.location,0.35,0.08);return true;});
    }
    if (e.beforeItemStack?.typeId==='minecraft:bucket' && (block.typeId==='minecraft:water' || e.itemStack?.typeId==='minecraft:water_bucket')) { // H4-10
      const dredge=nearest(p,'horror:dredge'); if (!dredge) return;
      const items=p.dimension.getEntities({type:'minecraft:item',location:dredge.location,maxDistance:4,closest:6}).filter(item=>item.isInWater);
      if(items.length) ready(dredge,()=>{for(const item of items)item.applyImpulse({x:0,y:-0.2,z:0});return true;});
    }
  } catch(err) { console.warn(`[Horror environment] ${err}`); }
});
world.afterEvents.playerInteractWithEntity.subscribe(({player:p,target})=>{
  try {
    if (!(target.typeId==='minecraft:boat' || target.typeId.endsWith('_boat')) || !target.isInWater) return;
    const dredge=nearest(p,'horror:dredge'); if (dredge) ready(dredge,()=>{impulseTo(target,target.location,dredge.location,0.4);return true;}); // H4-09
  } catch(err) { console.warn(`[Horror boat] ${err}`); }
});
world.afterEvents.playerLeave.subscribe(e=>noise.delete(e.playerId));
system.runInterval(()=>{
  for(const [id,t] of tethers) {
    if(system.currentTick>=t.end) {tethers.delete(id);continue;}
    try { for(const p of t.dimension.getPlayers({location:t.anchor,maxDistance:3,closest:2})) if(Math.hypot(p.location.x-t.anchor.x,p.location.z-t.anchor.z)>0.3) impulseTo(p,p.location,t.anchor,0.18); }
    catch(e){ console.warn(`[Horror tether] ${e}`);tethers.delete(id); }
  }
  for(const [id,end] of counterLocks) if(end<=system.currentTick) counterLocks.delete(id);
  for(const [id,n] of noise) if(n.end<=system.currentTick) noise.delete(id);
},20);
system.runInterval(()=>{
  for(const p of world.getAllPlayers()) {
    try {
      if (!['minecraft:wheat_seeds','minecraft:beetroot_seeds','minecraft:melon_seeds','minecraft:pumpkin_seeds'].includes(held(p))) continue;
      const reed=nearest(p,'horror:reed',10); if(!reed) continue;
      const d=Math.hypot(p.location.x-reed.location.x,p.location.y-reed.location.y,p.location.z-reed.location.z);
      if(d>5) ready(reed,()=>{impulseTo(reed,reed.location,p.location,0.35,0.1);return true;}); // H2-11
    } catch(e){ console.warn(`[Horror seed lure] ${e}`); }
  }
},100);

// React only to a player turning a lever on. No item or block is replaced.
// The delayed undo is conditional: if the player changed the lever in the
// meantime or its chunk unloaded, leave it alone.
world.afterEvents.leverAction.subscribe(({player,block,isPowered})=>{
  if (!player || !isPowered || block.typeId !== 'minecraft:lever') return;
  try {
    const dimension=block.dimension, at={...block.location}, observed=block.permutation;
    if (observed.getState('open_bit') !== true) return;
    const clown=nearest(player,'horror:clown');
    if (clown) ready(clown,()=>{ // CL13
      system.runTimeout(()=>{
        try {
          const current=dimension.getBlock(at);
          if (!current || current.typeId!=='minecraft:lever' || current.permutation !== observed) return;
          current.setPermutation(current.permutation.withState('open_bit',false));
        } catch(e) { console.warn(`[Horror lever] ${e}`); }
      },20);
      return true;
    });
    const bell=nearest(player,'horror:bellkeeper',10);
    if (bell && Math.hypot(bell.location.x-player.location.x,bell.location.z-player.location.z)>5) {
      const dest=safeSpot(dimension,{x:player.location.x+3,y:player.location.y,z:player.location.z});
      if (dest) ready(bell,()=>{bell.teleport(dest);return true;}); // H1-13
    }
  } catch(e) { console.warn(`[Horror lever reaction] ${e}`); }
});
