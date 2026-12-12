"""Declarative, versioned project boundary; no project-specific names or paths."""
from dataclasses import dataclass
from pathlib import Path
import json,re,copy

ID=re.compile(r'[A-Za-z0-9_-]{1,120}\Z')

@dataclass(frozen=True)
class ProjectConfig:
    root:Path
    config_path:Path
    data:dict

    @classmethod
    def load(cls, path, root):
        root=Path(root).resolve();path=Path(path).resolve();data=json.loads(path.read_text())
        if data.get('schema_version')!='1.0' or not isinstance(data.get('project_id'),str) or not ID.fullmatch(data['project_id']):raise ValueError('Invalid production project version or ID')
        fields={'schema_version','project_id','paths','priority_order','reference_views','reference_migrations','motion_suffix','registration','approval_policy'}
        if set(data)-fields:raise ValueError('Unknown production project fields: '+str(set(data)-fields))
        if data.get('approval_policy')!='final_owner_only':raise ValueError('Only final-owner approval policy supported')
        paths=data.get('paths',{});required={'base','production','profile','animations','reviews','template','reference_dir'}
        if set(paths)!=required:raise ValueError('Invalid project path keys')
        obj=cls(root,path,data)
        for k in required:obj.path(k)
        production=obj.path('production');base=obj.path('base')
        if not production.is_relative_to(base) or not obj.path('template').is_relative_to(production):raise ValueError('Production paths outside configured project base')
        writable=[production,obj.path('animations'),obj.path('reviews')]
        if any(a==b or a.is_relative_to(b) or b.is_relative_to(a) for i,a in enumerate(writable) for b in writable[i+1:]):raise ValueError('Production output paths must be isolated')
        for k in ('priority_order',):
            if not isinstance(data.get(k,[]),list) or any(not isinstance(x,str) or not ID.fullmatch(x) for x in data.get(k,[])):raise ValueError('Invalid '+k)
        views=data.get('reference_views',{});migrations=data.get('reference_migrations',{})
        if not isinstance(views,dict) or any(not isinstance(v,list) or not v or any(x not in ('front','back','left','right') for x in v) for v in views.values()):raise ValueError('Invalid reference views')
        if not isinstance(migrations,dict):raise ValueError('Invalid reference migrations')
        for jid,m in migrations.items():
            if not ID.fullmatch(jid) or not isinstance(m,dict) or not ID.fullmatch(m.get('character','')) or set(m)-{'character','views','standing_only','revisioned_id','replace_note','append_note','reference_note','palette_note'}:raise ValueError('Invalid migration entry')
            if not isinstance(m.get('views'),list) or any(v not in ('front','back','left','right') for v in m['views']):raise ValueError('Invalid migration views')
        registration=data.get('registration',{})
        if registration:
            size=registration.get('frame_size');anchor=registration.get('ground_anchor')
            if not isinstance(size,list) or len(size)!=2 or any(type(x) is not int or x<=0 for x in size) or not isinstance(anchor,list) or len(anchor)!=2 or any(type(x) is not int or not 0<=x<size[i] for i,x in enumerate(anchor)):raise ValueError('Invalid registration geometry')
        return obj

    def path(self,key):
        value=self.data['paths'][key]
        if not isinstance(value,str) or not value or Path(value).is_absolute():raise ValueError('Project paths must be studio-root relative')
        path=(self.root/value).resolve();outputs=(self.root/'outputs').resolve()
        if not path.is_relative_to(outputs) or path==outputs:raise ValueError('Project production path outside shared outputs: '+key)
        return path

    def manifest(self):
        m=json.loads((self.path('production')/'production-manifest.json').read_text())
        validate_manifest(m)
        jobs={j['id']:j for j in m['jobs']}
        for jid,rule in self.data.get('reference_migrations',{}).items():
            if jid not in jobs or jobs[jid].get('character')!=rule['character']:raise ValueError('Migration does not match project manifest: '+jid)
        return m

    def views(self,character):return self.data.get('reference_views',{}).get(character,self.data.get('reference_views',{}).get('*',['front','back','right']))


