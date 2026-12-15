"""Aster GT. Original two-door electric touring coupe, modelled in centimetres."""
from math import cos, sin, pi, tau, sqrt, exp, radians

from alct.assets.bundle import Assembly, material
from alct.assets.surfaces import Surfaces, curve, mix, steps

Z = (0,0,1)
X = (1,0,0)
Y = (0,1,0)


def palette(paint):
    return {
        "paint":material(paint,.64,.25,.96), "glass":material("#13202B",.37,.105,.78),
        "rubber":material("#212327",.01,.68), "trim":material("#101318",.18,.37,.25),
        "alloy":material("#BCD0DA",.94,.235,.3), "graphite":material("#46515E",.87,.34),
        "brake":material("#DB4815",.48,.3,.6),
        "led":material("#E4FCFF",.14,.16,.42,.92), "red":material("#F82013",.22,.19,.62,.64)
    }


def bump(x,width):
    return exp(-(x/width)**2)


def smooth(t):
    t = min(1,max(0,t))
    return t*t*(3-2*t)


class Tourer(Surfaces):
    def __init__(self, paint, mobile, lod):
        super().__init__(Assembly("aster_gt","星芒 GT",palette(paint),mobile))
        self.lod = lod
        self.detail = lod==0
        self.width = curve([(-225,84),(-210,92),(-154,98),(-105,96),(-8,91.8),
                            (80,93),(137,97),(195,92),(225,83)])
        self.deck = curve([(-225,88),(-209,92),(-169,91),(-105,89),(-5,86),
                           (72,83),(134,77),(193,70),(218,64),(225,57)])
        self.raise_z = curve([(-166,0),(-147,7),(-112,24),(-85,36),(-54,43),
                              (-20,45),(8,42),(35,33),(84,5),(98,0)])
        for s,side in [(-1,"right"),(1,"left")]:
            self.assembly.pivot(side+"_door",[88,s*89,77])
            for axle,x in (("rear",-140),("front",140)):
                self.assembly.pivot(side+"_"+axle,[x,s*81,35.5])

    def length(self,x,t):
        bend = smooth((abs(x)-183)/42)
        return x-(1 if x>0 else -1)*bend*17*t**4

    def crown(self,x,t):
        return (self.deck(x)+((13*bump(x-145,56)+6.4*bump(x+145,52))*bump(t-.86,.17))
                +1.5*bump(t-.69,.08)*bump(x-155,70)-4.8*t**8)

    def edge(self,x):
        return self.crown(x,1)

    def flank(self,x,z):
        a = (self.edge(x)-z)/(self.edge(x)-15)
        offset = 1.5*sin(pi*a) - 3.7*a**3 - 4.6*bump(a-.62,.26)*bump(x,88)
        return self.width(x) + offset*smooth((225-abs(x))/17)

    def side_point(self,x,z,s,extra=0):
        return (self.length(x,1),s*(self.flank(x,z)+extra),z)

    def cabin_width(self,x):
        return 76.3+2.4*bump(x+90,50)-2.6*bump(x-85,38)

    def lower_window(self,x):
        return self.crown(x,self.cabin_width(x)/self.width(x))

    def roof(self,x,t,s):
        h = self.raise_z(x)
        base = self.cabin_width(x)
        y = t*(base-.355*h)
        z = self.crown(x,y/self.width(x))+h*(1-.072*t*t-.082*t**8)
        return x,s*y,z

    def window(self,x,t,s):
        h = self.raise_z(x)
        _,y,z = self.roof(x,1,1)
        w,b = self.cabin_width(x),self.lower_window(x)
        return x,s*mix(y,w,t+.10*sin(pi*t)),mix(z,b,t-.055*sin(pi*t))

    def fender(self,s):
        """Wheel cutouts are in the side surface itself. The lip turns into a dark inner liner."""
        side = "left" if s==1 else "right"
        count = 44 if self.detail else 20
        intervals = [(-225,-179),(-101,-87),(-87,89),(89,101),(179,225)]
        for i,(a,b) in enumerate(intervals):
            self.joint = side+"_door" if i==2 else "body"
            key = side+("_door_skin" if i==2 else "_quarter_"+str(i))
            self.patch(key,"paint",max(4,int((b-a)/(4 if self.detail else 9))),12 if self.detail else 6,
                       lambda u,t:self.side_point(mix(a,b,u),mix(15,self.edge(mix(a,b,u)),t),s),(0,s,0))
        self.joint = "body"
        for ax in (-140,140):
            key = side+("_front" if ax>0 else "_rear")
            def arc(u,r=39):
                return ax-r*cos(pi*u),35.5+r*sin(pi*u)
            def skin(u,t):
                x,z = arc(u)
                return self.side_point(x,mix(z,self.edge(x),t),s)
            # Avoid a vanishing derivative at either end of the arch.
            self.patch(key+"_wing","paint",count,9 if self.detail else 4,skin,(0,s,0))
            self.patch(key+"_lip","paint",count,3,lambda u,t:self.side_point(
                *arc(u,39-1.2*t),s,1.25*sin(t*pi*.85)),(0,s,0))
            def inner(u,t):
                x,z = arc(u,37.8)
                return self.side_point(x,z,s,mix(.57,-26,t))
            self.patch(key+"_liner","trim",count,1,inner,X)
            for sign in (-1,1):
                self.patch(key+"_liner","trim",2,1,lambda u,t:
                           self.side_point(ax+39*sign,mix(15,35.5,u),s,-26*t),(-sign,0,0))
            self.solid(key+"_well","trim",(ax,s*64,42),(76,3,56),1)
        self.solid(side+"_sill","trim",(0,s*89,15),(202,10,6),2)
        self.solid(side+"_sill","paint",(0,s*92.8,18),(198,3.6,4),1.4)
        for x in [-87,89]:
            self.tube(side+"_gap","trim",[self.side_point(x,mix(18,self.edge(x),i),s,.08)
                                          for i in steps(18)],.36,X)
        self.solid(side+"_inner_sill","trim",(0,s*76,22),(198,18,12),2)
        self.joint = side+"_door"
        self.tube(side+"_gap","trim",[self.side_point(mix(-87,89,t),19.1,s,.1) for t in steps(32)],.37)
        y = self.flank(-63,73)
        self.solid(side+"_handle","trim",(-63,s*(y+.1),73),(17,1.8,3.2),.88)
        self.solid(side+"_handle","alloy",(-63,s*(y+.95),73),(14,.7,1.5),.32)
        self.solid(side+"_mirror","trim",(60,s*86,92),(5.2,21,3.4),1.4)
        self.solid(side+"_mirror","trim",(58,s*98,96),(10,17,7.5),3.6)
        self.solid(side+"_mirror","paint",(59,s*98,98),(9,17,4.2),2.0)
        self.solid(side+"_mirror","alloy",(53,s*98,95.7),(1,12,4.3),.45)
        self.joint = "body"

    def upper(self,s):
        side = "left" if s==1 else "right"
        for a,b,cover in [(-225,-166,True),(-166,98,False),(98,225,True)]:
            def outer(u,t):
                x = mix(a,b,u)
                w = self.width(x)
                v = mix(0 if cover else self.cabin_width(x)/w,1,t)
                return self.length(x,v),s*w*v,self.crown(x,v)
            self.patch(side+"_deck","paint",max(18,int((b-a)/(4 if self.detail else 8))),
                       (28 if cover else 12) if self.detail else (14 if cover else 5),outer,Z)
        # Endpoints have a very short roof line but no zero-area side panes.
        for a,b,mat in [(-166,-156,"paint"),(-156,-91,"glass"),(-91,16,"paint"),
                        (16,91,"glass"),(91,98,"paint")]:
            for i,(lo,hi) in enumerate([(0,.912),(.912,1)]):
                self.patch(side+("_canopy" if not i else "_rail"),mat if not i else "paint",
                           max(4,int((b-a)/(3 if self.detail else 7))), (16 if not i else 4) if self.detail else (8 if not i else 2),
                           lambda u,t:self.roof(mix(a,b,u),mix(lo,hi,t),s),Z)
        for a,b,mat in [(-165.8,-119,"paint"),(-119,-86,"glass"),(-86,-78,"trim"),
                        (-78,76,"glass"),(76,97.8,"paint")]:
            self.joint = side+"_door" if a==-78 else "body"
            self.patch(side+"_window",mat,max(4,int((b-a)/(3 if self.detail else 7))),6 if self.detail else 3,
                       lambda u,t:self.window(mix(a,b,u),t,s),(0,s,.4))
            if mat=="glass":
                for t in (0,1):
                    self.tube(side+"_seal","trim",[self.window(mix(a,b,u),t,s) for u in steps(36)],.97)
                for x in (a,b):
                    self.tube(side+"_seal","trim",[self.window(x,t,s) for t in steps(7)],1,X)
        self.joint = "body"
        for a,b in [(-156,-91),(16,91)]:
            for x in (a,b):
                self.tube(side+"_screen_seal","trim",[self.roof(x,t*.912,s) for t in steps(20)],.54)
            self.tube(side+"_screen_seal","trim",[self.roof(mix(a,b,t),.912,s) for t in steps(36)],.72)
        if self.detail:
            for a,b in [(-224,-166),(98,220)]:
                def seam(u):
                    x = mix(a,b,u)
                    t = (mix(.70,.56,u) if x>0 else .69)
                    return self.length(x,t),s*self.width(x)*t,self.crown(x,t)
                self.tube(side+"_lid","trim",[seam(i) for i in steps(30)],.22)
            for x in (-87,89):
                self.tube(side+"_gap","trim",[(x,s*self.width(x)*v,self.crown(x,v)) for v in
                          [mix(self.cabin_width(x)/self.width(x),1,u) for u in steps(12)]],.31)

    def ends(self,sign):
        front = sign>0
        end = "nose" if front else "tail"
        x = sign*225
        w = self.width(x)
        def point(y,z,d=0):
            t = abs(y/w)
            return self.length(x,t)+sign*(d+2.6*sin(pi*(z-15)/(self.crown(x,t)-15))*(1-t**2)),y,z
        self.patch(end+"_apron","paint",64 if self.detail else 36,12 if self.detail else 6,
                   lambda u,v:point(w*(2*u-1),mix(15,self.crown(x,abs(2*u-1)),v)),(sign,0,0))
        def panel(key,mat,l,r,b,h,off,cut=0,count=28):
            def p(u,v):
                t = mix(l,r,u)
                height = h(t) if callable(h) else h
                lower = b(t) if callable(b) else b
                t += cut*(1-v)*(1-2*u)
                return point(t,lower+height*v,off)
            self.patch(end+key,mat,count if self.detail else max(5,count//2),4,p,(sign,0,0))
        panel("_splitter","trim",-82,82,14,6,2.1,2,48)
        if front:
            panel("_intake","trim",-50,50,20,19,1.35,6)
            panel("_mesh","graphite",-45,45,36,1.1,1.94)
            for z in [23,27,31,35]:
                panel("_mesh","graphite",-42,42,z,.63,2.08)
            if self.detail:
                for i in range(-10,11):
                    self.solid("intake_fin","trim",point(i*4,29,2.28),(1.25,.78,16),.28)
            for s in (-1,1):
                a,b=sorted([s*54,s*78])
                panel("_brake_duct","trim",a,b,21,18,1.42,3)
                panel("_lip","graphite",a,b,18.5,1.6,2.18,1)
                for z in [24,28,32,36]:
                    panel("_duct_fins","graphite",a+4,b-4,z,.73,2.11)
                a,b=sorted([s*40,s*81])
                def lamp(t):
                    return 43.4+.0027*(abs(t)-40)**2
                panel("_headlights","trim",a,b,lamp,10.5,1.2,3)
                panel("_drl","led",a+1.5,b-1.5,lambda t:lamp(t)+7.45,1.55,1.86,1)
                for i in (52,62,72):
                    a,b=sorted([s*(i-3.55),s*(i+3.55)])
                    panel("_optics","alloy",a,b,lambda t:lamp(t)+2,3.8,1.84,.54,6)
                    panel("_lens","led",a+.52,b-.52,lambda t:lamp(t)+3.1,1.98,2.1,.35,6)
            self.solid("nose_emblem","alloy",(226.85,0,51),(1.2,7.8,2.35),.55)
            panel("_chin","graphite",-77,77,13,2.4,2.14,0,48)
            self.tube("hood_gap","trim",[point(t, self.crown(x,abs(t/w)), .09)
                                         for t in range(-47,48)],.26,X)
        else:
            panel("_valance","trim",-76,76,19,12,2.5,13)
            panel("_rear_glass","trim",-82,82,60,14,1.32,5,56)
            panel("_tailbar","red",-80,80,69,2.2,1.84,1,56)
            for s in (-1,1):
                l,r=sorted([s*54,s*75])
                panel("_tailbar","red",l,r,64,2.2,2.1,2,16)
                self.solid("diffuser","trim",(-219,s*36,15),(23,3,8),.95)
            self.solid("rear_plate","graphite",(-227.85,0,46),(2,39,10),.8)

    def wheel(self,x,s):
        self.joint = ("left" if s==1 else "right")+("_front" if x>0 else "_rear")
        n = 80 if self.detail else 36
        def at(r,d,angle):
            return x+r*cos(angle),s*(81+d),35.5+r*sin(angle)
        def ring(key,mat,profile,reverse=False,closed=False):
            def pos(i,t):
                return at(*profile[i],tau*t)
            dr,dd = (b-a for a,b in zip(profile[0],profile[1]))
            # In an (r, outward distance) section, caps and shoulders need opposite normals.
            away = (-dd,s*dr,0)
            if reverse:
                away=tuple(-a for a in away)
            self.patch(key,mat,range(len(profile)),n,pos,away,wrap_u=closed,wrap_v=True)
        def disk(key,mat,r,d):
            ring(key,mat,[(.06,d),(r,d)])
        ring("tire","rubber",[(24,11.6),(24.5,12.3),(28,12.8),(31.5,12.2),(34.3,11.3),
                               (35.3,9.8),(35.5,8),(35.5,-8),(35.3,-9.8),(34,-11.4),
                               (30,-12.4),(25,-12),(24,-11),(24,11.6)],closed=True)
        ring("rim","alloy",[(22.7,10),(23,12.5),(24,12.8),(24.9,12),(25,11.4),(23.6,10),(22.7,10)],closed=True)
        ring("barrel","graphite",[(22.7,11),(22.7,-11),(24,-11),(24,11),(22.7,11)],reverse=True,closed=True)
        disk("hub_inner","trim",23,-10.8)
        disk("rotor","graphite",19,6.2)
        disk("hub","alloy",5.5,12.5)
        disk("hub_cap","trim",3.45,12.67)
        if self.detail:
            for d in (-6,-2,2,6):
                ring("tire_groove","trim",[(35.54,d+.46),(35.54,d-.46)])
            for r in [25.9,30.5,32]:
                ring("sidewall","rubber",[(r-.28,12.2),(r,12.85),(r+.28,12.15)])
            for i in range(40):
                a = tau*i/40
                self.patch("tread","trim",1,2,lambda u,t: at(35.54,mix(-9.1,9.1,t),a+.012*u+.065*abs(2*t-1)),
                           (cos(a),0,sin(a)))
                self.solid("rotor_slot","trim",at(17.2,6.35,a),(.95,.3,.95),.13)
        # The caliper stays with the upright while the rotor turns with the wheel.
        wheel = self.joint
        self.joint = "body"
        self.solid(wheel+"_caliper","brake",at(15,7.69,pi),(6,2.3,17),1.1)
        self.joint = wheel
        for i in range(5):
            a = i*tau/5
            if self.detail:
                self.solid("hub_bolt","graphite",at(4.35,12.68,a),(1.2,.65,1.2),.3)
            for k in [-1,1]:
                # Split alloy spokes taper away from the centre cap.
                def spoke(u,t):
                    return at(mix(4.1,23.4,u),12.25-2.2*sin(pi*u)+.42*sin(pi*t),
                              a+k*mix(.085,.306,u)+mix(-1,1,t)*mix(.27,.048,u))
                self.patch("spoke","alloy",8 if self.detail else 4,4,spoke,(0,s,0))
                for j in [0,1]:
                    def edge(u,t):
                        a0,b0,c0 = spoke(u,j)
                        return a0,b0-1.7*s*t,c0
                    self.patch("spoke_side","graphite",8 if self.detail else 4,1,edge,
                               ((1-2*j)*sin(a),0,(2*j-1)*cos(a)))
        self.joint = "body"

    def build(self):
        self.solid("undertray","trim",(0,0,16),(405,138,5),2.25)
        self.solid("front_pan","trim",(194,0,16),(32,162,4),1.4)
        self.solid("rear_pan","trim",(-194,0,16),(32,162,4),1.4)
        for s in [-1,1]:
            self.fender(s)
            self.upper(s)
            self.ends(s)
            for x in [-140,140]:
                self.wheel(x,s)
        return self.assembly.pack()


def generate(paint="#AF4223", mobile=False, lod=0):
    return Tourer(paint,mobile,lod).build()
