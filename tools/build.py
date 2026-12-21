#!/usr/bin/env python3
"""Generate the Hollow Midnight prototype packs and import archives."""
import json, math, random, uuid, zipfile
from pathlib import Path
from PIL import Image, ImageDraw
import numpy as np, soundfile as sf
ROOT=Path(__file__).resolve().parent.parent
BP=ROOT/'packs/HollowMidnight_BP'; RP=ROOT/'packs/HollowMidnight_RP'
def save(root,path,obj):
 p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def ident(s): return str(uuid.uuid5(uuid.NAMESPACE_URL,'hollow-midnight/'+s))
ver=[1,0,8]
bp_id=ident('bp');rp_id=ident('rp')
save(BP,'manifest.json',{'format_version':2,'header':{'name':f'Hollow Midnight Behavior v{".".join(map(str,ver))}','description':'Экспериментальный прототип хоррора','uuid':bp_id,'version':ver,'min_engine_version':[1,26,70]},'modules':[{'type':'data','uuid':ident('bpdata'),'version':ver},{'type':'script','language':'javascript','entry':'scripts/main.js','uuid':ident('script'),'version':ver}],'dependencies':[{'uuid':rp_id,'version':ver},{'module_name':'@minecraft/server','version':'2.0.0'},{'module_name':'@minecraft/server-ui','version':'2.0.0'}]})
save(RP,'manifest.json',{'format_version':2,'header':{'name':f'Hollow Midnight Resources v{".".join(map(str,ver))}','description':'Экспериментальный прототип хоррора','uuid':rp_id,'version':ver,'min_engine_version':[1,26,70]},'modules':[{'type':'resources','uuid':ident('resources'),'version':ver}]})
# Use the same original square icon for both packs; keep the source in assets/.
icon=Image.open(ROOT/'assets/hollow_midnight_icon.png').convert('RGB').resize((256,256),Image.Resampling.LANCZOS)
for pack in (BP,RP): icon.save(pack/'pack_icon.png')
chars=[('clown','Клоун Узел','Улыбка сшита нитками; над ним качаются три шарика.',(165,40,55)),('bellkeeper','Звонарь','Сгорбленный страж носит колокол на спине.',(135,102,55)),('reed','Камышник','Высокий тонкий охотник с ветвистыми рогами.',(72,105,69)),('moth','Пепельная моль','Существо с четырьмя огромными крыльями и маской.',(118,113,145)),('dredge','Ильник','Низкое широкое тело с торчащими рёбрами.',(62,98,97)),('seamstress','Швея','Длиннорукая фигура с короной игл.',(164,156,140))]
def cube(o,s,uv=[0,0]):return {'origin':o,'size':s,'uv':uv}
def bone(n,p,c,parent=None):
 b={'name':n,'pivot':p,'cubes':c}
 if parent:b['parent']=parent
 return b
