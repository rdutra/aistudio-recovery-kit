"""Read-only deterministic technical QA and visual diagnostics for sprite revisions."""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from sprite_processor import ProcessingError, contact_sheet, crop_source_frame, extract_frames, gif_delays, matte, probe_video, sample_indices, sha256


DEFAULT_THRESHOLDS = {
    "anchor_drift_px": 2.0,
    "camera_translation_px": 2.0,
    "camera_zoom_fraction": 0.02,
    "scale_change_fraction": 0.02,
    "anatomy_ratio_fraction": 0.05,
    "green_spill_excess": 20,
    "green_spill_pixel_fraction": 0.002,
    "temporal_color_tv": 0.35,
    "speck_area_px": 3,
    "hole_area_px": 4,
    "max_duplicate_run": 2,
    "max_stationary_run": 4,
    "stationary_change_fraction": 0.001,
    "loop_seam_change_ratio": 2.5,
    "loop_min_motion_fraction": 0.001,
    "loop_min_endpoint_silhouette_iou": 0.6,
    "stationary_prop_drift_px": 2.0,
    "handoff_allowed_different_pixels": 0,
    "gif_duration_tolerance_ms": 20,
}


class QAError(RuntimeError):
    pass


def _check(name: str, status: str, metrics=None, threshold=None, detail="") -> dict:
    return {"name": name, "status": status, "metrics": metrics or {}, "threshold": threshold, "detail": detail}


def _status(checks: list[dict]) -> str:
    statuses = {c["status"] for c in checks}
    if "FAIL" in statuses: return "FAIL"
    if "REVIEW_REQUIRED" in statuses: return "REVIEW_REQUIRED"
    if "WARN" in statuses: return "WARN"
    return "PASS"


def _load_rgba_sheet(path: Path) -> np.ndarray:
    try:
        im = Image.open(path)
        im.load()
        if im.mode != "RGBA":
            raise QAError(f"{path.name} must be RGBA, got {im.mode}")
        return np.asarray(im).copy()
    except (OSError, ValueError) as exc:
        raise QAError(f"Missing or corrupted sprite sheet {path}: {exc}") from exc


