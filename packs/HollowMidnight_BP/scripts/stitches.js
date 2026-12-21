// Reversible, bounded record of seamstress swaps. Never writes ItemStacks;
// restoration is a single container swap only if both current stacks still
// match stackable snapshots and their amounts. Unknown or modified items are
// left alone rather than risking duplication or overwriting player changes.
import { system, world } from '@minecraft/server';
const records = new Map();
/** @param {import('@minecraft/server').Player} player */
export function recordSwap(player, owner, slot, other, first, second) {
  try {
    if (!first?.isStackableWith || !second?.isStackableWith || !first.clone || !second.clone) return;
    records.set(player.id, { owner, slot, other, first:first.clone(), second:second.clone(), end:system.currentTick+600 });
  } catch (e) { console.warn(`[Horror stitches] ${e}`); }
}
/** @param {import('@minecraft/server').Player} player */
export function restoreSwap(player, owner) {
  const r = records.get(player.id);
  if (!r || r.owner !== owner || system.currentTick >= r.end) { if (r && system.currentTick >= r.end) records.delete(player.id); return false; }
  try {
    const inv=player.getComponent('minecraft:inventory')?.container;
    const a=inv?.getItem(r.slot), b=inv?.getItem(r.other);
    // After the original swap, "second" should be in slot and "first" in other.
    if (!a || !b || a.amount!==r.second.amount || b.amount!==r.first.amount || !a.isStackableWith(r.second) || !b.isStackableWith(r.first)) return false;
    inv.swapItems(r.slot,r.other,inv);
    records.delete(player.id); return true;
  } catch (e) { console.warn(`[Horror stitches restore] ${e}`); return false; }
}
world.afterEvents.playerLeave.subscribe(e => records.delete(e.playerId));
system.runInterval(()=>{ for(const [id,r] of records) if(system.currentTick >= r.end) records.delete(id); },200);