for idx,(name,title,desc,col) in enumerate(chars):
 bones=[bone('body',[0,12,0],[cube([-4,12,-2],[8,10,4])]),bone('head',[0,22,0],[cube([-4,22,-4],[8,8,8],[0,16])],'body'),bone('arm_l',[4,21,0],[cube([4,11,-2],[3,10,4])],'body'),bone('arm_r',[-4,21,0],[cube([-7,11,-2],[3,10,4])],'body'),bone('leg_l',[2,12,0],[cube([1,0,-2],[3,12,4])]),bone('leg_r',[-2,12,0],[cube([-4,0,-2],[3,12,4])])]
 if name=='clown':
  bones[1]['cubes'] += [cube([-2,30,-2],[4,3,4])]
  bones += [bone('balloons',[5,20,0],[cube([7,19,0],[1,17,1]),cube([3,34,-3],[9,9,8]),cube([-11,17,2],[1,19,1]),cube([-15,34,-2],[9,9,8]),cube([0,29,3],[1,10,1]),cube([-4,38,0],[9,9,8])],'body')]
 elif name=='bellkeeper':bones[0]['cubes'] += [cube([-5,17,3],[10,11,7]),cube([-3,14,5],[6,3,4])]
 elif name=='reed':bones[1]['cubes'] += [cube([-8,29,-1],[2,9,2]),cube([6,29,-1],[2,9,2]),cube([-11,34,-1],[5,2,2]),cube([6,35,-1],[5,2,2])];bones[2]['cubes'][0]['size'][1]=16;bones[3]['cubes'][0]['size'][1]=16
 elif name=='moth':bones[0]['cubes'] += [cube([-16,15,2],[12,13,2]),cube([4,15,2],[12,13,2]),cube([-13,8,2],[9,7,2]),cube([4,8,2],[9,7,2])]
 elif name=='dredge':bones[0]['cubes'] += [cube([-9,12,-3],[18,6,8]),cube([-8,18,0],[2,6,2]),cube([-3,18,0],[2,8,2]),cube([3,18,0],[2,6,2])]
 else:bones[1]['cubes'] += [cube([-4,30,0],[1,9,1]),cube([0,30,0],[1,12,1]),cube([3,30,0],[1,9,1])];bones[2]['cubes'][0]['size'][1]=17;bones[3]['cubes'][0]['size'][1]=17
 # Extra silhouettes: torn jaws, spines, claws and ribs, modelled as actual cubes.
 bones[1]['cubes'] += [cube([-4,21,-5],[3,2,2]),cube([1,20,-5],[3,3,2]),cube([-3,19,-5],[1,2,1]),cube([2,18,-5],[1,3,1])]
 if name=='clown':
  bones[0]['cubes'] += [cube([-5,14,-4],[2,7,2]),cube([3,13,-4],[2,8,2])]
  bones[2]['cubes'] += [cube([5,8,-3],[1,4,2]),cube([7,7,-3],[1,5,2])]
 elif name=='bellkeeper':
  bones[0]['cubes'] += [cube([-6,25,1],[2,5,4]),cube([4,24,1],[2,6,4]),cube([-4,12,-4],[1,8,2]),cube([3,12,-4],[1,8,2])]
 elif name=='reed':
  bones[0]['cubes'] += [cube([-5,16,-3],[1,11,1]),cube([4,15,-3],[1,12,1]),cube([-2,19,-4],[1,5,2])]
  bones[2]['cubes'] += [cube([5,6,-2],[1,5,1]),cube([7,7,-2],[1,4,1])]
  bones[3]['cubes'] += [cube([-8,6,-2],[1,5,1]),cube([-6,7,-2],[1,4,1])]
 elif name=='moth':
  bones[0]['cubes'] += [cube([-18,23,2],[5,7,2]),cube([13,23,2],[5,7,2]),cube([-15,6,2],[4,5,2]),cube([11,6,2],[4,5,2])]
  bones[1]['cubes'] += [cube([-4,29,0],[1,7,1]),cube([3,29,0],[1,7,1])]
 elif name=='dredge':
  bones[0]['cubes'] += [cube([-8,18,-4],[2,5,2]),cube([-4,18,-4],[2,7,2]),cube([1,18,-4],[2,6,2]),cube([5,18,-4],[2,4,2])]
  bones[2]['cubes'] += [cube([7,8,-3],[3,3,2])];bones[3]['cubes'] += [cube([-10,8,-3],[3,3,2])]
 else:
  bones[0]['cubes'] += [cube([-3,15,-4],[1,6,2]),cube([2,15,-4],[1,6,2])]
  bones[2]['cubes'] += [cube([5,5,-2],[1,7,1]),cube([7,6,-2],[1,6,1])]
  bones[3]['cubes'] += [cube([-8,5,-2],[1,7,1]),cube([-6,6,-2],[1,6,1])]
 save(RP,f'models/entity/{name}.geo.json',{'format_version':'1.12.0','minecraft:geometry':[{'description':{'identifier':f'geometry.horror.{name}','texture_width':64,'texture_height':64,'visible_bounds_width':4,'visible_bounds_height':4,'visible_bounds_offset':[0,1.5,0]},'bones':bones}]})
 # Dark, mottled skin with asymmetric eyes; details use the cube head's actual UV faces.
 rng=random.Random(350+idx); base=tuple(max(8,int(c*.48)) for c in col)
 im=Image.new('RGBA',(64,64));pix=im.load()
 for yy in range(64):
  for xx in range(64):
   n=rng.randint(-16,16); pix[xx,yy]=tuple(max(0,min(255,c+n)) for c in base)+(255,)
 d=ImageDraw.Draw(im)
 for x in (8,24):
  d.rectangle((x,24,x+7,31),fill=(62,57,52,255))
  d.rectangle((x+1,25,x+2,27),fill=(8,7,9,255));d.rectangle((x+5,25,x+6,27),fill=(8,7,9,255))
  d.point((x+2,26),fill=(183,40,38,255));d.point((x+5,25),fill=(153,39,35,255))
  d.line((x+1,29,x+6,30),fill=(10,7,8,255),width=2)
  for k in (2,4,6):d.point((x+k,29),fill=(174,159,133,255))
  d.point((x+3,24),fill=(22,16,17,255))
 p=RP/f'textures/entity/{name}.png';p.parent.mkdir(parents=True,exist_ok=True);im.save(p)
 # Original illustrative icon inspired by the cube geometry; not the entity texture.
 im=Image.new('RGBA',(128,128),(18,18,25,255));d=ImageDraw.Draw(im);d.rectangle((48,64,80,112),fill=col);d.rectangle((43,24,85,65),fill=tuple(min(255,x+35) for x in col));d.rectangle((49,37,57,44),fill='white');d.rectangle((71,37,79,44),fill='white');d.rectangle((52,39,55,44),fill='black');d.rectangle((74,39,77,44),fill='black');d.line((53,55,75,55),fill='black',width=3)
 if name=='clown':
  for x,y,c in [(22,14,'#ca303d'),(101,20,'#4594bd'),(65,7,'#d5ae30')]:d.line((64,91,x,y+14),fill='#aaaaaa',width=1);d.ellipse((x-10,y-12,x+10,y+12),fill=c)
 elif name=='moth': d.polygon([(48,65),(8,39),(15,99),(48,87)],fill=col);d.polygon([(80,65),(120,39),(113,99),(80,87)],fill=col)
 elif name=='reed':d.line([(45,30),(33,8),(25,4)],fill=col,width=5);d.line([(83,30),(95,8),(103,4)],fill=col,width=5)
 elif name=='bellkeeper':d.rectangle((22,60,45,99),fill='#b49a62')
 elif name=='dredge':d.rectangle((25,75,103,108),fill=col)
 else:
  for x in [48,63,79]:d.line((x,26,x,4),fill=col,width=3)
 # Linked helpers are represented on their master's page, not as main characters.
 if name=='clown':
  d.rectangle((96,86,110,111),fill=col); d.rectangle((94,74,112,87),fill='#e4c5b7'); d.point((99,80),fill='black'); d.point((107,80),fill='black')
 if name=='bellkeeper':
  d.rectangle((96,87,110,110),fill=col); d.rectangle((94,76,112,88),fill='#b8a078'); d.point((99,81),fill='white'); d.point((107,81),fill='white')
 if name=='reed':
  d.rectangle((96,88,109,112),fill='#24252d'); d.rectangle((94,77,111,89),fill='#24252d'); d.line((96,78,90,66),fill='#24252d',width=3); d.line((109,78,115,66),fill='#24252d',width=3)
 p=RP/f'textures/ui/{name}.png';p.parent.mkdir(parents=True,exist_ok=True);im.save(p)
 components={'minecraft:type_family':{'family':['monster','horror','mob']},'minecraft:health':{'value':20+idx*3,'max':20+idx*3},'minecraft:collision_box':{'width':0.8,'height':2},'minecraft:movement':{'value':0.23},'minecraft:movement.basic':{},'minecraft:navigation.walk':{'can_path_over_water':True,'avoid_water':True},'minecraft:physics':{},'minecraft:jump.static':{},'minecraft:attack':{'damage':3},'minecraft:behavior.float':{'priority':0},'minecraft:behavior.nearest_attackable_target':{'priority':1,'must_see':True,'reselect_targets':True,'within_radius':16,'entity_types':[{'filters':{'test':'is_family','subject':'other','value':'player'},'max_dist':16}]},'minecraft:behavior.melee_attack':{'priority':2,'track_target':True,'speed_multiplier':1.0},'minecraft:behavior.random_stroll':{'priority':3,'speed_multiplier':0.7},'minecraft:behavior.look_at_player':{'priority':4,'look_distance':8},'minecraft:behavior.random_look_around':{'priority':5},'minecraft:despawn':{'despawn_from_distance':{}}}
 if name == 'reed': components['minecraft:is_hidden_when_invisible'] = {}
 save(BP,f'entities/{name}.json',{'format_version':'1.20.80','minecraft:entity':{'description':{'identifier':f'horror:{name}','is_spawnable':True,'is_summonable':True,'is_experimental':False},'components':components}})
 client={'identifier':f'horror:{name}','materials':{'default':'entity_alphatest'},'textures':{'default':f'textures/entity/{name}'},'geometry':{'default':f'geometry.horror.{name}'},'animations':{'idle':'animation.horror.idle','walk':'animation.horror.walk'},'scripts':{'animate':['idle',{'walk':'query.modified_move_speed'}]},'render_controllers':['controller.render.default'],'spawn_egg':{'base_color':'#%02x%02x%02x'%col,'overlay_color':'#ded6c6'}}
 save(RP,f'entity/{name}.entity.json',{'format_version':'1.10.0','minecraft:client_entity':{'description':client}})
