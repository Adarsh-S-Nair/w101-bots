"""Optional GPU spectator view. Never used as planner input."""
import math
import numpy as np
import moderngl as gl

from .atlas import paving
from .scenery import figure, town, streetscape


VERTEX = """
#version 330
in vec3 point, normal, tone;
in float material, joint;
uniform mat4 camera;
uniform vec4 pose;
uniform float stride;
out vec3 world, n, color;
flat out int kind;
void main(){
    vec3 p = point;
    vec2 d = pose.zw;
    mat3 spin = mat3(d.y,-d.x,0, d.x,d.y,0, 0,0,1);
    vec3 nn = normal;
    if(joint!=0){
        float pivot = abs(joint)>1.5 ? .275 : .174;
        float a = stride*sign(joint)*(abs(joint)>1.5 ? -.49 : .58);
        mat2 swing = mat2(cos(a),sin(a),-sin(a),cos(a));
        p.yz = swing*(p.yz-vec2(0,pivot))+vec2(0,pivot);
        nn.yz = swing*nn.yz;
    }
    p.z+=.023*abs(stride);
    n=spin*nn;
    world=spin*p+vec3(pose.xy,0);
    gl_Position=camera*vec4(world,1);
    color=tone;
    kind=int(material);
}
"""

FRAGMENT = """
#version 330
uniform sampler2D ground;
uniform sampler2DShadow shadow;
uniform mat4 light;
uniform vec4 extent;
uniform vec2 avatar;
uniform vec3 eye;
uniform vec3 actors[64];
uniform int count;
uniform float rings;
in vec3 world, n, color;
flat in int kind;
out vec4 frag;
void main(){
    if(kind!=3 && dot(world.xy-eye.xy,avatar-eye.xy)<.88*dot(avatar-eye.xy,avatar-eye.xy)
       && distance(world.xy,avatar)>.24) discard;
    vec3 base = color;
    if(kind==3){
        base=texture(ground,(world.xy-extent.xy)/extent.zw).rgb;
        for(int i=0;i<count;i++){
            float r=distance(world.xy,actors[i].xy);
            float bound = actors[i].z;
            base*=.60+.4*smoothstep(.02,.19,r);
            if(bound>0){
                float line=1.-smoothstep(.009,.018,abs(r-bound));
                base=mix(base,vec3(1.,.23,.10),rings*(.11*step(r,bound)+.74*line));
            }
        }
    }else if(kind>0){
        float row = world.z*(kind==1?6.:12.);
        vec2 uv=fract(vec2((world.x+world.y)*(kind==1?2.8:5.)+floor(row)*.5,row));
        float grout=min(min(uv.x,1.-uv.x),min(uv.y,1.-uv.y));
        base*=.76+.24*smoothstep(0.,.058,grout);
    }
    vec3 sun = normalize(vec3(-.44,-.34,1));
    float beam=max(dot(n,sun),0.);
    vec3 uv=(light*vec4(world+.009*n,1)).xyz*.5+.5;
    float lit=texture(shadow,uv-vec3(0,0,.00055));
    vec3 shade=vec3(.69,.71,.79)+lit*(.12+.34*beam)*vec3(1.10,1.,.84);
    if(base.r>.97 && base.g>.84)shade=max(shade,vec3(1.));
    float fog = smoothstep(3.,17.,distance(eye,world))*.46;
    frag = vec4(mix(base*shade, vec3(.71,.83,.95), fog),1);
}
"""


def camera(eye, aim, size, aspect, *, ortho=False):
    z = np.subtract(eye, aim)
    z /= np.linalg.norm(z)
    x = np.cross((0, 1, 0) if ortho else (0, 0, 1), z)
    x /= np.linalg.norm(x)
    view = np.eye(4)
    view[:3,:3] = [x, np.cross(z, x), z]
    view[:3,3] = -view[:3,:3]@eye
    projection = np.diag([1/(size*aspect), 1/size, -.55/size, 1.])
    projection[2,3] = -1
    if not ortho:
        projection[2:] = [[0,0,-1.002,-.08008], [0,0,-1,0]]
    return np.ascontiguousarray((projection@view).T, dtype='f4').tobytes()


