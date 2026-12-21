#!/usr/bin/env python3
"""Static checks and deterministic Bedrock import archives, not engine validation."""
import json, zipfile, re, struct
from pathlib import Path
R=Path(__file__).resolve().parent.parent
BP=R/'packs/HollowMidnight_BP'; RP=R/'packs/HollowMidnight_RP'
errors=[]
def check(ok,msg):
 if not ok: errors.append(msg)
def load(p): return json.loads(p.read_text(encoding='utf8'))
for p in (BP,RP):
 for f in p.rglob('*.json'):
  try:load(f)
  except Exception as e: errors.append(f'{f.relative_to(R)}: {e}')
for pack in (BP,RP):
 icon=pack/'pack_icon.png'
 check(icon.is_file() and icon.read_bytes()[:8]==b'\x89PNG\r\n\x1a\n',f'missing or invalid pack icon: {pack.name}')
b=load(BP/'manifest.json');r=load(RP/'manifest.json')
ids=[b['header']['uuid'],r['header']['uuid']]+[m['uuid'] for d in (b,r) for m in d['modules']]
check(len(ids)==len(set(ids)),'duplicate UUID'); check(any(x.get('uuid')==r['header']['uuid'] for x in b['dependencies']),'missing RP dependency')
geo={}
for f in (RP/'models/entity').glob('*.json'):
 for g in load(f)['minecraft:geometry']:geo[g['description']['identifier']]=g
anims={}
for f in (RP/'animations').glob('*.json'):anims.update(load(f)['animations'])
for f in (RP/'entity').glob('*.json'):
 desc=load(f)['minecraft:client_entity']['description']; name=desc['identifier'].split(':')[1]
 check((BP/'entities'/f'{name}.json').exists(),f'missing behavior {name}')
 for g in desc['geometry'].values():check(g in geo,f'missing geometry {g}')
 for t in desc['textures'].values():check((RP/f'{t}.png').exists(),f'missing texture {t}')
 for a in desc.get('animations',{}).values():check(a in anims,f'missing animation {a}')
 check(desc['render_controllers']==['controller.render.default'],f'unknown render controller in {name}')
for e in ['clown','bellkeeper','reed','moth','dredge','seamstress']:
 check((RP/'textures/ui'/f'{e}.png').exists(),f'missing portrait {e}')
for name,definition in load(RP/'sounds/sound_definitions.json')['sound_definitions'].items():
 for sound in definition['sounds']:check((RP/(sound['name']+'.ogg')).exists(),f'missing sound {name}')
# Validate local script imports, literal custom sound IDs and particle resources.
script_files=list((BP/'scripts').glob('*.js'))
scripts='\n'.join(f.read_text(encoding='utf8') for f in script_files)
for f in script_files:
 text=f.read_text(encoding='utf8')
 for module in re.findall(r"(?:from\s+|import\s+)[\"\'](\./[^\"\']+)[\"\']", text):
  check((f.parent/module).is_file(),f'missing script import {module} in {f.name}')
# Ensure every module carrying ability markers is reachable from the manifest entry.
entry=next((m.get('entry') for m in b['modules'] if m.get('type')=='script'), None)
reachable=set()
def visit(path):
 path=path.resolve()
 if path in reachable or not path.is_file(): return
 reachable.add(path)
 for module in re.findall(r"(?:from\s+|import\s+)[\"\'](\./[^\"\']+)[\"\']",path.read_text(encoding='utf8')): visit(path.parent/module)
if entry: visit(BP/entry)
else: check(False,'missing script entry')
for name in ['abilities.js','advanced_abilities.js','encounters.js','world_abilities.js','block_reactions.js']:
 check((BP/'scripts'/name).resolve() in reachable,f'ability module not reachable: {name}')
sound_ids=load(RP/'sounds/sound_definitions.json')['sound_definitions']
for sound in re.findall(r"['\"](horror\.(?:steps|whisper|rattle))['\"]", scripts):check(sound in sound_ids,f'missing scripted sound {sound}')
particles={}
for file in (RP/'particles').glob('*.json'):
 particle=load(file)['particle_effect'];particles[particle['description']['identifier']]=particle
 tex=particle['description']['basic_render_parameters']['texture']
 check((RP/(tex+'.png')).is_file(),f'missing particle texture {tex}')
for name in re.findall(r"spawnParticle\(['\"](horror:[^'\"]+)",scripts):check(name in particles,f'missing particle {name}')
for file in (BP/'entities').glob('*.json'):
 expected='horror:'+file.stem
 check(load(file)['minecraft:entity']['description']['identifier']==expected,f'behavior identifier mismatch {file}')
# Inventory the documented ability IDs against their implementation markers.
doc=(R/'docs/abilities.md').read_text(encoding='utf8')
ability_re=r'(?<![A-Za-z0-9-])(?:CL\d{2}|H[1-5]-\d{2})(?![0-9])'
doc_ids=re.findall(r'^\|\s*((?:CL\d{2}|H[1-5]-\d{2}))\s*\|',doc,re.MULTILINE)
code_ids=set(re.findall(ability_re,(BP/'scripts/abilities.js').read_text()+'\n'+(BP/'scripts/advanced_abilities.js').read_text()+'\n'+(BP/'scripts/encounters.js').read_text()+'\n'+(BP/'scripts/world_abilities.js').read_text()+'\n'+(BP/'scripts/block_reactions.js').read_text()))
check(len(doc_ids)==90 and len(set(doc_ids))==90,'expected 90 unique documented ability IDs')
check(set(doc_ids)==code_ids,f'ability ID mismatch: doc-only={set(doc_ids)-code_ids}, code-only={code_ids-set(doc_ids)}')
check((BP/'entities/bell_echo.json').is_file(),'missing bell echo behavior')
check((BP/'entities/clown_decoy.json').is_file(),'missing clown decoy behavior')
for png in RP.rglob('*.png'):
 check(png.read_bytes()[:8]==b'\x89PNG\r\n\x1a\n',f'invalid PNG {png}')
for ogg in RP.rglob('*.ogg'):
 check(ogg.read_bytes()[:4]==b'OggS',f'invalid OGG {ogg}')
if errors: raise SystemExit('\n'.join(errors))
def add(z,p,name):
 info=zipfile.ZipInfo(name, (2020,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o644<<16;z.writestr(info,p.read_bytes())
for folder,name in [(BP,'HollowMidnight_BP.mcpack'),(RP,'HollowMidnight_RP.mcpack')]:
 with zipfile.ZipFile(R/name,'w') as z:
  for f in sorted(folder.rglob('*')):
   if f.is_file():add(z,f,f.relative_to(folder).as_posix())
with zipfile.ZipFile(R/'HollowMidnight.mcaddon','w') as z:
 for name in ['HollowMidnight_BP.mcpack','HollowMidnight_RP.mcpack']:add(z,R/name,name)
for name in ['HollowMidnight_BP.mcpack','HollowMidnight_RP.mcpack','HollowMidnight.mcaddon']:
 with zipfile.ZipFile(R/name) as z:check(z.testzip() is None, f'bad zip {name}')
if errors:raise SystemExit('\n'.join(errors))
print('OK: JSON, UUIDs, client-to-behavior/geometry/animation/texture references, portraits, sounds, particles, script imports, 90 ability IDs, image headers, archive CRCs')
print('Not checked: Bedrock schema, API/runtime behavior, rendered UVs and in-game compatibility')