# Bedrock spawn egg and entity names for both common interface languages.
text_dir=RP/'texts';text_dir.mkdir(parents=True,exist_ok=True)
save(RP,'texts/languages.json',['en_US','ru_RU'])
for locale in ['en_US','ru_RU']:
 lines=[]
 for name,title,desc,col in chars:
  label=title if locale=='ru_RU' else {'clown':'The Knotted Clown','bellkeeper':'Bellkeeper','reed':'Reed Stalker','moth':'Ash Moth','dredge':'Dredge','seamstress':'Seamstress'}[name]
  lines += [f'entity.horror:{name}.name={label}',f'item.spawn_egg.entity.horror:{name}.name={label}']
 (text_dir/f'{locale}.lang').write_text('\n'.join(lines)+'\n',encoding='utf8')
save(RP,'animations/mobs.animation.json',{'format_version':'1.8.0','animations':{'animation.horror.idle':{'loop':True,'bones':{'head':{'rotation':[0,0,'math.sin(query.anim_time * 60) * 3']},'balloons':{'rotation':[0,0,'math.sin(query.anim_time * 90) * 5']}}},'animation.horror.walk':{'loop':True,'bones':{'leg_l':{'rotation':['math.cos(query.modified_distance_moved * 38.17) * 35',0,0]},'leg_r':{'rotation':['math.cos(query.modified_distance_moved * 38.17) * -35',0,0]},'arm_l':{'rotation':['math.cos(query.modified_distance_moved * 38.17) * -25',0,0]},'arm_r':{'rotation':['math.cos(query.modified_distance_moved * 38.17) * 25',0,0]}}}}})
# Six technical variants of a single face, not main characters.
colors=[('red',(189,34,45)),('blue',(40,87,201)),('yellow',(216,180,30)),('green',(45,155,66)),('white',(217,216,203)),('violet',(84,35,112))]
save(RP,'models/entity/scare.geo.json',{'format_version':'1.12.0','minecraft:geometry':[{'description':{'identifier':'geometry.horror.scare','texture_width':64,'texture_height':64,'visible_bounds_width':3,'visible_bounds_height':3,'visible_bounds_offset':[0,0.5,0]},'bones':[bone('face',[0,4,0],[cube([-6,0,-3],[12,10,6],[0,0]),cube([-7,6,-3],[2,4,6],[0,0]),cube([5,6,-3],[2,4,6],[0,0])]),bone('jaw',[0,2,0],[cube([-6,-3,-3],[12,3,6],[0,0])],'face')]}]})
animations={}
for i in range(3):
 animations[f'animation.horror.scare{i}']={'animation_length':0.6,'bones':{'face':{'rotation':{'0.0':[0,0,[-20,20,0][i]],'0.12':[[-25,15,0][i],0,[12,-12,0][i]],'0.6':[0,0,0]},'position':{'0.0':[0,0,3],'0.12':[0,0,-2],'0.6':[0,0,0]}},'jaw':{'rotation':{'0.0':[0,0,0],'0.12':[[-40,-65,-90][i],0,0],'0.6':[0,0,0]}}}}
