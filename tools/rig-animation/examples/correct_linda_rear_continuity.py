"""Create anchor-preserving mirrored rear atlas candidates, never edit game assets."""
from pathlib import Path
import hashlib,json,sys
import numpy as np
from PIL import Image
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    root=Path.home()/'AIStudio';g=Path.home()/'dev/personal/the_third_interface/assets/art/characters/linda_r005_rig'
    out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for name,count,fps in [('idle_back',1,12),('walk_back',16,20),('sit_back',16,12),('seated_back',12,12)]:
        src=g/(name+'.png');a=np.array(Image.open(src).convert('RGBA'));h,w=a.shape[:2];assert h%576==0 and w%384==0
        target=np.zeros_like(a)
        cols=w//384
        for i in range(count):
            y,x=i//cols*576,i%cols*384
            cell=a[y:y+576,x:x+384]
            # x'=384-x, not 383-x: reflect about the actual registered x=192 anchor.
            assert not cell[:,0,3].any()
            target[y:y+576,x+1:x+384]=cell[:,1:][:,::-1]
            f=target[y:y+576,x:x+384]
            assert np.array_equal(f[:,1:][:,::-1],cell[:,1:])
            assert np.array_equal(np.sort(f[:,:,3],axis=1),np.sort(cell[:,:,3],axis=1))
        dst=out/(name+'.png');Image.fromarray(target).save(dst)
        rows.append({'clip':name,'source':str(src),'source_sha256':sha(src),'candidate_sha256':sha(dst),'frames':count,'fps':fps})
    corrected=np.array(Image.open(out/'idle_back.png'))
    board=np.array(Image.open(root/'outputs/rigs-unified/linda/back-board-r003/reference_corrected_back.png'))
    assert np.array_equal(corrected,board),'Board reference must match corrected idle exactly'
    (out/'continuity-manifest.json').write_text(json.dumps({'character':'linda','revision':'rear-continuity-r006-candidate','anchor':[192,521],'method':'per-cell reflection around x=192, no interpolation, original frame timing','source_rows':rows,'board_rest_matches_idle':True,'approval':'REVIEW_REQUIRED'},indent=2))
    print('Corrected four rear atlases; board rest matches idle pixel-exactly.')
if __name__=='__main__':main()
