"""Procedural town and articulated figures for the optional spectator camera."""
import math
import random

import numpy as np

GOLD = 'f5b949'
TRIM = '64372b'
JADE = '217663'
WOOD = '77422b'
STONE = 'a69688'
IVORY = 'fff0c8'


class Mesh:
    def __init__(self):
        self.faces = []
        self.color = []
        self.joint = 0

    def quad(self, a, b, c, d, tone, kind=0):
        self.faces.extend((a, b, c, a, c, d))
        self.color.extend([(*bytes.fromhex(tone), kind, self.joint)]*6)

    def drum(self, x, y, z, radius, top, height, tone, n=12, *, kind=0,
             lean=0, stretch=1, angle=0):
        ring = [(math.cos(i*math.tau/n+angle), math.sin(i*math.tau/n+angle)*stretch)
                for i in range(n)]
        for i, (u, v) in enumerate(ring):
            a, b = ring[i-1]
            lo = (x+a*radius, y+b*radius, z)
            hi = (x+lean+a*top, y+b*top, z+height)
            end = (x+lean+u*top, y+v*top, z+height)
            self.quad(lo, (x+u*radius, y+v*radius, z), end, hi, tone, kind)
            self.quad(hi, end, (x+lean, y, z+height), hi, tone, kind)

    def block(self, x, y, z, w, d, h, tone, kind=0):
        self.drum(x, y, z, w*.707107, w*.707107, h, tone, 4,
                  stretch=d/w, angle=math.pi/4, kind=kind)

    def gem(self, x, y, z, r, h, tone, stretch=1):
        self.drum(x, y, z-h, .001, r, h, tone, 8, stretch=stretch)
        self.drum(x, y, z, r, .001, h, tone, 8, stretch=stretch)

    def vertices(self):
        pos = np.array(self.faces, 'f4').reshape(-1, 3, 3)
        edge = pos[:, 1:]-pos[:, :1]
        norm = np.cross(edge[:, 0], edge[:, 1])
        norm /= np.maximum(1e-9, np.linalg.norm(norm, axis=1)[:, None])
        info = np.array(self.color, 'f4')
        info[:, :3] /= 255
        return np.hstack((pos.reshape(-1, 3), norm.repeat(3, axis=0), info)).astype('f4')


def turret(m, x, y, r, h, roof):
    drum = m.drum
    drum(x, y, 0, r, .93*r, h, 'd6b592', kind=1)
    for z, color, w in ((.05, STONE, .11), (h*.56, TRIM, .08), (h*.57, GOLD, .026),
                        (h-.12, WOOD, .14), (h-.02, GOLD, .045)):
        drum(x, y, z, r*1.02, r*1.02, w, color)
    for j in range(8):
        a = (j+.5)*math.pi/4
        dx, dy = math.cos(a), math.sin(a)
        for z in (h*.27, h*.76):
            for offset, size, depth, tone in ((0, 1.18, .969, TRIM), (.015, 1, .977, 'ffe495')):
                px, py = x+dx*r*depth, y+dy*r*depth
                width = r*.09*size
                def at(u, v):
                    return (px-dy*u, py+dx*u, z+offset+v*size)
                m.quad(at(-width,-.14), at(width,-.14), at(width,.13), at(-width,.13), tone)
                m.quad(at(-width,.13), at(width,.13), at(0,.23), at(-width,.13), tone)
    for i in range(6):
        a, b = 1-i/6, 1-(i+1)/6
        drum(x, y, h+i*r*.27, r*(.08+1.08*a**1.5), r*(.04+1.08*b**1.5),
             .28*r, roof, 12, kind=2)
    drum(x, y, h+r*1.62, .07, .025, .25, GOLD)
    m.gem(x, y, h+r*1.62+.25, .067, .11, GOLD)