save(RP,'animations/scare.animation.json',{'format_version':'1.8.0','animations':animations})
for i,(color,rgb) in enumerate(colors):
 name='scare_'+color
 if name == 'reed': components['minecraft:is_hidden_when_invisible'] = {}
 save(BP,f'entities/{name}.json',{'format_version':'1.20.80','minecraft:entity':{'description':{'identifier':f'horror:{name}','is_spawnable':False,'is_summonable':True},'components':{'minecraft:type_family':{'family':['horror_scare']},'minecraft:collision_box':{'width':0.8,'height':1.0},'minecraft:physics':{'has_gravity':False,'has_collision':False},'minecraft:health':{'value':1,'max':1}}}})
 save(RP,f'entity/{name}.entity.json',{'format_version':'1.10.0','minecraft:client_entity':{'description':{'identifier':f'horror:{name}','materials':{'default':'entity_alphatest'},'textures':{'default':f'textures/entity/{name}'},'geometry':{'default':'geometry.horror.scare'},'animations':{'appear':f'animation.horror.scare{i%3}'},'scripts':{'animate':['appear']},'render_controllers':['controller.render.default']}}})
 im=Image.new('RGBA',(64,64),rgb+(255,));d=ImageDraw.Draw(im);d.rectangle((6,6,29,9),fill='white');d.rectangle((9,6,12,9),fill='black');d.rectangle((20,6,23,9),fill='black');d.rectangle((10,11,25,13),fill='black');p=RP/f'textures/entity/{name}.png';im.save(p)
