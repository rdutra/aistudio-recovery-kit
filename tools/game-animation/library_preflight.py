"""Offline reference checks for the character library."""
import json,sys
from PIL import Image
def main():
    for p in json.load(sys.stdin):
        r=p["registration"]
        with Image.open(p["path"]) as im:
            if im.size!=(r["width"],r["height"]):raise ValueError("Reference dimensions differ from registered cell")
            im.verify()
        with Image.open(p["path"]) as im:
            a=im.convert("RGBA")
            if not set(a.getchannel("A").getdata())<={0,255}:raise ValueError("Reference alpha must be binary")
            if not a.getchannel("A").getbbox():raise ValueError("Empty reference")
            if a.getchannel("A").getextrema()==(255,255) and any(a.getpixel(x)[:3]!=(0,255,0) for x in [(0,0),(a.width-1,0),(0,a.height-1),(a.width-1,a.height-1)]):raise ValueError("Opaque pose requires pure green corners")
if __name__=="__main__":
    try:main()
    except Exception as e:print(str(e));sys.exit(1)
