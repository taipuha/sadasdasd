"""Original cubic Bedrock geometry. Coordinates are in sixteenths of a block."""
def cube(origin,size,uv=(0,0)):
 return {'origin':origin,'size':size,'uv':list(uv)}
def bone(name,pivot,cubes,parent=None):
 b={'name':name,'pivot':pivot,'cubes':cubes}
 if parent:b['parent']=parent
 return b

def horror_bones(kind):
 # The core anatomy and limb proportions differ between creatures. All feet
 # reach y=0, so the visible body rests on the ground at the entity origin.
 spec={
  'clown':(24,43,(-5,24,-3),(10,14,6),(-4,38,-4),(8,8,8),(-9,8,-2),(3,30,4),(-4,0,-2),(3,24,4)),
  'bellkeeper':(21,40,(-5,21,-4),(10,14,8),(-4,35,-4),(8,8,8),(-10,3,-3),(4,29,5),(-4,0,-2),(3,21,4)),
  'reed':(30,54,(-3,30,-2),(6,17,4),(-3,47,-3),(6,8,6),(-7,7,-2),(2,38,3),(-3,0,-2),(2,30,3)),
  'moth':(24,44,(-4,24,-3),(8,14,6),(-3,38,-4),(6,8,8),(-8,10,-2),(2,26,3),(-3,0,-2),(2,24,3)),
  'dredge':(16,30,(-7,16,-4),(14,10,8),(-5,26,-5),(10,7,9),(-12,1,-3),(4,22,5),(-5,0,-2),(4,16,4)),
  'seamstress':(28,51,(-3,28,-2),(6,16,4),(-3,44,-3),(6,8,6),(-7,2,-2),(2,38,3),(-3,0,-2),(2,28,3)),
 }
 hip,top,bo,bs,ho,hs,ao,asz,lo,lsz=spec[kind]
 # left and right are mirrored across x=0; pivots are at shoulders and hips.
 def mirror(o,size):return [-o[0]-size[0],o[1],o[2]]
 shoulder=ao[1]+asz[1]
 bones=[bone('body',[0,hip,0],[cube(bo,bs)]),bone('head',[0,ho[1],0],[cube(ho,hs,(0,16))],'body'),
        bone('arm_r',[ao[0]+asz[0],shoulder,0],[cube(ao,asz)],'body'),
        bone('arm_l',[-ao[0]-asz[0],shoulder,0],[cube(mirror(ao,asz),asz)],'body'),
        bone('leg_r',[lo[0]+lsz[0],hip,0],[cube(lo,lsz)]),
        bone('leg_l',[-lo[0]-lsz[0],hip,0],[cube(mirror(lo,lsz),lsz)])]
 body,head,armr,arml,legr,legl=bones
 # Body ribs and long fingers form geometry, not marks on a flat texture.
 if kind in ('reed','seamstress','bellkeeper'):
  for y in range(hip+3,hip+14,3):
   body['cubes'] += [cube([-4,y,-4],[8,1,1])]
 for arm in (armr,arml):
  x=arm['cubes'][0]['origin'][0]
  y=arm['cubes'][0]['origin'][1]
  for i in range(2):arm['cubes'].append(cube([x+i*2,y-4,-2],[1,4+i,1]))
 # Long jaws and individual teeth stand out in silhouette on both sides.
 hx,hy,hz=ho; hw,hh,hd=hs
 for z in (hz-1,hz+hd):
  head['cubes'].extend([cube([hx,hy-2,z],[hw,2,1]),cube([hx,hy-5,z],[2,3,1]),cube([hx+hw-2,hy-5,z],[2,3,1])])
  for x in range(hx+1,hx+hw-1,2):head['cubes'].append(cube([x,hy-4,z-0.1],[1,2,1],(40,0)))
 if kind=='clown':
  head['cubes'] += [cube([-2,hy+hh,-2],[4,3,4])]
  # Three faceted, truly volumetric balloon shapes and narrow strings.
  balls=[]
  for x,y,z in [(-13,54,2),(7,52,1),(-3,61,4)]:
   balls += [cube([x+3,shoulder,z+3],[1,y-shoulder,1]),cube([x,y,z],[7,7,7]),cube([x+1,y+7,z+1],[5,1,5]),cube([x+1,y-1,z+1],[5,1,5])]
  bones.append(bone('balloons',[0,shoulder,0],balls,'body'))
 elif kind=='bellkeeper':
  body['cubes'] += [cube([-6,hip+8,4],[12,12,7]),cube([-5,hip+6,5],[10,2,8]),cube([-1,hip+3,8],[2,3,2],(40,0))]
 elif kind=='reed':
  for x in (-5,4):head['cubes'] += [cube([x,hy+hh,-1],[1,9,1]),cube([x-2,hy+hh+5,-1],[5,1,1])]
 elif kind=='moth':
  for side in (-1,1):
   x=-20 if side<0 else 4
   body['cubes'] += [cube([x,hip+7,3],[16,12,1]),cube([x+2,hip+1,3],[14,6,1]),cube([x+(0 if side<0 else 13),hip+12,3],[3,6,1])]
  head['cubes'] += [cube([-4,hy+hh,-1],[1,6,1]),cube([3,hy+hh,-1],[1,6,1])]
 elif kind=='dredge':
  for x in (-6,-3,0,3):body['cubes'] += [cube([x,hip+9,0],[1,7+(x%3),2])]
  for arm in (armr,arml):arm['cubes'].append(cube([arm['cubes'][0]['origin'][0]-1,0,-4],[6,3,6]))
 elif kind=='seamstress':
  for x in (-3,0,2):head['cubes'] += [cube([x,hy+hh,-1],[1,7+(x%2)*2,1],(40,0))]
 return bones

def scare_bones():
 # Open mask: cheeks, eye ridges, brows, teeth and moving lower jaw are
 # separate solids; there is no opaque solid block filling the mouth.
 upper=[cube([-7,3,-3],[2,8,6]),cube([5,3,-3],[2,8,6]),cube([-5,9,-3],[10,3,6]),cube([-4,7,-4],[3,2,2],(40,0)),cube([1,7,-4],[3,2,2],(40,0)),cube([-5,5,-4],[10,1,2])]
 lower=[cube([-6,-5,-3],[12,2,6]),cube([-6,-3,-3],[2,4,5]),cube([4,-3,-3],[2,4,5])]
 for x in (-4,-2,0,2,4):
  upper.append(cube([x,3,-4],[1,2,2],(40,0)));lower.append(cube([x,-3,-4],[1,2,2],(40,0)))
 # Both sides receive details so a yaw mismatch does not leave a blank square.
 for z in (3,):
  upper += [cube([-4,7,z],[3,2,1],(40,0)),cube([1,7,z],[3,2,1],(40,0))]
  for x in (-4,-2,0,2,4):upper.append(cube([x,3,z],[1,2,1],(40,0)));lower.append(cube([x,-3,z],[1,2,1],(40,0)))
 return [bone('face',[0,4,0],upper),bone('jaw',[0,1,0],lower,'face')]
