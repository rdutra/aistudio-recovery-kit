"""Create a deliberately synthetic example; no character design or motion approval."""
import argparse,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from test_rig import fixture
p=argparse.ArgumentParser();p.add_argument("directory",type=Path);a=p.parse_args()
a.directory.mkdir(parents=True,exist_ok=False);fixture(a.directory)
print(a.directory/"clip.json")