def town(world, seed):
    rng = random.Random(seed)
    m = Mesh()
    mid = world.district.middle
    m.quad((-10,mid-10,0), (10,mid-10,0), (10,mid+10,0), (-10,mid+10,0), IVORY, 3)
    # Boundary walls with towers and a second skyline beyond the playable area.
    for b in world.boxes[:4]:
        x, y = (b.right+b.left)/2, (b.top+b.bottom)/2
        for z, h, material in ((0, 1.85, 'c6ac94'), (.32,.09,STONE), (1.8,.14,TRIM), (1.93,.04,GOLD)):
            m.block(x, y, z, b.right-b.left, b.top-b.bottom, h, material, int(z==0))
    for sign in (-1, 1):
        for i in range(9):
            x, y = sign*6.26, mid+(i-4)*2.04
            turret(m, x, y, rng.uniform(.85, 1.07), rng.uniform(1.9, 3.35),
                   rng.choice([JADE,'427b5c','328478','256455']))
            turret(m, sign*8, y+1, 1.1, rng.uniform(3.5, 5.5), '598277')
        for i in range(-3, 4):
            turret(m, i*1.9, mid+sign*(mid+1.95), .95, rng.uniform(1.9, 3.15), JADE)
        for y in (mid-4.9, mid, mid+4.9):
            x = sign*5.28
            m.block(x,y,0,.27,.92,1.13,TRIM)
            m.block(x-sign*.05,y,0,.26,.78,1.08,'93513a')
            for z in (.08,.84,1.05):
                m.block(x-sign*.1,y,z,.2,.83,.055,GOLD)
            for i in range(-3,4):
                m.block(x-sign*.045,y+i*.146,1.13,.68,.149,.12,'d63749' if i%2 else IVORY)
            m.gem(x-sign*.22,y,.55,.065,.09,GOLD)
    # Raised star beacon on the central island.
    for z, radius, top, height, tone in ((0,.53,.53,.11,'636577'),(.11,.53,.43,.08,GOLD),
            (.19,.42,.37,.21,JADE),(.40,.43,.43,.05,GOLD),(.45,.34,.27,.65,STONE),
            (1.1,.33,.39,.1,GOLD),(1.2,.39,.28,.09,JADE)):
        m.drum(0, mid, z, radius, top, height, tone, 8, kind=int(tone==STONE))
    m.gem(0,mid,1.67,.25,.42,'79f6fd')
    for a in np.arange(0, math.tau-.01, math.pi/3):
        m.gem(.31*math.cos(a),mid+.31*math.sin(a),1.33,.07,.22,GOLD)
    for b in world.boxes[5:]:
        x, y = (b.right+b.left)/2, (b.top+b.bottom)/2
        if b.height < 1:
            m.drum(x,y,0,.034,.024,.94,WOOD)
            m.gem(x,y,.97,.049,.092,GOLD)
            m.block(x+.122,y,.51,.24,.019,.36,'ae3147')
            m.gem(x+.12,y,.69,.066,.111,GOLD,.26)
        else:
            m.drum(x,y,0,.41,.35,.22,STONE,8,kind=1)
            m.drum(x,y,.22,.36,.36,.04,'ead8b6',8)
            m.drum(x,y,.25,.145,.07,b.height-.53,WOOD,8)
            for _ in range(22):
                a=rng.random()*math.tau
                r=rng.uniform(.15,.54)
                z=b.height+rng.uniform(-.16,.39)-r*.6
                m.gem(x+math.sin(a)*r,y+math.cos(a)*r,z,rng.uniform(.22,.47),
                      rng.uniform(.32,.57),rng.choice(['63ac39','427f38','84b93d','a5c848','518c44']))
    # Destination standard.
    x, y = world.goal
    for i in (-1, 1):
        m.block(x+i*.69,y+.91,0,.21,.20,1.28,STONE,1)
        m.block(x+i*.69,y+.90,1.26,.25,.24,.12,GOLD)
        m.gem(x+i*.69,y+.9,1.56,.12,.2,'69e9fa')
    m.block(x,y+.95,0,1.18,.13,1.27,TRIM)
    m.block(x,y+.9,1.25,1.56,.24,.17,JADE)
    m.block(x,y+.9,1.43,1.68,.26,.07,GOLD)
    for i in range(-3,4):
        m.block(x+i*.155,y+.87,.03,.144,.055,1.18,'954d26')
    for z in (.23,1.05):
        m.block(x,y+.82,z,1.13,.06,.077,'502c2e')
    m.gem(x,y+.81,.68,.265,.295,GOLD,.24)
    m.gem(x,y+.76,.68,.19,.218,'55dcf0',.23)
    m.drum(x,y,0,.17,.13,.14,JADE)
    m.drum(x,y,.14,.026,.019,1.1,GOLD)
    m.block(x+.18,y,.79,.36,.014,.43,'2264aa')
    m.gem(x+.18,y,1,.10,.15,GOLD,.16)
    m.gem(x,y,1.29,.045,.08,GOLD)
    return m


