#!/usr/bin/env python3
"""
COSMO JUMPER - A 2D Space Platformer

Controls:
  Arrow Keys / WASD  - Move
  Tap Space          - Jump (double jump!)
  Hold Space (air)   - Rocket boost  🚀  (needs fuel)
  L                  - Toggle landing gear (level 6 docking)
  Stomp enemies      - Jump on top of them
  F11                - Toggle fullscreen
  ESC                - Back to menu
"""

import array
import pygame
import sys
import random
import math

# Mixer must be pre-initialised before pygame.init()
try:
    pygame.mixer.pre_init(44100, -16, 2, 512)   # 44.1 kHz, 16-bit signed, stereo
except Exception:
    pass
pygame.init()
try:
    _SOUND_OK = bool(pygame.mixer.get_init())
except Exception:
    _SOUND_OK = False

# ── Constants ─────────────────────────────────────────────────────────────────
SCREEN_W, SCREEN_H = 900, 600
FPS           = 60
GRAVITY       = 0.35    # floaty space feel
MAX_FALL      = 14
PLAYER_SPEED  = 4.5
JUMP_POWER    = -13
DOUBLE_JUMP   = -11
SPRING_POWER  = 20
ROCKET_THRUST = 0.80
ROCKET_DRAIN  = 0.7     # fuel lasts ~2× longer
ROCKET_DELAY  = 14      # frames of holding before rocket ignites (~0.23 s)
FUEL_MAX      = 100
_SR           = 44100   # audio sample rate

# ── Palette ───────────────────────────────────────────────────────────────────
BLACK       = (0,   0,   0)
WHITE       = (255, 255, 255)
PLAYER_SUIT = (215, 215, 250)
HELMET_BLUE = (90,  175, 255)
VISOR_GLOW  = (195, 230, 255)
ENEMY_PINK  = (255, 100, 155)
STAR_YELLOW = (255, 220,  50)
PORTAL_CYAN = (80,  255, 200)
FUEL_ORANGE = (255, 130,  30)
SPRING_GREEN= (80,  220,  90)
WARN_YELLOW = (255, 210,  30)

# ── Level themes ──────────────────────────────────────────────────────────────
LEVEL_THEMES = {
    1: dict(name="ORBITAL STATION", sub="Learn the ropes, rookie",
            sky_top=(4,6,22), sky_bot=(10,12,42),
            nebula=[(40,10,80,28),(10,30,80,22),(10,80,70,18)],
            plat=[(70,65,92),(55,75,88),(80,80,102),(60,60,90)]),
    2: dict(name="ASTEROID BELT", sub="Mind the gaps",
            sky_top=(20,8,4), sky_bot=(40,16,8),
            nebula=[(80,35,10,25),(60,25,5,28),(70,50,10,18)],
            plat=[(92,68,40),(78,55,32),(100,72,28),(85,60,44)]),
    3: dict(name="NEBULA DRIFT", sub="Where gravity is optional",
            sky_top=(18,4,24), sky_bot=(30,8,44),
            nebula=[(80,20,90,28),(50,10,80,22),(90,40,80,20)],
            plat=[(80,42,96),(65,38,82),(90,52,86),(70,48,100)]),
    4: dict(name="THE CORE", sub="No mistakes allowed",
            sky_top=(24,4,4), sky_bot=(44,8,8),
            nebula=[(90,20,10,28),(80,10,8,24),(70,30,5,20)],
            plat=[(95,35,28),(80,25,20),(70,40,35),(90,30,24)]),
}
LEVEL_PLANS = {
    1: ["easy","easy","spring_intro","easy","normal","climb","reward"],
    2: ["normal","moving","fuel_gap","easy","enemy_cluster","spring_chain","climb"],
    3: ["normal","fuel_gap","spring_chain","enemy_cluster",
        "vertical_shaft","fuel_gap","moving","reward"],
    4: ["easy","fuel_gap_hard","enemy_dense","spring_chain",
        "fuel_gap","vertical_shaft","moving_gauntlet","fuel_gap_hard"],
}


