import { system, world } from '@minecraft/server';
import { chooseDifferent } from './logic.js';

const state = new Map();
function delay() { return 1600 + Math.floor(Math.random() * 2000); }
/** @param {import('@minecraft/server').Player} p */
function offset(p, distance, side = 0) {
  const v = p.getViewDirection(), h = Math.hypot(v.x, v.z) || 1;
  return { x: p.location.x + v.x / h * distance - v.z / h * side,
    y: p.location.y + 1, z: p.location.z + v.z / h * distance + v.x / h * side };
}
/** @param {import('@minecraft/server').Player} p */
function sound(p, name, at) { p.playSound(name, { location: at, volume: 0.65 }); }
/** @param {import('@minecraft/server').Player} p */
function removeFog(p) { try { p.runCommand('fog @s remove hollow_atmosphere'); } catch {} }
/** @param {import('@minecraft/server').Player} p */
function act(p, type) {
  const at = offset(p, 5, 3);
  switch (type) {
    case 0: // distant uneven steps behind the player
      sound(p, 'horror.steps', offset(p, -7, -3)); return true;
    case 1: // whisper from the side
      sound(p, 'horror.whisper', offset(p, 1, 6)); return true;
    case 2: // motes in the player's vicinity
      p.dimension.spawnParticle('horror:ash_motes', at); return true;
    case 3: { // a harmless temporary silhouette, only in a clear ray and floor
      if (p.getBlockFromViewDirection({ maxDistance: 10, includeLiquidBlocks: true })) return false;
      const eye = p.getHeadLocation(), dir = p.getViewDirection();
      const loc = { x: eye.x + dir.x * 9, y: eye.y + dir.y * 9 - 1.5, z: eye.z + dir.z * 9 };
      loc.y = Math.floor(loc.y);
      const block = pos => p.dimension.getBlock({ x: Math.floor(loc.x), y: loc.y + pos, z: Math.floor(loc.z) });
      const a = block(0), b = block(1), ground = block(-1);
      if (!a?.isAir || !b?.isAir || !ground || ground.isAir) return false;
      const figure = p.dimension.spawnEntity('horror:afterimage', loc);
      system.runTimeout(() => { try { if (figure.isValid) figure.remove(); } catch {} }, 60);
      figure.teleport(loc, { facingLocation: eye });
      return true;
    }
    case 4: // limited fog layer; remove our tag without touching others
      removeFog(p);
      p.runCommand('fog @s push horror:midnight hollow_atmosphere');
      system.runTimeout(() => removeFog(p), 400);
      return true;
    case 5: // delayed movement cue after the visible trail
      p.dimension.spawnParticle('horror:ash_motes', offset(p, 4, -2));
      system.runTimeout(() => { try { if (p.isValid) sound(p, 'horror.rattle', offset(p, -4, 4)); } catch {} }, 30);
      return true;
  }
  return false;
}
world.afterEvents.playerLeave.subscribe(e => state.delete(e.playerId));
system.runInterval(() => {
  for (const p of world.getAllPlayers()) {
    try {
      let s = state.get(p.id);
      if (!s) { removeFog(p); s = { next: system.currentTick + delay(), last: -1 }; state.set(p.id, s); }
      if (p.getDynamicProperty('horror:atmosphere_off') || system.currentTick < s.next) continue;
      const choice = chooseDifferent(6, s.last);
      if (act(p, choice)) { s.last = choice; s.next = system.currentTick + delay(); }
      else s.next = system.currentTick + 300 + Math.floor(Math.random() * 300);
    } catch (e) { console.warn(`[Horror atmosphere] ${e}`); const s = state.get(p.id); if (s) s.next = system.currentTick + 600; }
  }
}, 100);