def _frame_cells(sheet: np.ndarray, cell: tuple[int, int], count: int, columns: int) -> list[np.ndarray]:
    cw, ch = cell
    return [sheet[(i // columns)*ch:(i // columns+1)*ch, (i % columns)*cw:(i % columns+1)*cw].copy()
            for i in range(count)]


def _run_lengths(values: list[bool]) -> list[int]:
    result=[]; current=0
    for value in values:
        current = current + 1 if value else 0
        result.append(current)
    return result


def _bbox_iou(a: np.ndarray, b: np.ndarray) -> float:
    aa, bb = a.astype(bool), b.astype(bool)
    union = int(np.logical_or(aa, bb).sum())
    return float(np.logical_and(aa, bb).sum() / union) if union else 1.0


def _centroid(mask: np.ndarray) -> tuple[float, float] | None:
    ys, xs = np.where(mask)
    return (float(xs.mean()), float(ys.mean())) if len(xs) else None


def _measure_roi_drift(frames: list[np.ndarray], roi: list[int]) -> dict:
    x,y,w,h=map(int,roi); positions=[]
    for frame in frames:
        pt=_centroid(frame[y:y+h,x:x+w,3]>0)
        positions.append(None if pt is None else (pt[0]+x,pt[1]+y))
    valid=[p for p in positions if p]
    drift=max((math.hypot(p[0]-valid[0][0],p[1]-valid[0][1]) for p in valid),default=0.0)
    return {"positions_px":positions,"max_drift_px":drift}


def _source_edge_contact(alpha: np.ndarray) -> bool:
    return bool(np.any(alpha[0]) or np.any(alpha[-1]) or np.any(alpha[:,0]) or np.any(alpha[:,-1]))


def _palette_mismatch_count(rgb: np.ndarray, alpha: np.ndarray, allowed: set[tuple[int,int,int]]) -> int:
    return sum(1 for px in rgb[alpha==255] if tuple(map(int,px)) not in allowed)


def _green_spill_count(rgb: np.ndarray, alpha: np.ndarray, excess: int) -> int:
    green=rgb[:,:,1].astype(np.int16); other=np.maximum(rgb[:,:,0],rgb[:,:,2]).astype(np.int16)
    return int(np.count_nonzero((alpha==255)&((green-other)>excess)))


def _dimension_spread(frames: list[np.ndarray], roi: list[int]) -> tuple[float,list[list[int]]]:
    x,y,w,h=map(int,roi); dims=[]
    for f in frames:
        yy,xx=np.where(f[y:y+h,x:x+w,3]>0)
        dims.append([int(xx.max()-xx.min()+1),int(yy.max()-yy.min()+1)] if len(xx) else [0,0])
    valid=[d for d in dims if min(d)>0]; widths=[d[0] for d in valid]; heights=[d[1] for d in valid]
    spread=max(max(widths)/min(widths)-1,max(heights)/min(heights)-1) if widths and heights else math.inf
    return max(spread,0.0),dims


def _resolve(base: Path, value: str | None) -> Path | None:
    if not value: return None
    p = Path(value).expanduser()
    return p if p.is_absolute() else (base / p).resolve()


def _effective_thresholds(config: dict, qa_cfg: dict) -> dict:
    result = dict(DEFAULT_THRESHOLDS)
    result.update(qa_cfg.get("thresholds", {}))
    animation = qa_cfg.get("animation_types", {}).get(config.get("animation_type", {}), {})
    result.update(animation.get("thresholds", {}))
    character = qa_cfg.get("characters", {}).get(config.get("character", {}), {})
    result.update(character.get("thresholds", {}))
    for name,value in result.items():
        if not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise QAError(f"QA threshold {name} must be a finite non-negative number")
    return result


def _validate_roi(roi: list[int] | None, size: tuple[int,int], name: str) -> None:
    if roi is None: return
    if not isinstance(roi,list) or len(roi)!=4 or any(not isinstance(v,int) for v in roi):
        raise QAError(f"{name} must be integer [x,y,width,height]")
    x,y,w,h=roi; maxw,maxh=size
    if min(x,y)<0 or min(w,h)<1 or x+w>maxw or y+h>maxh:
        raise QAError(f"{name} lies outside its {maxw}x{maxh} coordinate space")


def _check_png(path: Path, mode: str) -> np.ndarray:
    try:
        with Image.open(path) as image:
            image.load()
            if image.mode != mode: raise QAError(f"{path.name} has mode {image.mode}; expected {mode}")
            return np.asarray(image).copy()
    except (OSError, ValueError) as exc:
        raise QAError(f"Missing/corrupt {path}: {exc}") from exc


def _component_metrics(mask: np.ndarray, speck_limit: int, hole_limit: int) -> dict:
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    areas = [int(stats[i, cv2.CC_STAT_AREA]) for i in range(1, count)]
    fg_specks = [a for a in areas if a <= speck_limit]
    # Count only enclosed transparent components inside the subject bounds; exterior background is ignored.
    inv = (~mask).astype(np.uint8)
    h, w = mask.shape
    flood = inv.copy(); flood_mask = np.zeros((h+2,w+2),np.uint8)
    for x in range(w):
        if flood[0,x] == 1: cv2.floodFill(flood,flood_mask,(x,0),2)
        if flood[h-1,x] == 1: cv2.floodFill(flood,flood_mask,(x,h-1),2)
    for y in range(h):
        if flood[y,0] == 1: cv2.floodFill(flood,flood_mask,(0,y),2)
        if flood[y,w-1] == 1: cv2.floodFill(flood,flood_mask,(w-1,y),2)
    holes = (flood == 1).astype(np.uint8)
    hc, _, hs, _ = cv2.connectedComponentsWithStats(holes, 8)
    hole_areas = [int(hs[i,cv2.CC_STAT_AREA]) for i in range(1,hc)]
    return {"foreground_components": count-1, "speck_count": len(fg_specks), "speck_pixels": sum(fg_specks),
            "enclosed_holes": len(hole_areas), "small_hole_pixels": sum(a for a in hole_areas if a <= hole_limit)}


def _loop_metrics(frames: list[np.ndarray], thresholds: dict) -> dict:
    masks=[frame[:,:,3] > 0 for frame in frames]
    centers=[_centroid(mask) for mask in masks]
    adjacent=[]; silhouette_changes=[]; rgb_changes=[]
    for fa,fb,a,b in zip(frames,frames[1:],masks,masks[1:]):
        silhouette_changes.append(float(np.logical_xor(a,b).mean()))
        visible=(fa[:,:,3]>0)|(fb[:,:,3]>0)
        rgb_changes.append(float(np.any(fa[:,:,:3]!=fb[:,:,:3],axis=2)[visible].mean()) if visible.any() else 0.0)
        adjacent.append(max(silhouette_changes[-1],rgb_changes[-1]))
    seam_alpha=float(np.logical_xor(masks[-1],masks[0]).mean())
    seam_visible=masks[-1]|masks[0]
    seam_rgb=float(np.any(frames[-1][:,:,:3]!=frames[0][:,:,:3],axis=2)[seam_visible].mean()) if seam_visible.any() else 0.0
    seam=max(seam_alpha,seam_rgb)
    interior=float(np.median(adjacent)) if adjacent else 0.0
    seam_ratio=(seam / max(interior, 1e-9)) if frames else math.inf
    iou=_bbox_iou(masks[0],masks[-1])
    motion=float(np.mean(adjacent)) if adjacent else 0.0
    # Centroid velocity at both ends is an additional signal; it is not a pose or gait classifier.
    def velocity(p, q):
        return None if p is None or q is None else (q[0]-p[0],q[1]-p[1])
    start_v=velocity(centers[0],centers[1]) if len(centers)>1 else None
    end_v=velocity(centers[-2],centers[-1]) if len(centers)>1 else None
    seam_v=velocity(centers[-1],centers[0]) if len(centers)>1 else None
    velocity_gap=None if start_v is None or seam_v is None else math.hypot(start_v[0]-seam_v[0],start_v[1]-seam_v[1])
    return {"first_last_silhouette_iou":iou,"mean_adjacent_silhouette_change_fraction":motion,
            "mean_adjacent_alpha_change_fraction":float(np.mean(silhouette_changes)) if silhouette_changes else 0.0,
            "mean_adjacent_rgb_change_fraction":float(np.mean(rgb_changes)) if rgb_changes else 0.0,
            "seam_silhouette_change_fraction":seam_alpha,"seam_rgb_change_fraction":seam_rgb,"seam_visual_change_fraction":seam,"seam_to_median_change_ratio":seam_ratio,
            "start_velocity_centroid_px":start_v,"end_velocity_centroid_px":end_v,"seam_velocity_centroid_px":seam_v,"start_to_seam_velocity_gap_px":velocity_gap,
            "centroids_px":centers}


def _compare_handoff(base: Path, handoff: dict, frames: list[np.ndarray]) -> dict:
    prev_path=_resolve(base,handoff.get("previous_endpoint"))
    if prev_path is None or not prev_path.is_file():
        return {"status":"REVIEW_REQUIRED","detail":"Previous approved endpoint was not supplied or is missing."}
    try:
        previous=np.asarray(Image.open(prev_path).convert("RGBA"))
    except OSError as exc:
        return {"status":"FAIL","detail":f"Cannot decode previous endpoint: {exc}"}
    current=frames[0].copy()
    dx,dy=handoff.get("offset_xy",[0,0])
    if not isinstance(dx,int) or not isinstance(dy,int):
        return {"status":"FAIL","detail":"Handoff registration offsets must be integers."}
    # Translate previous into the next cell's coordinates. No scaling/interpolation is allowed.
    aligned=np.zeros_like(current)
    h,w=current.shape[:2]; ph,pw=previous.shape[:2]
    sx0=max(0,-dx); sy0=max(0,-dy); dx0=max(0,dx); dy0=max(0,dy)
    ww=min(pw-sx0,w-dx0); hh=min(ph-sy0,h-dy0)
    if ww>0 and hh>0: aligned[dy0:dy0+hh,dx0:dx0+ww]=previous[sy0:sy0+hh,sx0:sx0+ww]
    compare=np.ones((h,w),dtype=bool)
    for x,y,rw,rh in handoff.get("exclude_regions",[]): compare[y:y+rh,x:x+rw]=False
    # Pixels transparent on both images are not visible handoff content.
    compare &= (aligned[:,:,3]>0) | (current[:,:,3]>0)
    different=np.any(aligned!=current,axis=2)&compare
    count=int(different.sum()); allowed=int(handoff.get("allowed_different_pixels",0))
    return {"status":"PASS" if count<=allowed else "FAIL","different_visible_pixels":count,
            "compared_visible_pixels":int(compare.sum()),"offset_xy":[dx,dy],"excluded_regions":handoff.get("exclude_regions",[]),
            "detail":"Exact RGBA comparison after documented integer translation and excluded prop regions."}


def _camera_drift(source_frames: list[Path], roi: list[int] | None) -> dict:
    if not roi: return {"status":"REVIEW_REQUIRED","detail":"No stationary camera ROI configured; character motion is not a camera reference."}
    x,y,w,h=map(int,roi)
    first=cv2.imread(str(source_frames[0]),cv2.IMREAD_GRAYSCALE)[y:y+h,x:x+w]
    if first.size==0: return {"status":"FAIL","detail":"camera_roi is outside source frame bounds"}
    points=cv2.goodFeaturesToTrack(first,maxCorners=500,qualityLevel=.01,minDistance=5)
    if points is None or len(points)<8: return {"status":"REVIEW_REQUIRED","detail":"Too few stationary ROI features for reliable camera estimate."}
    translations=[]; zooms=[]
    for path in source_frames[1:]:
        gray=cv2.imread(str(path),cv2.IMREAD_GRAYSCALE)[y:y+h,x:x+w]
        moved,status,_=cv2.calcOpticalFlowPyrLK(first,gray,points,None)
        if moved is None or status is None or int(status.sum())<8: continue
        matrix,inliers=cv2.estimateAffinePartial2D(points[status.ravel()==1],moved[status.ravel()==1],method=cv2.RANSAC)
        if matrix is not None:
            translations.append([float(matrix[0,2]),float(matrix[1,2])])
            zooms.append(float(math.hypot(matrix[0,0],matrix[1,0])-1.0))
    if not translations: return {"status":"REVIEW_REQUIRED","detail":"No stable camera transforms could be estimated."}
    return {"status":"MEASURED","translation_px_by_frame":translations,"zoom_fraction_by_frame":zooms,
            "max_translation_px":max(math.hypot(*p) for p in translations),"max_abs_zoom_fraction":max(abs(z) for z in zooms)}


def _diagnostics(out: Path, frames: list[np.ndarray], cell: tuple[int,int], columns: int,
                 loop: dict, anchor: list[int], reference: Path | None, drift: dict) -> None:
    ims=[Image.fromarray(frame) for frame in frames]
    sheet=contact_sheet(ims,columns,cell); sheet.save(out/"contact_sheet.png"); draw=ImageDraw.Draw(sheet)
    cw,ch=cell
    for i in range(len(frames)):
        ox,oy=(i%columns)*cw,(i//columns)*ch; ax,ay=anchor
        draw.line((ox+ax-5,oy+ay,ox+ax+5,oy+ay),fill=(255,0,0),width=1)
        draw.line((ox+ax,oy+ay-5,ox+ax,oy+ay+5),fill=(255,0,0),width=1)
    sheet.save(out/"anchor_overlay.png")
    picks=sorted(set([0,len(frames)//2,len(frames)-1]))
    silhouettes=Image.new("RGB",(cw*len(picks),ch),(16,16,16))
    for col,i in enumerate(picks):
        silhouette=np.where(frames[i][:,:,3,None]>0,255,0).astype(np.uint8)
        silhouettes.paste(Image.fromarray(np.repeat(silhouette,3,axis=2)),(col*cw,0))
    silhouettes.save(out/"silhouette_comparison.png")
    seam=Image.new("RGB",(cw*2,ch),(16,16,16))
    for col,i in enumerate((0,len(frames)-1)):
        im=Image.fromarray(frames[i]); bg=Image.new("RGBA",(cw,ch),(64,64,64,255)); bg.alpha_composite(im)
        seam.paste(bg.convert("RGB"),(col*cw,0))
    ImageDraw.Draw(seam).text((2,2),f"first / last; silhouette IoU={loop['first_last_silhouette_iou']:.3f}",fill=(255,255,0))
    seam.save(out/"loop_seam.png")
    if reference and reference.is_file():
        try:
            ref=Image.open(reference).convert("RGBA"); ref.thumbnail((cw,ch),Image.Resampling.NEAREST)
            current=Image.fromarray(frames[len(frames)//2],"RGBA")
            comp=Image.new("RGB",(cw*2,ch),(40,40,40))
            for x,im in ((0,ref),(cw,current)):
                bg=Image.new("RGBA",(cw,ch),(48,48,48,255)); bg.alpha_composite(im,(0,0)); comp.paste(bg.convert("RGB"),(x,0))
            ImageDraw.Draw(comp).text((2,2),"reference / middle frame",fill=(255,255,0)); comp.save(out/"reference_comparison.png")
        except OSError: pass
    else:
        missing=Image.new("RGB",(cw*2,ch),(32,32,32)); ImageDraw.Draw(missing).text((8,8),"Reference unavailable; visual comparison required",fill=(255,220,0)); missing.save(out/"reference_comparison.png")
    # Compact deterministic drift chart/report; plot source camera transform magnitudes where measured.
    chart=Image.new("RGB",(640,240),(24,24,24)); d=ImageDraw.Draw(chart)
    d.text((12,10),"Camera drift measurements (configured stationary ROI)",fill=(255,255,255))
    if drift.get("max_translation_px") is not None:
        vals=[math.hypot(*p) for p in drift["translation_px_by_frame"]]; scale=170/max(max(vals),1)
        d.line([(40+i*max(1,560//max(len(vals),1)),210-v*scale) for i,v in enumerate(vals)],fill=(40,190,255),width=2)
        d.text((12,220),f"max translation: {drift['max_translation_px']:.2f}px; max |zoom|: {drift['max_abs_zoom_fraction']:.4f}",fill=(220,220,220))
    else: d.text((12,100),drift.get("detail","Camera drift not measured"),fill=(255,200,80))
    chart.save(out/"drift_measurements.png")


def run_qa(asset_dir: Path, output_dir: Path | None = None, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> Path:
    asset_dir=asset_dir.resolve()
    try:
        manifest=json.loads((asset_dir/"manifest.json").read_text())
        config=json.loads((asset_dir/"source"/"config.json").read_text())
    except (OSError,ValueError) as exc:
        raise QAError(f"Asset revision needs readable manifest.json and source/config.json: {exc}") from exc
    from sprite_processor import validate_config
    config.setdefault("schema_version","1.0")
    try: validate_config(config)
    except ProcessingError as exc: raise QAError(f"Stored animation config is invalid: {exc}") from exc
    if not isinstance(manifest.get("animation"),dict) or not isinstance(manifest.get("source"),dict):
        raise QAError("manifest.json must contain animation and source objects")
    qa_cfg=config.get("qa",{})
    if not isinstance(qa_cfg,dict): raise QAError("config.qa must be an object")
    thresholds=_effective_thresholds(config,qa_cfg); animation=manifest["animation"]
    anim_id=animation["id"]; count=int(animation["frame_count"]); cols=int(animation["columns"])
    cw,ch=map(int,animation["cell_size"]); cell=(cw,ch); rows=int(animation["rows"])
    if min(count,cols,cw,ch,rows)<1: raise QAError("Manifest frame count, columns, rows and cell dimensions must be positive")
    for field in ("character_scale_roi","anchor_roi","stationary_prop_roi"):
        _validate_roi(qa_cfg.get(field),cell,f"qa.{field}")
    handoff_validation=qa_cfg.get("handoff",{})
    if not isinstance(handoff_validation,dict): raise QAError("qa.handoff must be an object")
    for region in handoff_validation.get("exclude_regions",[]): _validate_roi(region,cell,"qa.handoff.exclude_regions entry")
    offset=handoff_validation.get("offset_xy",[0,0])
    if not isinstance(offset,list) or len(offset)!=2 or any(not isinstance(v,int) for v in offset): raise QAError("qa.handoff.offset_xy must contain two integers")
    allowed_diffs=handoff_validation.get("allowed_different_pixels",thresholds["handoff_allowed_different_pixels"])
    if not isinstance(allowed_diffs,int) or allowed_diffs<0: raise QAError("qa.handoff.allowed_different_pixels must be a non-negative integer")
    rows_expected=math.ceil(count/max(cols,1))
    if output_dir is None:
        output_dir=asset_dir/("qa-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    output_dir=Path(output_dir); output_dir.mkdir(parents=True,exist_ok=False)
    checks=[]
    def add(name,status,metrics=None,threshold=None,detail=""): checks.append(_check(name,status,metrics,threshold,detail))

    rgba_path=asset_dir/f"{anim_id}_rgba.png"; chroma_path=asset_dir/f"{anim_id}_chroma.png"; gif_path=asset_dir/f"{anim_id}_preview.gif"
    try:
        rgba=_load_rgba_sheet(rgba_path); chroma=_check_png(chroma_path,"RGB")
        add("sprite_files_decode","PASS",{"rgba_size":list(rgba.shape[1::-1]),"chroma_size":list(chroma.shape[1::-1])})
    except QAError as exc:
        add("sprite_files_decode","FAIL",detail=str(exc))
        result={"schema_version":"1.0","asset_revision":str(asset_dir),"created_at_utc":datetime.now(timezone.utc).isoformat(),
                "overall_status":"FAIL","production_approval":"BLOCKED","thresholds":thresholds,"checks":checks,
                "limitations":["Missing/corrupt sprite sheets prevent downstream pixel diagnostics."]}
        (output_dir/"qa_report.json").write_text(json.dumps(result,indent=2))
        return output_dir
    expected=(cw*cols,ch*rows_expected)
    dims_ok=rgba.shape[1::-1]==expected and chroma.shape[1::-1]==expected and rows==rows_expected
    add("cell_dimensions","PASS" if dims_ok else "FAIL",{"expected_sheet_size":list(expected),"rgba_sheet_size":list(rgba.shape[1::-1]),"chroma_sheet_size":list(chroma.shape[1::-1]),"cell_size":[cw,ch],"manifest_rows":rows,"expected_rows":rows_expected})
    if not dims_ok:
        result={"schema_version":"1.0","asset_revision":str(asset_dir),"created_at_utc":datetime.now(timezone.utc).isoformat(),
                "overall_status":"FAIL","production_approval":"BLOCKED","thresholds":thresholds,"checks":checks,
                "limitations":["Incorrect sheet dimensions prevent reliable cell extraction and downstream checks."]}
        (output_dir/"qa_report.json").write_text(json.dumps(result,indent=2))
        return output_dir
    frames=_frame_cells(rgba,cell,count,cols)
    expected_files=manifest.get("sha256",{}); file_errors=[]
    for name,digest in expected_files.items():
        candidate=asset_dir/name
        if not candidate.is_file(): file_errors.append({"file":name,"problem":"missing"})
        elif sha256(candidate)!=digest: file_errors.append({"file":name,"problem":"checksum mismatch"})
    add("export_file_integrity","PASS" if expected_files and not file_errors else "FAIL" if file_errors else "REVIEW_REQUIRED",
        {"hashed_file_count":len(expected_files),"errors":file_errors},detail="Checks output checksums recorded in manifest; old manifests without hashes require review.")
    # Manifest hashes make row-major order verifiable against the deterministic export order.
    meta=animation.get("frames",[]); ordered=True; hash_checked=0
    for i,frame in enumerate(frames):
        expected_hash=meta[i].get("rgba_sha256") if i<len(meta) else None
        if expected_hash:
            hash_checked+=1
            if hashlib.sha256(frame.tobytes()).hexdigest()!=expected_hash: ordered=False
    add("row_major_order","PASS" if ordered and hash_checked==count else "REVIEW_REQUIRED",
        {"frame_count":count,"columns":cols,"rows":rows,"order":animation.get("order"),"verified_cell_hashes":hash_checked},
        detail="Cell content hashes verify row-major ordering." if ordered and hash_checked==count else "Older manifest lacks per-cell hashes; visual order cannot be mechanically verified.")

    alpha_bad=sum(int(np.count_nonzero(~np.isin(f[:,:,3],[0,255]))) for f in frames)
    add("binary_alpha","PASS" if alpha_bad==0 else "FAIL",{"non_binary_alpha_pixels":alpha_bad},"alpha ∈ {0,255}")
    transparent_rgb=sum(int(np.count_nonzero(np.any(f[f[:,:,3]==0,:3]!=0,axis=1))) for f in frames)
    add("transparent_rgb_zero","PASS" if transparent_rgb==0 else "FAIL",{"transparent_pixels_with_nonzero_rgb":transparent_rgb})
    # Chroma pixels are checked exactly for all transparent pixels and every unoccupied atlas cell.
    chroma_bad=0; foreground_color_mismatches=0
    for i,f in enumerate(frames):
        c=chroma[(i//cols)*ch:(i//cols+1)*ch,(i%cols)*cw:(i%cols+1)*cw]
        chroma_bad+=int(np.count_nonzero(np.any(c[f[:,:,3]==0]!=[0,255,0],axis=1)))
        foreground_color_mismatches+=int(np.count_nonzero(np.any(c[f[:,:,3]==255]!=f[f[:,:,3]==255,:3],axis=1)))
    unused_bad=0
    for i in range(count,rows*cols):
        x,y=(i%cols)*cw,(i//cols)*ch
        unused_bad+=int(np.count_nonzero(np.any(chroma[y:y+ch,x:x+cw]!=[0,255,0],axis=2)))
        unused_bad+=int(np.count_nonzero(rgba[y:y+ch,x:x+cw]))
    add("chroma_green_and_unused_padding","PASS" if chroma_bad==unused_bad==foreground_color_mismatches==0 else "FAIL",
        {"transparent_chroma_mismatches":chroma_bad,"foreground_color_mismatches":foreground_color_mismatches,"nonempty_unused_cell_values":unused_bad},"transparent RGB=(0,255,0); opaque pixels match RGBA; unused RGBA=(0,0,0,0)")

    allowed={tuple(x) for x in manifest.get("palette",{}).get("colors",[])}
    palette_bad=0; spill_pixels=0; fg_pixels=0; specks=holes=0; color_hist=[]; frame_hashes=[]
    for frame in frames:
        visible=frame[:,:,3]==255; rgb=frame[:,:,:3]
        fg_pixels+=int(visible.sum())
        if allowed: palette_bad+=_palette_mismatch_count(rgb,frame[:,:,3],allowed)
        spill_pixels+=_green_spill_count(rgb,frame[:,:,3],thresholds["green_spill_excess"])
        cm=_component_metrics(visible,thresholds["speck_area_px"],thresholds["hole_area_px"]); specks+=cm["speck_count"]; holes+=cm["enclosed_holes"]
        hist=np.zeros(len(allowed),dtype=np.int64) if allowed else np.zeros(1,dtype=np.int64)
        if allowed:
            idx={c:j for j,c in enumerate(sorted(allowed))}
            for px in rgb[visible]: hist[idx.get(tuple(map(int,px)),0)]+=1
        color_hist.append(hist)
        frame_hashes.append(hashlib.sha256(frame.tobytes()).hexdigest())
    spill_fraction=spill_pixels/max(fg_pixels,1)
    add("approved_palette_membership","PASS" if allowed and palette_bad==0 else "FAIL" if allowed else "REVIEW_REQUIRED",{"unapproved_foreground_pixels":palette_bad,"palette_size":len(allowed)},detail="Exact RGB membership against manifest palette; an absent palette is not a pass.")
    spill_status="WARN" if spill_fraction>thresholds["green_spill_pixel_fraction"] else "PASS"
    add("foreground_green_spill",spill_status,{"green_dominant_pixels":spill_pixels,"foreground_pixels":fg_pixels,"fraction":spill_fraction},thresholds["green_spill_pixel_fraction"],"Foreground green dominance is a review signal; costume accents can be legitimately green.")
    add("isolated_specks_and_holes","WARN" if specks or holes else "PASS",{"small_components":specks,"enclosed_holes":holes},
        {"speck_area_px":thresholds["speck_area_px"],"hole_area_px":thresholds["hole_area_px"]},"Counts are conservative topology signals, not automatic cleanup instructions.")

    duplicates=[frame_hashes[i]==frame_hashes[i-1] for i in range(1,len(frame_hashes))]
    changes=[float(np.mean(frames[i][:,:,3]!=frames[i-1][:,:,3])) for i in range(1,len(frames))]
    # Include RGB changes on jointly opaque pixels as well as silhouette changes.
    for index,value in enumerate(changes,1):
        both=(frames[index][:,:,3]==255)&(frames[index-1][:,:,3]==255)
        changes[index-1]=max(value,float(np.any(frames[index][:,:,:3]!=frames[index-1][:,:,:3],axis=2)[both].mean()) if both.any() else 0.0)
    stationary=[v<=thresholds["stationary_change_fraction"] for v in changes]
    max_dup=max(_run_lengths(duplicates),default=0); max_stationary=max(_run_lengths(stationary),default=0)
    hold_warn=max_dup>thresholds["max_duplicate_run"] or max_stationary>thresholds["max_stationary_run"]
    add("duplicate_frames_and_stationary_holds","WARN" if hold_warn else "PASS",
        {"consecutive_duplicate_transitions":sum(duplicates),"max_duplicate_run":max_dup,"max_stationary_run":max_stationary,"frame_change_fractions":changes},
        {"max_duplicate_run":thresholds["max_duplicate_run"],"max_stationary_run":thresholds["max_stationary_run"],"stationary_change_fraction":thresholds["stationary_change_fraction"]})
    if color_hist and allowed:
        tv=[]
        for a,b in zip(color_hist,color_hist[1:]):
            denom=max(int(a.sum()+b.sum()),1); tv.append(float(np.abs(a/a.sum().clip(min=1)-b/b.sum().clip(min=1)).sum()/2))
        mean_tv=float(np.mean(tv)) if tv else 0.0
        color_limit=float(thresholds["temporal_color_tv"])
        add("temporal_color_stability","WARN" if mean_tv>color_limit else "PASS",{"mean_palette_histogram_total_variation":mean_tv,"max_palette_histogram_total_variation":max(tv,default=0.0)},color_limit,
            "Pose changes also alter palette histograms; interpret alongside contact sheet.")
    else: add("temporal_color_stability","REVIEW_REQUIRED",detail="Palette unavailable; temporal palette consistency cannot be checked.")

    transform=manifest.get("transform",{}); scale=float(transform.get("scale",0))
    scale_roi=qa_cfg.get("character_scale_roi")
    if scale_roi:
        spread,dims=_dimension_spread(frames,scale_roi)
        add("uniform_character_scale","WARN" if spread>thresholds["scale_change_fraction"] else "PASS",
            {"manifest_global_scale":scale,"tracked_roi_dimensions_px":dims,"max_dimension_spread_fraction":spread},thresholds["scale_change_fraction"],"ROI must isolate a stable anatomical or prop landmark; pose-dependent silhouette changes can also alter it.")
    else:
        add("uniform_character_scale","REVIEW_REQUIRED",{"manifest_global_scale":scale},thresholds["scale_change_fraction"],"The manifest has one fixed transform, but source-scale wobble cannot be separated from pose changes without qa.character_scale_roi or a stationary camera ROI.")

    # Anchor ROI and prop ROI are measured only if explicitly isolated in config; acting is never removed.
    anchor_roi=qa_cfg.get("anchor_roi")
    if anchor_roi:
        metrics=_measure_roi_drift(frames,anchor_roi); drift_px=metrics["max_drift_px"]
        add("stationary_anchor_drift","WARN" if drift_px>thresholds["anchor_drift_px"] else "PASS",metrics,thresholds["anchor_drift_px"],"Only meaningful when anchor_roi isolates a stationary contact feature. Natural gait bob is not corrected.")
    else: add("stationary_anchor_drift","REVIEW_REQUIRED",detail="Configure qa.anchor_roi for an isolated stationary anchor; the declared cell anchor alone cannot measure image drift.")
    prop_roi=qa_cfg.get("stationary_prop_roi")
    if prop_roi:
        metrics=_measure_roi_drift(frames,prop_roi); drift=metrics["max_drift_px"]
        limit=float(thresholds["stationary_prop_drift_px"])
        add("stationary_prop_movement","WARN" if drift>limit else "PASS",metrics,limit,"Measure only an ROI containing a stationary prop; moving chairs must be configured as intentional.")
    elif config.get("prop_mode","character_only")!="character_only":
        add("stationary_prop_movement","REVIEW_REQUIRED",detail="Composite prop/chair asset has no isolated qa.stationary_prop_roi; movement intent cannot be inferred.")
    else: add("stationary_prop_movement","PASS",detail="Not applicable: character-only animation.")

    source_value=manifest.get("source",{}).get("path")
    source_copied=asset_dir/"source"/Path(source_value or "source.mp4").name
    source=source_copied if source_copied.is_file() else Path(source_value or "")
    decoded_source=[]; source_probe=None
    if not source.is_file():
        add("source_video_integrity","FAIL",detail=f"Original source video unavailable: {source}")
        add("source_frame_timestamps","FAIL",detail="Cannot validate timestamps without source video.")
    else:
        try:
            actual_hash=sha256(source); source_probe=probe_video(source,ffprobe)
            source_ok=actual_hash==manifest.get("source",{}).get("sha256")
            add("source_video_integrity","PASS" if source_ok else "FAIL",{"path":str(source),"sha256":actual_hash,"expected_sha256":manifest.get("source",{}).get("sha256"),"frame_count":len(source_probe["frame_timestamps"])})
            selected=[int(f["source_index"]) for f in animation.get("frames",[])]
            timestamps=source_probe["frame_timestamps"]
            timestamp_ok=all(0<=i<len(timestamps) and abs(timestamps[i]-float(animation["frames"][n]["timestamp_sec"]))<0.002 for n,i in enumerate(selected))
            add("source_frame_timestamps","PASS" if timestamp_ok else "FAIL",{"selected_indices":selected,"timestamp_count":len(timestamps),"strictly_increasing":all(b>a for a,b in zip(timestamps,timestamps[1:]))})
            expected_indices=sample_indices(timestamps,float(config["target_fps"]),config.get("keep_source_endpoints",True))
            selection=manifest.get("loop_selection",{})
            if selection.get("terminal_excluded"):
                start,end=selection["selected_range"]
                if not (0<=start<end<len(expected_indices)) or selection.get("terminal_source_index")!=expected_indices[end]:
                    raise ProcessingError("Invalid loop selection provenance")
                expected_indices=expected_indices[start:end]
            expected_count=qa_cfg.get("expected_frame_count",len(expected_indices))
            selected_ok=selected==expected_indices
            count_ok=count==int(expected_count)==len(expected_indices) and selected_ok
            add("expected_frame_count","PASS" if count_ok else "FAIL",{"actual":count,"expected":expected_count,"expected_from_timestamp_sampling":len(expected_indices),"selected_indices_match_sampling":selected_ok,"manifest_indices":selected,"expected_indices":expected_indices})
            with tempfile.TemporaryDirectory(prefix="sprite-qa-source-") as work:
                decoded_source=extract_frames(source,Path(work)/"frames",len(timestamps),ffmpeg)
                # Full decode extraction count proves no frame silently failed in the source stream.
                add("missing_or_corrupt_source_frames","PASS" if len(decoded_source)==len(timestamps) else "FAIL",{"decoded":len(decoded_source),"probed":len(timestamps)})
                if qa_cfg.get("camera_roi"):
                    _validate_roi(qa_cfg["camera_roi"],(int(source_probe["streams"][0]["width"]),int(source_probe["streams"][0]["height"])),"qa.camera_roi")
                    drift=_camera_drift(decoded_source,qa_cfg["camera_roi"])
                    if drift.get("status")=="MEASURED":
                        camera_status="WARN" if drift["max_translation_px"]>thresholds["camera_translation_px"] or drift["max_abs_zoom_fraction"]>thresholds["camera_zoom_fraction"] else "PASS"
                        add("camera_translation_and_zoom",camera_status,drift,{"translation_px":thresholds["camera_translation_px"],"zoom_fraction":thresholds["camera_zoom_fraction"]},"Estimated only from configured stationary ROI; no correction applied.")
                    else: add("camera_translation_and_zoom",drift["status"],drift)
                else:
                    drift={"status":"REVIEW_REQUIRED","detail":"No camera_roi configured; actor movement is deliberately not used as a camera reference."}
                    add("camera_translation_and_zoom","REVIEW_REQUIRED",detail=drift["detail"])
                # Source boundary scan samples only manifest-selected source frames and does not infer missing limbs.
                edge_indices=[]
                for i in selected:
                    bgr=cv2.imread(str(decoded_source[i]),cv2.IMREAD_COLOR)
                    if bgr is None: continue
                    bgr=crop_source_frame(bgr,config.get("source_crop"))
                    rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB); _,a=matte(rgb,config)
                    if _source_edge_contact(a): edge_indices.append(i)
                add("source_boundary_contact_and_possible_clipping","REVIEW_REQUIRED" if edge_indices else "PASS",{"source_frame_indices":edge_indices,"count":len(edge_indices)},detail="Boundary contact can indicate clipped feet/props; pixels alone cannot identify anatomy or determine whether crop is intentional.")
                # save source contact sheet from first, middle, last sampled source frames
                preview_ids=sorted(set([selected[0],selected[len(selected)//2],selected[-1]])) if selected else []
                src_ims=[]
                for i in preview_ids:
                    bgr=crop_source_frame(cv2.imread(str(decoded_source[i])),config.get("source_crop"))
                    src_ims.append(Image.fromarray(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)).convert("RGBA"))
                if src_ims:
                    maxw=max(im.width for im in src_ims); maxh=max(im.height for im in src_ims)
                    src_ims=[im.resize((maxw,maxh),Image.Resampling.NEAREST) for im in src_ims]
                    contact_sheet(src_ims,len(src_ims),(maxw,maxh)).save(output_dir/"source_contact_sheet.png")
        except (ProcessingError,OSError,ValueError,IndexError) as exc:
            add("source_video_integrity","FAIL",detail=str(exc)); add("source_frame_timestamps","FAIL",detail=str(exc))

    loop=_loop_metrics(frames,thresholds)
    loop_checks=[]
    if animation.get("loop"):
        motion=loop["mean_adjacent_silhouette_change_fraction"]
        if motion < thresholds["loop_min_motion_fraction"]:
            loop_status="REVIEW_REQUIRED"; msg="Sequence is static or nearly static; endpoint similarity alone is not evidence of a valid cycle."
        elif loop["first_last_silhouette_iou"]<thresholds["loop_min_endpoint_silhouette_iou"] or loop["seam_to_median_change_ratio"]>thresholds["loop_seam_change_ratio"]:
            loop_status="WARN"; msg="Loop seam changes more than typical adjacent transitions; inspect pose and temporal velocity."
        else:
            loop_status="REVIEW_REQUIRED"; msg="Metrics are compatible with a loop but cannot establish gait phase, intended motion, or a seamless cycle."
        add("loop_cycle_temporal_analysis",loop_status,loop,{"min_motion_fraction":thresholds["loop_min_motion_fraction"],"min_endpoint_silhouette_iou":thresholds["loop_min_endpoint_silhouette_iou"],"max_seam_change_ratio":thresholds["loop_seam_change_ratio"]},msg)
    else:
        add("loop_cycle_temporal_analysis","PASS",loop,detail="Animation is marked non-looping; seam check is diagnostic only.")
    if loop["seam_to_median_change_ratio"]>thresholds["loop_seam_change_ratio"] and animation.get("loop"):
        loop_checks.append("seam change exceeds typical adjacent change")
    ref_record=next((r for r in manifest.get("references",[]) if r.get("id")=="reference_turnaround"),{})
    ref_path=Path(ref_record["path"]) if ref_record.get("path") else _resolve(asset_dir/"source",config.get("reference_turnaround"))
    _diagnostics(output_dir,frames,cell,cols,loop,manifest.get("transform",{}).get("cell_anchor_px",[cw//2,ch-1]),
                 ref_path,
                 drift if "drift" in locals() else {"detail":"Camera drift not measured"})

    handoff_cfg=qa_cfg.get("handoff",{})
    if handoff_cfg and not handoff_cfg.get("previous_endpoint"):
        prev_ref=next((r.get("path") for r in manifest.get("references",[]) if r.get("id")=="previous_endpoint"),None)
        if prev_ref: handoff_cfg={**handoff_cfg,"previous_endpoint":prev_ref}
    if handoff_cfg:
        handoff=_compare_handoff(asset_dir,{**handoff_cfg,"allowed_different_pixels":handoff_cfg.get("allowed_different_pixels",thresholds["handoff_allowed_different_pixels"])},frames)
        add("animation_state_handoff",handoff["status"],handoff)
    elif config.get("previous_endpoint"):
        handoff={"previous_endpoint":config["previous_endpoint"],"status":"REVIEW_REQUIRED","detail":"Configure qa.handoff.offset_xy and optional exclude_regions for exact continuity comparison."}
        add("animation_state_handoff","REVIEW_REQUIRED",handoff)
    else:
        handoff={"status":"REVIEW_REQUIRED","detail":"No previous approved endpoint supplied; state continuity cannot be checked."}
        add("animation_state_handoff","REVIEW_REQUIRED",handoff)

    continuity = manifest.get("continuity")
    if continuity:
        raw_checks = []
        for name, field in (("registered_first_raw.png", "raw_first_sha256"), ("registered_last_raw.png", "raw_last_sha256")):
            path = asset_dir / "source" / name
            if continuity.get(field):
                try:
                    raw_checks.append(hashlib.sha256(np.asarray(Image.open(path).convert("RGBA")).tobytes()).hexdigest() == continuity[field])
                except (OSError, ValueError): raw_checks.append(False)
        state = continuity.get("status")
        if state == "SKIPPED" or (state == "APPLIED" and (len(raw_checks)!=2 or not all(raw_checks))):
            status = "FAIL"
        else: status = "REVIEW_REQUIRED"
        add("endpoint_reconciliation_review",status,{**continuity,"raw_diagnostic_hashes_verified":raw_checks},detail="Review the unmodified registered endpoints, exact locked start, first motion step and loop seam; deterministic pixel reconciliation is not artistic approval.")

    # GIF is decoded and compared against each RGB sprite frame composited on exact green.
    gif_results={"frame_count":0,"duration_ms":[],"different_pixels":[]}
    try:
        with Image.open(gif_path) as gif:
            for i in range(getattr(gif,"n_frames",1)):
                gif.seek(i); rgb=np.asarray(gif.convert("RGB")); gif_results["frame_count"]+=1
                gif_results["duration_ms"].append(int(gif.info.get("duration",0)))
                if i<count:
                    expected=Image.new("RGB",cell,(0,255,0)); f=Image.fromarray(frames[i]); expected.paste(f.convert("RGB"),(0,0),f.getchannel("A"))
                    gif_results["different_pixels"].append(int(np.any(rgb!=np.asarray(expected),axis=2).sum()))
        timing_expected=gif_delays([float(f.get("playback_duration_sec",f.get("duration_sec",0))) for f in animation.get("frames",[])])
        timing_delta=[abs(a-b) for a,b in zip(gif_results["duration_ms"],timing_expected)]
        gif_ok=gif_results["frame_count"]==count and len(timing_delta)==count and max(timing_delta,default=0)<=thresholds["gif_duration_tolerance_ms"] and not any(gif_results["different_pixels"])
        add("gif_timing_and_decoded_pixels","PASS" if gif_ok else "FAIL",{**gif_results,"expected_duration_ms":timing_expected,"max_duration_error_ms":max(timing_delta,default=None)},thresholds["gif_duration_tolerance_ms"])
    except (OSError,ValueError) as exc: add("gif_timing_and_decoded_pixels","FAIL",detail=f"GIF missing or corrupt: {exc}")

    # Visual checks that no deterministic metric can certify are explicit, non-destructive review gates.
    add("anatomy_identity_and_prop_visual_review","REVIEW_REQUIRED",detail="Inspect limbs, face, clothing, intended chair/prop motion and any source clipping. Automated metrics do not establish likeness or reconstruct missing content.")
    add("anatomical_proportion_review","REVIEW_REQUIRED",{"provisional_ratio_tolerance_fraction":thresholds["anatomy_ratio_fraction"]},thresholds["anatomy_ratio_fraction"],"No automatic anatomical landmark detector is available; compare head/torso/leg bands against the approved reference manually.")
    result={"schema_version":"1.0","asset_revision":str(asset_dir),"created_at_utc":datetime.now(timezone.utc).isoformat(),
            "overall_status":_status(checks),"production_approval":"BLOCKED" if any(c["status"] in ("FAIL","REVIEW_REQUIRED") for c in checks) else "NOT_APPROVED",
            "thresholds":thresholds,"checks":checks,"loop_analysis":loop,"handoff_analysis":handoff if "handoff" in locals() else None,
            "limitations":["Metrics are diagnostic signals, not character-likeness or anatomy recognition.","Camera and stationary-prop motion require explicit isolated regions of interest.","Natural gait bob, foot lift, turns and intended chair motion are never corrected by QA."]}
    (output_dir/"qa_report.json").write_text(json.dumps(result,indent=2))
    return output_dir
