"""Offline CPU-only editor validation; no provider calls or output generation."""
import sys,json
from pathlib import Path
from PIL import Image
from generate_game_animation import load_spec,prepare_start_image,build_prompt,SPRITE_DIR
sys.path.insert(0,str(SPRITE_DIR))
from sprite_processor import palette_colors

def main():
    spec,base=load_spec(Path(sys.argv[1]))
    out=spec["output_requirements"];g=spec["generation"];engine=g.get("engine","ltx")
    colors=palette_colors({"palette":spec["palette"],"_config_dir":str(base)})
    if len(colors)>255:raise ValueError("Palette exceeds 255 visible colors; one GIF color is reserved for chroma")
    dimensions={}
    for k in ("starting_image","end_image","previous_endpoint"):
        if not spec.get(k):continue
        with Image.open(spec[k]) as im:
            if im.width*im.height>4_194_304:raise ValueError("Input image exceeds 4 megapixels")
            im.verify()
        with Image.open(spec[k]) as im:
            rgba=im.convert("RGBA")
            if not set(rgba.getchannel("A").getdata())<={0,255}:raise ValueError("Endpoint alpha must be binary")
            if not rgba.getchannel("A").getbbox():raise ValueError("Empty endpoint")
            if rgba.getchannel("A").getextrema()==(255,255) and any(rgba.getpixel(p)[:3]!=(0,255,0) for p in [(0,0),(im.width-1,0),(0,im.height-1),(im.width-1,im.height-1)]):raise ValueError("Opaque endpoint requires pure green corners")
            dimensions[k]=list(im.size)
    for r in spec.get("character_references",[]):
        with Image.open(r["path"]) as im:
            if im.width*im.height>4_194_304:raise ValueError("Reference exceeds 4 megapixels")
            im.verify()
    if spec.get("previous_endpoint") and Path(spec["previous_endpoint"]).read_bytes()!=Path(spec["starting_image"]).read_bytes():raise ValueError("Previous endpoint must match start exactly")
    warnings=[]
    if engine=="h3" and spec["loop_behavior"]=="loop" and Path(spec["end_image"]).read_bytes()!=Path(spec["starting_image"]).read_bytes():raise ValueError("H3 loop must return to the exact starting reference")
    if engine=="ltx":
        size=dimensions["starting_image"];factor=spec["preparation"].get("upscale_factor",1);pad=spec["preparation"].get("padding_px",{})
        prepared=[size[0]*factor+pad.get("left",0)+pad.get("right",0),size[1]*factor+pad.get("top",0)+pad.get("bottom",0)]
        if max(prepared)>2048 or prepared[0]*prepared[1]>4_194_304:raise ValueError("Prepared image too large")
        image,_=prepare_start_image(spec,base);prepared=list(image.size)
        warnings.append("LTX has no guaranteed end keyframe. Live capability and size checks occur at dispatch.")
    else:
        prepared=None
        warnings.append("H3 preset dimensions and keyframe fit are checked at dispatch against live provider capabilities.")
    if dimensions["starting_image"]!=out["frame_size"]:warnings.append("Reference and output cell dimensions differ; inspect registration and scale.")
    if spec["loop_behavior"]=="loop":warnings.append("Loop ranking is not a certified start/loop/stop family; inspect playback and finalize transitions separately.")
    return {"engine":engine,"image_dimensions":dimensions,"palette_colors":len(colors),"prepared_size":prepared,"prompt":build_prompt(spec),"warnings":warnings}
if __name__=="__main__":
    try:print(json.dumps(main()))
    except Exception as e:print(str(e));sys.exit(1)
