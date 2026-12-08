"""Small orthographic catalogue views, projected from the same meshes as the scene viewport."""
import math
import struct
import zlib
from alct.transform import transform
from .scene import scene

def png_rgba(width, height, rgba):
    def chunk(name, data):
        return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data))
    scanlines=b"".join(b"\0"+rgba[y*width*4:(y+1)*width*4] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,6,0,0,0))+
            chunk(b"IDAT",zlib.compress(scanlines,5))+chunk(b"IEND",b""))


def rasterize(triangles,width=220,height=132):
    """Orthographic per-sample depth, including overlapping long/slanted triangles."""
    w,h=width*2,height*2
    pixels=[None]*(w*h)
    depth=[-math.inf]*(w*h)
    if triangles:
        x0=min(p[0] for pts,_ in triangles for p in pts);x1=max(p[0] for pts,_ in triangles for p in pts)
        y0=min(p[1] for pts,_ in triangles for p in pts);y1=max(p[1] for pts,_ in triangles for p in pts)
        scale=min(.9*w/max(1,x1-x0),.85*h/max(1,y1-y0))
        for pts,color in triangles:
            a,b,c=[(w/2+(x-(x0+x1)/2)*scale,h/2+(y-(y0+y1)/2)*scale,z) for x,y,z in pts]
            bx,by,bz=(b[j]-a[j] for j in range(3));cx,cy,cz=(c[j]-a[j] for j in range(3))
            area=bx*cy-cx*by
            if abs(area)<1e-10:continue
            slope_x=(bz*cy-cz*by)/area
            slope_y=(cz*bx-bz*cx)/area
            for y in range(max(0,math.ceil(min(a[1],b[1],c[1])-.5)),min(h,math.ceil(max(a[1],b[1],c[1])-.5))):
                sy=y+.5
                xs=[]
                for l,r in ((a,b),(b,c),(c,a)):
                    if (l[1]<=sy<r[1]) or (r[1]<=sy<l[1]):
                        xs.append(l[0]+(sy-l[1])*(r[0]-l[0])/(r[1]-l[1]))
                if len(xs)!=2:continue
                first=max(0,math.ceil(min(xs)-.5));end=min(w,math.ceil(max(xs)-.5))
                z=a[2]+(first+.5-a[0])*slope_x+(sy-a[1])*slope_y
                for i in range(y*w+first,y*w+end):
                    if z>depth[i]:
                        pixels[i]=color
                        depth[i]=z
                    z+=slope_x
    rgba=bytearray(width*height*4)
    for y in range(height):
        for x in range(width):
            i=y*2*w+x*2
            samples=[p for p in (pixels[i],pixels[i+1],pixels[i+w],pixels[i+w+1]) if p is not None]
            if samples:
                j=(y*width+x)*4
                rgba[j:j+4]=bytes([sum(channel)//len(samples) for channel in zip(*samples)]+[round(255*len(samples)/4)])
    return png_rgba(width,height,rgba)


def thumbnail(library, asset):
    row=library.structure(asset,"card",library.example["regions"][0]["id"],[0,0,0])
    data=scene(library.preview_layout(row),library)
    # Wall signs and rails can have their mounting angle baked into the component.
    # Turn the camera when the longest horizontal member would appear end-on.
    longest=0
    heading=(1,0)
    for part in data["instances"]:
        lo,hi=part["bounds"]
        for i,axis in enumerate(part["basis"]):
            horizontal=math.hypot(axis[0],axis[1])
            length=(hi[i]-lo[i])*horizontal
            if length>longest and horizontal>.8:
                longest=length
                heading=(axis[0]/horizontal,axis[1]/horizontal)
    ux,uy=heading if abs(.84*heading[0]+.54*heading[1])<.52 else (1,0)
    triangles=[]
    for part in data["instances"]:
        mesh=data["meshes"][part["mesh"]]
        rgb=bytes.fromhex(part.get("color_hex","#9BAAA4")[1:])
        points=[]
        for vertex in mesh["vertices"]:
            x,y,z=transform(vertex,part["basis"],part["position"])
            x,y=ux*x+uy*y,-uy*x+ux*y
            points.append((.84*x+.54*y,.24*x-.38*y-.89*z,.48*x-.75*y+.45*z))
        for a,b,c in mesh["triangles"]:
            p,q,r=points[a],points[b],points[c]
            u=[q[i]-p[i] for i in range(3)];v=[r[i]-p[i] for i in range(3)]
            nx=u[1]*v[2]-u[2]*v[1];ny=u[2]*v[0]-u[0]*v[2];nz=u[0]*v[1]-u[1]*v[0]
            norm=math.hypot(nx,ny,nz)
            if norm<1e-8:continue
            if nz>0:nx,ny,nz=-nx,-ny,-nz
            shade=.78+.22*(-nx*.5+ny*.55-nz*.6)/norm
            color=tuple(min(255,round(value*shade)) for value in rgb)
            triangles.append(((p,q,r),color))
    return rasterize(triangles)
