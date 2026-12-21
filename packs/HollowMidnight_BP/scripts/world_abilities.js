import { system, world } from '@minecraft/server';
import { ready } from './abilities.js';

const counters = new Map();
/** @param {import('@minecraft/server').Player} p @param {string} type */
function nearest(p,type,radius=8) { return p.dimension.getEntities({type,location:p.location,maxDistance:radius,closest:1})[0]; }
function counterReady(mob) {
  if ((counters.get(mob.id) ?? 0) > system.currentTick) return false;
  counters.set(mob.id, system.currentTick+400); return true;
}
world.afterEvents.playerInteractWithBlock.subscribe(e=>{
  if (!e.isFirstEvent) return;
  const p=e.player, block=e.block;
  try {
    if (block.typeId==='minecraft:cake') { // CL15: steal a serving without deleting the final slice
      const clown=nearest(p,'horror:clown'), n=block.permutation.getState('bite_counter');
      if (clown && typeof n==='number' && n>=0 && n<6) ready(clown,()=>{block.setPermutation(block.permutation.withState('bite_counter',n+1));return true;});
    }
    if (e.beforeItemStack?.typeId==='minecraft:water_bucket' && p.getEffect('poison')) { // H2-12: water antidote
      const reed=nearest(p,'horror:reed');
      if (reed && counterReady(reed)) p.removeEffect('poison');
    }
    if (e.beforeItemStack?.typeId==='minecraft:bone_meal' && ['minecraft:wheat','minecraft:carrots','minecraft:potatoes'].includes(block.typeId)) { // H2-13
      const reed=nearest(p,'horror:reed'), n=block.permutation.getState('growth');
      if (reed && typeof n==='number' && n>0 && n<=7) ready(reed,()=>{block.setPermutation(block.permutation.withState('growth',n-1));return true;});
    }
    if (block.typeId==='minecraft:cauldron') { // H4-12: drains water, never potion/lava/powder snow
      const dredge=nearest(p,'horror:dredge'), fluid=block.getComponent('minecraft:fluid_container');
      const n=block.permutation.getState('fill_level');
      if (dredge && fluid?.getFluidType()==='Water' && typeof n==='number' && n>1 && n<=6)
        ready(dredge,()=>{block.setPermutation(block.permutation.withState('fill_level',n-1));return true;});
    }
  } catch(err) { console.warn(`[Horror environment abilities] ${err}`); }
});
world.afterEvents.entityHurt.subscribe(({hurtEntity:mob,damage,damageSource})=>{
  try {
    if (mob.typeId!=='horror:bellkeeper' || damageSource.damagingProjectile?.typeId!=='minecraft:arrow' || damage<=0) return;
    const health=mob.getComponent('minecraft:health');
    // H1-14: restore actual arrow damage only when the survivor is still valid;
    // this is not protection against an already fatal hit.
    if (health && health.currentValue>0 && mob.isValid) ready(mob,()=>health.setCurrentValue(Math.min(health.effectiveMax,health.currentValue+damage)));
  } catch(err) { console.warn(`[Horror arrow guard] ${err}`); }
});
world.afterEvents.projectileHitEntity.subscribe(e=>{
  try {
    if (e.projectile.typeId!=='minecraft:snowball' || e.source?.typeId!=='minecraft:player') return;
    const moth=e.getEntityHit().entity;
    if (moth.typeId==='horror:moth') ready(moth,()=>{moth.clearVelocity();moth.applyImpulse({x:0,y:-0.5,z:0});return true;}); // H3-12
  } catch(err) { console.warn(`[Horror snowball] ${err}`); }
});
system.runInterval(()=>{
  for (const p of world.getAllPlayers()) {
    try {
      if (!p.isSprinting) continue;
      const inv=p.getComponent('minecraft:inventory')?.container;
      if (inv?.getItem(p.selectedSlotIndex)?.typeId!=='minecraft:ender_pearl') continue;
      // Never shorten an existing cooldown supplied by another pack or the game.
      if (p.getItemCooldown('ender_pearl')>=100) continue;
      const seamstress=nearest(p,'horror:seamstress',5);
      if (seamstress) ready(seamstress,()=>{p.startItemCooldown('ender_pearl',100);return true;}); // H5-12
    } catch(err) { console.warn(`[Horror pearl] ${err}`); }
  }
  for (const [key,end] of counters) if (end<=system.currentTick) counters.delete(key);
},100);
