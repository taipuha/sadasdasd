import { system, world, ItemStack } from '@minecraft/server';
import { ActionFormData } from '@minecraft/server-ui';
import './abilities.js';
import './advanced_abilities.js';
import './encounters.js';
import './world_abilities.js';
import './block_reactions.js';
import './atmosphere.js';
import { chooseDifferent } from './logic.js';

const entries = [
  ['clown', 'Клоун Узел', 'Сшитая улыбка, три шарика и опасный двойник-приманка.'],
  ['bellkeeper', 'Звонарь', 'Горбатый страж несёт колокол и может вызвать маленький отголосок.'],
  ['reed', 'Камышник', 'Высокий охотник с ветвистыми рогами; его безвредный силуэт виден вдали.'],
  ['moth', 'Пепельная моль', 'Четыре широких крыла и неподвижная маска.'],
  ['dredge', 'Ильник', 'Низкий широкий силуэт с выступающими рёбрами.'],
  ['seamstress', 'Швея', 'Длинные руки и корона из игл.']
];
const colors = ['red', 'blue', 'yellow', 'green', 'white', 'violet'];
const nextScare = new Map();
const online = new Set();

// Gives only after addItem reports that the whole stack fit. A full inventory
// leaves the persistent property unset, so the next periodic pass retries.
/** @param {import('@minecraft/server').Player} p */
function giveGuide(p) {
  if (p.getDynamicProperty('horror:guide_given')) return;
  const inventory = p.getComponent('minecraft:inventory')?.container;
  if (!inventory || inventory.emptySlotsCount < 1) return;
  const leftover = inventory.addItem(new ItemStack('horror:field_guide', 1));
  if (!leftover) p.setDynamicProperty('horror:guide_given', true);
}
/** @param {import('@minecraft/server').Player} p */
function scare(p, testing = false) {
  if (p.getDynamicProperty('horror:scares_off') && !testing) return false;
  if (!testing && (nextScare.get(p.id) ?? 0) > system.currentTick) return false;
  try {
    const eye = p.getHeadLocation(), dir = p.getViewDirection();
    // Reject a nearby obstruction rather than placing the face beyond it.
    if (p.getBlockFromViewDirection({ maxDistance: 2.8, includeLiquidBlocks: true })) return false;
    const at = { x: eye.x + dir.x * 2.1, y: eye.y + dir.y * 2.1 - 0.18, z: eye.z + dir.z * 2.1 };
    // Conservative cube around the face, not merely the centre block.
    for (const x of [-0.45, 0, 0.45]) for (const y of [-0.45, 0, 0.45]) for (const z of [-0.45, 0, 0.45]) {
      const block = p.dimension.getBlock({ x: Math.floor(at.x + x), y: Math.floor(at.y + y), z: Math.floor(at.z + z) });
      if (!block || !block.isAir) return false;
    }
    const last = p.getDynamicProperty('horror:last_color');
    const index = chooseDifferent(colors.length, last);
    const entity = p.dimension.spawnEntity(`horror:scare_${colors[index]}`, at);
    // Schedule cleanup immediately even if teleport or sound subsequently fails.
    system.runTimeout(() => { try { if (entity.isValid) entity.remove(); } catch {} }, 12);
    entity.teleport(at, { facingLocation: eye });
    p.setDynamicProperty('horror:last_color', index);
    const quiet = !!p.getDynamicProperty('horror:quiet');
    p.playSound(`horror.sting${index % 3}`, { volume: quiet ? 0.2 : 1.0 });
    nextScare.set(p.id, system.currentTick + 2400 + Math.floor(Math.random() * 2400));
    return true;
  } catch (e) {
    console.warn(`[Horror] scare failed: ${e}`);
    return false;
  }
}
/** @param {import('@minecraft/server').Player} p */
async function guide(p) {
  try {
    const form = new ActionFormData().title('Полевой справочник').body('Полночь под холстом. Выберите запись.');
    for (const [id, name] of entries) form.button(name, `textures/ui/${id}.png`);
    form.button('Настройки и проверка');
    const r = await form.show(p);
    if (r.canceled) return;
    if (r.selection === entries.length) return settings(p);
    const e = entries[r.selection];
    if (!e) return;
    const page = await new ActionFormData().title(e[1]).body(e[2]).button('Назад', `textures/ui/${e[0]}.png`).show(p);
    if (!page.canceled) return guide(p);
  } catch (e) { console.warn(`[Horror] guide: ${e}`); }
}
/** @param {import('@minecraft/server').Player} p */
async function settings(p) {
  try {
    const disabled = !!p.getDynamicProperty('horror:scares_off');
    const quiet = !!p.getDynamicProperty('horror:quiet');
    const atmosphereOff = !!p.getDynamicProperty('horror:atmosphere_off');
    const r = await new ActionFormData().title('Настройки скримера')
      .body('Тест запускается даже при выключенных автоматических скримерах. Освободите место перед собой.')
      .button(disabled ? 'Включить скримеры' : 'Отключить скримеры')
      .button(quiet ? 'Обычная громкость' : 'Тихий режим')
      .button('Тест скримера')
      .button(atmosphereOff ? 'Включить атмосферные события' : 'Отключить атмосферные события')
      .button('Назад').show(p);
    if (r.canceled) return;
    if (r.selection === 0) { p.setDynamicProperty('horror:scares_off', !disabled); return settings(p); }
    if (r.selection === 1) { p.setDynamicProperty('horror:quiet', !quiet); return settings(p); }
    if (r.selection === 2) system.runTimeout(() => { if (!scare(p, true)) p.sendMessage('§cСкример не создан: посмотрите в свободное пространство и повторите.'); }, 10);
    if (r.selection === 3) {
      p.setDynamicProperty('horror:atmosphere_off', !atmosphereOff);
      if (!atmosphereOff) { try { p.runCommand('fog @s remove hollow_atmosphere'); } catch {} }
      return settings(p);
    }
    if (r.selection === 4) return guide(p);
  } catch (e) { console.warn(`[Horror] settings: ${e}`); }
}
system.beforeEvents.startup.subscribe(event => {
  event.itemComponentRegistry.registerCustomComponent('horror:open_guide', { onUse: e => { system.run(() => guide(e.source)); } });
});
world.afterEvents.playerLeave.subscribe(e => { online.delete(e.playerId); nextScare.delete(e.playerId); });
system.runInterval(() => {
  for (const p of world.getAllPlayers()) {
    try {
      giveGuide(p);
      if (!online.has(p.id)) {
        online.add(p.id);
        nextScare.set(p.id, system.currentTick + 1200 + Math.floor(Math.random() * 2400));
      }
      if ((nextScare.get(p.id) ?? Infinity) <= system.currentTick && !p.getDynamicProperty('horror:scares_off')) {
        if (!scare(p)) nextScare.set(p.id, system.currentTick + 400 + Math.floor(Math.random() * 400));
      }
    } catch (e) { console.warn(`[Horror] player tick: ${e}`); }
  }
}, 100);
