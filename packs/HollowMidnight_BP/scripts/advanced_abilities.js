import { system, world } from '@minecraft/server';
import { ready } from './abilities.js';
import { recordSwap } from './stitches.js';

// Abilities use the same per-entity 12s lock as abilities.js. Temporary traps
// live only in memory, never overwrite blocks, and have a hard global cap.
const traps = new Map();
const maxTraps = 32;
export function cancelTrap(owner) { return traps.delete(owner); }
const ids = new Set(['horror:clown','horror:bellkeeper','horror:reed','horror:moth','horror:dredge','horror:seamstress']);
const vec = (a, b, power, y = 0) => {
  const dx = b.x - a.x, dz = b.z - a.z, length = Math.hypot(dx, dz) || 1;
  return { x: dx / length * power, y, z: dz / length * power };
};
/** @param {import('@minecraft/server').Player} p @param {string} type */
function nearby(p, type, radius = 8) {
  return p.dimension.getEntities({ type, location: p.location, maxDistance: radius, closest: 1 })[0];
}
/** @param {import('@minecraft/server').Entity} entity */
function health(entity) { return entity.getComponent('minecraft:health'); }
/** @param {import('@minecraft/server').Entity} entity */
function damaged(entity) { const h = health(entity); return h && h.currentValue > 0 && h.currentValue < h.effectiveMax; }
/** @param {import('@minecraft/server').Entity} entity @param {number} amount */
function heal(entity, amount) { const h = health(entity); if (!h || h.currentValue <= 0 || h.currentValue >= h.effectiveMax) return false; return h.setCurrentValue(Math.min(h.effectiveMax, h.currentValue + amount)); }
/** @param {import('@minecraft/server').Entity} entity @param {import('@minecraft/server').Vector3} from @param {import('@minecraft/server').Vector3} to @param {number} power */
function impulse(entity, from, to, power, y = 0) { entity.applyImpulse(vec(from, to, power, y)); return true; }
/** @param {import('@minecraft/server').Entity} entity @param {string} name @param {number} duration */
function effect(entity, name, duration) { entity.addEffect(name, duration, { showParticles: false }); return true; }
/** @param {import('@minecraft/server').Entity} mob @param {import('@minecraft/server').Vector3} loc @param {string} kind */
function placeTrap(mob, loc, kind) {
  if (traps.size >= maxTraps && !traps.has(mob.id)) return false;
  traps.set(mob.id, { mob, dimension: mob.dimension, loc: { x: loc.x + 0.5, y: loc.y + 0.5, z: loc.z + 0.5 }, kind, end: system.currentTick + 400 });
  // Visual cue is secondary; the trap is a server-side proximity mechanic.
  try { mob.dimension.spawnParticle('horror:ash_motes', traps.get(mob.id).loc); } catch {}
  return true;
}
/** @param {import('@minecraft/server').Entity} mob @param {import('@minecraft/server').Vector3} raw */
function warpTo(mob, raw) {
  const x = Math.floor(raw.x), y = Math.floor(raw.y), z = Math.floor(raw.z);
  const dimension = mob.dimension;
  const a = dimension.getBlock({x,y,z}), b = dimension.getBlock({x,y:y+1,z}), floor = dimension.getBlock({x,y:y-1,z});
  if (!a?.isAir || !b?.isAir || !floor || floor.isAir || floor.isLiquid) return false;
  mob.teleport({x:x+0.5,y,z:z+0.5}); return true;
}
/** @param {import('@minecraft/server').Entity} mob @param {import('@minecraft/server').Player} p */
function warpBehind(mob, p) {
  const dir = p.getViewDirection(), horizontal = Math.hypot(dir.x,dir.z) || 1;
  return warpTo(mob, {x:p.location.x-dir.x/horizontal*3,y:p.location.y,z:p.location.z-dir.z/horizontal*3});
}
function consumeTrap(trap, p) {
  switch (trap.kind) {
    case 'clown': return effect(p,'blindness',60); // CL04
    case 'bellkeeper': return p.applyDamage(2); // H1-05
    case 'reed': return effect(p,'slowness',100); // H2-04
    case 'moth': if (!trap.mob.isValid) return false; return impulse(trap.mob,trap.mob.location,p.location,0.7,0.15); // H3-04
    case 'dredge': p.clearVelocity(); return true; // H4-04
    case 'seamstress': return impulse(p, trap.loc, p.location, 0.55, 0.15); // H5-04
  }
  return false;
}
// Traps are checked once per second, expire after 20 s, and disappear when
// the first affected player triggers them. No inventory or block mutations.
system.runInterval(() => {
  for (const [key, trap] of traps) {
    if (system.currentTick >= trap.end) { traps.delete(key); continue; }
    try {
      const players = trap.dimension.getPlayers({location:trap.loc,maxDistance:1.3,closest:1});
      if (players.length && consumeTrap(trap,players[0])) traps.delete(key);
    } catch (e) { console.warn(`[Horror trap] ${e}`); traps.delete(key); }
  }
}, 20);

