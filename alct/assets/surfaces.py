"""Parametric surface patches, continuous normals, sweep tubes and rounded solids."""
from bisect import bisect_right
from math import cos, sin, tau

from .bundle import unit, require


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def sub(a,b):
    return tuple(x-y for x,y in zip(a,b))


def cross(a,b):
    x,y,z = a
    u,v,w = b
    return y*w-z*v,z*u-x*w,x*v-y*u


def mix(a,b,t):
    return a+(b-a)*t


def steps(n):
    return [i/n for i in range(n+1)]


def curve(knots):
    """Shape-preserving cubic interpolation for longitudinal design sections."""
    xs, ys = zip(*knots)
    slopes = [(b-a)/(q-p) for a,b,p,q in zip(ys,ys[1:],xs,xs[1:])]
    m = [slopes[0]]+[2*a*b/(a+b) if a*b>0 else 0 for a,b in zip(slopes,slopes[1:])]+[slopes[-1]]

    def at(x):
        i = min(len(xs)-2,max(0,bisect_right(xs,x)-1))
        d = xs[i+1]-xs[i]
        t = min(1,max(0,(x-xs[i])/d))
        return mix(ys[i],ys[i+1],t*t*(3-2*t))+d*t*(1-t)*((1-t)*m[i]-t*m[i+1])
    return at


class Surfaces:
    def __init__(self, assembly):
        self.assembly = assembly
        self.joint = "body"

    def patch(self,key,mat,us,vs,fn,outward,wrap_u=False,wrap_v=False):
        us = steps(us) if isinstance(us,int) else us
        vs = steps(vs) if isinstance(vs,int) else vs
        cols, rows = len(vs),len(us)
        pts = [fn(u,v) for u in us for v in vs]
        vertices, faces = [], []
        for i,u in enumerate(us):
            for j,v in enumerate(vs):
                a = i*cols+j
                du = sub(pts[(1 if wrap_u and i==rows-1 else min(i+1,rows-1))*cols+j],
                         pts[(rows-2 if wrap_u and i==0 else max(0,i-1))*cols+j])
                dv = sub(pts[i*cols+(1 if wrap_v and j==cols-1 else min(j+1,cols-1))],
                         pts[i*cols+(cols-2 if wrap_v and j==0 else max(0,j-1))])
                n = cross(du,dv)
                ref = outward(u,v) if callable(outward) else outward
                if i==j==0:
                    reverse = dot(n,ref)<0
                if reverse:
                    n = tuple(-k for k in n)
                vertices.append((*pts[a],*unit(n),i/(rows-1),j/(cols-1)))
                if i<rows-1 and j<cols-1:
                    tri = ((a,a+cols,a+cols+1),(a,a+cols+1,a+1))
                    faces.extend([f[::-1] for f in tri] if reverse else tri)
        self.assembly.add(key,mat,vertices,faces,self.joint)

    def solid(self,key,mat,pos,size,bevel=0,basis=((1,0,0),(0,1,0),(0,0,1))):
        half = [v/2 for v in size]
        r = min(bevel,.999*min(half))
        require(min(half)>0 and r>=0,"Invalid solid size.")
        inner = [v-r for v in half]
        vertices, faces = [], []

        def coords(i):
            a,b = inner[i],half[i]
            return [-b,-a,a,b] if r else [-b,b]
        for k in range(3):
            for sign in (-1,1):
                i,j = (k+1)%3,(k+2)%3
                u,v = coords(i),coords(j)
                for a,x in enumerate(u):
                    for b,y in enumerate(v):
                        p = [0]*3
                        p[k],p[i],p[j] = sign*half[k],x,y
                        q = [min(t,max(-t,z)) for z,t in zip(p,inner)]
                        n = unit(sub(p,q)) if r else tuple(sign if l==k else 0 for l in range(3))
                        off = [z+r*t for z,t in zip(q,n)]
                        pt = [z+dot(col,off) for z,col in zip(pos,zip(*basis))]
                        world = [dot(col,n) for col in zip(*basis)]
                        t = len(vertices)
                        vertices.append((*pt,*world,(x/half[i]+1)/2,(y/half[j]+1)/2))
                        if a<len(u)-1 and b<len(v)-1:
                            tri = [(t,t+len(v),t+len(v)+1),(t,t+len(v)+1,t+1)]
                            faces.extend(tri if sign>0 else [f[::-1] for f in tri])
        self.assembly.add(key,mat,vertices,faces,self.joint)

    def tube(self,key,mat,points,radius,axis=(0,0,1),sides=6):
        """Follow a polyline using a stable reference axis away from the tangent."""
        frames = []
        for i,p in enumerate(points):
            a = sub(points[min(i+1,len(points)-1)],points[max(i-1,0)])
            b = unit(cross(a,axis))
            c = unit(cross(a,b))
            frames.append((b,c))
        def at(i,t):
            b,c = frames[i]
            return tuple(x+radius*(y*cos(tau*t)+z*sin(tau*t)) for x,y,z in zip(points[i],b,c))
        self.patch(key,mat,range(len(points)),sides,at,frames[0][0],wrap_v=True)
