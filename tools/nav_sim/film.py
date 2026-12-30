"""Render a trial with a separate spectator camera. Requires ModernGL and FFmpeg."""
import argparse
from functools import lru_cache
import math
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .atlas import paving
from .scene import Scene
from .trial import run, DT
from .world import generate

FPS = 30
SIZE = (1600, 900)
GOLD = '#ffe094'


@lru_cache(None)
def font(size, bold=True):
    return ImageFont.truetype('segoeuib.ttf' if bold else 'segoeui.ttf', size)


class Film:
    def __init__(self, seed):
        self.seed = seed
        self.world = generate(seed)
        self.track = []
        self.result = run(seed, record=self.record)
        self.scene = Scene(self.world, seed, SIZE)
        self.length = self.result.seconds
        self.map = Image.fromarray(paving(self.world, 512)[::-1]).resize((320,320))
        self.ends = np.arange(len(self.track))*DT
        self.heading = np.unwrap(np.radians([a for _, a in self.track]))
        self.path = np.array([p for p, _ in self.track])
        self.distance = np.cumsum([0, *np.linalg.norm(np.diff(self.path, axis=0), axis=1)])

    def record(self, world, pos, yaw, *args):
        self.track.append((pos, yaw))

    def inset(self, img, pos, time):
        # The inset is ground truth, including patrols behind the player.
        mid = self.world.district.middle
        def point(p):
            return 160+16*p[0], 160-16*(p[1]-mid)
        tile = self.map.copy()
        d = ImageDraw.Draw(tile, 'RGBA')
        def circle(p, r, color, border):
            x,y = point(p)
            d.ellipse((x-r,y-r,x+r,y+r),color,border,2)
        for mob in self.world.patrols:
            center = mob.at(time)
            trail = [point(mob.at(time-i*.2)) for i in range(17, -1, -1)]
            d.line(trail,'#862f30',4)
            d.line(trail,'#ffb39a',2)
            circle(center, mob.radius*16, (245,45,36,65), (255,145,123,166))
            circle(center, 4, '#ff5641', '#6d1f23')
        circle(self.world.goal, 6, GOLD, '#7c4914')
        trail = [point(p) for p in self.path[self.ends <= time]]+[point(pos)]
        if len(trail)>1:
            d.line(trail,'#193958',5)
            d.line(trail,'#83e7ff',3)
        circle(pos,6,'#83e7ff','#0b284e')
        mask = Image.new('L',(320,320))
        ImageDraw.Draw(mask).rounded_rectangle((74,31,246,289),18,fill=255)
        img.paste(tile,(1307,0),mask)
        ImageDraw.Draw(img).rounded_rectangle((1381,31,1553,289),18,outline=GOLD,width=3)

    def frame(self, time):
        t = max(0.,min(self.length,time))
        world = self.world
        pos = tuple(np.interp(t,self.ends,v) for v in self.path.T)
        angle = np.interp(t,self.ends,self.heading)
        walked = np.interp(t,self.ends,self.distance)
        gait = math.sin(walked*18) if 0 < time < self.length else 0.
        mid = world.district.middle
        if time < -6:
            # Long establishing view over the two lanes and the roundabout.
            eye = (3*math.sin((time+9)*.24),mid-6.6,8.8-.35*(time+12))
            aim = (0,mid,0)
            title, label = 'Lantern Square', 'Avenue patrols split around the green.'
            rings = 1.
        elif time < 0:
            lead = world.patrols[3].at(time)
            eye = (lead[0]+1.2,lead[1]-.63,.58)
            aim = (lead[0]-.12,lead[1]+.12,.26)
            title, label = 'Patrol pair', 'Two sentries share a loop and keep a gap.'
            rings = .65
        else:
            # Smooth only the spectator camera. The decision and position
            # samples used for scoring stay at their original timestamps.
            yaw = np.mean(np.interp(t+np.linspace(-.7,.7,15),self.ends,self.heading))
            sx,sy = math.sin(yaw),math.cos(yaw)
            eye = (pos[0]-.87*sx,pos[1]-.87*sy,.72)
            aim = (pos[0]+2*sx,pos[1]+2*sy,-.19)
            title = 'Route to the blue banner'
            label = 'Red rings show encounter range.'
            rings = .91
            if time >= self.length:
                title = self.result.outcome.capitalize()
                label = f'{self.length:.1f} seconds   /   {self.result.stops} stops   /   {self.result.turns} turns'
        pixels = self.scene.frame(eye,aim,pos,math.degrees(angle),time,gait,rings=rings)
        img = Image.fromarray(pixels)
        self.inset(img,pos,time)
        d = ImageDraw.Draw(img,'RGBA')
        d.rounded_rectangle((37,35,590,161),18,fill=(14,23,45,221),outline=(245,204,118,215),width=2)
        d.text((60,53),title,font=font(33),fill=GOLD)
        d.text((60,106),label,font=font(22,False),fill='#f8f7eb')
        d.rounded_rectangle((38,814,385,865),13,fill=(14,23,45,219))
        d.text((60,823),f'SIMULATION    /    MAP {self.seed}',font=font(22),fill=GOLD)
        return img


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--seed',type=int,default=1098)
    args = parser.parse_args()
    film = Film(args.seed)
    print(film.result, flush=True)
    command = ['ffmpeg','-loglevel','error','-nostdin','-n','-f','rawvideo','-pix_fmt','rgb24',
               '-s','%dx%d'%SIZE,'-r',str(FPS),'-i','-','-an','-c:v','libx264','-crf','17',
               '-preset','veryfast','-pix_fmt','yuv420p','-movflags','+faststart',str(args.output)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for i in range(-12*FPS, round((film.length+2.5)*FPS)):
            encoder.stdin.write(film.frame(i/FPS).tobytes())
    if encoder.returncode:
        raise RuntimeError('Video export failed.')


if __name__ == '__main__':
    main()