// Hurt reactions; checks for the right actor before obtaining the shared lock.
world.afterEvents.entityHurt.subscribe(({hurtEntity: mob, damageSource}) => {
  if (!ids.has(mob.typeId)) return;
  const attacker = damageSource.damagingEntity;
  if (!attacker || attacker.typeId !== 'minecraft:player') return;
  try {
    switch (mob.typeId) {
      case 'horror:clown': // CL03: shove the attacker away
        ready(mob, () => impulse(attacker,mob.location,attacker.location,0.65,0.12)); break;
      case 'horror:bellkeeper': { // H1-03: arrows use the separate H1-14 guard
        if (damageSource.damagingProjectile?.typeId !== 'minecraft:arrow') ready(mob, () => attacker.applyDamage(2)); break;
      }
      case 'horror:reed': // H2-03: leap away from the attacker
        ready(mob, () => impulse(mob,attacker.location,mob.location,0.6,0.15)); break;
      case 'horror:moth': // H3-03: projectile hits are handled separately by the cloud response
        if (damageSource.cause !== 'projectile') ready(mob, () => { mob.applyImpulse({x:0,y:0.55,z:0}); return true; }); break;
      case 'horror:dredge': // H4-07: defensive shell on being struck
        ready(mob, () => effect(mob,'resistance',100)); break;
      case 'horror:seamstress': // H5-03: a short burn punishes an attacker
        ready(mob, () => attacker.setOnFire(2)); break;
    }
  } catch(e) { console.warn(`[Horror reaction] ${e}`); }
});

// Breaking particular blocks lays temporary, localized hazards or signals.
world.afterEvents.playerBreakBlock.subscribe(({player:p, block, brokenBlockPermutation}) => {
  const id = brokenBlockPermutation.type.id, loc = block.location;
  try {
    let m;
    if (id.includes('glass') && (m=nearby(p,'horror:clown'))) ready(m,()=>placeTrap(m,loc,'clown')); // CL04
    if ((id.includes('ore') || id === 'minecraft:deepslate') && (m=nearby(p,'horror:bellkeeper'))) { // H1-04
      const ally = p.dimension.getEntities({families:['horror'],location:m.location,maxDistance:9,closest:8}).find(e=>e.id!==m.id && ids.has(e.typeId));
      if (ally) ready(m,()=>impulse(ally,ally.location,p.location,0.55,0.12));
    }
    if ((id.includes('leaves') || id.includes('grass')) && (m=nearby(p,'horror:reed'))) ready(m,()=>placeTrap(m,loc,'reed')); // H2-04
    if ((id.includes('torch') || id.includes('lantern')) && (m=nearby(p,'horror:moth'))) ready(m,()=>placeTrap(m,loc,'moth')); // H3-04
    if ((id.includes('clay') || id.includes('mud')) && (m=nearby(p,'horror:dredge'))) ready(m,()=>placeTrap(m,loc,'dredge')); // H4-04
    if ((id.includes('wool') || id.includes('cobweb')) && (m=nearby(p,'horror:seamstress'))) ready(m,()=>placeTrap(m,loc,'seamstress')); // H5-04
  } catch(e) { console.warn(`[Horror block break] ${e}`); }
});

world.afterEvents.playerPlaceBlock.subscribe(({player:p,block}) => {
  const id = block.typeId, loc = block.location;
  try {
    let m;
    if (id.includes('wool') && (m=nearby(p,'horror:clown'))) ready(m,()=>impulse(m,m.location,p.location,0.6,0.15)); // CL05
    if (id.includes('torch') && (m=nearby(p,'horror:bellkeeper'))) ready(m,()=>placeTrap(m,loc,'bellkeeper')); // H1-05
    if ((id==='minecraft:moss_block' || id==='minecraft:grass_block') && (m=nearby(p,'horror:reed'))) // H2-05
      ready(m,()=>warpTo(m,{x:loc.x,y:loc.y+1,z:loc.z}));
    if ((id==='minecraft:campfire' || id==='minecraft:soul_campfire') && (m=nearby(p,'horror:moth'))) // H3-05
      ready(m,()=>{ if (block.permutation.getState('extinguished') !== false) return false; block.setPermutation(block.permutation.withState('extinguished',true)); return true; });
    if ((id.includes('dirt') || id==='minecraft:mud') && (m=nearby(p,'horror:dredge'))) ready(m,()=>effect(p,'slowness',100)); // H4-05
    if (id.includes('wool') && (m=nearby(p,'horror:seamstress')) && damaged(m)) ready(m,()=>heal(m,4)); // H5-05
  } catch(e) { console.warn(`[Horror block place] ${e}`); }
});