# Original procedurally synthesized sounds; noise bursts with three distinct envelopes.
sounds={}
for i in range(3):
 sr=24000;t=np.arange(int(sr*.55))/sr;rng=np.random.default_rng(41+i);noise=rng.uniform(-1,1,len(t));sig=(0.43*noise+0.3*np.sin(2*np.pi*(390+i*230)*t+45*t*t))*np.exp(-t*(7+i*2));sig[:100]*=np.linspace(0,1,100)
 p=RP/f'sounds/horror/sting{i}.ogg';p.parent.mkdir(parents=True,exist_ok=True);sf.write(str(p),sig,sr,format='OGG',subtype='VORBIS');sounds[f'horror.sting{i}']={'category':'hostile','sounds':[{'name':f'sounds/horror/sting{i}','stream':False}]}
save(RP,'sounds/sound_definitions.json',{'format_version':'1.14.0','sound_definitions':sounds})
save(BP,'items/field_guide.json',{'format_version':'1.21.90','minecraft:item':{'description':{'identifier':'horror:field_guide','menu_category':{'category':'items'}},'components':{'minecraft:icon':'horror_guide','minecraft:display_name':{'value':'Полевой справочник'},'minecraft:max_stack_size':1,'horror:open_guide':{}}}})
im=Image.new('RGBA',(16,16),(0,0,0,0));d=ImageDraw.Draw(im);d.rectangle((2,1,13,14),fill='#4b1821',outline='#c7b888');d.line((5,2,5,13),fill='#e5d9af');d.rectangle((7,5,11,9),fill='#b0a48e');p=RP/'textures/items/guide.png';p.parent.mkdir(parents=True,exist_ok=True);im.save(p)
save(RP,'textures/item_texture.json',{'resource_pack_name':'horror','texture_name':'atlas.items','texture_data':{'horror_guide':{'textures':'textures/items/guide'}}})
save(RP,'fogs/midnight.json',{'format_version':'1.16.100','minecraft:fog_settings':{'description':{'identifier':'horror:midnight'},'distance':{'air':{'fog_start':12,'fog_end':60,'fog_color':'#343443','render_distance_type':'fixed'}}}})
print('Generated definitions, geometry, textures, sound and fog.')
# An auxiliary, non-hostile afterimage of the reed monster. Its timer provides
# cleanup even if the scheduled script callback is interrupted by a reload.
save(BP,'entities/afterimage.json',{'format_version':'1.20.80','minecraft:entity':{'description':{'identifier':'horror:afterimage','is_spawnable':False,'is_summonable':True},'component_groups':{'horror:expire':{'minecraft:instant_despawn':{}}},'components':{'minecraft:type_family':{'family':['horror_afterimage']},'minecraft:collision_box':{'width':0.01,'height':0.01},'minecraft:physics':{'has_gravity':False,'has_collision':False},'minecraft:health':{'value':1,'max':1},'minecraft:timer':{'looping':False,'time':3.5,'time_down_event':{'event':'horror:expire','target':'self'}}},'events':{'horror:expire':{'add':{'component_groups':['horror:expire']}}}}})
save(RP,'entity/afterimage.entity.json',{'format_version':'1.10.0','minecraft:client_entity':{'description':{'identifier':'horror:afterimage','materials':{'default':'entity_alphatest'},'textures':{'default':'textures/entity/afterimage'},'geometry':{'default':'geometry.horror.reed'},'animations':{'idle':'animation.horror.idle'},'scripts':{'animate':['idle']},'render_controllers':['controller.render.default']}}})
im=Image.new('RGBA',(64,64),(24,25,32,255)); im.save(RP/'textures/entity/afterimage.png')
# Separate original noises for distance cues, not the jump-scare transients.
sr=24000
for n in ['steps','whisper','rattle']:
 t=np.arange(sr*2)/sr; rng=np.random.default_rng({'steps':71,'whisper':72,'rattle':73}[n]); noise=rng.uniform(-1,1,len(t))
 if n=='steps':
  envelope=sum(np.exp(-np.maximum(0,t-start)*24)*(t>=start)*(t<start+.17) for start in [0.12,.52,1.05,1.53]);sig=.25*noise*envelope+.14*np.sin(2*np.pi*80*t)*envelope
 elif n=='whisper':sig=.12*noise*np.sin(np.pi*t/2)**2*(.55+.45*np.sin(2*np.pi*3.1*t))
 else:sig=.16*noise*np.exp(-t*2.0)*(.5+.5*np.sin(2*np.pi*13*t))+.1*np.sin(2*np.pi*740*t)*np.exp(-t*6)
 sf.write(str(RP/f'sounds/horror/{n}.ogg'),sig,sr,format='OGG',subtype='VORBIS')
 sounds[f'horror.{n}']={'category':'ambient','sounds':[{'name':f'sounds/horror/{n}','stream':False}]}