def validate_manifest(m):
    """Validate the execution-critical subset of legacy or versioned manifests."""
    if not isinstance(m,dict) or not isinstance(m.get('revision'),str) or not isinstance(m.get('jobs'),list):raise ValueError('Invalid production manifest')
    if m.get('schema_version','1.0')!='1.0':raise ValueError('Unsupported production manifest version')
    ids=set()
    for j in m['jobs']:
        if not isinstance(j,dict) or not isinstance(j.get('id'),str) or not ID.fullmatch(j['id']) or j['id'] in ids:raise ValueError('Invalid or duplicate production job ID')
        ids.add(j['id'])
        if 'character' in j and (not isinstance(j['character'],str) or not ID.fullmatch(j['character'])):raise ValueError('Invalid character ID')
        if 'depends_on' in j and (not isinstance(j['depends_on'],list) or any(not isinstance(x,str) for x in j['depends_on'])):raise ValueError('Invalid dependencies')
    deps={j['id']:j.get('depends_on',[]) for j in m['jobs']};visiting=set();done=set()
    def walk(j):
        if j in done:return
        if j in visiting or j not in deps:raise ValueError('Cyclic or unknown production dependency: '+j)
        visiting.add(j)
        for d in deps[j]:walk(d)
        visiting.remove(j);done.add(j)
    for j in deps:walk(j)
    return m


def migrate_reference(spec,job,rule,manifest,endpoint,reference_path):
    if not rule:return spec
    s=copy.deepcopy(spec);char=s['character']
    if char!=rule['character'] or char!=job.get('character'):raise ValueError('Reference migration character mismatch')
    if s.get('previous_endpoint'):raise ValueError('Historical chained endpoint needs explicit migration')
    if rule.get('standing_only') and not all(job[k].startswith('standing_') for k in ('from_pose','to_pose')):raise ValueError('Reference migration requires standing endpoints')
    s['starting_image']=str(endpoint(char,job['from_pose']));s['end_image']=str(endpoint(char,job['to_pose']))
    design=manifest.get('character_design_revisions',{}).get(char,'')
    if rule.get('revisioned_id'):
        if not design:raise ValueError('Migration requires character design revision')
        s['id']=job['id'].removeprefix(char+'_')+'_h3_'+design
    s['character_references']=[{'path':str(reference_path(char,v)),'role':'identity_reference','notes':rule.get('reference_note','Approved illustration').replace('{revision}',design)} for v in rule['views']]
    palette=manifest['character_palettes'][char];s['palette']={'path':palette,'version':json.loads(Path(palette).read_text())['version'],'description':rule.get('palette_note','Approved character palette')}
    notes=s.get('motion_notes','');old=rule.get('replace_note')
    if old:notes=notes.replace(old,design)
    note=rule.get('append_note','')
    if note and note not in notes:notes+=' '+note
    if old or note:s['motion_notes']=notes
    return s


def task_type(job):
    if job.get('kind'):return job['kind']
    if job['id'].endswith('_pose'):return 'pose'
    if 'spec' in job:return 'animation_spec'
    if 'from_pose' in job:return 'animation_transition'
    return 'unsupported'


class StrategyRegistry:
    def __init__(self):self.handlers={}
    def register(self,kind,handler):
        if kind in self.handlers or not callable(handler):raise ValueError('Invalid or duplicate strategy: '+kind)
        self.handlers[kind]=handler
    def execute(self,controller,job):
        kind=task_type(job)
        if kind not in self.handlers:raise ValueError('Unsupported production task: '+kind)
        for dep in job.get('depends_on',[]):
            if controller.state['jobs'].get(dep,{}).get('status') not in ('PROVISIONAL_ENDPOINT','OWNER_APPROVED_FAMILY','DESIGN_APPROVED_REGISTERED','NATIVE_REUSE_PLANNED'):raise ValueError('Dependency not cleared: '+dep)
        return self.handlers[kind](controller,job)