world.afterEvents.itemUse.subscribe(({source:p,itemStack}) => {
  try {
    const id=itemStack.typeId; let m;
    if ((id==='minecraft:bow' || id==='minecraft:crossbow') && (m=nearby(p,'horror:clown'))) // CL06
      ready(m,()=>{p.clearVelocity();return true;});
    if ((id==='minecraft:bow' || id==='minecraft:crossbow') && (m=nearby(p,'horror:bellkeeper'))) // H1-06
      ready(m,()=>effect(p,'weakness',100));
    if (id.includes('potion') && (m=nearby(p,'horror:reed'))) ready(m,()=>effect(p,'blindness',60)); // H2-06
    if (id.includes('potion') && p.getEffect('night_vision') && (m=nearby(p,'horror:moth'))) // H3-06
      ready(m,()=>p.removeEffect('night_vision'));
    if ((id.includes('bread') || id.includes('fish') || id.includes('stew')) && (m=nearby(p,'horror:dredge'))) // H4-06
      ready(m,()=>effect(p,'nausea',100));
    if ((id==='minecraft:bow' || id==='minecraft:crossbow') && (m=nearby(p,'horror:seamstress'))) // H5-06
      ready(m,()=>{const v=p.getViewDirection(), d=Math.hypot(v.x,v.z)||1; p.applyImpulse({x:-v.z/d*0.45,y:0,z:v.x/d*0.45});return true;});
    if (p.getEffect('regeneration') && id.includes('potion') && (m=nearby(p,'horror:clown'))) // CL08
      ready(m,()=>{ if (!p.removeEffect('regeneration')) return false; return effect(m,'regeneration',100); });
  } catch(e) { console.warn(`[Horror item use] ${e}`); }
});

world.afterEvents.playerInteractWithBlock.subscribe(e => {
  if (!e.isFirstEvent) return;
  const p=e.player, id=e.block.typeId;
  try {
    let m;
    if (id.includes('chest') && (m=nearby(p,'horror:clown'))) ready(m,()=>warpBehind(m,p)); // CL07
    if (id==='minecraft:bell' && (m=nearby(p,'horror:bellkeeper')) && damaged(m) && !p.dimension.getEntities({type:'horror:bell_echo',location:m.location,maxDistance:12,closest:1}).length) ready(m,()=>heal(m,4)); // H1-08
    if ((id.includes('vine') || id.includes('leaves')) && (m=nearby(p,'horror:reed')) && (m.getEffect('slowness') || m.getEffect('blindness'))) // H2-08
      ready(m,()=>{const a=m.removeEffect('slowness'); const b=m.removeEffect('blindness'); return a || b;});
    if (e.beforeItemStack?.typeId==='minecraft:water_bucket' && (m=nearby(p,'horror:dredge'))) ready(m,()=>m.extinguishFire()); // H4-08
    if (id.includes('door') && p.getEffect('speed') && (m=nearby(p,'horror:seamstress'))) ready(m,()=>p.removeEffect('speed')); // H5-07
  } catch(err) { console.warn(`[Horror interact] ${err}`); }
});

// Context-sensitive abilities. Capped to one closest instance per type/player.
system.runInterval(() => {
  for (const p of world.getAllPlayers()) {
    try {
      let m;
      if (p.isSprinting && (m=nearby(p,'horror:clown',6))) ready(m,()=>impulse(p,p.location,m.location,0.45,0.05)); // CL09
      if ((m=nearby(p,'horror:bellkeeper',6))) {
        const players=p.dimension.getPlayers({location:m.location,maxDistance:4,closest:4});
        if (players.length>=2) ready(m,()=>{ for(const q of players) impulse(q,m.location,q.location,0.5,0.12); return true; }); // H1-07
        const h=health(m);
        if (h && h.currentValue>0 && h.currentValue<=h.effectiveMax*0.35 && !m.hasTag('horror:echo_called')) ready(m,()=>{ // H1-09
          const echo=m.dimension.spawnEntity('horror:bell_echo',m.location);
          echo.setDynamicProperty('horror:bell_owner',m.id);
          system.runTimeout(()=>{try {if(echo.isValid) echo.remove();}catch{}},300);
          m.addTag('horror:echo_called'); return true;
        });
      }
      if (p.isSneaking && (m=nearby(p,'horror:reed',4))) ready(m,()=>{p.clearVelocity();return true;}); // H2-07
      if (!p.isOnGround && (m=nearby(p,'horror:moth',4))) ready(m,()=>{p.applyImpulse({x:0,y:0.3,z:0});return true;}); // H3-08
      if (p.isInWater && (m=nearby(p,'horror:dredge',6))) ready(m,()=>{p.applyImpulse({x:0,y:-0.35,z:0});return true;}); // H4-03
      if (p.isSprinting && (m=nearby(p,'horror:seamstress',5))) { // H5-08
        const inv=p.getComponent('minecraft:inventory')?.container, slot=p.selectedSlotIndex, other=(slot+1)%9;
        const first=inv?.getItem(slot), second=inv?.getItem(other);
        if (first && second) ready(m,()=>{inv.swapItems(slot,other,inv);recordSwap(p,m.id,slot,other,first,second);return true;});
      }
    } catch(e) { console.warn(`[Horror context] ${e}`); }
  }
}, 100);