save(RP,'sounds/sound_definitions.json',{'format_version':'1.14.0','sound_definitions':sounds})
im=Image.new('RGBA',(8,8),(0,0,0,0)); d=ImageDraw.Draw(im); d.ellipse((1,1,6,6),fill=(186,176,157,120));d.ellipse((2,2,5,5),fill=(232,222,206,190));p=RP/'textures/particle/ash.png';p.parent.mkdir(parents=True,exist_ok=True);im.save(p)
save(RP,'particles/ash_motes.json',{'format_version':'1.10.0','particle_effect':{'description':{'identifier':'horror:ash_motes','basic_render_parameters':{'material':'particles_alpha','texture':'textures/particle/ash'}},'components':{'minecraft:emitter_rate_instant':{'num_particles':12},'minecraft:emitter_lifetime_once':{'active_time':0.1},'minecraft:emitter_shape_sphere':{'radius':1.2,'direction':[0,1,0]},'minecraft:particle_initial_speed':0.1,'minecraft:particle_lifetime_expression':{'max_lifetime':2},'minecraft:particle_appearance_billboard':{'size':[0.1,0.1],'facing_camera_mode':'lookat_xyz','uv':{'texture_width':8,'texture_height':8,'uv':[0,0],'uv_size':[8,8]}}}}})
# Technical scare faces must clean themselves up even if the world is reloaded.
for color,_ in colors:
 p=BP/f'entities/scare_{color}.json';data=json.loads(p.read_text());ent=data['minecraft:entity'];ent['component_groups']={'horror:expire':{'minecraft:instant_despawn':{}}};ent['components']['minecraft:timer']={'looping':False,'time':2.5,'time_down_event':{'event':'horror:expire','target':'self'}};ent['events']={'horror:expire':{'add':{'component_groups':['horror:expire']}}};save(BP,f'entities/scare_{color}.json',data)
