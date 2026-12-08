#!/usr/bin/env python3
"""Resume sprite processing from an immutable generated video, without GPU inference."""
import argparse
import fcntl
import os
import tempfile
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import generate_game_animation as ga

sys.path.insert(0, str(ga.SPRITE_DIR))
from sprite_processor import process, probe_video
from quality_assurance import run_qa


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def source_details(revision):
    revision = revision.resolve()
    source = revision / "source"
    if (revision / "generation-manifest.json").exists():
        raise ValueError("Already exported: recovery only accepts unfinished revisions")
    cfg = read(source / "sprite-config.json")
    meta = read(source / "phosphene-client-metadata.json")
    spec = read(source / "animation-spec.json")
    video = Path(cfg["source_video"])
    if not video.is_absolute():
        video = (source / video).resolve()
    if not video.is_file():
        raise ValueError(f"Missing original video: {video}")
    if not (source / "start-prepared.png").is_file():
        raise ValueError("Missing prepared input")
    return cfg, meta, spec, video


def plan(revision):
    cfg, meta, spec, video = source_details(revision)
    stream = next(s for s in meta["ffprobe"]["streams"] if s["codec_type"] == "video")
    return {"source_revision": str(revision.resolve()), "video": str(video),
            "prepared_size": cfg["anchor"].get("source_image_size_px"),
            "decoded_size": [stream["width"], stream["height"]],
            "engine": meta.get("engine"), "gpu_generation": False}


def recover(revision, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    revision = revision.resolve()
    cfg, meta, spec, video = source_details(revision)
    probe = probe_video(video, ffprobe)
    stream = probe["streams"][0]
    ref = cfg["anchor"].get("source_image_size_px")
    if ref and abs((stream["width"]/ref[0])/(stream["height"]/ref[1])-1) > .005 and not cfg.get("source_crop"):
        cfg["detect_letterbox"] = True
    # Repeated recovery of the same original returns the existing immutable export.
    for manifest in sorted(revision.parent.glob("r*/generation-manifest.json"), reverse=True):
        prior = read(manifest)
        if prior.get("recovered_from") == str(revision) and prior.get("video_sha256") == ga._sha(video):
            return {"revision": str(manifest.parent), "qa_status": prior["qa_status"],
                    "source_crop": prior.get("source_crop"), "production_approval": False, "already_recovered": True}
    number = max([0] + [int(p.name[1:]) for p in revision.parent.glob("r[0-9]*") if p.name[1:].isdigit()]) + 1
    dest = revision.parent / f"r{number:03d}"
    dest.mkdir(exist_ok=False)
    source = dest / "source"
    source.mkdir()
    try:
        # Keep historical evidence; copied video is byte-identical.
        shutil.copytree(revision / "source", source, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("generation-failure.json", "generated-video"))
        original_failure = revision / "source/generation-failure.json"
        if original_failure.exists():
            shutil.copy2(original_failure, source / "original-generation-failure.json")
        video_dir = source / "generated-video"
        video_dir.mkdir()
        copy = video_dir / video.name
        shutil.copy2(video, copy)
        digest = ga._sha(video)
        if ga._sha(copy) != digest:
            raise ValueError("Source copy checksum mismatch")
        # Resolve original relative dependencies before moving config.
        for key in ("previous_endpoint", "reference_turnaround"):
            if cfg.get(key):
                cfg[key] = str(ga._resolve(revision / "source", cfg[key]))
        cfg["palette"]["path"] = str(ga._resolve(revision / "source", cfg["palette"]["path"]))
        cfg.update(revision=dest.name, source_video=str(copy))
        config = source / "sprite-config.json"
        write(config, cfg)
        sprite = process(config, dest / "sprites", ffmpeg, ffprobe)
        qa = run_qa(sprite, ffmpeg=ffmpeg, ffprobe=ffprobe)
        report = read(qa / "qa_report.json")
        resolved = read(sprite / "source/config.json")
        write(dest / "generation-manifest.json", {
            "status": "complete", "recovery_only": True, "recovered_from": str(revision),
            "generation_engine": "h3" if "h3" in str(meta.get("engine", "")).lower() else "ltx",
            "generation_mode": meta.get("mode"), "prompt": meta.get("prompt"),
            "video_path": str(copy), "video_sha256": digest,
            "client_metadata_path": str(source / "phosphene-client-metadata.json"),
            "requested_dimensions_px": ref,
            "returned_video_dimensions_px": [stream["width"], stream["height"]],
            "source_crop": resolved.get("source_crop"),
            "sprite_revision": str(sprite), "qa_report": str(qa / "qa_report.json"),
            "qa_status": report["overall_status"], "production_approval": False,
            "completed_at_utc": datetime.now(timezone.utc).isoformat()})
        return {"revision": str(dest), "qa_status": report["overall_status"],
                "source_crop": resolved.get("source_crop"), "production_approval": False}
    except Exception as exc:
        write(source / "recovery-failure.json", {"stage": "post_processing",
              "recovered_from": str(revision), "error": str(exc), "production_approval": False})
        raise


def atomic_write(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(value, f, indent=2)
        f.write("\n")
        temp = f.name
    os.replace(temp, path)


def recover_queue(*args, **kwargs):
    try:
        from recover_project_queue import recover_queue as project_recover_queue
    except ModuleNotFoundError as exc:
        if exc.name != "recover_project_queue":
            raise
        raise ValueError("Queue recovery requires a local project adapter; use an individual revision instead") from exc
    return project_recover_queue(*args, **kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("revision", type=Path, nargs="?")
    p.add_argument("--queue", type=Path, help="Recover current blocked jobs while controller is stopped")
    p.add_argument("--limit", type=int)
    p.add_argument("--apply", action="store_true", help="Write a new candidate revision; default is read-only plan")
    p.add_argument("--ffmpeg", default="ffmpeg")
    p.add_argument("--ffprobe", default="ffprobe")
    args = p.parse_args()
    try:
        if bool(args.queue) == bool(args.revision):
            p.error("Provide either a revision or --queue")
        if args.queue:
            result = recover_queue(args.queue, args.apply, args.limit, args.ffmpeg, args.ffprobe)
        else:
            result = recover(args.revision, args.ffmpeg, args.ffprobe) if args.apply else plan(args.revision)
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(f"recovery: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
