"""Deterministic 2D linear-blend skinning of image-space triangle meshes."""
import math
import cv2
import numpy as np

def area(t):
    a,b,c=t
    return float((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))

def validate(mesh,bones,shape):
    if not isinstance(mesh,dict) or set(mesh)!={"vertices","triangles"}:raise ValueError("Expected mesh vertices and triangles")
    vertices=mesh["vertices"];triangles=mesh["triangles"]
    if not 3<=len(vertices)<=4096 or not 1<=len(triangles)<=8192:raise ValueError("Mesh size outside limits")
    xy=[];weights=[]
    for v in vertices:
        p=v["xy"];ws=v["weights"]
        if len(p)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) for x in p) or not 0<=p[0]<=shape[1] or not 0<=p[1]<=shape[0]:raise ValueError("Mesh vertex outside texture")
        if not isinstance(ws,dict) or not 1<=len(ws)<=4 or any(k not in bones or type(w) not in (int,float) or not math.isfinite(w) or not 0<w<=1 for k,w in ws.items()) or abs(sum(ws.values())-1)>1e-6:raise ValueError("Invalid normalized bone weights")
        xy.append(p);weights.append(ws)
    xy=np.asarray(xy,float)
    seen=set()
    for t in triangles:
        if len(t)!=3 or any(type(i)!=int or not 0<=i<len(xy) for i in t) or len(set(t))!=3 or tuple(sorted(t)) in seen or abs(area(xy[t]))<1e-5:raise ValueError("Degenerate or duplicate mesh triangle")
        seen.add(tuple(sorted(t)))
    return xy,weights,triangles

def deform(mesh,bind,world,attachment):
    xy,weights,triangles=mesh
    src=np.column_stack((xy,np.ones(len(xy))))
    # Evaluate the affine transform directly. Some macOS BLAS builds report
    # spurious floating-point flags for this small matrix multiplication.
    rest=np.column_stack([attachment[i,0]*src[:,0]+attachment[i,1]*src[:,1]+attachment[i,2] for i in range(3)])
    matrices={k:world[k]@np.linalg.inv(bind[k]) for k in world}
    dst=np.array([sum(w*(matrices[k]@v)[:2] for k,w in ws.items()) for v,ws in zip(rest,weights)])
    return dst

def raster(texture,mesh,dst,w,h):
    src,_,triangles=mesh
    mx=np.full((h,w),-1,np.float32);my=mx.copy();folded=False
    for ids in triangles:
        a=src[ids].astype(np.float32);b=dst[ids].astype(np.float32)
        if area(a)*area(b)<=1e-5:
            folded=True;continue
        lo=np.maximum(0,np.floor(b.min(0)).astype(int));hi=np.minimum([w-1,h-1],np.ceil(b.max(0)).astype(int));x,y=lo;u,v=hi
        if u<x or v<y:continue
        gridx,gridy=np.meshgrid(np.arange(x,u+1),np.arange(y,v+1))
        m=cv2.getAffineTransform(b,a);sx=m[0,0]*gridx+m[0,1]*gridy+m[0,2];sy=m[1,0]*gridx+m[1,1]*gridy+m[1,2]
        # Exact triangle inclusion avoids sampling beyond the mesh on shared edges.
        sign=1 if area(b)>0 else -1
        z=np.ones(gridx.shape,bool)
        for i,j in ((0,1),(1,2),(2,0)):
            edge=b[j]-b[i];z &= sign*(edge[0]*(gridy-b[i,1])-edge[1]*(gridx-b[i,0]))>=-1e-4
        mx[y:v+1,x:u+1][z]=sx[z];my[y:v+1,x:u+1][z]=sy[z]
    return cv2.remap(texture,mx,my,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT),folded
