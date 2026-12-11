"""Versioned, engine-aware skill-family metadata shared by UI and installer."""
import json
from pathlib import Path

def load(root):
    doc=json.loads((Path(root)/".agents/skill-packs.json").read_text())
    packs=doc["packs"]; engines=doc["engines"]
    ids=[p["id"] for p in packs]; names=[n for p in packs for n in p["skills"]]
    actual={p.name for p in (Path(root)/".agents/skills").iterdir() if (p/"SKILL.md").is_file()}
    if len(ids)!=len(set(ids)) or len(names)!=len(set(names)) or set(names)!=actual:
        raise ValueError("Skill catalog must assign every canonical skill to exactly one family")
    eids=[e["id"] for e in engines]
    if len(eids)!=len(set(eids)) or "generic" not in eids or any(not set(e["packs"])<=set(ids) for e in engines):
        raise ValueError("Invalid engine pack configuration")
    return doc

def selected_names(doc,engine=None,packs=None):
    if engine and packs:raise ValueError("Select either --engine or --pack, not both")
    ids={p["id"] for p in doc["packs"]}
    if engine:
        e=next((e for e in doc["engines"] if e["id"]==engine),None)
        if not e:raise ValueError("Unknown project engine: "+engine)
        ids=set(e["packs"])
    elif packs:
        if not set(packs)<=ids:raise ValueError("Unknown skill pack: "+", ".join(sorted(set(packs)-ids)))
        ids=set(packs)
    return {n for p in doc["packs"] if p["id"] in ids for n in p["skills"]}
