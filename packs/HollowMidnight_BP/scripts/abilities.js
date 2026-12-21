import { system, world } from '@minecraft/server';
import { reserveCooldown, pruneCooldowns } from './logic.js';

// Each mob has one shared lock across all its own abilities. This prevents
// several effects from firing at once even if multiple players are nearby.
const locks = new Map();
/** @param {import('@minecraft/server').Entity} mob @param {() => boolean} action */
export function ready(mob, action) {
  if (!reserveCooldown(locks, mob.id, system.currentTick, 240)) return false;
  try { return action(); }
  catch (e) { console.warn(`[Horror ability ${mob.typeId}] ${e}`); return false; }
}
// Counterplay can extend the lock, but never shortens an existing lock.
/** @param {import('@minecraft/server').Entity} mob @param {number} ticks */
export function suppress(mob, ticks) { locks.set(mob.id, Math.max(locks.get(mob.id) ?? 0, system.currentTick + ticks)); }
/** @param {import('@minecraft/server').Entity} target @param {string} id @param {number} ticks */
function effect(target, id, ticks) { target.addEffect(id, ticks, { showParticles: false }); return true; }

// One distinctive contact effect per character; nothing is added to other mobs.
world.afterEvents.entityHitEntity.subscribe(({ damagingEntity: mob, hitEntity: victim }) => {
  if (victim.typeId !== 'minecraft:player') return;
  switch (mob.typeId) {
    // CL01
    case 'horror:clown': ready(mob, () => effect(victim, 'levitation', 30)); break;
    // H1-01
    case 'horror:bellkeeper': ready(mob, () => effect(victim, 'mining_fatigue', 160)); break;
    // H2-01
    case 'horror:reed': ready(mob, () => effect(victim, 'poison', 60)); break;
    // H3-01
    case 'horror:moth': ready(mob, () => effect(victim, 'nausea', 100)); break;
    // H4-01
    case 'horror:dredge': ready(mob, () => effect(victim, 'hunger', 160)); break;
    // H5-01
    case 'horror:seamstress': ready(mob, () => { const player = /** @type {import('@minecraft/server').Player} */ (victim); player.selectedSlotIndex = (player.selectedSlotIndex + 1) % 9; return true; }); break;
  }
});

// Slow, bounded proximity check. Per-player scan is capped; cooldowns prevent
// multiple players from triggering the same monster on the same interval.
system.runInterval(() => {
  pruneCooldowns(locks, system.currentTick);
  for (const p of world.getAllPlayers()) {
    try {
      const mobs = p.dimension.getEntities({ location: p.location, maxDistance: 9, families: ['horror'], closest: 8 });
      for (const mob of mobs) {
        // Leave opportunities for event-driven abilities sharing this lock.
        if (Math.random() >= 0.35) continue;
        const dx = p.location.x - mob.location.x, dz = p.location.z - mob.location.z;
        const distance2 = dx * dx + dz * dz + (p.location.y - mob.location.y) ** 2;
        switch (mob.typeId) {
          // CL02
          case 'horror:clown':
            // A visible high balloon bouquet makes the clown harder to pin down.
            if (distance2 < 25) ready(mob, () => effect(mob, 'speed', 80));
            break;
          // H1-02
          case 'horror:bellkeeper': {
            // A bellkeeper protects another nearby main horror entity, not itself.
            const ally = mobs.find(e => e.id !== mob.id && e.typeId.startsWith('horror:'));
            if (ally && distance2 < 81) ready(mob, () => effect(ally, 'resistance', 100));
            break;
          }
          // H2-02
          case 'horror:reed': {
            const l = mob.location;
            const floor = mob.dimension.getBlock({ x: Math.floor(l.x), y: Math.floor(l.y - 0.1), z: Math.floor(l.z) });
            if (floor && ['minecraft:grass_block', 'minecraft:moss_block', 'minecraft:podzol'].includes(floor.typeId))
              ready(mob, () => effect(mob, 'invisibility', 100));
            break;
          }
          // H3-02
          case 'horror:moth': {
            // Fall slowly only when there is open space directly beneath.
            const l = mob.location;
            const below = mob.dimension.getBlock({ x: Math.floor(l.x), y: Math.floor(l.y - 1.2), z: Math.floor(l.z) });
            if (below?.isAir) ready(mob, () => effect(mob, 'slow_falling', 100));
            break;
          }
          // H4-02
          case 'horror:dredge': {
            const l = mob.location;
            const block = mob.dimension.getBlock({ x: Math.floor(l.x), y: Math.floor(l.y), z: Math.floor(l.z) });
            if (block?.typeId === 'minecraft:water') ready(mob, () => effect(mob, 'regeneration', 100));
            break;
          }
          // H5-02
          case 'horror:seamstress':
            if (distance2 < 36 && p.isSneaking) ready(mob, () => effect(p, 'weakness', 80));
            break;
        }
      }
    } catch (e) { console.warn(`[Horror proximity] ${e}`); }
  }
}, 100);