def figure(wizard):
    """Local forward is +Y. Signed joint IDs drive opposing arm and leg swings."""
    m = Mesh()
    dark = '2e2135'
    cloth = '2150b4' if wizard else '763535'
    for sign in (-1, 1):
        x = sign*.037
        m.joint = sign
        m.drum(x,0,.035,.023,.019,.15, '302753' if wizard else IVORY,8)
        m.drum(x,0,.008,.03,.025,.075,TRIM,8)
        m.block(x,.014,.004,.049,.077,.027,dark)
        m.drum(x,0,.074,.029,.03,.009,GOLD,8)
        m.joint = sign*2
        m.drum(2*x,0,.183,.019,.026,.103,cloth if wizard else IVORY,8,lean=-sign*.012)
        m.drum(2*x,0,.17,.024,.021,.025,GOLD if wizard else TRIM,8)
        m.gem(2*x,0,.166,.021,.025,IVORY)
        if sign > 0:
            if wizard:
                m.drum(.094,0,.05,.007,.007,.30,GOLD,6)
                m.gem(.094,0,.366,.021,.034,'70fcff')
            else:
                m.drum(.09,0,.16,.012,.011,.06,TRIM,6)
                m.block(.09,0,.202,.055,.017,.012,GOLD)
                m.drum(.09,0,.22,.016,.003,.123,'c1e6ec',5,lean=.033)
    m.joint = 0
    m.drum(0,0,.145,.049,.066,.144,cloth,10)
    m.drum(0,0,.172,.061,.058,.027,TRIM)
    m.drum(0,0,.18,.063,.062,.008,GOLD)
    m.drum(0,0,.26,.082,.055,.048,'4fa2d1' if wizard else 'e33f36')
    m.drum(0,0,.298,.04,.057,.04,IVORY,10)
    m.drum(0,0,.338,.057,.05,.055,IVORY)
    for sign in (-1,1):
        m.gem(.023*sign,.052,.345,.016,.022,dark,.48)
    if wizard:
        m.block(0,-.045,.295,.083,.035,.084,'673523')
        m.drum(0,0,.092,.089,.048,.086,cloth)
        m.drum(0,0,.09,.089,.086,.011,GOLD)
        m.block(0,-.057,.111,.087,.014,.145,'242e83')
        m.gem(0,-.067,.201,.025,.046,GOLD,.24)
        m.drum(0,0,.377,.116,.058,.025,'28399c')
        m.drum(0,0,.375,.117,.117,.005,GOLD)
        m.drum(0,0,.394,.065,.032,.108,cloth,lean=.016)
        m.drum(0,0,.401,.067,.062,.018,GOLD)
        m.gem(0,-.057,.444,.012,.018,GOLD,.25)
        m.drum(.016,0,.502,.032,.006,.052,cloth,lean=-.05)
        m.gem(-.034,0,.555,.012,.018,GOLD)
    else:
        m.drum(0,0,.367,.069,.061,.032,'dd4136')
        m.drum(0,0,.389,.106,.09,.032,dark,3)
        m.drum(0,0,.418,.092,.093,.009,GOLD,3)
        m.drum(0,0,.398,.057,.041,.046,dark)
        m.gem(0,.055,.316,.009,.011,dark)
    return m


def streetscape(world, seed, extent):
    """Chase camera scenery on the actual footprints of procedural streets."""
    rng = random.Random(seed)
    m = Mesh()
    a, b, w, d = extent
    m.quad((a,b,0), (a+w,b,0), (a+w,b+d,0), (a,b+d,0), IVORY, 3)
    for box in world.boxes:
        x, y = (box.left+box.right)/2, (box.bottom+box.top)/2
        w, d, h = box.right-box.left, box.top-box.bottom, box.height
        r = min(w,d)*.48
        if d < .6 or h < .67:
            m.block(x,y,0,w,d,h*.25,STONE,1)
            m.drum(x,y,h*.25,r*.34,r*.2,h*.72,WOOD,8)
            for i in range(6):
                a = i*math.pi/3
                m.gem(x+r*math.sin(a),y+r*math.cos(a),h,r*1.36,r*1.8,
                      rng.choice(['508545','7cb338','a1be41','347441']))
            continue
        roof = rng.choice([JADE,'3d7491','b34b3c','297f76'])
        if w < 1 and rng.random() < .18:
            turret(m,x,y,r,h,roof)
            continue
        m.block(x,y,0,w,d,h,rng.choice(['d8bc91','c7ac8b','cfbb9d','9b9692']),1)
        for z, color, depth in ((.06,STONE,.12),(h-.12,TRIM,.12),(h-.025,GOLD,.04)):
            m.block(x,y,z,w+.035,d+.035,depth,color)
        for i in range(5):
            m.block(x,y,h+i*.074,w+.08-i*.13,d+.08-i*.13,.084,roof,2)
        for axis in (0, 1):
            for offset in np.arange(.32,(w,d)[axis],.65):
                u = offset-(w,d)[axis]/2
                for z in np.arange(.36,h-.22,.58):
                    for inset, width, height, color in ((.014,.21,.32,TRIM),(.021,.16,.27,'ffea9f'),
                                                        (.027,.016,.28,WOOD)):
                        if axis:
                            m.block(x,y+u,z-.15,w+inset,width,height,color)
                        else:
                            m.block(x+u,y,z-.15,width,d+inset,height,color)
    x, y = world.goal
    m.drum(x,y,0,.26,.24,.09,JADE)
    m.drum(x,y,.09,.24,.23,.035,GOLD)
    m.gem(x,y,.56,.15,.34,'79f8ff')
    m.gem(x,y,1.,.08,.1,GOLD)
    return m
