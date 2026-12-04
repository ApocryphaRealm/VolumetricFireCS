import numpy as np, json, sys
w=r'D:\Claude output\6. current wip mods\VolumetricFireCS\work\df'
r=np.load(w+r'\campfire_df_raw.npy',mmap_mode='r')
F,NZ,NY,NX,_=r.shape
acc=np.zeros((NZ,NY,NX),np.float64)
for i in range(0,F,6): acc+= (r[i][...,0].astype(np.float32)/255)**2
acc/=len(range(0,F,6))
prof=acc.reshape(NZ,-1).max(1); pk=prof.max()
idx=np.where(prof>0.1*pk)[0]; base,top=idx[0]/NZ,(idx[-1]+1)/NZ
m=json.load(open(w+r'\campfire_df_meta.json'))
sx,sy,sz=m['size_cm']
yy,xx=np.mgrid[0:NY,0:NX]; cx=(xx+0.5)/NX*sx-sx/2; cy=(yy+0.5)/NY*sy-sy/2
mass=acc.sum(0); rr=np.sqrt(cx**2+cy**2).ravel(); o=np.argsort(rr); c=np.cumsum(mass.ravel()[o]); r90=rr[o][np.searchsorted(c,0.9*c[-1])]
comx=(mass*cx).sum()/mass.sum(); comy=(mass*cy).sum()/mass.sum()
print('base',round(base,3),'top',round(top,3),'r90_cm',round(r90,1),'units',round(r90*0.7,1),'com cm',round(comx,1),round(comy,1),'size units',[round(v*0.7,2) for v in m['size_cm']])
