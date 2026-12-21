import { world } from '@minecraft/server';
import { ready } from './abilities.js';

// Exact IDs keep these reactions separate from the older broad block rules.
// Break and place events are post-action: nothing is cancelled or restored.
const reactions = {
  break: {
    'minecraft:crafting_table': {type:'clown', effect:'blindness', ticks:60}, // CL16
    'minecraft:stone': {type:'bellkeeper', effect:'mining_fatigue', ticks:100}, // H1-15
    'minecraft:oak_log': {type:'reed', effect:'slowness', ticks:80}, // H2-14
    'minecraft:bookshelf': {type:'moth', effect:'darkness', ticks:80}, // H3-13
    'minecraft:gravel': {type:'dredge', effect:'hunger', ticks:100}, // H4-13
    'minecraft:barrel': {type:'seamstress', effect:'weakness', ticks:80}, // H5-13
  },
  place: {
    'minecraft:cobweb': {type:'clown', effect:'speed', ticks:80, target:'mob'}, // CL17
    'minecraft:iron_block': {type:'bellkeeper', effect:'resistance', ticks:80, target:'mob'}, // H1-16
    'minecraft:hay_block': {type:'reed', effect:'regeneration', ticks:80, target:'mob'}, // H2-15
    'minecraft:lantern': {type:'moth', effect:'slow_falling', ticks:100, target:'mob'}, // H3-14
    'minecraft:sand': {type:'dredge', effect:'slowness', ticks:80}, // H4-14
    'minecraft:barrel': {type:'seamstress', effect:'mining_fatigue', ticks:80}, // H5-14
  },
};
/** @param {import('@minecraft/server').Player} player @param {string} blockId @param {'break'|'place'} kind */
function react(player, blockId, kind) {
  const rule = reactions[kind][blockId];
  if (!rule) return;
  try {
    const mob=player.dimension.getEntities({type:`horror:${rule.type}`,location:player.location,maxDistance:8,closest:1})[0];
    if (!mob) return;
    ready(mob,()=>{(rule.target==='mob'?mob:player).addEffect(rule.effect,rule.ticks,{showParticles:false});return true;});
  } catch (e) { console.warn(`[Horror block reaction] ${e}`); }
}
world.afterEvents.playerBreakBlock.subscribe(e=>react(e.player,e.brokenBlockPermutation.type.id,'break'));
world.afterEvents.playerPlaceBlock.subscribe(e=>react(e.player,e.block.typeId,'place'));
