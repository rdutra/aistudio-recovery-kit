"""Explicit semantic bypass, never a fabricated semantic PASS."""
import hashlib,json
from pathlib import Path
VERSION='terra-gate-bypass-v1'
class Disabled(RuntimeError):pass

def enabled(manifest):return manifest.get('retry_policy',{}).get('tera_validation_gate',True) is not False

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def receipt(rev):
 rev=Path(rev).resolve();g=rev/'generation-manifest.json'
 return {'version':VERSION,'outcome':'SKIPPED','checks':[],'summary':'Tera disabled by project settings. Semantic quality is unverified; owner playback review required.','source_generation_sha256':sha(g),'revision':str(rev),'provider':{'model':None},'production_approval':False}

def valid(manifest,rev,report):
 if enabled(manifest) or report.get('version')!=VERSION or report.get('outcome')!='SKIPPED' or report.get('checks')!=[]:return False
 try:return report==receipt(rev)
 except (OSError,ValueError):return False

def pose_wait(v):return v.get('status')=='POSE_TERA_DISABLED'