# ── Helpers ───────────────────────────────────────────────────────────────────
def lerp_color(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def make_gradient_surface(w, h, top, bot):
    surf = pygame.Surface((w, h))
    for y in range(h):
        pygame.draw.line(surf, lerp_color(top, bot, y / h), (0, y), (w, y))
    return surf


# ── Sound synthesis ───────────────────────────────────────────────────────────
def _mkbuf(samples, vol=1.0):
    """Pack mono float samples → stereo pygame.Sound."""
    buf = array.array('h')
    for s in samples:
        v = max(-32767, min(32767, int(s * vol)))
        buf.append(v); buf.append(v)        # L + R identical
    return pygame.mixer.Sound(buffer=buf)

def _sweep(f0, f1, dur, vol=0.4, wave='sin', env='decay'):
    """Frequency sweep from f0→f1 over `dur` seconds."""
    n     = int(_SR * dur)
    phase = 0.0
    out   = []
    for i in range(n):
        t = i / n
        freq   = f0 + (f1 - f0) * t
        phase += 2 * math.pi * freq / _SR
        if   wave == 'sqr': v = 1.0 if math.sin(phase) > 0 else -1.0
        elif wave == 'saw': v = 2*(freq * i / _SR % 1.0) - 1.0
        else:               v = math.sin(phase)
        e = (1.0 - t) if env == 'decay' else min(t * 8, 1.0) * (1.0 - t)
        out.append(v * e * 32767 * vol)
    return _mkbuf(out)

def _chord(freqs, dur, vol=0.3, env='decay'):
    """Multiple sine waves mixed together."""
    n      = int(_SR * dur)
    phases = [0.0] * len(freqs)
    out    = []
    for i in range(n):
        t = i / n
        v = sum(math.sin(phases[j]) for j in range(len(freqs))) / len(freqs)
        for j in range(len(freqs)):
            phases[j] += 2 * math.pi * freqs[j] / _SR
        e = (1 - t) ** 0.5 if env == 'decay' else min(t * 5, 1.0) * (1.0 - t)
        out.append(v * e * 32767 * vol)
    return _mkbuf(out)

def _seq(notes, note_dur, vol=0.35):
    """Sequence of sine tones, each with an attack-decay envelope."""
    out = []
    for freq in notes:
        n  = int(_SR * note_dur)
        ph = 0.0
        for i in range(n):
            t   = i / n
            ph += 2 * math.pi * freq / _SR
            e   = min(t * 6, 1.0) * (1.0 - t)
            out.append(math.sin(ph) * e * 32767 * vol)
    return _mkbuf(out)

def _rocket_loop():
    """Seamlessly looping low-frequency rumble.
    Exactly 1000 stereo frames = one period of 44.1 Hz → zero click on loop."""
    n   = 1000
    out = []
    for i in range(n):
        ph = 2 * math.pi * 44.1 * i / _SR
        v  = math.sin(ph)*0.55 + math.sin(ph*2)*0.30 + math.sin(ph*3)*0.15
        out.append(v * 0.13 * 32767)
    return _mkbuf(out)

def _wormhole_music_loop():
    """8-second ominous ambient loop: sub-bass drone + tritone + eerie close-interval pad."""
    dur = 8.0
    n   = int(_SR * dur)
    buf = array.array('h')
    for i in range(n):
        t = i / _SR
        # Sub bass A0/A1 with slight detune → psychoacoustic beating
        bass  = (math.sin(math.tau * 27.5  * t) * 0.42 +
                 math.sin(math.tau * 55.0  * t) * 0.30 +
                 math.sin(math.tau * 55.65 * t) * 0.22)
        bass *= 0.55 + 0.28 * math.sin(math.tau * 0.13 * t)
        # Tritone (diabolus in musica): flat-5th above A1
        tri   = math.sin(math.tau * 77.8 * t) * 0.17
        tri  *= 0.45 + 0.38 * math.sin(math.tau * 0.19 * t + 1.2)
        # Minor-2nd cluster (E4 + F4) → harsh close-interval beating
        pad   = (math.sin(math.tau * 329.6 * t) +
                 math.sin(math.tau * 349.2 * t)) * 0.09
        pad  *= 0.28 + 0.20 * math.sin(math.tau * 0.38 * t + 0.6)
        # Slow siren glide 110→165→110 Hz over 5-second cycle
        sf    = 110 + 55 * math.sin(math.tau * t / 5.0)
        siren = math.sin(math.tau * sf * t) * 0.06
        siren*= 0.18 + 0.14 * math.sin(math.tau * 0.21 * t)
        v = bass + tri + pad + siren
        val = max(-32767, min(32767, int(v * 25000)))
        # Slight stereo spread for depth
        spread = int(600 * math.sin(math.tau * 0.07 * t))
        buf.append(max(-32767, min(32767, val + spread)))  # L
        buf.append(max(-32767, min(32767, val - spread)))  # R
    return pygame.mixer.Sound(buffer=buf)

def _hurry_loop():
    """Urgent looping cue: pulsing siren + ticking beeps while exit shrinks."""
    dur = 1.0
    n   = int(_SR * dur)
    buf = array.array('h')
    for i in range(n):
        t = i / _SR
        # Rising/falling siren body (continuous anxiety bed)
        sf    = 720 + 260 * math.sin(math.tau * 1.3 * t)
        siren = math.sin(math.tau * sf * t) * 0.34
        # Sharp pulse train around 4.5 Hz to drive urgency
        pulse = max(0.0, math.sin(math.tau * 4.5 * t)) ** 2
        tick1 = math.sin(math.tau * 1280 * t) * 0.45 * pulse
        tick2 = math.sin(math.tau * 1720 * t) * 0.30 * pulse
        # Slight low movement so it sits over wormhole ambience
        low   = math.sin(math.tau * 120 * t) * 0.10
        v = siren + tick1 + tick2 + low
        val = max(-32767, min(32767, int(v * 15000)))
        # Narrow stereo wobble keeps motion without being distracting
        spread = int(420 * math.sin(math.tau * 0.9 * t))
        buf.append(max(-32767, min(32767, val + spread)))  # L
        buf.append(max(-32767, min(32767, val - spread)))  # R
    return pygame.mixer.Sound(buffer=buf)

def _touchdown_tune():
    """Upbeat space-cantina style loop for successful landing celebration."""
    pattern = [
        370, 440, 494, 587, 494, 440, 370, 330,
        370, 494, 587, 659, 587, 494, 440, 370,
        330, 370, 440, 494, 554, 494, 440, 370,
        330, 370, 440, 494, 440, 392, 370, 330,
    ]
    return _seq(pattern, 0.155, 0.34)

def build_sounds():
    if not _SOUND_OK:
        return {k: None for k in
                ('jump1','jump2','spring','land','gem','fuel',
                 'stomp','hit','rocket','clear','gameover','win',
                 'wormhole_music','hurry','gear_out','gear_in','touchdown_tune')}
    return dict(
        jump1          = _sweep(160,  400, 0.11, 0.38, 'sin', 'decay'),
        jump2          = _sweep(320,  750, 0.11, 0.38, 'sin', 'decay'),
        spring         = _sweep( 90, 1500, 0.22, 0.44, 'sin', 'ad'),
        land           = _sweep(200,   55, 0.07, 0.44, 'sqr', 'decay'),
        gem            = _chord([880, 1100, 1650], 0.20, 0.32, 'decay'),
        fuel           = _sweep(320,  680, 0.26, 0.30, 'sin', 'ad'),
        stomp          = _sweep(280,   70, 0.16, 0.50, 'sqr', 'decay'),
        hit            = _sweep(340,  100, 0.30, 0.46, 'sqr', 'decay'),
        rocket         = _rocket_loop(),
        clear          = _seq([523, 659, 784, 1047],                0.10, 0.38),
        gameover       = _seq([440, 330, 275, 220],                 0.18, 0.38),
        win            = _seq([523, 659, 784, 1047, 784, 1047, 1319], 0.12, 0.38),
        wormhole_music = _wormhole_music_loop(),
        hurry          = _hurry_loop(),
        gear_out       = _sweep(260, 110, 2.00, 0.34, 'saw', 'decay'),
        gear_in        = _sweep(120, 280, 2.00, 0.30, 'saw', 'decay'),
        touchdown_tune = _touchdown_tune(),
    )


# ── Camera ────────────────────────────────────────────────────────────────────
class Camera:
    def __init__(self):
        self.x = 0.0;  self.y = 0.0

    def update(self, target_rect):
        self.x += (target_rect.centerx - SCREEN_W * 0.4 - self.x) * 0.12
        self.y += (target_rect.centery - SCREEN_H * 0.5 - self.y) * 0.10

    def world_to_screen(self, rect):
        return pygame.Rect(int(rect.x - self.x), int(rect.y - self.y), rect.w, rect.h)

    def wts_xy(self, x, y):
        return int(x - self.x), int(y - self.y)


# ── Particle ──────────────────────────────────────────────────────────────────
class Particle:
    __slots__ = ("x","y","vx","vy","color","life","max_life","size")
    def __init__(self, x, y, color, vx=None, vy=None, size=4, life=30):
        self.x=float(x); self.y=float(y)
        self.vx=vx if vx is not None else random.uniform(-3.0,3.0)
        self.vy=vy if vy is not None else random.uniform(-4.5,-0.5)
        self.color=color; self.life=life; self.max_life=life; self.size=size
    def update(self):
        self.x+=self.vx; self.y+=self.vy; self.vy+=0.15; self.vx*=0.97; self.life-=1
    def draw(self, surf, cam):
        a=self.life/self.max_life; r=max(1,int(self.size*a))
        c=tuple(int(ch*a) for ch in self.color)
        sx,sy=cam.wts_xy(self.x,self.y)
        pygame.draw.circle(surf, c, (sx,sy), r)


# ── Platform ──────────────────────────────────────────────────────────────────
class Platform:
    def __init__(self, x, y, w, h=22, moving=False, move_range=110,
                 color=None, spring=False, has_warning=False):
        self.rect       = pygame.Rect(x, y, w, h)
        self.color      = color or (55,75,88)
        self.moving     = moving
        self.origin_x   = float(x)
        self.move_range = move_range
        self.vel        = 1.8 if moving else 0.0
        self.dir        = 1
        self.spring     = spring
        self.has_warning= has_warning
        self.spring_t   = 0.0
        self.dx         = 0   # x displacement this frame (read by player carrier logic)

    def update(self):
        self.dx = 0
        if self.moving:
            old_x = self.rect.x
            self.rect.x += int(self.vel * self.dir)
            if abs(self.rect.x - self.origin_x) >= self.move_range:
                self.dir *= -1
            self.dx = self.rect.x - old_x
        if self.spring:
            self.spring_t += 0.12

    def draw(self, surf, cam):
        r = cam.world_to_screen(self.rect)
        pygame.draw.rect(surf, (0,0,0,50), r.move(3,4), border_radius=7)

        if self.spring:
            col=SPRING_GREEN; hi=lerp_color(SPRING_GREEN,WHITE,0.4)
            dark=lerp_color(SPRING_GREEN,BLACK,0.35)
            pygame.draw.rect(surf, col, r, border_radius=7)
            pygame.draw.rect(surf, hi, (r.x+4,r.y+3,r.w-8,5), border_radius=3)
            pygame.draw.rect(surf, dark, r, 2, border_radius=7)
            seg_w=r.w//7
            pts=[(r.x+i*seg_w, r.y+2+(4 if i%2==0 else 0)) for i in range(8)]
            pygame.draw.lines(surf, WHITE, False, pts, 2)
            for ax in (r.x+r.w//4, r.centerx, r.x+3*r.w//4):
                comp=int(math.sin(self.spring_t)*2)
                pygame.draw.polygon(surf, WHITE, [
                    (ax, r.y-6-comp),(ax-5,r.y-1-comp),(ax+5,r.y-1-comp)])
        else:
            col=self.color; hi=lerp_color(col,WHITE,0.35); dark=lerp_color(col,BLACK,0.40)
            pygame.draw.rect(surf, col, r, border_radius=7)
            pygame.draw.rect(surf, hi, (r.x+4,r.y+3,r.w-8,5), border_radius=3)
            pygame.draw.rect(surf, dark, r, 2, border_radius=7)

        if self.moving:
            ac=(200,200,255); cx,cy=r.centerx,r.centery
            for dx,flip in ((-18,1),(18,-1)):
                pygame.draw.polygon(surf, ac,
                    [(cx+dx,cy),(cx+dx+9*flip,cy-4),(cx+dx+9*flip,cy+4)])

        if self.has_warning:
            wx,wy=r.right-14, r.y-22
            pts=[(wx,wy-10),(wx+10,wy),(wx,wy+10),(wx-10,wy)]
            pygame.draw.polygon(surf, WARN_YELLOW, pts)
            pygame.draw.polygon(surf, (180,140,0), pts, 2)
            font=pygame.font.Font(None,18)
            lbl=font.render("🚀",True,BLACK)
            surf.blit(lbl,(wx-lbl.get_width()//2,wy-lbl.get_height()//2))


# ── Gem ───────────────────────────────────────────────────────────────────────
GEM_COLORS=[(255,90,90),(90,255,130),(90,130,255),(255,200,80),(220,80,255)]

class Gem:
    SIZE=9
    def __init__(self,x,y):
        self.base_y=float(y); self.x=float(x)
        self.t=random.uniform(0,math.tau); self.color=random.choice(GEM_COLORS)
        self.collected=False
        self.rect=pygame.Rect(int(x)-self.SIZE,int(y)-self.SIZE,self.SIZE*2,self.SIZE*2)
    def update(self):
        self.t+=0.06; self.rect.y=int(self.base_y+math.sin(self.t)*5)-self.SIZE
    def draw(self,surf,cam):
        if self.collected: return
        r=cam.world_to_screen(self.rect); cx,cy=r.centerx,r.centery; s=self.SIZE
        pts=[(cx,cy-s),(cx+int(s*.65),cy),(cx,cy+s),(cx-int(s*.65),cy)]
        g=pygame.Surface((s*4,s*4),pygame.SRCALPHA)
        pygame.draw.ellipse(g,(*self.color,40),(0,0,s*4,s*4)); surf.blit(g,(cx-s*2,cy-s*2))
        pygame.draw.polygon(surf,self.color,pts)
        hi=lerp_color(self.color,WHITE,0.6)
        pygame.draw.polygon(surf,hi,[(cx,cy-s),(cx+int(s*.35),cy-int(s*.3)),(cx,cy)])


# ── FuelCanister ──────────────────────────────────────────────────────────────
class FuelCanister:
    W,H=14,22
    def __init__(self,x,y):
        self.base_y=float(y); self.x=float(x)
        self.t=random.uniform(0,math.tau); self.collected=False
        self.rect=pygame.Rect(int(x)-self.W//2,int(y)-self.H,self.W,self.H)
    def update(self):
        self.t+=0.05; self.rect.y=int(self.base_y)-self.H+int(math.sin(self.t)*5)
    def draw(self,surf,cam):
        if self.collected: return
        r=cam.world_to_screen(self.rect); cx=r.centerx
        g=pygame.Surface((r.w+22,r.h+22),pygame.SRCALPHA)
        p=int(55+30*math.sin(self.t*2))
        pygame.draw.ellipse(g,(*FUEL_ORANGE,p),(0,0,r.w+22,r.h+22)); surf.blit(g,(r.x-11,r.y-11))
        body=pygame.Rect(r.x,r.y+4,r.w,r.h-8)
        pygame.draw.rect(surf,(200,90,20),body,border_radius=4)
        pygame.draw.rect(surf,FUEL_ORANGE,body,2,border_radius=4)
        pygame.draw.rect(surf,(255,180,80),(r.x+3,r.y+6,r.w-6,4),border_radius=2)
        pygame.draw.ellipse(surf,(220,110,30),(r.x+1,r.y,r.w-2,8))
        pygame.draw.rect(surf,(160,70,10),(cx-3,r.bottom-4,6,6),border_radius=2)
        fl=random.randint(2,4)
        for fi in range(3):
            pygame.draw.circle(surf,(255,200,50) if fi==1 else FUEL_ORANGE,
                               (cx-1+fi,r.bottom+fl),fl-fi)
        font=pygame.font.Font(None,16)
        lbl=font.render("FUEL",True,WHITE); surf.blit(lbl,(cx-lbl.get_width()//2,r.y+7))


# ── Portal ────────────────────────────────────────────────────────────────────
class Portal:
    W,H=44,62
    def __init__(self,x,y):
        self.cx=x; self.cy=y
        self.rect=pygame.Rect(x-self.W//2,y-self.H,self.W,self.H); self.t=0.0
    def update(self): self.t+=0.05
    def draw(self,surf,cam):
        sx,sy=cam.wts_xy(self.cx,self.cy); t=self.t
        for i in range(4,0,-1):
            rx=int(self.W*.55+i*5+math.sin(t+i)*3); ry=int(self.H*.55+i*5+math.sin(t+i)*2)
            gs=pygame.Surface((rx*2+4,ry*2+4),pygame.SRCALPHA)
            pygame.draw.ellipse(gs,(*PORTAL_CYAN,18*i),(0,0,rx*2+4,ry*2+4))
            surf.blit(gs,(sx-rx-2,sy-self.H//2-ry-2))
        fr=cam.world_to_screen(self.rect)
        pygame.draw.ellipse(surf,PORTAL_CYAN,fr,3)
        inner=pygame.Rect(fr.x+6,fr.y+6,fr.w-12,fr.h-12)
        pygame.draw.ellipse(surf,lerp_color(PORTAL_CYAN,WHITE,0.3+0.2*math.sin(t*2)),inner)
        for i in range(8):
            angle=t*1.5+i*math.tau/8
            pygame.draw.circle(surf,WHITE,(sx+int(math.cos(angle)*(self.W*.7)),
                                          sy-self.H//2+int(math.sin(angle)*(self.H*.7))),2)
        font=pygame.font.Font(None,22); lbl=font.render("EXIT",True,PORTAL_CYAN)
        surf.blit(lbl,(sx-lbl.get_width()//2,fr.bottom+5))


# ── Enemy ─────────────────────────────────────────────────────────────────────
class Enemy:
    W,H=30,30
    def __init__(self,x,y,plat,speed=1.6):
        self.rect=pygame.Rect(x,y,self.W,self.H); self.plat=plat
        self.vel=speed; self.dir=1; self.alive=True; self.t=0.0
    def update(self):
        if not self.alive: return
        self.t+=0.12; self.rect.x+=int(self.vel*self.dir)
        if self.rect.right>self.plat.rect.right: self.rect.right=self.plat.rect.right; self.dir=-1
        elif self.rect.left<self.plat.rect.left: self.rect.left=self.plat.rect.left; self.dir=1
    def draw(self,surf,cam):
        if not self.alive: return
        r=cam.world_to_screen(self.rect); cx=r.centerx; sq=int(math.sin(self.t)*2)
        pygame.draw.ellipse(surf,ENEMY_PINK,pygame.Rect(r.x,r.y+sq,r.w,r.h-sq))
        eo=5*self.dir
        pygame.draw.circle(surf,WHITE,(cx+eo,r.y+10),6)
        pygame.draw.circle(surf,BLACK,(cx+eo+self.dir,r.y+10),3)
        pygame.draw.circle(surf,WHITE,(cx+eo-2,r.y+8),1)
        for i in range(4):
            tx=r.x+(i+1)*r.w//5; ty=r.bottom+int(math.sin(self.t*2+i*.8)*5)
            pygame.draw.line(surf,lerp_color(ENEMY_PINK,BLACK,0.2),(tx,r.bottom-2),(tx,ty+6),2)


# ── Player ────────────────────────────────────────────────────────────────────
class Player:
    W,H=28,36
    def __init__(self,x,y):
        self.rect=pygame.Rect(x,y,self.W,self.H)
        self.vx=0.0; self.vy=0.0; self.on_ground=False; self.jumps=2
        self.facing=1; self.hp=3; self.inv=0; self.dead=False; self.walk_t=0.0
        self.fuel=30.0; self.boosting=False
        self.rocket_hold = 0    # frames Space has been held in-air (gate for ignition)
        self.carrier: Platform | None = None   # platform currently stood on
        # Sound event flags – read & cleared each frame by Game._update
        self.snd_land   = False
        self.snd_spring = False

    def jump(self, particles):
        if self.jumps > 0:
            power = JUMP_POWER if self.jumps == 2 else DOUBLE_JUMP
            self.vy=power; self.jumps-=1
            col=(180,180,255) if self.jumps==1 else (255,180,80)
            for _ in range(10):
                particles.append(Particle(self.rect.centerx,self.rect.bottom,col,life=22))
            return 1 if self.jumps==1 else 2   # which jump number was consumed
        return 0

    def hit(self, particles):
        if self.inv>0: return
        self.hp-=1; self.inv=90; self.vy=-6
        for _ in range(18):
            particles.append(Particle(self.rect.centerx,self.rect.centery,
                                      (255,80,80),size=5,life=28))
        if self.hp<=0: self.dead=True

    def update(self, platforms, particles, wind_force=0.0):
        if self.inv>0: self.inv-=1

        # Ride moving platform: apply its x displacement before anything else
        if self.carrier is not None and self.on_ground:
            self.rect.x += self.carrier.dx

        keys=pygame.key.get_pressed(); moving=False
        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            self.vx=-PLAYER_SPEED; self.facing=-1; moving=True
        elif keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            self.vx=PLAYER_SPEED; self.facing=1; moving=True
        else:
            self.vx*=0.72
        if moving: self.walk_t+=0.22

        # Horizontal wind drift (always applied, both ground and air)
        self.vx += wind_force

        self.vy=min(self.vy+GRAVITY,MAX_FALL)

        # Rocket boost – must hold Space for ROCKET_DELAY frames before ignition
        holding=(keys[pygame.K_SPACE] or keys[pygame.K_UP] or keys[pygame.K_w])
        if holding and not self.on_ground:
            self.rocket_hold = min(self.rocket_hold + 1, ROCKET_DELAY + 60)
        else:
            self.rocket_hold = 0

        self.boosting = (holding and self.fuel > 0
                         and not self.on_ground
                         and self.rocket_hold >= ROCKET_DELAY)
        if self.boosting:
            self.fuel=max(0.0,self.fuel-ROCKET_DRAIN); self.vy-=ROCKET_THRUST
            px=self.rect.right-3 if self.facing==1 else self.rect.left+3
            ny=self.rect.y+30
            for _ in range(3):
                particles.append(Particle(px+random.randint(-3,3),ny+random.randint(0,4),
                    random.choice([(255,200,50),(255,130,20),(255,60,0)]),
                    vx=random.uniform(-1.0,1.0),vy=random.uniform(1.5,4.0),
                    size=random.randint(3,6),life=18))

        self.rect.x+=int(self.vx)
        for p in platforms:
            if self.rect.colliderect(p.rect):
                if self.vx>0: self.rect.right=p.rect.left
                else:         self.rect.left=p.rect.right
                self.vx=0

        prev_ground=self.on_ground; self.on_ground=False; self.carrier=None
        self.rect.y+=int(self.vy)
        for p in platforms:
            if self.rect.colliderect(p.rect):
                if self.vy>=0:
                    self.rect.bottom=p.rect.top
                    if p.spring and self.vy>1:
                        self.vy=-SPRING_POWER; self.jumps=2; self.snd_spring=True
                        for _ in range(14):
                            particles.append(Particle(self.rect.centerx,self.rect.bottom,
                                SPRING_GREEN,vy=random.uniform(-5,-1),life=25))
                    else:
                        self.vy=1  # keep pressing into ground so collision fires every frame
                        if not self.on_ground:
                            self.on_ground=True; self.jumps=2
                            if not prev_ground: self.snd_land=True
                        self.carrier=p   # track which platform we're standing on
                else:
                    self.rect.top=p.rect.bottom; self.vy=0

    def draw(self, surf, cam):
        r=cam.world_to_screen(self.rect)
        if self.inv>0 and (self.inv//5)%2: return
        cx=r.centerx; f=self.facing

        leg_col=lerp_color(PLAYER_SUIT,BLACK,0.28)
        sw=int(math.sin(self.walk_t)*5) if abs(self.vx)>0.3 else 0
        pygame.draw.rect(surf,leg_col,(cx-10,r.bottom-12+sw,9,13))
        pygame.draw.rect(surf,leg_col,(cx+1,r.bottom-12-sw,9,13))

        pack_x=(r.right-6) if f==1 else r.x-2; noz_cx=pack_x+4; noz_y=r.y+30
        pygame.draw.rect(surf,(70,70,100),(pack_x,r.y+12,8,20),border_radius=3)
        fc=lerp_color((255,60,20),(100,255,80),max(0.0,self.fuel/FUEL_MAX))
        pygame.draw.rect(surf,fc,(pack_x+1,r.y+14,6,3),border_radius=1)
        pygame.draw.rect(surf,(50,50,70),(pack_x+1,noz_y,6,5),border_radius=2)
        if self.fuel>0 and not self.boosting:
            if not self.on_ground and self.rocket_hold>0:
                # charging: glow pulses faster as ignition approaches
                charge=min(self.rocket_hold/ROCKET_DELAY,1.0)
                t_ms=pygame.time.get_ticks()*0.001
                pulse=0.5+0.5*math.sin(t_ms*(4.0+charge*8.0)*math.tau)
                gr=max(2,int(2+charge*3+pulse*2))
                gc=lerp_color((255,100,0),(255,255,80),charge*pulse)
                pygame.draw.circle(surf,gc,(noz_cx,noz_y+6),gr)
            else:
                pygame.draw.circle(surf,(255,160,40),(noz_cx,noz_y+6),2)
        if self.boosting:
            for fi in range(5):
                flen=random.randint(6,16); fx=noz_cx+random.randint(-4,4)
                pygame.draw.circle(surf,
                    random.choice([(255,230,80),(255,150,20),(255,60,0),WHITE]),
                    (fx,noz_y+4+flen),random.randint(2,5))

        body_r=pygame.Rect(r.x+2,r.y+13,r.w-4,r.h-20)
        pygame.draw.rect(surf,PLAYER_SUIT,body_r,border_radius=5)
        pygame.draw.rect(surf,lerp_color(PLAYER_SUIT,WHITE,0.25),
                         (body_r.x+3,body_r.y+2,body_r.w-6,5),border_radius=3)
        arm_x=r.right-4 if f==1 else r.x-2
        pygame.draw.rect(surf,lerp_color(PLAYER_SUIT,BLACK,0.2),(arm_x,r.y+14,6,12),border_radius=3)
        pygame.draw.ellipse(surf,HELMET_BLUE,pygame.Rect(r.x+3,r.y,r.w-6,18))
        pygame.draw.ellipse(surf,VISOR_GLOW,pygame.Rect(r.x+7,r.y+3,r.w-14,12))
        pygame.draw.line(surf,WHITE,(r.x+9,r.y+5),(r.x+14,r.y+5),2)

        if not self.on_ground and self.vy<-2 and not self.boosting:
            for _ in range(2):
                jx=r.centerx+random.randint(-3,3); jy=r.bottom+random.randint(0,5)
                pygame.draw.circle(surf,random.choice([(255,160,50),(255,220,100)]),(jx,jy),
                                   random.randint(1,3))


# ── Level ─────────────────────────────────────────────────────────────────────
class Level:
    def __init__(self, num):
        self.num=num; self.theme=LEVEL_THEMES[min(num,4)]
        self.platforms:      list[Platform]    = []
        self.gems:           list[Gem]          = []
        self.fuel_canisters: list[FuelCanister] = []
        self.enemies:        list[Enemy]        = []
        self.portal:         Portal
        self.spawn=(80,460); self._build(num)

    def _build(self, num):
        rng=random.Random(num*31337); tc=self.theme['plat']
        ground=Platform(0,520,360,28,color=tc[0]); self.platforms.append(ground)
        for gx in (70,140,220): self.gems.append(Gem(gx,500))
        cx,cy=ground.rect.right,ground.rect.top
        for seg in LEVEL_PLANS.get(min(num,4),LEVEL_PLANS[4]):
            cx,cy=getattr(self,f'_seg_{seg}')(rng,cx,cy,tc)
        last=self.platforms[-1]; self.portal=Portal(last.rect.centerx,last.rect.top)

    def _plat(self,x,y,w,tc,**kw):
        p=Platform(x,y,w,color=random.choice(tc),**kw); self.platforms.append(p); return p
    def _gems_on(self,p,n):
        for i in range(n): self.gems.append(Gem(p.rect.x+(i+1)*p.rect.w//(n+1),p.rect.top))
    def _fuel_at(self,x,y): self.fuel_canisters.append(FuelCanister(x,y))
    def _enemy_on(self,p,speed=1.6):
        self.enemies.append(Enemy(p.rect.x+p.rect.w//3,p.rect.top-Enemy.H,p,speed=speed))

    def _seg_easy(self,rng,cx,cy,tc):
        for _ in range(3):
            cx+=rng.randint(90,150); cy=max(200,min(510,cy+rng.randint(-50,30)))
            p=self._plat(cx,cy,rng.randint(110,200),tc); self._gems_on(p,rng.randint(1,2))
        return cx+rng.randint(110,200),cy

    def _seg_normal(self,rng,cx,cy,tc):
        last=None
        for i in range(rng.randint(3,4)):
            cx+=rng.randint(110,180); cy=max(180,min(500,cy+rng.randint(-80,50)))
            p=self._plat(cx,cy,rng.randint(100,180),tc); self._gems_on(p,rng.randint(1,3)); last=p
        if last: self._enemy_on(last)
        return cx+rng.randint(110,180),cy

    def _seg_spring_intro(self,rng,cx,cy,tc):
        cx+=rng.randint(100,150); p=self._plat(cx,cy,120,tc); self._gems_on(p,1)
        cx+=160; self._plat(cx,cy,90,tc,spring=True)
        cx+=rng.randint(100,160); shelf_y=max(120,cy-240)
        p=self._plat(cx,shelf_y,150,tc); self._gems_on(p,4); self._fuel_at(p.rect.centerx,p.rect.top)
        return cx+200,min(cy,shelf_y+130)

    def _seg_spring_chain(self,rng,cx,cy,tc):
        for i in range(3):
            cx+=rng.randint(130,190); self._plat(cx,cy,80,tc,spring=True)
            cx+=rng.randint(90,140); cy=max(100,cy-rng.randint(160,220))
            p=self._plat(cx,cy,120,tc); self._gems_on(p,2)
            if i==1: self._fuel_at(p.rect.centerx,p.rect.top)
        return cx+150,cy

    def _seg_fuel_gap(self,rng,cx,cy,tc):
        gap=rng.randint(440,500)
        dep=self._plat(cx,cy,rng.randint(110,160),tc,has_warning=True); self._gems_on(dep,2)
        for frac in (0.25,0.50,0.75):
            self._fuel_at(cx+dep.rect.w+int(gap*frac), cy-rng.randint(20,70))
        arr_x=cx+dep.rect.w+gap; arr_y=cy-rng.randint(0,50)
        arr=self._plat(arr_x,arr_y,rng.randint(120,180),tc); self._gems_on(arr,3)
        return arr_x+arr.rect.w+80,arr_y

    def _seg_fuel_gap_hard(self,rng,cx,cy,tc):
        gap=rng.randint(520,600)
        dep=self._plat(cx,cy,rng.randint(100,140),tc,has_warning=True); self._gems_on(dep,1)
        self._fuel_at(cx+dep.rect.w+gap//3,      cy-rng.randint(10,40))
        self._fuel_at(cx+dep.rect.w+2*gap//3,    cy-rng.randint(60,120))
        arr_x=cx+dep.rect.w+gap; arr_y=max(100,cy-rng.randint(60,120))
        arr=self._plat(arr_x,arr_y,rng.randint(120,170),tc); self._gems_on(arr,4)
        return arr_x+arr.rect.w+80,arr_y

    def _seg_climb(self,rng,cx,cy,tc):
        for _ in range(5):
            cx+=rng.randint(80,130); cy=max(100,cy-rng.randint(80,120))
            p=self._plat(cx,cy,rng.randint(90,150),tc); self._gems_on(p,rng.randint(1,2))
        self._fuel_at(self.platforms[-1].rect.centerx,self.platforms[-1].rect.top)
        return cx+150,cy

    def _seg_vertical_shaft(self,rng,cx,cy,tc):
        base_x=cx+60; side=1
        for i in range(6):
            px=base_x+side*rng.randint(30,70); cy=max(80,cy-rng.randint(100,140))
            p=self._plat(px,cy,rng.randint(80,130),tc); self._gems_on(p,1)
            if i==2: self._fuel_at(p.rect.centerx,p.rect.top)
            side*=-1
        self._fuel_at(self.platforms[-1].rect.centerx,self.platforms[-1].rect.top-10)
        return base_x+rng.randint(150,250),cy

    def _seg_moving(self,rng,cx,cy,tc):
        speed=1.4+self.num*0.15
        for _ in range(rng.randint(4,5)):
            cx+=rng.randint(100,160); cy=max(180,min(490,cy+rng.randint(-70,60)))
            p=self._plat(cx,cy,rng.randint(90,150),tc,moving=True,move_range=rng.randint(70,140))
            p.vel=speed+rng.uniform(-0.3,0.3); self._gems_on(p,rng.randint(1,2))
        return cx+150,cy

    def _seg_enemy_cluster(self,rng,cx,cy,tc):
        cx+=rng.randint(100,160); cy=max(200,min(490,cy+rng.randint(-40,40)))
        w=rng.randint(280,380); p=self._plat(cx,cy,w,tc); self._gems_on(p,5)
        speed=1.4+self.num*0.1
        for _ in range(2+self.num//2): self._enemy_on(p,speed=speed+rng.uniform(-0.2,0.2))
        self._fuel_at(cx+w//2,cy); return cx+w+100,cy

    def _seg_enemy_dense(self,rng,cx,cy,tc):
        for _ in range(3):
            cx+=rng.randint(80,130); cy=max(180,min(500,cy+rng.randint(-60,40)))
            p=self._plat(cx,cy,rng.randint(180,260),tc); self._gems_on(p,3)
            for _ in range(2): self._enemy_on(p,speed=2.0+rng.uniform(0,0.5))
        return cx+150,cy

    def _seg_moving_gauntlet(self,rng,cx,cy,tc):
        speed=2.0+self.num*0.1
        for i in range(5):
            cx+=rng.randint(110,160); cy=max(180,min(480,cy+rng.randint(-70,60)))
            p=self._plat(cx,cy,rng.randint(100,160),tc,moving=True,move_range=rng.randint(60,120))
            p.vel=speed+rng.uniform(-0.3,0.3); self._gems_on(p,rng.randint(1,2))
            if i%2==0: self._enemy_on(p,speed=1.8+rng.uniform(0,0.4))
        return cx+150,cy

    def _seg_reward(self,rng,cx,cy,tc):
        for _ in range(3):
            cx+=rng.randint(80,130); cy=max(200,min(490,cy+rng.randint(-30,20)))
            p=self._plat(cx,cy,rng.randint(120,180),tc); self._gems_on(p,3)
        self._fuel_at(self.platforms[-1].rect.centerx,self.platforms[-1].rect.top)
        return cx+150,cy


# ── HUD helpers ───────────────────────────────────────────────────────────────
def draw_heart(surf, cx, cy, filled):
    col=(220,50,50) if filled else (60,25,25)
    pygame.draw.circle(surf,col,(cx-5,cy),7); pygame.draw.circle(surf,col,(cx+5,cy),7)
    pygame.draw.polygon(surf,col,[(cx-12,cy+2),(cx+12,cy+2),(cx,cy+16)])
    if filled: pygame.draw.circle(surf,lerp_color(col,WHITE,0.4),(cx-4,cy-2),3)


# ── Wormhole: Ship ────────────────────────────────────────────────────────────
class WormholeShip:
    W, H = 38, 22
    GEAR_HITBOX_EXTRA = 12

    def __init__(self):
        self.x   = 210.0
        self.y   = float(SCREEN_H // 2)
        self.vx  = 0.0
        self.vy  = 0.0
        self.hp  = 3
        self.inv = 0        # invincibility frames after wall hit
        self.alive    = True
        self.snd_hit  = False
        self._sparks: list = []   # (x,y,vx,vy,life,col) screen-space sparks
        # Level 6 landing mode state
        self.landing_mode  = False
        self.landing_thrust= False
        self.gear_deployed = False
        self.gear_anim     = 0.0
        self.angle         = 0.0
        self.ang_v         = 0.0
        self.landed        = False
        self.snd_gear_out  = False
        self.snd_gear_in   = False

    @property
    def rect(self):
        r = pygame.Rect(int(self.x - self.W//2), int(self.y - self.H//2), self.W, self.H)
        if self.landing_mode and self.gear_anim > 0.02:
            # Landing gear contributes to collision bounds in docking mode.
            ex = int(4 * self.gear_anim)
            eh = int(self.GEAR_HITBOX_EXTRA * self.gear_anim)
            return pygame.Rect(r.x - ex, r.y, r.w + ex * 2, r.h + eh)
        return r

    def update(self, grav_vec, keys_held):
        if self.landing_mode:
            return
        THRUST = 0.30
        if keys_held[pygame.K_UP]    or keys_held[pygame.K_w] or keys_held[pygame.K_SPACE]:
            self.vy -= THRUST
        if keys_held[pygame.K_DOWN]  or keys_held[pygame.K_s]:
            self.vy += THRUST
        if keys_held[pygame.K_LEFT]  or keys_held[pygame.K_a]:
            self.vx -= THRUST
        if keys_held[pygame.K_RIGHT] or keys_held[pygame.K_d]:
            self.vx += THRUST
        gx, gy = grav_vec
        self.vx += gx
        self.vy += gy
        self.vx *= 0.96   # slight damping
        self.vy *= 0.96
        MAX_V = 7.0
        self.vx = max(-MAX_V, min(MAX_V, self.vx))
        self.vy = max(-MAX_V, min(MAX_V, self.vy))
        self.x  = max(self.W, min(SCREEN_W - self.W, self.x + self.vx))
        self.y  = max(self.H, min(SCREEN_H - self.H, self.y + self.vy))
        if self.inv > 0: self.inv -= 1
        # Update engine sparks
        for sp in self._sparks:
            sp[0] += sp[2]; sp[1] += sp[3]; sp[4] -= 1
        self._sparks = [sp for sp in self._sparks if sp[4] > 0]
        # Emit new engine sparks when thrusting
        speed = math.hypot(self.vx, self.vy)
        if speed > 0.4:
            for _ in range(2):
                ex = self.x - self.W//2 + random.randint(-3, 3)
                ey = self.y + random.randint(-4, 4)
                evx = -speed * 0.6 + random.uniform(-1.5, 1.5)
                evy = random.uniform(-1.0, 1.0)
                ec  = random.choice([(255,160,40),(255,80,10),(220,220,100),(180,60,0)])
                self._sparks.append([ex, ey, evx, evy, random.randint(8, 18), ec])

    def toggle_gear(self):
        if self.landing_mode and not self.landed:
            self.gear_deployed = not self.gear_deployed
            if self.gear_deployed:
                self.snd_gear_out = True
            else:
                self.snd_gear_in = True

    def update_landing(self, keys_held):
        if not self.landing_mode or not self.alive or self.landed:
            self.landing_thrust = False
            return
        ROT_ACC      = 0.0038
        MAIN_THRUST  = 0.12
        GRAV_LAND    = 0.032

        if keys_held[pygame.K_LEFT] or keys_held[pygame.K_a]:
            self.ang_v -= ROT_ACC
        if keys_held[pygame.K_RIGHT] or keys_held[pygame.K_d]:
            self.ang_v += ROT_ACC
        self.ang_v *= 0.985
        self.ang_v = max(-0.09, min(0.09, self.ang_v))
        self.angle += self.ang_v
        while self.angle > math.pi:
            self.angle -= math.tau
        while self.angle < -math.pi:
            self.angle += math.tau

        self.landing_thrust = bool(keys_held[pygame.K_UP] or keys_held[pygame.K_w] or
                                   keys_held[pygame.K_SPACE])
        if self.landing_thrust:
            ax = math.sin(self.angle) * MAIN_THRUST
            ay = -math.cos(self.angle) * MAIN_THRUST
            self.vx += ax
            self.vy += ay

        self.vy += GRAV_LAND
        self.vx *= 0.995
        self.vy *= 0.995
        self.vx = max(-5.0, min(5.0, self.vx))
        self.vy = max(-6.0, min(6.0, self.vy))
        self.x += self.vx
        self.y += self.vy
        self.x = max(self.W, min(SCREEN_W - self.W, self.x))
        self.y = max(self.H, min(SCREEN_H - self.H, self.y))
        target = 1.0 if self.gear_deployed else 0.0
        gear_step = 1.0 / (FPS * 2.0)  # 2 seconds for full travel
        if self.gear_anim < target:
            self.gear_anim = min(target, self.gear_anim + gear_step)
        elif self.gear_anim > target:
            self.gear_anim = max(target, self.gear_anim - gear_step)

    def hit(self):
        if self.inv > 0: return
        self.hp      -= 1
        self.inv      = 80
        self.snd_hit  = True
        if self.hp <= 0: self.alive = False

    def draw(self, surf):
        if self.landing_mode:
            cx, cy = int(self.x), int(self.y)
            ship_surf = pygame.Surface((80, 80), pygame.SRCALPHA)
            ox, oy = 40, 40
            body_col = (220, 230, 250)
            dark_col = (110, 120, 145)
            # Hull with nose at top when angle=0
            hull = [(ox, oy-19), (ox+12, oy-6), (ox+12, oy+18),
                    (ox-12, oy+18), (ox-12, oy-6)]
            pygame.draw.polygon(ship_surf, body_col, hull)
            pygame.draw.polygon(ship_surf, lerp_color(body_col, WHITE, 0.35), hull, 1)
            pygame.draw.ellipse(ship_surf, HELMET_BLUE, (ox-7, oy-14, 14, 10))
            pygame.draw.rect(ship_surf, dark_col, (ox-15, oy+5, 30, 12), border_radius=4)

            # Animated gear extension/retraction.
            g = self.gear_anim
            leg_drop = int(5 + 8 * g)
            leg_out  = int(10 + 7 * g)
            ski_w    = int(5 + 5 * g)
            c_leg = (200, 200, 210) if g > 0.15 else (120, 120, 130)
            c_ski = (255, 220, 120) if g > 0.40 else (135, 130, 125)
            pygame.draw.line(ship_surf, c_leg, (ox-10, oy+16), (ox-leg_out, oy+16+leg_drop), 3 if g > 0.25 else 2)
            pygame.draw.line(ship_surf, c_leg, (ox+10, oy+16), (ox+leg_out, oy+16+leg_drop), 3 if g > 0.25 else 2)
            pygame.draw.line(ship_surf, c_ski, (ox-leg_out-ski_w, oy+16+leg_drop),
                             (ox-leg_out+ski_w, oy+16+leg_drop), 3 if g > 0.35 else 2)
            pygame.draw.line(ship_surf, c_ski, (ox+leg_out-ski_w, oy+16+leg_drop),
                             (ox+leg_out+ski_w, oy+16+leg_drop), 3 if g > 0.35 else 2)

            if self.landing_thrust and self.alive and not self.landed:
                for _ in range(3):
                    fx = ox + random.randint(-5, 5)
                    fl = random.randint(8, 17)
                    pygame.draw.circle(ship_surf,
                        random.choice([(255,230,90), (255,170,50), (255,90,30), WHITE]),
                        (fx, oy+22+fl), random.randint(2, 4))

            rot = pygame.transform.rotozoom(ship_surf, -math.degrees(self.angle), 1.0)
            rr = rot.get_rect(center=(cx, cy))
            surf.blit(rot, rr)
            return
        # Engine sparks behind ship
        for sp in self._sparks:
            a = sp[4] / 18
            pygame.draw.circle(surf, sp[5], (int(sp[0]), int(sp[1])), max(1, int(3*a)))
        if self.inv > 0 and (self.inv // 5) % 2: return
        cx, cy = int(self.x), int(self.y)
        hw, hh = self.W // 2, self.H // 2
        col = (210, 228, 255)
        # Arrow-shaped hull pointing right
        hull = [
            (cx + hw,      cy         ),  # nose
            (cx - hw + 10, cy - hh    ),  # top-rear
            (cx - hw,      cy - hh + 5),  # top-engine
            (cx - hw,      cy + hh - 5),  # bot-engine
            (cx - hw + 10, cy + hh    ),  # bot-rear
        ]
        pygame.draw.polygon(surf, col, hull)
        pygame.draw.polygon(surf, lerp_color(col, WHITE, 0.4), hull, 1)
        # Cockpit dome
        pygame.draw.ellipse(surf, HELMET_BLUE, (cx - 2, cy - 7, 16, 14))
        pygame.draw.ellipse(surf, VISOR_GLOW,  (cx + 0, cy - 5, 11, 10))
        pygame.draw.line(surf, WHITE, (cx + 1, cy - 4), (cx + 6, cy - 4), 1)
        # Engine glow (two nozzles at rear)
        ec = (255, 140, 40) if math.hypot(self.vx, self.vy) > 0.4 else (180, 60, 20)
        pygame.draw.circle(surf, ec, (cx - hw + 2, cy - hh + 6), 4)
        pygame.draw.circle(surf, ec, (cx - hw + 2, cy + hh - 6), 4)
        pygame.draw.circle(surf, WHITE, (cx - hw + 2, cy - hh + 6), 2)
        pygame.draw.circle(surf, WHITE, (cx - hw + 2, cy + hh - 6), 2)


# ── Wormhole: Tunnel ──────────────────────────────────────────────────────────
class WormholeTunnel:
    SEG_W     = 20    # world pixels per segment
    TOTAL_LEN = {4: 10000, 5: 13000, 6: 4200}

    def __init__(self, level_num):
        self.level_num  = level_num
        self.scroll     = 0.0
        self.speed      = 2.5
        self.max_speed  = 5.5
        self._total     = self.TOTAL_LEN.get(level_num, 10000)
        self._segs: list = []
        self._gen_ahead(800)
        # Streaming speed lines: (screen_x, screen_y, length, alpha)
        self._lines = [(float(random.randint(0, SCREEN_W)),
                        float(random.randint(20, SCREEN_H - 20)),
                        random.randint(18, 65),
                        random.randint(35, 90)) for _ in range(28)]

    def _gen_one(self, idx):
        t = idx * self.SEG_W * 0.001
        cy = SCREEN_H // 2
        cy += math.sin(t * 2.1) * 65 + math.sin(t * 4.7 + 1.3) * 28
        if self.level_num == 5:
            cy += math.sin(t * 8.1 + 2.7) * 35   # more erratic
        elif self.level_num == 6:
            cy += math.sin(t * 5.1 + 0.7) * 18
        cy = max(110, min(SCREEN_H - 110, cy))
        progress  = min(1.0, idx * self.SEG_W / self._total)
        base_hw   = (165 - progress * 55) if self.level_num == 4 else (125 - progress * 45)
        base_hw  += math.sin(t * 3.3) * 18
        hw = max(68, base_hw)
        r = int(55  + 80  * abs(math.sin(t * 0.8)))
        g = int(8   + 45  * abs(math.sin(t * 0.5 + 1.0)))
        b = int(115 + 105 * abs(math.sin(t * 0.6 + 2.0)))
        return (cy, hw, (r, g, b))

    def _gen_ahead(self, n):
        start = len(self._segs)
        for i in range(n): self._segs.append(self._gen_one(start + i))

    def _lookup(self, world_x):
        idx  = int(world_x / self.SEG_W)
        frac = (world_x % self.SEG_W) / self.SEG_W
        while idx + 2 >= len(self._segs): self._gen_ahead(100)
        idx  = max(0, idx)
        c0, hw0, _ = self._segs[idx]
        c1, hw1, _ = self._segs[idx + 1]
        return c0 + (c1 - c0) * frac, hw0 + (hw1 - hw0) * frac

    def update(self):
        self.scroll += self.speed
        self.speed   = min(self.speed + 0.0012, self.max_speed)
        # Advance speed lines
        for i, (lx, ly, ll, la) in enumerate(self._lines):
            lx -= self.speed * 2.8
            if lx + ll < 0:
                lx = float(SCREEN_W + random.randint(10, 80))
                ly = float(random.randint(20, SCREEN_H - 20))
            self._lines[i] = (lx, ly, ll, la)

    @property
    def complete(self): return self.scroll >= self._total
    @property
    def progress(self): return min(1.0, self.scroll / self._total)

    def draw(self, surf):
        surf.fill((3, 2, 10))
        STEP = 8
        cols = list(range(0, SCREEN_W + STEP, STEP))
        top_pts = []; bot_pts = []
        for sx in cols:
            cy, hw = self._lookup(sx + self.scroll)
            top_pts.append((sx, int(cy - hw)))
            bot_pts.append((sx, int(cy + hw)))

        # Wormhole interior (dark glowing fill)
        mid_idx = max(0, min(int((SCREEN_W//2 + self.scroll) / self.SEG_W), len(self._segs)-1))
        _, _, seg_col = self._segs[mid_idx]
        int_col = (max(4, seg_col[0]//5), max(2, seg_col[1]//8), max(12, seg_col[2]//3))
        interior = top_pts + list(reversed(bot_pts))
        if len(interior) >= 3:
            pygame.draw.polygon(surf, int_col, interior)

        # Top wall (space above tunnel)
        top_wall = [(cols[0], 0)] + top_pts + [(cols[-1], 0)]
        pygame.draw.polygon(surf, (8, 4, 18), top_wall)
        # Bottom wall
        bot_wall = bot_pts + [(cols[-1], SCREEN_H), (cols[0], SCREEN_H)]
        pygame.draw.polygon(surf, (8, 4, 18), bot_wall)

        # Glowing edge halos (drawn back-to-front, dimmest first)
        for layer in range(5, 0, -1):
            gc = (min(255, seg_col[0] + layer * 8),
                  min(255, seg_col[1] + layer * 4),
                  min(255, seg_col[2] + layer * 10))
            if len(top_pts) >= 2:
                pygame.draw.lines(surf, gc, False, top_pts, layer)
                pygame.draw.lines(surf, gc, False, bot_pts, layer)
        # Bright inner edge
        bright = (min(255, seg_col[0]+160), min(255, seg_col[1]+110), min(255, seg_col[2]+130))
        if len(top_pts) >= 2:
            pygame.draw.lines(surf, bright, False, top_pts, 2)
            pygame.draw.lines(surf, bright, False, bot_pts, 2)

        # Speed lines (inside tunnel only)
        for lx, ly, ll, la in self._lines:
            cy_h, hw_h = self._lookup(lx + self.scroll)
            if cy_h - hw_h + 12 < ly < cy_h + hw_h - 12:
                c = (la, la, min(255, la + 60))
                pygame.draw.line(surf, c, (int(lx), int(ly)), (int(lx + ll), int(ly)), 1)

        # End-goal ring is drawn and controlled by WormholeLevel.


# ── Wormhole: Level controller ────────────────────────────────────────────────
class WormholeLevel:
    # Gravity configs per level_num
    _GRAV = {
        4: ('constant',  0.0,   0.13),   # (mode, base_angle, magnitude)
        5: ('rotating',  0.0,   0.13),   # angle rotates over time
        6: ('constant',  0.0,   0.12),
    }

    def __init__(self, level_num):
        self.level_num = level_num
        self.tunnel    = WormholeTunnel(level_num)
        self.ship      = WormholeShip()
        self._grav_t   = 0.0
        mode, base, mag = self._GRAV.get(level_num, ('constant', math.pi/2, 0.13))
        self._grav_mode  = mode
        self._grav_base  = base
        self._grav_mag   = mag
        # End-goal circle: must be entered to finish wormhole levels.
        self._goal_started  = False
        self._goal_success  = False
        self._goal_failed   = False
        self._goal_radius   = 0.0
        self._goal_shrink   = 0.0
        self._doom_timer    = 0
        self.phase          = "tunnel"
        self.planet_cx      = 650
        self.planet_cy      = 980
        self.planet_r       = 520
        self.landing_pad    = pygame.Rect(560, 500, 230, 16)
        self._align_pad_to_planet()
        self.landing_msg    = ""
        self._land_fx_timer = 0
        self._land_fx_dur   = FPS * 5
        self.snd_touchdown  = False

    def _planet_surface_y(self, x):
        dx = x - self.planet_cx
        inside = max(0.0, self.planet_r * self.planet_r - dx * dx)
        return int(self.planet_cy - math.sqrt(inside))

    def _align_pad_to_planet(self):
        cx = self.landing_pad.centerx
        y = self._planet_surface_y(cx)
        self.landing_pad.y = y - self.landing_pad.h

    def gravity(self):
        if self._grav_mode == 'rotating':
            angle = self._grav_t * 0.28   # full rotation every ~22 seconds
        else:
            angle = math.pi / 2           # constant downward
        return (math.cos(angle) * self._grav_mag,
                math.sin(angle) * self._grav_mag)

    def toggle_landing_gear(self):
        if self.phase == "landing":
            self.ship.toggle_gear()

    def _enter_landing_phase(self):
        self.phase = "landing"
        self.ship.landing_mode = True
        self.ship.gear_deployed = False
        self.ship.gear_anim = 0.0
        self.ship.landed = False
        self.ship.x = float(SCREEN_W * 0.28)
        self.ship.y = float(SCREEN_H * 0.26)
        self.ship.vx = 0.8
        self.ship.vy = 0.2
        self.ship.angle = 0.45
        self.ship.ang_v = 0.0
        self.landing_msg = "Deploy gear (L), keep upright, and land softly."

    def start_landing_phase(self):
        if self.level_num != 6:
            return
        self._goal_started = True
        self._goal_success = True
        self._goal_failed = False
        self._goal_radius = 0.0
        self._enter_landing_phase()

    def _update_tunnel(self, keys_held, particles):
        self._grav_t += 1.0 / FPS
        self.tunnel.update()
        gv = self.gravity()
        self.ship.update(gv, keys_held)

        # Wall collision: sample tunnel at ship's current screen x
        cy, hw = self.tunnel._lookup(self.ship.x + self.tunnel.scroll)
        top_y   = cy - hw + 4
        bot_y   = cy + hw - 4
        ship_t  = self.ship.y - self.ship.H // 2
        ship_b  = self.ship.y + self.ship.H // 2

        if ship_t < top_y or ship_b > bot_y:
            self.ship.hit()
            if ship_t < top_y:
                self.ship.y  = top_y + self.ship.H // 2 + 2
                self.ship.vy = max(0.0, self.ship.vy)
            if ship_b > bot_y:
                self.ship.y  = bot_y - self.ship.H // 2 - 2
                self.ship.vy = min(0.0, self.ship.vy)
            for _ in range(18):
                particles.append(Particle(int(self.ship.x), int(self.ship.y),
                    random.choice([(255,160,50),(255,80,20),(200,200,255)]),
                    size=4, life=36))

        # Start the shrinking exit circle once traversal reaches the end.
        if not self._goal_started and self.tunnel.complete:
            self._goal_started = True
            ring_x = int(SCREEN_W * 0.85)
            _, hw_end = self.tunnel._lookup(ring_x + self.tunnel.scroll)
            self._goal_radius = max(16.0, hw_end * 0.7)
            # Always give the player a full 10 seconds before the circle vanishes.
            self._goal_shrink = self._goal_radius / (FPS * 10.0)

        if self._goal_started and not self._goal_success:
            ring_x = int(SCREEN_W * 0.85)
            ring_y, _ = self.tunnel._lookup(ring_x + self.tunnel.scroll)
            if not self._goal_failed:
                dx = self.ship.x - ring_x
                dy = self.ship.y - ring_y
                if math.hypot(dx, dy) <= self._goal_radius:
                    self._goal_success = True
                    if self.level_num == 6:
                        self._enter_landing_phase()
                else:
                    self._goal_radius = max(0.0, self._goal_radius - self._goal_shrink)
                    if self._goal_radius <= 0.0:
                        self._goal_failed = True

        # Missed circle: trapped in wormhole and slowly dies.
        if self._goal_failed and self.ship.alive:
            self._doom_timer += 1
            if self._doom_timer >= int(FPS * 2.2):
                self._doom_timer = 0
                self.ship.inv = 0
                self.ship.hit()

    def _update_landing(self, keys_held, particles):
        if self.ship.landed:
            self._land_fx_timer = max(0, self._land_fx_timer - 1)
            # Celebration effects: smoke jets + bright spark showers.
            pad = self.landing_pad
            sx = int(self.ship.x)
            sy = int(self.ship.y + self.ship.H * 0.45)
            if self._land_fx_timer % 2 == 0:
                for _ in range(3):
                    particles.append(Particle(
                        sx + random.randint(-10, 10),
                        sy + random.randint(-2, 4),
                        random.choice([(160,170,185),(130,145,165),(190,200,215)]),
                        vx=random.uniform(-0.8, 0.8),
                        vy=random.uniform(-1.9, -0.4),
                        size=random.randint(4, 7),
                        life=random.randint(28, 48)
                    ))
            if self._land_fx_timer % 4 == 0:
                for _ in range(5):
                    particles.append(Particle(
                        random.randint(pad.left + 6, pad.right - 6),
                        pad.top - random.randint(2, 12),
                        random.choice([(255,210,90),(120,255,190),(140,220,255),(255,130,90)]),
                        vx=random.uniform(-2.6, 2.6),
                        vy=random.uniform(-4.2, -1.0),
                        size=random.randint(2, 5),
                        life=random.randint(24, 42)
                    ))
            return

        self.ship.update_landing(keys_held)
        pad = self.landing_pad
        hit_r = self.ship.rect

        # Keep ship in playable area.
        if hit_r.top > SCREEN_H + 70 or hit_r.right < -40 or hit_r.left > SCREEN_W + 40:
            self.ship.alive = False
            return

        # Contact check against landing pad plane.
        touching = (hit_r.bottom >= pad.top and hit_r.right >= pad.left and hit_r.left <= pad.right)
        if not touching:
            return

        speed = math.hypot(self.ship.vx, self.ship.vy)
        upright = abs(self.ship.angle) <= math.radians(12)
        stable_spin = abs(self.ship.ang_v) <= 0.035
        inside_pad = (pad.left + 24) <= self.ship.x <= (pad.right - 24)
        soft = (speed <= 2.05 and abs(self.ship.vy) <= 1.80)
        gear_ok = self.ship.gear_anim >= 0.92

        if gear_ok and upright and stable_spin and inside_pad and soft:
            self.ship.landed = True
            self.ship.landing_thrust = False
            self.ship.vx = 0.0
            self.ship.vy = 0.0
            self.ship.ang_v = 0.0
            self.ship.angle = 0.0
            self.ship.y = (pad.top - self.ship.H * 0.5 -
                           WormholeShip.GEAR_HITBOX_EXTRA)
            self._land_fx_timer = self._land_fx_dur
            self.snd_touchdown = True
            self.landing_msg = "Touchdown confirmed."
        else:
            self.ship.alive = False
            self.ship.snd_hit = True
            for _ in range(24):
                particles.append(Particle(int(self.ship.x), int(self.ship.y),
                    random.choice([(255,200,80), (255,90,40), (220,220,255)]),
                    size=5, life=34))

    def update(self, keys_held, particles):
        if self.phase == "landing":
            self._update_landing(keys_held, particles)
            return
        self._update_tunnel(keys_held, particles)

    @property
    def complete(self):
        if self.level_num == 6:
            return self.ship.landed and self._land_fx_timer <= 0
        return self._goal_success

    def draw(self, surf, cam_zero, particles):
        if self.phase == "landing":
            surf.fill((4, 7, 16))
            t = pygame.time.get_ticks() * 0.001
            for i in range(70):
                sx = (i * 73 + 19) % SCREEN_W
                sy = (i * 41 + 33) % SCREEN_H
                br = int(120 + 90 * math.sin(t + i * 0.7))
                pygame.draw.circle(surf, (br, br, br), (sx, sy), 1 if i % 3 else 2)
            # Planet body beneath the landing platform.
            pygame.draw.circle(surf, (42, 58, 86), (self.planet_cx, self.planet_cy), self.planet_r)
            pygame.draw.circle(surf, (62, 80, 112), (self.planet_cx - 36, self.planet_cy - 24),
                               self.planet_r - 34, 24)
            pygame.draw.circle(surf, (84, 108, 148), (self.planet_cx - 72, self.planet_cy - 50),
                               self.planet_r - 72, 14)
            for ox, oy, rr in ((-210, -132, 34), (-40, -98, 22), (130, -150, 28), (225, -82, 20)):
                pygame.draw.circle(surf, (34, 48, 72), (self.planet_cx + ox, self.planet_cy + oy), rr)

            pad = self.landing_pad
            # Local planetary surface crest under pad.
            surface_pts = []
            sx0 = max(0, pad.left - 70)
            sx1 = min(SCREEN_W, pad.right + 70)
            for sx in range(sx0, sx1 + 1, 8):
                surface_pts.append((sx, self._planet_surface_y(sx)))
            if len(surface_pts) >= 2:
                pygame.draw.lines(surf, (132, 172, 220), False, surface_pts, 3)
                shade = [(surface_pts[0][0], SCREEN_H)] + surface_pts + [(surface_pts[-1][0], SCREEN_H)]
                pygame.draw.polygon(surf, (36, 50, 72), shade)

            pygame.draw.rect(surf, (65, 78, 95), pad, border_radius=4)
            pygame.draw.rect(surf, (170, 190, 210), pad, 2, border_radius=4)
            pygame.draw.line(surf, (120, 220, 140), (pad.left + 15, pad.top - 3),
                             (pad.right - 15, pad.top - 3), 2)
            for x in range(pad.left + 30, pad.right, 34):
                pygame.draw.line(surf, (90, 105, 125), (x, pad.top), (x + 8, pad.bottom), 1)
            if self.ship.landed and self._land_fx_timer > 0:
                glow = pygame.Surface((pad.w + 120, 80), pygame.SRCALPHA)
                a = 120 + int(70 * math.sin(pygame.time.get_ticks() * 0.012))
                pygame.draw.ellipse(glow, (120, 255, 180, a), (0, 22, pad.w + 120, 36))
                surf.blit(glow, (pad.x - 60, pad.y - 30))
                title = pygame.font.Font(None, 68).render("TOUCHDOWN!", True, (140, 255, 200))
                sub = pygame.font.Font(None, 34).render("Landing successful", True, (220, 245, 255))
                surf.blit(title, (SCREEN_W//2 - title.get_width()//2, 88))
                surf.blit(sub, (SCREEN_W//2 - sub.get_width()//2, 146))
                # Circular celebratory arcs around ship.
                cx, cy = int(self.ship.x), int(self.ship.y)
                for i, col in enumerate(((120,255,200), (140,220,255), (255,220,120))):
                    rr = 34 + i * 12 + int(3 * math.sin(pygame.time.get_ticks() * 0.007 + i))
                    pygame.draw.circle(surf, col, (cx, cy), rr, 2)
            for p in particles:
                p.draw(surf, cam_zero)
            self.ship.draw(surf)
            return

        self.tunnel.draw(surf)
        if self._goal_started and not self._goal_success and self._goal_radius > 0:
            ring_x = int(SCREEN_W * 0.85)
            ring_y, _ = self.tunnel._lookup(ring_x + self.tunnel.scroll)
            t_tick = pygame.time.get_ticks() * 0.004
            rc = (int(90 + 80*math.sin(t_tick)),
                  min(255, int(190 + 65*math.cos(t_tick))),
                  int(170 + 70*math.sin(t_tick + 0.8)))
            pygame.draw.circle(surf, rc, (ring_x, int(ring_y)), int(self._goal_radius), 4)
            if self._goal_radius > 8:
                pygame.draw.circle(surf, WHITE, (ring_x, int(ring_y)),
                                   int(self._goal_radius - 6), 1)
        # Screen-space particles (cam_zero has x=0,y=0 → identity transform)
        for p in particles:
            p.draw(surf, cam_zero)
        self.ship.draw(surf)


# ── Main game class ───────────────────────────────────────────────────────────
class Game:
    TOTAL_LEVELS      = 6
    WORMHOLE_FROM_LVL = 4   # levels ≥ this are wormhole mode

    # Static metadata for the level-select screen
    _LEVEL_INFO = {
        1: dict(name="ORBITAL\nSTATION",   kind="PLATFORM", diff=1, accent=(70,65,92)),
        2: dict(name="ASTEROID\nBELT",     kind="PLATFORM", diff=2, accent=(92,68,40)),
        3: dict(name="NEBULA\nDRIFT",      kind="PLATFORM", diff=3, accent=(80,42,96)),
        4: dict(name="WORMHOLE\nSECTOR 1", kind="WORMHOLE", diff=3, accent=(60,30,110)),
        5: dict(name="WORMHOLE\nSECTOR 2", kind="WORMHOLE", diff=4, accent=(80,20,120)),
        6: dict(name="DOCKING\nTRIAL",     kind="LANDER",   diff=4, accent=(80,90,130)),
    }

    def __init__(self, debug_mode: bool = False):
        # Display – fullscreen with logical 900×600 canvas
        self.fullscreen = True
        self.screen = pygame.display.set_mode(
            (SCREEN_W, SCREEN_H),
            pygame.FULLSCREEN | pygame.SCALED
        )
        pygame.display.set_caption("COSMO JUMPER")
        self.clock = pygame.time.Clock()

        self.font_xl = pygame.font.Font(None, 80)
        self.font_lg = pygame.font.Font(None, 48)
        self.font_md = pygame.font.Font(None, 34)
        self.font_sm = pygame.font.Font(None, 22)

        # Audio
        self.sounds = build_sounds()
        self.rocket_ch    = pygame.mixer.Channel(7) if _SOUND_OK else None
        self.music_ch     = pygame.mixer.Channel(6) if _SOUND_OK else None
        self.hurry_ch     = pygame.mixer.Channel(5) if _SOUND_OK else None
        self.celebr_ch    = pygame.mixer.Channel(4) if _SOUND_OK else None
        self._was_boosting= False
        self._start_landing_direct = False
        self.wormhole: WormholeLevel | None = None
        self._cam_zero = Camera()   # identity camera for wormhole screen-space particles

        # Static twinkling stars (screen-space)
        self.bg_stars = [(random.Random(i*7).randint(0,SCREEN_W),
                          random.Random(i*7+1).randint(0,SCREEN_H),
                          random.Random(i*7+2).randint(1,3),
                          random.Random(i*7+3).random()*math.tau)
                         for i in range(160)]
        # Parallax stars (world-space)
        rp=random.Random(9999)
        self.par_stars=[(rp.randint(-200,8000),rp.randint(-600,600),
                         rp.randint(1,2),rp.random()*math.tau) for _ in range(80)]

        self.debug_mode  = debug_mode
        self.max_unlocked= self.TOTAL_LEVELS if debug_mode else 1
        self.sel_level   = 1     # cursor on level-select screen

        self.bg = self.nebula = None
        self.state       = "menu"
        self.level_num   = 1
        self.score       = 0
        self.high_score  = 0
        self.particles: list[Particle] = []
        self.intro_timer = 0
        self.wind_t      = 0.0   # evolving time for wind function
        self.wind_force  = 0.0   # current per-frame horizontal push
        self.level: Level;  self.player: Player;  self.camera: Camera
        self._load_level()

    # ── helpers ────────────────────────────────────────────────────────────────
    def _toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        flags = (pygame.FULLSCREEN | pygame.SCALED) if self.fullscreen else 0
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H), flags)

    def _play(self, name):
        snd = self.sounds.get(name)
        if snd: snd.play()

    def _make_bg(self, theme):
        self.bg = make_gradient_surface(SCREEN_W, SCREEN_H,
                                        theme['sky_top'], theme['sky_bot'])
        self.nebula = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        rng=random.Random(self.level_num*42)
        for color in theme['nebula']:
            nx=rng.randint(0,SCREEN_W); ny=rng.randint(0,SCREEN_H); nr=rng.randint(60,130)
            pygame.draw.ellipse(self.nebula,color,(nx-nr,ny-nr//2,nr*2,nr))

    def _load_level(self):
        self.particles.clear()
        self.intro_timer   = 210
        self.wind_t        = 0.0
        self._was_boosting = False
        start_landing_direct = self._start_landing_direct
        self._start_landing_direct = False
        if self.rocket_ch: self.rocket_ch.stop()
        if self.hurry_ch:  self.hurry_ch.stop()
        if self.celebr_ch: self.celebr_ch.stop()

        if self.level_num >= self.WORMHOLE_FROM_LVL:
            self.wormhole = WormholeLevel(self.level_num)
            self.level    = None   # type: ignore
            self.player   = None   # type: ignore
            self.camera   = self._cam_zero
            # Start ominous music
            snd = self.sounds.get('wormhole_music')
            if self.music_ch and snd:
                self.music_ch.play(snd, loops=-1, fade_ms=1500)
            if self.level_num == 6 and start_landing_direct:
                self.wormhole.start_landing_phase()
        else:
            self.wormhole = None
            if self.music_ch: self.music_ch.fadeout(800)
            self.level  = Level(self.level_num)
            self._make_bg(self.level.theme)
            self.player = Player(*self.level.spawn)
            self.camera = Camera()

    # ── drawing ────────────────────────────────────────────────────────────────
    def _draw_bg(self):
        self.screen.blit(self.bg,(0,0)); self.screen.blit(self.nebula,(0,0))
        t=pygame.time.get_ticks()*0.001
        for wx,wy,sz,ph in self.par_stars:
            sx=int(wx-self.camera.x*0.25)%SCREEN_W; sy=int(wy-self.camera.y*0.10)%SCREEN_H
            br=int(100+60*math.sin(t*0.7+ph))
            pygame.draw.circle(self.screen,(br,br,br),(sx,sy),sz)
        for sx,sy,sz,ph in self.bg_stars:
            br=int(160+70*math.sin(t+ph))
            pygame.draw.circle(self.screen,(br,br,br),(sx,sy),sz)

    def _blit_text(self, font, text, color, cx, y, shadow=True):
        if shadow:
            s=font.render(text,True,BLACK)
            self.screen.blit(s,(cx-s.get_width()//2+3,y+3))
        s=font.render(text,True,color)
        self.screen.blit(s,(cx-s.get_width()//2,y))

    def _draw_hud(self):
        for i in range(3): draw_heart(self.screen,28+i*36,28,i<self.player.hp)
        bx,by,bw,bh=14,50,96,11
        pygame.draw.rect(self.screen,(30,25,40),(bx,by,bw,bh),border_radius=5)
        fr=max(0.0,self.player.fuel/FUEL_MAX)
        if fr>0:
            fc=lerp_color((255,50,10),(255,200,30),fr); fw=max(4,int(bw*fr))
            pygame.draw.rect(self.screen,fc,(bx,by,fw,bh),border_radius=5)
            pygame.draw.rect(self.screen,lerp_color(fc,WHITE,0.35),(bx+3,by+2,fw-6,3),border_radius=2)
        pygame.draw.rect(self.screen,(80,70,100),(bx,by,bw,bh),2,border_radius=5)
        self.screen.blit(self.font_sm.render("🚀",True,WHITE),(bx+bw+4,by-3))
        # Wind indicator bar
        wwy=by+bh+6; wwh=7
        pygame.draw.rect(self.screen,(25,22,38),(bx,wwy,bw,wwh),border_radius=3)
        wn=max(-1.0,min(1.0,self.wind_force/0.9))
        mid_x=bx+bw//2; wb=int(abs(wn)*(bw//2))
        if wb>0:
            wx0=(mid_x if wn>=0 else mid_x-wb)
            pygame.draw.rect(self.screen,(80,150,255),(wx0,wwy,wb,wwh),border_radius=3)
        pygame.draw.line(self.screen,(120,110,150),(mid_x,wwy),(mid_x,wwy+wwh),1)
        pygame.draw.rect(self.screen,(80,70,100),(bx,wwy,bw,wwh),2,border_radius=3)
        wlabel=self.font_sm.render("WIND",True,(110,110,160))
        self.screen.blit(wlabel,(bx+bw+4,wwy-1))
        if self.player.fuel>0 and self.player.on_ground and pygame.time.get_ticks()<20000:
            h=self.font_sm.render("hold SPACE → boost",True,(180,130,60))
            self.screen.blit(h,(bx,by+bh+3))
        sc=self.font_md.render(f"SCORE: {self.score}",True,WHITE)
        self.screen.blit(sc,(SCREEN_W-sc.get_width()-18,14))
        lv=self.font_sm.render(f"LEVEL {self.level_num}/{self.TOTAL_LEVELS}  —  "
                                f"{self.level.theme['name']}",True,(180,180,255))
        self.screen.blit(lv,(SCREEN_W//2-lv.get_width()//2,14))
        rem=self.font_sm.render(f"Gems: {sum(1 for g in self.level.gems if not g.collected)} left",
                                True,STAR_YELLOW)
        self.screen.blit(rem,(SCREEN_W//2-rem.get_width()//2,34))
        age=pygame.time.get_ticks()
        if age<7000:
            a=max(0,min(255,(7000-age)//7))
            h=self.font_sm.render("WASD/Arrows: Move   Tap Space: Jump   Hold Space (air): Rocket",
                True,(int(160*a/255),int(160*a/255),int(220*a/255)))
            self.screen.blit(h,(SCREEN_W//2-h.get_width()//2,SCREEN_H-26))
        fs_hint=self.font_sm.render("F11: toggle fullscreen",True,(80,80,100))
        self.screen.blit(fs_hint,(SCREEN_W-fs_hint.get_width()-8,SCREEN_H-20))

    def _draw_level_intro(self):
        if self.intro_timer<=0: return
        dim=pygame.Surface((SCREEN_W,SCREEN_H),pygame.SRCALPHA)
        dim.fill((0,0,20,min(160,self.intro_timer*2))); self.screen.blit(dim,(0,0))
        th=self.level.theme
        self._blit_text(self.font_xl,th['name'],lerp_color(PORTAL_CYAN,WHITE,0.3),SCREEN_W//2,210)
        self._blit_text(self.font_md,th['sub'],(180,180,255),SCREEN_W//2,295)
        lv=self.font_sm.render(f"Level {self.level_num} of {self.TOTAL_LEVELS}",True,(140,140,200))
        self.screen.blit(lv,(SCREEN_W//2-lv.get_width()//2,335))

    # ── level select ───────────────────────────────────────────────────────────
    def _draw_padlock(self, surf, cx, cy):
        col = (130, 110, 55)
        pygame.draw.rect(surf, col, (cx-10, cy-2, 20, 15), border_radius=3)
        pygame.draw.arc(surf, col, (cx-7, cy-16, 14, 16), 0, math.pi, 3)
        pygame.draw.circle(surf, (30, 24, 10), (cx, cy+4), 3)
        pygame.draw.rect(surf, (30, 24, 10), (cx-2, cy+4, 4, 5))

    def _draw_level_select(self):
        # Starfield background
        self.screen.fill((4, 3, 14))
        t = pygame.time.get_ticks() * 0.001
        for sx, sy, sz, ph in self.bg_stars:
            br = int(140 + 70 * math.sin(t + ph))
            pygame.draw.circle(self.screen, (br, br, br), (sx, sy), sz)

        self._blit_text(self.font_lg, "SELECT  LEVEL", (120, 255, 200), SCREEN_W // 2, 28)
        if self.debug_mode:
            d = self.font_sm.render("DEBUG MODE — all levels unlocked + direct L6 landing",
                                    True, (255, 200, 60))
            self.screen.blit(d, (SCREEN_W//2 - d.get_width()//2, 74))

        CARD_W, CARD_H = 140, 158
        GAP             = 14
        slot_count = self.TOTAL_LEVELS + (1 if self.debug_mode else 0)
        total_w = slot_count * CARD_W + (slot_count - 1) * GAP
        ox = (SCREEN_W - total_w) // 2
        oy = 100

        pulse = 0.5 + 0.5 * math.sin(t * 3.5)

        debug_landing_slot = self.TOTAL_LEVELS + 1
        for i in range(slot_count):
            lvl = i + 1
            is_debug_landing = self.debug_mode and lvl == debug_landing_slot
            if is_debug_landing:
                info = dict(name="LEVEL 6\nLANDING", kind="DEBUG", diff=4, accent=(110,140,170))
                locked = False
                num_text = "6L"
            else:
                info = self._LEVEL_INFO[lvl]
                locked = lvl > self.max_unlocked
                num_text = str(lvl)
            sel = lvl == self.sel_level
            cx      = ox + i * (CARD_W + GAP)
            cr      = pygame.Rect(cx, oy, CARD_W, CARD_H)
            accent  = info['accent']

            # Card background
            bg_base = (14, 10, 28) if info['kind'] == 'WORMHOLE' else (10, 14, 24)
            if sel and not locked:
                bg_col = tuple(min(255, c + 18) for c in bg_base)
            else:
                bg_col = bg_base
            pygame.draw.rect(self.screen, bg_col, cr, border_radius=10)

            # Subtle accent stripe at top
            stripe_col = accent if not locked else (30, 28, 40)
            pygame.draw.rect(self.screen, stripe_col, (cx+2, oy+2, CARD_W-4, 6),
                             border_radius=5)

            # Level number
            num_col = (lerp_color((200,180,80),(255,230,80),pulse)
                       if sel and not locked else
                       (180, 160, 220) if not locked else (60, 58, 78))
            n_s = self.font_lg.render(num_text, True, num_col)
            self.screen.blit(n_s, (cx + CARD_W//2 - n_s.get_width()//2, oy + 16))

            # Name (two lines)
            for li, line in enumerate(info['name'].split('\n')):
                nc = (210, 210, 255) if not locked else (65, 62, 85)
                ls = self.font_sm.render(line, True, nc)
                self.screen.blit(ls, (cx + CARD_W//2 - ls.get_width()//2, oy + 62 + li*19))

            # Kind badge
            if info['kind'] == 'PLATFORM':
                kc = (70,160,255) if not locked else (45,42,65)
            elif info['kind'] == 'DEBUG':
                kc = (150,220,255) if not locked else (45,42,65)
            else:
                kc = (155,70,255) if not locked else (45,42,65)
            ks = self.font_sm.render(info['kind'], True, kc)
            self.screen.blit(ks, (cx + CARD_W//2 - ks.get_width()//2, oy + 106))

            # Difficulty dots
            for di in range(4):
                dc = (255,200,40) if di < info['diff'] and not locked else (40, 36, 58)
                dx = cx + CARD_W//2 - 22 + di * 15
                pygame.draw.circle(self.screen, dc, (dx, oy + CARD_H - 20), 5)
                if di < info['diff'] and not locked:
                    pygame.draw.circle(self.screen, WHITE, (dx, oy + CARD_H - 20), 2)

            # Card border
            if sel and not locked:
                bc  = lerp_color((200,160,30),(255,230,80), pulse)
                bw  = 3
            elif locked:
                bc, bw = (38, 34, 55), 1
            else:
                bc  = lerp_color(accent, WHITE, 0.25)
                bw  = 2
            pygame.draw.rect(self.screen, bc, cr, bw, border_radius=10)

            # Lock overlay + icon
            if locked:
                ov = pygame.Surface((CARD_W, CARD_H), pygame.SRCALPHA)
                ov.fill((0, 0, 0, 145))
                self.screen.blit(ov, (cx, oy))
                self._draw_padlock(self.screen, cx + CARD_W//2, oy + CARD_H//2)

        # Directional arrows outside cards
        arr_col = (int(160 + 80*pulse), int(160 + 80*pulse), int(200 + 40*pulse))
        if self.sel_level > 1:
            a = self.font_xl.render("<", True, arr_col)
            self.screen.blit(a, (ox - a.get_width() - 6, oy + CARD_H//2 - a.get_height()//2))
        if self.sel_level < slot_count:
            a = self.font_xl.render(">", True, arr_col)
            self.screen.blit(a, (ox + total_w + 6, oy + CARD_H//2 - a.get_height()//2))

        # Bottom hint
        locked_sel = self.sel_level > self.max_unlocked
        if locked_sel:
            action, ac = "LOCKED", (160, 80, 80)
        else:
            action, ac = "SPACE / ENTER — Play", (120, 255, 160)
        hint_txt = f"← →  Navigate    {action}    ESC  Back"
        hint = self.font_sm.render(hint_txt, True, (140, 140, 185))
        self.screen.blit(hint, (SCREEN_W//2 - hint.get_width()//2, SCREEN_H - 28))
    def _draw_menu(self):
        self._draw_bg()
        self._blit_text(self.font_xl,"COSMO JUMPER",(120,255,200),SCREEN_W//2,80)
        self._blit_text(self.font_md,"A Space Platformer",(180,180,255),SCREEN_W//2,158)
        lines=[
            (PORTAL_CYAN,"WASD / Arrows",    WHITE,"— Move"),
            (PORTAL_CYAN,"Tap Space / Up",   WHITE,"— Jump  (double jump!)"),
            (FUEL_ORANGE,"Hold Space (air)",  WHITE,"— Rocket boost 🚀"),
            (STAR_YELLOW,"Gems",              WHITE,"— 10 pts"),
            (FUEL_ORANGE,"Fuel canisters",    WHITE,"— +40 fuel"),
            (SPRING_GREEN,"Spring platforms", WHITE,"— mega bounce!"),
            (ENEMY_PINK, "Stomp enemies",     WHITE,"— 20 pts"),
            (PORTAL_CYAN,"EXIT portal",       WHITE,"— next level"),
            ((180,210,255),"Level 6: press L",WHITE,"— deploy landing gear"),
        ]
        y=220
        for lc,lbl,rc,desc in lines:
            l_s=self.font_sm.render(lbl,True,lc); d_s=self.font_sm.render(desc,True,rc)
            ox=SCREEN_W//2-(l_s.get_width()+d_s.get_width()+8)//2
            self.screen.blit(l_s,(ox,y)); self.screen.blit(d_s,(ox+l_s.get_width()+8,y))
            y+=24
        pulse=int(185+65*math.sin(pygame.time.get_ticks()*0.003))
        self._blit_text(self.font_md,"PRESS  SPACE  TO  START",(pulse,pulse,80),SCREEN_W//2,430)
        if self.high_score:
            self._blit_text(self.font_sm,f"High Score: {self.high_score}",STAR_YELLOW,SCREEN_W//2,470)

    def _draw_overlay(self, title, subtitle, title_col):
        dim=pygame.Surface((SCREEN_W,SCREEN_H),pygame.SRCALPHA); dim.fill((0,0,10,160))
        self.screen.blit(dim,(0,0))
        self._blit_text(self.font_xl,title,title_col,SCREEN_W//2,175)
        self._blit_text(self.font_md,subtitle,WHITE,SCREEN_W//2,275)
        self._blit_text(self.font_md,f"Score: {self.score}",STAR_YELLOW,SCREEN_W//2,325)
        pulse=int(185+65*math.sin(pygame.time.get_ticks()*0.005))
        self._blit_text(self.font_sm,"SPACE to continue   |   ESC for menu",
                        (pulse,pulse,pulse),SCREEN_W//2,415)

    # ── update ─────────────────────────────────────────────────────────────────
    def _update(self):
        if self.intro_timer>0: self.intro_timer-=1

        if self.wormhole:
            self._update_wormhole(); return

        for p in self.level.platforms: p.update()

        # Ever-changing horizontal wind – sum of slow sinusoids at different periods
        self.wind_t += 1.0 / FPS
        t = self.wind_t
        raw = (math.sin(t * 0.21) * 0.50 +
               math.sin(t * 0.58 + 1.13) * 0.32 +
               math.sin(t * 1.27 + 2.41) * 0.18)
        scale = 0.6 + 0.2 * (self.level_num - 1)   # stronger in later levels
        self.wind_force = raw * scale
        self.player.update(self.level.platforms, self.particles, wind_force=self.wind_force)
        self.camera.update(self.player.rect)

        # ── sound events from player flags ──
        if self.player.snd_land:
            self.player.snd_land=False; self._play('land')
        if self.player.snd_spring:
            self.player.snd_spring=False; self._play('spring')

        # ── rocket boost audio ──
        if self.rocket_ch:
            if self.player.boosting and not self._was_boosting:
                self.rocket_ch.play(self.sounds['rocket'], loops=-1, fade_ms=40)
            elif not self.player.boosting and self._was_boosting:
                self.rocket_ch.fadeout(80)
        self._was_boosting = self.player.boosting

        # ── fall into void ──
        if self.player.rect.top>750:
            self._play('hit')
            self.player.hit(self.particles)
            if self.player.hp>0:
                self.player.rect.topleft=self.level.spawn
                self.player.vy=0; self.player.vx=0

        # ── fuel ──
        for fc in self.level.fuel_canisters:
            fc.update()
            if not fc.collected and self.player.rect.colliderect(fc.rect):
                fc.collected=True; self.player.fuel=min(self.player.fuel+40.0,FUEL_MAX)
                self._play('fuel')
                for _ in range(14):
                    self.particles.append(Particle(fc.rect.centerx,fc.rect.centery,
                                                   FUEL_ORANGE,size=5,life=30))

        # ── gems ──
        for g in self.level.gems:
            g.update()
            if not g.collected and self.player.rect.colliderect(g.rect):
                g.collected=True; self.score+=10; self._play('gem')
                for _ in range(14):
                    self.particles.append(Particle(g.rect.centerx,g.rect.centery,
                                                   g.color,size=5,life=32))

        # ── enemies ──
        for e in self.level.enemies:
            if not e.alive: continue
            e.update()
            if self.player.rect.colliderect(e.rect):
                if self.player.vy>1 and self.player.rect.bottom<e.rect.centery+12:
                    e.alive=False; self.player.vy=JUMP_POWER*0.65; self.score+=20
                    self._play('stomp')
                    for _ in range(16):
                        self.particles.append(Particle(e.rect.centerx,e.rect.centery,
                                                       ENEMY_PINK,size=5,life=28))
                else:
                    self._play('hit'); self.player.hit(self.particles)

        # ── portal ──
        self.level.portal.update()
        if self.player.rect.colliderect(self.level.portal.rect):
            if self.level_num>=self.TOTAL_LEVELS:
                self.high_score=max(self.high_score,self.score)
                self._play('win'); self.state="win"
            else:
                self._play('clear'); self.state="level_clear"

        for p in self.particles: p.update()
        self.particles=[p for p in self.particles if p.life>0]

        if self.player.dead:
            self.high_score=max(self.high_score,self.score)
            self._play('gameover'); self.state="game_over"

    # ── wormhole update / draw ──────────────────────────────────────────────────
    def _update_wormhole(self):
        keys = pygame.key.get_pressed()
        self.wormhole.update(keys, self.particles)
        if self.wormhole.snd_touchdown:
            self.wormhole.snd_touchdown = False
            if self.music_ch:
                self.music_ch.fadeout(1000)
            tune = self.sounds.get('touchdown_tune')
            if self.celebr_ch and tune:
                self.celebr_ch.play(tune, loops=-1, fade_ms=120)
        if self.wormhole.ship.snd_gear_out:
            self.wormhole.ship.snd_gear_out = False
            self._play('gear_out')
        if self.wormhole.ship.snd_gear_in:
            self.wormhole.ship.snd_gear_in = False
            self._play('gear_in')
        # Urgency loop plays exactly while the exit circle is actively shrinking.
        hurry_active = (self.wormhole._goal_started and
                        not self.wormhole._goal_success and
                        not self.wormhole._goal_failed and
                        self.wormhole._goal_radius > 0)
        snd_hurry = self.sounds.get('hurry')
        if self.hurry_ch and snd_hurry:
            if hurry_active and not self.hurry_ch.get_busy():
                self.hurry_ch.play(snd_hurry, loops=-1, fade_ms=70)
            elif not hurry_active and self.hurry_ch.get_busy():
                self.hurry_ch.fadeout(120)
        # Hit sound
        if self.wormhole.ship.snd_hit:
            self.wormhole.ship.snd_hit = False
            self._play('hit')
        if not self.wormhole.ship.alive:
            if self.hurry_ch: self.hurry_ch.fadeout(120)
            if self.celebr_ch: self.celebr_ch.fadeout(250)
            if self.music_ch: self.music_ch.fadeout(600)
            self.high_score = max(self.high_score, self.score)
            self._play('gameover'); self.state = "game_over"
        elif self.wormhole.complete:
            if self.hurry_ch: self.hurry_ch.fadeout(120)
            if self.celebr_ch: self.celebr_ch.fadeout(400)
            if self.level_num >= self.TOTAL_LEVELS:
                if self.music_ch: self.music_ch.fadeout(800)
                self.high_score = max(self.high_score, self.score)
                self._play('win'); self.state = "win"
            else:
                self._play('clear'); self.state = "level_clear"

        for p in self.particles:
            p.update()
        self.particles = [p for p in self.particles if p.life > 0]

    def _draw_ship_telemetry(self):
        wh = self.wormhole
        if not wh:
            return
        if wh.phase != "landing":
            return
        ship = wh.ship
        sw, sh = 320, 182
        sx, sy = SCREEN_W - (sw + 18), 56

        panel = pygame.Surface((sw, sh), pygame.SRCALPHA)
        panel.fill((10, 18, 30, 175))
        self.screen.blit(panel, (sx, sy))
        pygame.draw.rect(self.screen, (95, 145, 200), (sx, sy, sw, sh), 2, border_radius=9)
        pygame.draw.rect(self.screen, (24, 40, 58), (sx + 6, sy + 6, sw - 12, sh - 12), 1, border_radius=7)

        title = self.font_sm.render("LANDING INSTRUMENTS", True, (130, 230, 255))
        self.screen.blit(title, (sx + 10, sy + 8))

        def draw_safe_gauge(cx, cy, r, label, v_ratio, ok):
            # v_ratio: 1.0 == exact gameplay threshold, >1.0 unsafe.
            max_scale = 2.0
            safe_frac = 1.0 / max_scale
            a0 = math.radians(150)
            sweep = math.radians(240)

            pygame.draw.circle(self.screen, (22, 34, 48), (cx, cy), r + 7)
            pygame.draw.circle(self.screen, (70, 98, 126), (cx, cy), r + 7, 2)
            pygame.draw.circle(self.screen, (10, 16, 26), (cx, cy), r + 1)

            for i in range(56):
                t0 = i / 56.0
                t1 = (i + 1) / 56.0
                ang0 = a0 + sweep * t0
                ang1 = a0 + sweep * t1
                col = (110, 255, 170) if t0 <= safe_frac else (255, 110, 90)
                p0 = (cx + int(math.cos(ang0) * (r - 5)), cy + int(math.sin(ang0) * (r - 5)))
                p1 = (cx + int(math.cos(ang1) * (r - 5)), cy + int(math.sin(ang1) * (r - 5)))
                pygame.draw.line(self.screen, col, p0, p1, 3)

            th_ang = a0 + sweep * safe_frac
            th0 = (cx + int(math.cos(th_ang) * (r - 10)), cy + int(math.sin(th_ang) * (r - 10)))
            th1 = (cx + int(math.cos(th_ang) * (r + 2)), cy + int(math.sin(th_ang) * (r + 2)))
            pygame.draw.line(self.screen, WHITE, th0, th1, 2)

            n = max(0.0, min(1.0, v_ratio / max_scale))
            needle_ang = a0 + sweep * n
            tip = (cx + int(math.cos(needle_ang) * (r - 9)),
                   cy + int(math.sin(needle_ang) * (r - 9)))
            needle_col = (120, 255, 170) if ok else (255, 95, 80)
            pygame.draw.line(self.screen, needle_col, (cx, cy), tip, 3)
            pygame.draw.circle(self.screen, (220, 230, 245), (cx, cy), 4)
            pygame.draw.circle(self.screen, (40, 55, 72), (cx, cy), 2)

            ls = self.font_sm.render(label, True, (200, 220, 245))
            self.screen.blit(ls, (cx - ls.get_width() // 2, cy + r + 10))
            ss = self.font_sm.render("SAFE" if ok else "UNSAFE", True,
                                     (120, 255, 170) if ok else (255, 110, 90))
            self.screen.blit(ss, (cx - ss.get_width() // 2, cy - r - 20))

        # Use the exact landing-check thresholds for visual truthfulness.
        tilt_ratio  = abs(math.degrees(ship.angle)) / 12.0
        rot_ratio   = tilt_ratio
        rot_ok      = rot_ratio <= 1.0

        speed       = math.hypot(ship.vx, ship.vy)
        speed_ratio = speed / 2.05
        vspd_ratio  = abs(ship.vy) / 1.80
        soft_ratio  = max(speed_ratio, vspd_ratio)
        soft_ok     = soft_ratio <= 1.0

        draw_safe_gauge(sx + 86,  sy + 98, 46, "ROTATION", rot_ratio, rot_ok)
        draw_safe_gauge(sx + 234, sy + 98, 46, "SPEED",    soft_ratio, soft_ok)

    def _draw_wormhole_hud(self):
        ship = self.wormhole.ship
        # Hearts
        for i in range(3): draw_heart(self.screen, 28+i*36, 28, i < ship.hp)
        if self.wormhole.phase == "landing":
            lv = self.font_sm.render("DOCKING  PHASE  —  deploy gear with L", True, (190, 210, 255))
            self.screen.blit(lv, (SCREEN_W//2 - lv.get_width()//2, 16))
            if ship.gear_deployed and ship.gear_anim < 0.98:
                gear_col = (255, 220, 120)
                gear_lbl = "GEAR: DEPLOYING"
            elif (not ship.gear_deployed) and ship.gear_anim > 0.02:
                gear_col = (255, 170, 110)
                gear_lbl = "GEAR: RETRACTING"
            elif ship.gear_anim >= 0.98:
                gear_col = (120, 255, 170)
                gear_lbl = "GEAR: DEPLOYED"
            else:
                gear_col = (255, 170, 110)
                gear_lbl = "GEAR: RETRACTED"
            gs = self.font_sm.render(gear_lbl, True, gear_col)
            self.screen.blit(gs, (SCREEN_W//2 - gs.get_width()//2, 38))
            speed = math.hypot(ship.vx, ship.vy)
            sp = self.font_sm.render(f"SPEED {speed:.2f}   TILT {abs(math.degrees(ship.angle)):.1f}°",
                                     True, (220, 220, 230))
            self.screen.blit(sp, (SCREEN_W//2 - sp.get_width()//2, 58))
            hint = self.font_sm.render("Land softly, upright, and centered on the pad.", True, (170, 190, 210))
            self.screen.blit(hint, (SCREEN_W//2 - hint.get_width()//2, 80))
        else:
            # Progress bar
            prog = self.wormhole.tunnel.progress
            pw, ph, px, py = 200, 10, SCREEN_W//2 - 100, 14
            pygame.draw.rect(self.screen, (30,25,40), (px,py,pw,ph), border_radius=5)
            if prog > 0:
                pc = lerp_color((100,50,200),(80,255,200), prog)
                pygame.draw.rect(self.screen, pc, (px, py, max(6,int(pw*prog)), ph), border_radius=5)
            pygame.draw.rect(self.screen, (80,70,100), (px,py,pw,ph), 2, border_radius=5)
            sector = self.level_num - self.WORMHOLE_FROM_LVL + 1
            lv = self.font_sm.render(f"WORMHOLE  SECTOR {sector}  —  {int(prog*100)}% traversed",
                                     True, (180,180,255))
            self.screen.blit(lv, (SCREEN_W//2 - lv.get_width()//2, 28))
        # Score
        sc = self.font_md.render(f"SCORE: {self.score}", True, WHITE)
        self.screen.blit(sc, (SCREEN_W - sc.get_width() - 18, 14))
        # Gravity direction compass (bottom-left)
        gx, gy = self.wormhole.gravity()
        angle   = math.atan2(gy, gx)
        ax, ay  = 42, SCREEN_H - 46
        pygame.draw.circle(self.screen, (25,22,38), (ax, ay), 28)
        pygame.draw.circle(self.screen, (80,70,100), (ax, ay), 28, 2)
        aend = (ax + int(math.cos(angle)*22), ay + int(math.sin(angle)*22))
        pygame.draw.line(self.screen, (255,100,50), (ax,ay), aend, 3)
        pygame.draw.circle(self.screen, (255,100,50), aend, 4)
        pygame.draw.circle(self.screen, WHITE, aend, 2)
        gl = self.font_sm.render("GRAV", True, (140,100,60))
        self.screen.blit(gl, (ax - gl.get_width()//2, ay + 32))
        # Thrust hint (first 6 s)
        if self.intro_timer > 0:
            a = max(0, min(255, self.intro_timer * 2))
            h = self.font_sm.render("ARROWS / WASD / Space — Thrust", True,
                                    (int(160*a/255), int(160*a/255), int(220*a/255)))
            self.screen.blit(h, (SCREEN_W//2 - h.get_width()//2, SCREEN_H - 26))
        if self.wormhole._goal_failed and self.wormhole.ship.alive:
            msg = self.font_sm.render("MISSED THE EXIT — LOST IN THE WORMHOLE", True, (255, 90, 90))
            self.screen.blit(msg, (SCREEN_W//2 - msg.get_width()//2, 48))
        self._draw_ship_telemetry()
        fs = self.font_sm.render("F11: toggle fullscreen", True, (80,80,100))
        self.screen.blit(fs, (SCREEN_W - fs.get_width() - 8, SCREEN_H - 20))

    def _draw_level_intro_wormhole(self):
        if self.intro_timer <= 0: return
        dim = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
        dim.fill((0, 0, 10, min(160, self.intro_timer * 2)))
        self.screen.blit(dim, (0, 0))
        sector = self.level_num - self.WORMHOLE_FROM_LVL + 1
        titles = {4: "WORMHOLE  SECTOR  1", 5: "WORMHOLE  SECTOR  2", 6: "WORMHOLE  DOCKING  RUN"}
        subs   = {4: "Gravity is pulling you down — thrust to survive!",
                  5: "Gravity rotates — stay alert, pilot!",
                  6: "Enter the circle, then deploy gear (L) and land softly."}
        self._blit_text(self.font_xl, titles.get(self.level_num,"WORMHOLE"),
                        lerp_color((180,80,255), WHITE, 0.25), SCREEN_W//2, 210)
        self._blit_text(self.font_md, subs.get(self.level_num,""), (200,160,255), SCREEN_W//2, 295)
        lv = self.font_sm.render(f"Level {self.level_num} of {self.TOTAL_LEVELS}", True, (140,140,200))
        self.screen.blit(lv, (SCREEN_W//2 - lv.get_width()//2, 335))

    def _draw_world(self):
        if self.wormhole:
            self.wormhole.draw(self.screen, self._cam_zero, self.particles)
            self._draw_wormhole_hud()
            self._draw_level_intro_wormhole()
            return
        self._draw_bg()
        for p in self.level.platforms:  p.draw(self.screen,self.camera)
        for g in self.level.gems:       g.draw(self.screen,self.camera)
        for fc in self.level.fuel_canisters: fc.draw(self.screen,self.camera)
        self.level.portal.draw(self.screen,self.camera)
        for e in self.level.enemies:    e.draw(self.screen,self.camera)
        for p in self.particles:        p.draw(self.screen,self.camera)
        self.player.draw(self.screen,self.camera)
        self._draw_hud(); self._draw_level_intro()

    # ── main loop ──────────────────────────────────────────────────────────────
    def run(self):
        while True:
            for event in pygame.event.get():
                if event.type==pygame.QUIT:
                    pygame.quit(); sys.exit()

                if event.type==pygame.KEYDOWN:
                    k=event.key

                    if k==pygame.K_F11:
                        self._toggle_fullscreen(); continue

                    if k==pygame.K_ESCAPE:
                        if self.rocket_ch: self.rocket_ch.stop()
                        if self.music_ch:  self.music_ch.fadeout(400)
                        if self.celebr_ch: self.celebr_ch.fadeout(300)
                        if self.state == "level_select":
                            self.state="menu"; continue
                        self.state="menu"; self.score=0; self.level_num=1
                        self._load_level(); continue

                    if self.state=="menu":
                        if k==pygame.K_SPACE:
                            self.sel_level=1
                            self.state="level_select"

                    elif self.state=="level_select":
                        slot_count = self.TOTAL_LEVELS + (1 if self.debug_mode else 0)
                        debug_landing_slot = self.TOTAL_LEVELS + 1
                        if k in (pygame.K_LEFT, pygame.K_a):
                            self.sel_level=max(1, self.sel_level-1)
                        elif k in (pygame.K_RIGHT, pygame.K_d):
                            self.sel_level=min(slot_count, self.sel_level+1)
                        elif k in (pygame.K_SPACE, pygame.K_RETURN):
                            can_play = (self.sel_level <= self.max_unlocked) or (
                                self.debug_mode and self.sel_level == debug_landing_slot
                            )
                            if can_play:
                                self.score = 0
                                if self.debug_mode and self.sel_level == debug_landing_slot:
                                    self.level_num = 6
                                    self._start_landing_direct = True
                                else:
                                    self.level_num = self.sel_level
                                    self._start_landing_direct = False
                                self._load_level(); self.state="playing"

                    elif self.state=="playing":
                        # Wormhole: thrust is polled per-frame, no jump events needed
                        if self.wormhole:
                            if k == pygame.K_l:
                                self.wormhole.toggle_landing_gear()
                        else:
                            if k in (pygame.K_SPACE,pygame.K_UP,pygame.K_w):
                                prev_jumps=self.player.jumps
                                self.player.jump(self.particles)
                                if self.player.jumps<prev_jumps:
                                    snd='jump1' if prev_jumps==2 else 'jump2'
                                    self._play(snd)

                    elif self.state in ("game_over","level_clear","win"):
                        if k==pygame.K_SPACE:
                            if self.state=="game_over":
                                # Return to level select with cursor on the level just attempted
                                self.sel_level=self.level_num
                                if self.rocket_ch: self.rocket_ch.stop()
                                if self.music_ch:  self.music_ch.fadeout(300)
                                if self.celebr_ch: self.celebr_ch.fadeout(300)
                                self.level_num=1; self._load_level()
                                self.state="level_select"
                            elif self.state=="level_clear":
                                self.level_num+=1
                                # Unlock the new level
                                if not self.debug_mode:
                                    self.max_unlocked=max(self.max_unlocked, self.level_num)
                                self._load_level(); self.state="playing"
                            elif self.state=="win":
                                if self.music_ch: self.music_ch.fadeout(400)
                                if self.celebr_ch: self.celebr_ch.fadeout(300)
                                self.state="menu"

            if   self.state=="menu":         self._draw_menu()
            elif self.state=="level_select": self._draw_level_select()
            elif self.state=="playing":      self._update(); self._draw_world()
            elif self.state=="game_over":
                self._draw_world()
                go_msg = ("Your ship was destroyed!" if self.wormhole
                          else "You drifted into the void…")
                self._draw_overlay("GAME  OVER", go_msg, (255,70,70))
            elif self.state=="level_clear":
                self._draw_world()
                if self.level_num == 3:
                    self._draw_overlay("SPACESHIP  FOUND!",
                                       "Board the vessel — the wormhole awaits…", FUEL_ORANGE)
                elif self.wormhole:
                    self._draw_overlay("SECTOR  CLEAR!",
                                       "Deeper into the wormhole…", (140,80,255))
                else:
                    self._draw_overlay(f"LEVEL {self.level_num}  CLEAR!",
                                       "Onward, space explorer!", PORTAL_CYAN)
            elif self.state=="win":
                self._draw_world()
                self._draw_overlay("YOU  WIN!","The cosmos belongs to you!",STAR_YELLOW)

            pygame.display.flip()
            self.clock.tick(FPS)


def main():
    debug = "--debug" in sys.argv
    game = Game(debug_mode=debug)
    game.run()

if __name__ == "__main__":
    main()
