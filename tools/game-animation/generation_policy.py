"""Resource-aware generation policy; lifetime counters are telemetry."""
import shutil
from urllib.request import urlopen
import json

DEFAULT_MEMORY_USAGE_PCT = 95
WARNING_MEMORY_USAGE_PCT = 90

def memory_safe(memory, max_usage_pct=DEFAULT_MEMORY_USAGE_PCT):
    """Used RAM is not OS pressure; permit higher usage only with normal pressure."""
    if not isinstance(memory, dict): return False
    pct = memory.get("pressure_pct")
    level = memory.get("pressure_level")
    if type(pct) not in (int, float) or not 0 <= pct <= 100: return False
    if level is not None and (type(level) is not int or level not in (1, 2)): return False
    threshold = max_usage_pct if level == 1 else min(max_usage_pct, WARNING_MEMORY_USAGE_PCT)
    return pct < threshold

def resolve_policy(manifest):
    limits={"max_new_h3":None,"max_new_ltx":None,"max_new_pose":None}
    for k,v in manifest.get("generation_budget",{}).items():
        if k not in limits or (v is not None and (type(v) is not int or v<1)):
            raise ValueError("Invalid optional generation cap: "+str(k))
        limits[k]=v
    retry=manifest.get("retry_policy",{})
    auto=retry.get("automatic_corrections_per_asset",2)
    owner=retry.get("owner_directed_corrections_per_asset",None)
    if type(auto) is not int or not 0<=auto<=20:raise ValueError("Automatic correction limit must be 0–20")
    if owner is not None and (type(owner) is not int or owner<1):raise ValueError("Invalid owner correction limit")
    resources=manifest.get("resource_policy",{})
    disk=resources.get("min_free_disk_gib",30)
    pressure=resources.get("max_memory_usage_pct",DEFAULT_MEMORY_USAGE_PCT)
    if type(disk) is not int or disk<30:raise ValueError("Disk reserve must be at least 30 GiB")
    if type(pressure) is not int or not 1<=pressure<=DEFAULT_MEMORY_USAGE_PCT:raise ValueError("Invalid memory threshold")
    return {**limits,"extra_generations_per_asset":auto,"owner_directed_corrections_per_asset":owner,"min_free_disk_gib":disk,"max_memory_usage_pct":pressure,"provider_timeout_seconds":240,"candidate_only":True}

def exhausted(count,limit):
    return limit is not None and count>=limit

class ResourceHold(RuntimeError):
    pass

def check_resources(path,policy,fetch=None,disk_usage=None):
    usage=(disk_usage or shutil.disk_usage)(path)
    if usage.free<policy["min_free_disk_gib"]*1024**3:
        raise ResourceHold("Free disk below "+str(policy["min_free_disk_gib"])+" GiB reserve")
    try:
        if fetch is None:
            with urlopen("http://127.0.0.1:8198/status",timeout=3) as f: status=json.load(f)
        else:status=fetch()
        m=status["memory"]; pct=m["pressure_pct"]; level=m.get("pressure_level")
        if type(pct) not in (int,float) or not 0<=pct<=100:raise ValueError("invalid memory telemetry")
    except Exception as exc:
        raise ResourceHold("Memory telemetry unavailable; inspect Phosphene before resuming") from exc
    if not memory_safe(m, policy["max_memory_usage_pct"]):
        raise ResourceHold("High unified memory usage or critical memory pressure; free memory before resuming")


class ResourceWait(RuntimeError):
    """A single job must wait; do not pause unrelated production."""

def pose_memory_preflight(status, available_percent, required_gib=12):
    mem=status.get('memory') or {}
    total=mem.get('total_gb'); used=mem.get('used_gb')
    if not isinstance(total,(int,float)) or not isinstance(used,(int,float)):
        return # provider preflight is authoritative
    if not isinstance(available_percent,(int,float)) or not 0<=available_percent<=100:
        return
    free=max(total-used,total*available_percent/100)
    if free<required_gib and not (status.get('helper') or {}).get('alive'):
        raise ResourceWait(f'FLUX needs {required_gib:g} GiB available; macOS reports {free:.1f} GiB. Waiting for memory without interrupting other applications.')