print('Generated ambience, particles, auxiliary afterimage and cleanup timers.')
# Bellkeeper's temporary subordinate. It reuses the master's silhouette and
# has its own timed despawn; it is not one of the six main characters.
p=BP/'entities/bellkeeper.json'; bell=json.loads(p.read_text())['minecraft:entity']; components=bell['components'].copy();components['minecraft:type_family']={'family':['horror_bell_echo','mob']};components['minecraft:health']={'value':6,'max':6};components['minecraft:collision_box']={'width':0.4,'height':1};components['minecraft:attack']={'damage':1};components['minecraft:timer']={'looping':False,'time':16,'time_down_event':{'event':'horror:expire','target':'self'}}
save(BP,'entities/bell_echo.json',{'format_version':'1.20.80','minecraft:entity':{'description':{'identifier':'horror:bell_echo','is_spawnable':False,'is_summonable':True},'component_groups':{'horror:expire':{'minecraft:instant_despawn':{}}},'components':components,'events':{'horror:expire':{'add':{'component_groups':['horror:expire']}}}}})
save(RP,'entity/bell_echo.entity.json',{'format_version':'1.10.0','minecraft:client_entity':{'description':{'identifier':'horror:bell_echo','materials':{'default':'entity_alphatest'},'textures':{'default':'textures/entity/bellkeeper'},'geometry':{'default':'geometry.horror.bellkeeper'},'animations':{'idle':'animation.horror.idle','walk':'animation.horror.walk'},'scripts':{'scale':'0.5','animate':['idle',{'walk':'query.modified_move_speed'}]},'render_controllers':['controller.render.default']}}})

# A harmless-looking, hittable clown decoy; attacking it has scripted effects.
save(BP,'entities/clown_decoy.json',{'format_version':'1.20.80','minecraft:entity':{'description':{'identifier':'horror:clown_decoy','is_spawnable':False,'is_summonable':True},'component_groups':{'horror:expire':{'minecraft:instant_despawn':{}}},'components':{'minecraft:type_family':{'family':['horror_clown_decoy']},'minecraft:collision_box':{'width':0.8,'height':2},'minecraft:physics':{},'minecraft:health':{'value':20,'max':20},'minecraft:timer':{'looping':False,'time':12.5,'time_down_event':{'event':'horror:expire','target':'self'}}},'events':{'horror:expire':{'add':{'component_groups':['horror:expire']}}}}})
save(RP,'entity/clown_decoy.entity.json',{'format_version':'1.10.0','minecraft:client_entity':{'description':{'identifier':'horror:clown_decoy','materials':{'default':'entity_alphatest'},'textures':{'default':'textures/entity/clown'},'geometry':{'default':'geometry.horror.clown'},'animations':{'idle':'animation.horror.idle'},'scripts':{'animate':['idle']},'render_controllers':['controller.render.default']}}})
