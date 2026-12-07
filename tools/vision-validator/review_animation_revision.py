#!/usr/bin/env python3
"""Review an existing generation or registered sprite revision; no GPU generation or publishing."""
import argparse,json,sys
from pathlib import Path
from PIL import Image,ImageDraw
import vision_validator as vv
from project_context import contextualize

def build_request(profile,revision,output,pose=False,character=None):
    revision=revision.resolve()
    if pose:
        req=json.loads((revision/'request.json').read_text())
        character=character or revision.name.split('_')[0]
        request={'schema_version':'1.0','asset_id':revision.name,'task_type':'starting_image','references':[],'assets':[{'path':str(revision/'candidate.png'),'role':'candidate_pose','label':'UNAPPROVED registered-view pose candidate'}],'specification':{'character':character,'action':req['pose'],'orientation':req['view'],'motion_notes':(revision/'prompt.txt').read_text(),'prop_ownership':'character only; furniture separate','loop_behavior':'one_shot'}}
    else:
        generation=revision/'generation-manifest.json'
        if generation.is_file():
            g=json.loads(generation.read_text());sprite=Path(g['sprite_revision']); video=Path(g['video_path']); spec=json.loads((revision/'source'/'animation-spec.json').read_text())
        else:
            sprite=revision; m=json.loads((sprite/'manifest.json').read_text());video=Path(m['source']['path']);spec=None
        m=json.loads((sprite/'manifest.json').read_text()); c=m['config'];a=m['animation'];character=character or c['character']
        # Candidate sheets are ordered in row-major playback. Include details at native scale.
        assets=[{'path':str(sprite/'contact_sheet.png'),'role':'processed_sprite_contact_sheet','label':f'Exported registered frames 0..{a["frame_count"]-1}, row-major at {a["fps"]} fps'},
                {'path':str(sprite/'first_frame_rgba.png'),'role':'candidate_start','label':'Actual exported first pose; not an approved reference'},
                {'path':str(sprite/'last_frame_rgba.png'),'role':'candidate_end','label':'Actual exported last pose; not an approved reference'},
                {'path':str(video),'role':'video','label':'Raw generated video: timestamped still evidence only'}]
        refs=[]
        if spec:
            for k in ('starting_image','end_image'):
                if spec.get(k):refs.append({'path':spec[k],'role':'conditioning_pose','label':f'Supplied {k}; intended condition, not evidence of output approval'})
        reports=sorted(sprite.glob('qa-*/qa_report.json'));q=json.loads(reports[-1].read_text()) if reports else {}
        palette=m['palette']; request={'schema_version':'1.0','asset_id':f'{character}-{a["id"]}-{revision.name}','task_type':'video','references':refs,'assets':assets,'specification':{'character':character,'action':spec['action'] if spec else a['id'],'orientation':spec.get('orientation') if spec else a['id'],'camera':spec.get('camera') if spec else 'fixed','motion_notes':spec.get('motion_notes','') if spec else 'Review corrected sprite export against original motion and profile','prop_ownership':spec.get('prop_ownership') if spec else c.get('prop_mode'),'intended_endpoint':spec.get('intended_endpoint') if spec else 'registered motion phase','loop_behavior':'loop' if a['loop'] else 'one_shot','technical_qa_status':q.get('overall_status','not available'),'technical_nonpasses':[{k:x[k] for k in ('name','status')} for x in q.get('checks',[]) if x['status']!='PASS'],'actual_export_palette_version':palette.get('version'),'actual_export_palette_rgb':palette['colors'],'loop_selection':m.get('loop_selection'),'frame_count':a['frame_count'],'fps':a['fps'],'transform':m['transform']},'video_sampling':{'representative_count':12,'individual_frame_attachments':3,'loop_boundaries_seconds':[0] if a['loop'] else []}}
    return contextualize(request,profile,character)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('revision',type=Path);p.add_argument('--profile',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--pose',action='store_true');p.add_argument('--character');p.add_argument('--prepare-only',action='store_true');p.add_argument('--timeout',type=int,default=900);args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    try:
        request=build_request(args.profile,args.revision,args.output,args.pose,args.character)
        req=args.output/'request.json';req.write_text(json.dumps(request,indent=2));vv.read_spec(req);entries,_=vv.resolve_inputs(request,req)
        if args.prepare_only:
            inputs,frames,limits=vv.build_inputs(request,entries,args.output/'prepared')
            checks=vv.TASK_CHECKS[request['task_type']]+request.get('additional_checks',[])
            (args.output/'prepared-prompt.txt').write_text(vv.requested_prompt(request,checks,inputs,False,0))
            print('PREPARED',req);return 0
        report=vv.run(req,args.output/'terra',provider_name='codex_cli',model='gpt-6.1-terra',timeout=args.timeout)
        print('SEMANTIC',report['outcome'],args.output/'terra/visual-validation-report.json')
        return 0
    except Exception as exc:
        (args.output/'review-blocked.json').write_text(json.dumps({'status':'REVIEW_REQUIRED','reason':str(exc),'production_approval':False},indent=2));print('REVIEW_BLOCKED',exc,file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