class Scene:
    def __init__(self, world, seed, size, *, street_texture=None):
        self.world = world
        self.size = size
        self.ctx = c = gl.create_standalone_context()
        c.enable(gl.DEPTH_TEST)
        self.prog = prog = c.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        depth = c.program(vertex_shader="""#version 330
            in vec3 point; uniform mat4 light;
            void main(){gl_Position=light*vec4(point,1);}""",
            fragment_shader="#version 330\nvoid main(){}")
        self.screen = c.simple_framebuffer(size, samples=4)
        self.output = c.simple_framebuffer(size)
        self.street = street_texture is not None
        if self.street:
            from .streets import RESOLUTION
            height, width = np.array(world.tiles.shape)/RESOLUTION
            extent = (*world.origin, width, height)
            mesh = streetscape(world, seed, extent)
            texture = street_texture
        else:
            extent = (-10., world.district.middle-10., 20., 20.)
            mesh = town(world,seed)
            texture = paving(world,2048)
        self.ground = c.texture(texture.shape[1::-1], 3, texture.tobytes())
        self.ground.build_mipmaps()
        self.ground.anisotropy = 8
        self.shadow = c.depth_texture((3072,3072))
        self.shadow.repeat_x = self.shadow.repeat_y = False
        self.shadow.compare_func = '<='
        self.shadow_fbo = c.framebuffer(depth_attachment=self.shadow)
        x, y, width, height = extent
        cx, cy = x+width/2, y+height/2
        span = max(width, height)*.75
        lamp = camera((cx-.44*span,cy-.34*span,span), (cx,cy,0), span*.74, 1, ortho=True)
        depth['light'].write(lamp)
        prog['light'].write(lamp)
        prog['extent'].value = extent
        prog['ground'].value = 0
        prog['shadow'].value = 1
        self.objects = []
        for mesh in (mesh, figure(True), figure(False)):
            buf = c.buffer(mesh.vertices())
            self.objects.append(c.vertex_array(prog, [(buf,'3f 3f 3f f f',
                                 'point','normal','tone','material','joint')]))
            if len(self.objects)==1:
                self.shadow_fbo.use()
                self.shadow_fbo.clear()
                c.vertex_array(depth, [(buf,'3f 32x','point')]).render()
        self.ground.use(0)
        self.shadow.use(1)

    def frame(self, eye, aim, pos, yaw, now, walk, *, fov=.57, rings=1.):
        self.screen.use()
        self.screen.clear(.55,.79,.97)
        prog = self.prog
        prog['camera'].write(camera(eye, aim, fov, self.size[0]/self.size[1]))
        prog['eye'].value = eye
        prog['rings'].value = rings
        actors = np.zeros((64,3), 'f4')
        actors[0,:2] = pos
        mobs = []
        for i,p in enumerate(self.world.patrols,1):
            x,y = p.at(now)
            dx,dy = np.subtract(p.at(now+.07),p.at(now-.07))
            if i < len(actors):
                actors[i] = (x,y,p.radius)
            mobs.append((x,y,math.atan2(dx,dy),math.sin((now*p.speed+p.phase)*23)))
        prog['count'].value = min(len(actors), 1+len(mobs))
        prog['avatar'].value = pos if self.street else eye[:2]
        prog['actors'].write(actors.tobytes())

        def draw(index, x, y, angle, stride):
            prog['pose'].value = (x,y,math.sin(angle),math.cos(angle))
            prog['stride'].value = stride
            self.objects[index].render()
        draw(0,0,0,0,0)
        draw(1,*pos,math.radians(yaw),walk)
        for mob in mobs:
            draw(2,*mob)
        self.ctx.copy_framebuffer(self.output,self.screen)
        return np.frombuffer(self.output.read(components=3, alignment=1),np.uint8).reshape(
            self.size[1],self.size[0],3)[::-1]
