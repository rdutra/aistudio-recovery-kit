<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import StudioQueue from './StudioQueue.vue'
import ProductionWizard from './ProductionWizard.vue'
import EngineTools from './EngineTools.vue'
import ValidationWorkspace from './ValidationWorkspace.vue'
import CoverageWorkspace from './CoverageWorkspace.vue'
import AnimationEditor from './AnimationEditor.vue'
import RigAnimationEditor from './RigAnimationEditor.vue'
import AnimationGuide from './AnimationGuide.vue'
import CharacterLibrary from './CharacterLibrary.vue'
import PipelineSettings from './PipelineSettings.vue'
type Job = {id?:string;title?:string;status?:string;group:string;engine:Record<string,string>;progress:Record<string,number|string>;has_error:boolean;elapsed_sec?:number}
type Status = {timestamp:string;scheduler:string;phosphene:{reachable:boolean;gpu:Record<string,unknown>;memory:Record<string,number>;paused?:boolean};ace_step:{reachable:boolean};disk:{free_gib:number;total_gib:number};jobs:Job[];skills:number}
type Project = {id:number;name:string;root:string;asset_root:string|null;created_at:string;engine:string}
type EngineProfile={id:string;name:string;packs:string[];engine_specific_pack:boolean}
type SkillPack={id:string;name:string;description:string;skills:string[]}
type Asset = {path:string;name:string;kind:string;bytes:number;modified:number;category:string}
type Skill = {name:string;description:string;linked:boolean;pack:string}
type AssetDetail = {path:string;reports:{name:string;fields:Record<string,unknown>}[]}
const nav = [{id:'overview',label:'Dashboard',icon:'◈'},{id:'character-library',label:'Characters',icon:'♙'},{id:'rig-editor',label:'Animations',icon:'♧'},{id:'animation-guide',label:'Animation guide',icon:'➜'},{id:'assets',label:'Assets',icon:'▧'},{id:'wizard',label:'Production wizard',icon:'✦'},{id:'queue',label:'Jobs',icon:'⇅'}]
const advancedNav=[{id:'projects',label:'Projects',icon:'▱'},{id:'settings',label:'Pipeline settings',icon:'⚙'},{id:'animation-editor',label:'Video authoring',icon:'✎'},{id:'coverage',label:'Animation coverage',icon:'▦'},{id:'validation',label:'Legacy review & diagnostics',icon:'✓'},{id:'tools',label:'Audio tools',icon:'♫'},{id:'jobs',label:'Engine activity',icon:'≋'},{id:'skills',label:'Skills',icon:'⌘'},{id:'system',label:'System',icon:'◉'}]
const allNav=[...nav,...advancedNav]
function route(){const id=location.hash.slice(1).split('/')[0];return allNav.some(n=>n.id===id)?id:'overview'}
type WizardSource={path:string;title:string;sha256:string}
const wizardSource=ref<WizardSource|null>(null)
const wizardJob=ref('')
const rigCorrection=ref('')
const autoRigPath=ref('')
const animationDraft=ref<{spec:Record<string,any>;title:string;notes:string;jobId?:string}|null>(null)
const initialAnimationTab=ref<'library'|'create'|'review'|'publish'>('library')
const page=ref(route()),status=ref<Status|null>(null),statusError=ref(''),error=ref(''),loading=ref(false)
const advancedOpen=ref(advancedNav.some(n=>n.id===page.value)),helpOpen=ref(false),rigDirty=ref(false)
const projects = ref<Project[]>([]), projectId = ref<number|null>(null)
const projectForm = ref({name:'',root:'',asset_root:'',engine:'generic'})
const engineProfiles=ref<EngineProfile[]>([]),skillPacks=ref<SkillPack[]>([]),packFilter=ref('recommended')
const onboardingProfile=computed(()=>engineProfiles.value.find(e=>e.id===projectForm.value.engine))
const selectedProject = computed(()=>projects.value.find(p=>p.id===projectId.value))
const assets = ref<Asset[]>([]), assetCount=ref(0), scanned=ref(0), truncated=ref(false), query=ref(''), mediaType=ref('')
const selectedAsset=ref<Asset|null>(null), detail=ref<AssetDetail|null>(null), detailLoading=ref(false)
const skills=ref<Skill[]>([]), skillQuery=ref(''), selectedSkill=ref<{name:string;markdown:string}|null>(null)
const jobGroup=ref('all'), current=computed(()=>status.value?.jobs.find(j=>j.group==='current'))
const jobs=computed(()=>status.value?.jobs.filter(j=>jobGroup.value==='all'||j.group===jobGroup.value)||[])
const recommendedPacks=computed(()=>engineProfiles.value.find(e=>e.id===(selectedProject.value?.engine||'generic'))?.packs||[])
const filteredSkills=computed(()=>skills.value.filter(s=>(packFilter.value==='all'||(packFilter.value==='recommended'?recommendedPacks.value.includes(s.pack):s.pack===packFilter.value))&&(s.name+' '+s.description).toLowerCase().includes(skillQuery.value.toLowerCase())))
const skillGroups=computed(()=>skillPacks.value.map(p=>({...p,items:filteredSkills.value.filter(s=>s.pack===p.id)})).filter(p=>p.items.length))
function engineName(id:string){return engineProfiles.value.find(e=>e.id===id)?.name||id||'Generic'}
function packName(id:string){return skillPacks.value.find(p=>p.id===id)?.name||id}
const mem=computed(()=>status.value?.phosphene.memory||{})
const memoryPct=computed(()=>Number(mem.value.pressure_pct)||0)
const diskPct=computed(()=>status.value?Math.max(0,Math.min(100,Math.round((1-status.value.disk.free_gib/status.value.disk.total_gib)*100))):0)
const scope=computed(()=>projectId.value)
const displayedAssetRoot=ref(''),assetDirectoryExists=ref(true)
const title=computed(()=>allNav.find(n=>n.id===page.value)?.label||'Overview')
let timer:ReturnType<typeof setInterval>|undefined, debounce:ReturnType<typeof setTimeout>|undefined, statusBusy=false, assetSequence=0, detailSequence=0
async function api<T>(path:string, options:RequestInit={}):Promise<T>{
  const headers=new Headers(options.headers)
  if(options.method && options.method!=='GET'){headers.set('X-AIStudio','1');headers.set('Content-Type','application/json')}
  const res=await fetch('/api/'+path,{...options,headers})
  if(!res.ok){let msg='Request failed ('+res.status+')';try{const data=await res.json();if(typeof data.detail==='string')msg=data.detail}catch{}throw new Error(msg)}
  return res.json() as Promise<T>
}
function message(e:unknown){return e instanceof Error?e.message:String(e)}
async function refreshStatus(){
  if(statusBusy)return;statusBusy=true
  try{status.value=await api<Status>('status');statusError.value=''}catch(e){statusError.value=message(e)}finally{statusBusy=false}
}
async function loadProjects(){try{projects.value=await api<Project[]>('projects');if(projectId.value&&!projects.value.some(p=>p.id===projectId.value))projectId.value=null}catch(e){error.value=message(e)}}
async function addProject(){
  error.value='';loading.value=true
  try{const p=await api<Project>('projects',{method:'POST',body:JSON.stringify({...projectForm.value,asset_root:projectForm.value.asset_root||null})});projectForm.value={name:'',root:'',asset_root:'',engine:'generic'};await loadProjects();projectId.value=p.id}catch(e){error.value=message(e)}finally{loading.value=false}
}
async function loadCatalog(){try{const d=await api<{packs:SkillPack[];engines:EngineProfile[]}>('skill-packs');skillPacks.value=d.packs;engineProfiles.value=d.engines}catch(e){error.value=message(e)}}
async function updateProjectEngine(p:Project,engine:string){
  if(engine===p.engine)return;loading.value=true;error.value=''
  try{await api<Project>('projects/'+p.id+'/engine',{method:'POST',body:JSON.stringify({engine})});await loadProjects()}catch(e){error.value=message(e);await loadProjects()}finally{loading.value=false}
}
async function removeProject(p:Project){
  if(!confirm('Remove '+p.name+' from the registry? No project files will be deleted.'))return
  try{await api('projects/'+p.id,{method:'DELETE'});await loadProjects()}catch(e){error.value=message(e)}
}
function assetParams(path?:string){
  const p=new URLSearchParams()
  if(scope.value!==null)p.set('project_id',String(scope.value))
  if(path!==undefined)p.set('path',path)
  return p
}
function mediaURL(a:Asset){return '/api/assets/media?'+assetParams(a.path)}
async function loadAssets(){
  const seq=++assetSequence;loading.value=true;error.value='';assets.value=[];assetCount.value=0;scanned.value=0;truncated.value=false;displayedAssetRoot.value='';assetDirectoryExists.value=true
  const p=assetParams();p.set('q',query.value);p.set('media_type',mediaType.value);p.set('limit','120')
  try{const data=await api<{items:Asset[];matched:number;scanned:number;truncated:boolean;root:string;project_id:number|null;directory_exists:boolean}>('assets?'+p);if(seq!==assetSequence)return;assets.value=data.items;assetCount.value=data.matched;scanned.value=data.scanned;truncated.value=data.truncated;displayedAssetRoot.value=data.root;assetDirectoryExists.value=data.directory_exists}
  catch(e){if(seq===assetSequence)error.value=message(e)}finally{if(seq===assetSequence)loading.value=false}
}
async function openAsset(a:Asset){
  const seq=++detailSequence;selectedAsset.value=a;detail.value=null;detailLoading.value=true
  try{const d=await api<AssetDetail>('assets/detail?'+assetParams(a.path));if(seq===detailSequence)detail.value=d}catch(e){if(seq===detailSequence)error.value=message(e)}finally{if(seq===detailSequence)detailLoading.value=false}
}
async function loadSkills(){try{skills.value=await api<Skill[]>('skills')}catch(e){error.value=message(e)}}
async function openSkill(s:Skill){try{selectedSkill.value=await api('skills/'+encodeURIComponent(s.name))}catch(e){error.value=message(e)}}
function canLeave(){return !rigDirty.value||confirm('Discard unsaved animation edits? Save a draft first to keep your changes.')}
function navigate(next:string,fromHash=false){if(next===page.value)return;if(!canLeave()){if(fromHash)history.replaceState(null,'','#'+page.value);return}if(next!=='rig-editor')initialAnimationTab.value='library';if(next!=='rig-editor'&&next!=='animation-editor')wizardSource.value=null;if(next!=='rig-editor'){rigCorrection.value='';autoRigPath.value=''};if(next!=='animation-editor')animationDraft.value=null;if(next!=='wizard')wizardJob.value='';rigDirty.value=false;error.value='';page.value=next;selectedAsset.value=null;selectedSkill.value=null;if(!fromHash)history.pushState(null,'','#'+next);if(advancedNav.some(n=>n.id===next))advancedOpen.value=true;if(next==='assets')void loadAssets();if(next==='skills')void loadSkills()}
function correctImage(id:string){wizardJob.value=id;navigate('wizard')}
function openAutoRig(path:string){autoRigPath.value=path;initialAnimationTab.value='create';navigate('rig-editor')}
function correctRig(id:string){rigCorrection.value=id;navigate('rig-editor');initialAnimationTab.value='create'}
async function correctAnimation(id:string){try{const d=await api<{spec:Record<string,any>;title:string;notes:string;project_id:number|null}>('queue/'+id+'/animation-correction-draft',{method:'POST',body:'{}'});if(d.project_id!==null&&d.project_id!==projectId.value){error.value='Select the job’s project before correcting this animation.';return}animationDraft.value={...d,jobId:id};navigate('animation-editor')}catch(e){error.value=message(e)}}
function openWizardRoute(route:'video'|'rig',source:WizardSource){wizardSource.value=source;initialAnimationTab.value='create';navigate(route==='video'?'animation-editor':'rig-editor');if(route==='rig')initialAnimationTab.value='create'}
function guideNavigate(target:string){
  const tabs:Record<string,'library'|'create'|'review'|'publish'>={'rig-editor':'create','rig-review':'review','rig-publish':'publish'}
  const dest=tabs[target]?'rig-editor':target==='queue-image'?'queue':target
  if(tabs[target])initialAnimationTab.value=tabs[target]!
  navigate(dest)
}
function hashChanged(){navigate(route(),true)}
function selectProject(e:Event){const el=e.target as HTMLSelectElement;const next=el.value===''?null:Number(el.value);if(next===projectId.value)return;if(!canLeave()){el.value=projectId.value===null?'':String(projectId.value);return}rigDirty.value=false;autoRigPath.value='';wizardSource.value=null;wizardJob.value='';projectId.value=next}
function beforeUnload(e:BeforeUnloadEvent){if(rigDirty.value){e.preventDefault();e.returnValue=''}}

function bytes(n:number){return n>=2**30?(n/2**30).toFixed(2)+' GB':n>=2**20?(n/2**20).toFixed(1)+' MB':(n/1024).toFixed(0)+' KB'}
function elapsed(v:unknown){const n=Number(v);return Number.isFinite(n)&&v!==undefined?Math.floor(n/60)+'m '+Math.floor(n%60)+'s':'—'}
function pct(j?:Job){return Math.max(0,Math.min(100,Number(j?.progress?.pct)||0))}
function fmt(v:unknown){return v===null||v===undefined?'—':typeof v==='object'?JSON.stringify(v):String(v)}
function stamp(t?:string){return t?new Date(t).toLocaleTimeString():'—'}
watch([query,mediaType],()=>{if(page.value==='assets'){clearTimeout(debounce);debounce=setTimeout(loadAssets,250)}})
watch(projectId,()=>{selectedAsset.value=null;detail.value=null;detailSequence++;if(page.value==='assets')void loadAssets()})
onMounted(()=>{window.addEventListener('hashchange',hashChanged);window.addEventListener('beforeunload',beforeUnload);if(page.value==='assets')void loadAssets();if(page.value==='skills')void loadSkills();void loadCatalog();void loadProjects();void refreshStatus();timer=setInterval(refreshStatus,10000)})
onUnmounted(()=>{window.removeEventListener('hashchange',hashChanged);window.removeEventListener('beforeunload',beforeUnload);clearInterval(timer);clearTimeout(debounce)})
</script>

<template>
<div class="shell">
  <aside class="sidebar">
    <div class="brand"><span class="brandmark">A</span><div><strong>AIStudio</strong><small>CONTROL CENTER</small></div></div>
    <div class="nav-caption">WORKSPACE</div>
    <nav><button v-for="n in nav" :key="n.id" :class="{active:page===n.id}" @click="navigate(n.id)"><span class="nav-icon">{{n.icon}}</span>{{n.label}}</button></nav>
    <div class="nav-caption">CONFIGURATION</div>
    <button class="nav-disclosure" @click="advancedOpen=!advancedOpen" :aria-expanded="advancedOpen">{{advancedOpen?'▾':'▸'}} Advanced tools</button>
    <nav v-if="advancedOpen"><button v-for="n in advancedNav" :key="n.id" :class="{active:page===n.id}" @click="navigate(n.id)"><span class="nav-icon">{{n.icon}}</span>{{n.label}}</button></nav>
    <button class="nav-disclosure" @click="helpOpen=!helpOpen" :aria-expanded="helpOpen">? Help &amp; workflow</button>
    <div class="sidebar-footer"><div class="dot" :class="{offline:!status||!!statusError}"></div><span>Local workspace<small>v0.9 · Character library</small></span></div>
  </aside>
  <main>
    <header class="topbar"><div><small class="eyebrow">STUDIO / {{title.toUpperCase()}}</small><h1>{{title}}</h1></div><div class="header-actions"><select  :value="projectId===null?'':projectId" @change="selectProject" aria-label="Project scope"><option value="">Shared studio</option><option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}} · {{engineName(p.engine)}}</option></select><button class="secondary" @click="refreshStatus">↻ Refresh</button></div></header>
    <section v-if="helpOpen" class="panel workspace-help"><div class="section-head"><h3>How AIStudio works</h3><button class="secondary" @click="helpOpen=false">Close</button></div><p><strong>Choose a project → prepare a character → create motion → render → review → integrate into the game.</strong></p><p>Characters stores approved source artwork. Animations is your everyday rig workspace. Jobs controls the global render queue. Approval accepts a particular render; it never changes your game automatically.</p><p class="muted">Advanced tools contains the existing video editor, coverage records, legacy review, engine diagnostics and settings. Shared studio includes shared authored files and review jobs across projects; choose a project before rendering for that game.</p><button class="primary" @click="navigate('rig-editor');helpOpen=false">Open Animations</button></section>
    <div v-if="error||statusError" class="alert" role="alert">{{error||statusError}}</div>
    <div v-if="page==='overview'" class="content">
      <section class="hero"><div><span class="eyebrow">LOCAL PRODUCTION ENVIRONMENT</span><h2>Studio at a glance</h2><p>Monitor generation engines, resources, assets and projects in one place.</p></div><div class="pill"><span class="dot" :class="{offline:!status?.phosphene.reachable}"></span>{{status?.phosphene.reachable?'Phosphene connected':'Phosphene unavailable'}}</div></section>
      <div class="metrics">
        <article class="panel metric"><span class="eyebrow">CURRENT ENGINE JOB</span><strong>{{!status?.phosphene.reachable?'—':current?'1':'0'}}</strong><span class="muted">{{status?.jobs.filter(j=>j.group==='queue').length??'—'}} queued · Phosphene</span></article>
        <article class="panel metric"><span class="eyebrow">UNIFIED MEMORY</span><strong>{{mem.used_gb?.toFixed(1)??'—'}} <small>GB</small></strong><div class="meter"><i :style="{width:memoryPct+'%'}" :class="{warn:memoryPct>=90}"></i></div><span class="muted">{{mem.total_gb??'—'}} GB total · {{mem.swap_gb?.toFixed(1)??'—'}} GB swap</span></article>
        <article class="panel metric"><span class="eyebrow">DISK AVAILABLE</span><strong>{{status?.disk.free_gib??'—'}} <small>GiB</small></strong><div class="meter"><i :style="{width:diskPct+'%'}"></i></div><span class="muted">{{diskPct}}% used</span></article>
        <article class="panel metric"><span class="eyebrow">REPOSITORY SKILLS</span><strong>{{status?.skills??'—'}}</strong><button class="text-button" @click="navigate('skills')">Explore skills →</button></article>
      </div>
      <div class="split">
        <section class="panel"><div class="section-head"><h3>Active generation</h3><button class="text-button" @click="navigate('jobs')">All jobs →</button></div>
          <div v-if="current" class="render"><div class="row"><span class="tag">{{current.status||'Current'}}</span><small>{{current.id}}</small></div><h3>{{current.title||'Generation job'}}</h3><p class="muted">{{current.progress.phase_label||current.progress.phase||'Awaiting progress'}}</p><div class="meter large"><i :style="{width:pct(current)+'%'}"></i></div><div class="row muted"><span>{{pct(current).toFixed(1)}}%</span><span>Elapsed {{elapsed(current.progress.elapsed_sec)}} · estimate {{elapsed(current.progress.remaining_sec??current.progress.eta_sec)}}</span></div></div>
          <p v-else class="empty">{{status?.phosphene.reachable?'No current render reported.':'Engine status unavailable.'}}</p>
        </section>
        <section class="panel"><h3>Engine connections</h3><div class="engine-row"><span><i class="dot" :class="{offline:!status?.phosphene.reachable}"></i> Phosphene</span><span>{{status?.phosphene.reachable?(status.phosphene.gpu.busy?'Busy':'Connected'):'Unavailable'}}</span></div><div class="engine-row"><span><i class="dot" :class="{offline:!status?.ace_step.reachable}"></i> ACE-Step</span><span>{{status?.ace_step.reachable?'Connected':'Unavailable'}}</span></div><div class="engine-row"><span>Shared GPU lock</span><span class="tag">{{status?.scheduler||'Unknown'}}</span></div><div class="engine-row"><span>AudioCraft / Terra</span><span class="muted">On demand · not probed</span></div></section>
      </div>
      <section class="panel"><div class="section-head"><h3>Registered projects</h3><button class="text-button" @click="navigate('projects')">Manage projects →</button></div><div v-if="!projects.length" class="empty">No projects registered. Add a game repository without changing its files.</div><div v-for="p in projects" :key="p.id" class="engine-row"><div><strong>{{p.name}}</strong><small class="path">{{engineName(p.engine)}} · {{p.root}}</small></div><button class="secondary" @click="projectId=p.id;navigate('assets')">Browse</button></div></section>
    </div>
    <div v-else-if="page==='projects'" class="content">
      <div class="split"><section class="panel"><h3>Register a project</h3><p class="muted">Link an existing directory. Registration stores paths locally; it does not modify the game.</p><form @submit.prevent="addProject"><label>Project name<input v-model="projectForm.name" required placeholder="My game"></label><label>Target game engine<select v-model="projectForm.engine" required><option v-for="e in engineProfiles" :key="e.id" :value="e.id">{{e.name}}</option></select></label><div class="project-packs"><strong>Recommended skill families</strong><div class="queue-summary"><span v-for="id in onboardingProfile?.packs||[]" :key="id" class="tag">{{packName(id)}}</span></div><p class="muted small">{{onboardingProfile?.engine_specific_pack?'Includes the bundled Godot-specific skills.':'Engine-neutral skills only; dedicated integration/skills for this engine are not bundled.'}} Selection changes recommendations, not generation engines or project files.</p></div><label>Repository path<input v-model="projectForm.root" required placeholder="~/dev/my-game"></label><label>Asset directory (optional)<input v-model="projectForm.asset_root" placeholder="~/dev/my-game/assets"></label><p class="muted small">Must be inside the project or AIStudio outputs. Without a directory, the library uses the project’s assets folder if present. Shared outputs are only shown in Shared studio scope.</p><button class="primary" :disabled="loading||!engineProfiles.length">Register project</button></form></section><section class="panel"><h3>Projects · {{projects.length}}</h3><p v-if="!projects.length" class="empty">No registered projects yet.</p><article v-for="p in projects" :key="p.id" class="project"><strong>{{p.name}}</strong><label>Target engine<select :value="p.engine" :disabled="loading" @change="updateProjectEngine(p,($event.target as HTMLSelectElement).value)"><option v-for="e in engineProfiles" :key="e.id" :value="e.id">{{e.name}}</option></select></label><div class="queue-summary"><span v-for="id in engineProfiles.find(e=>e.id===p.engine)?.packs||[]" :key="id" class="tag">{{packName(id)}}</span></div><small class="path">{{p.root}}</small><small class="path">Assets: {{p.asset_root||'Shared studio outputs'}}</small><div class="row"><button class="secondary" @click="projectId=p.id;navigate('assets')">Browse assets</button><button class="text-button danger" @click="removeProject(p)">Unregister</button></div></article></section></div>
    </div>
    <div v-else-if="page==='assets'" class="content">
      <section class="panel"><div class="section-head"><div><h3>{{selectedProject?selectedProject.name+' · assets':'Shared studio outputs'}}</h3><small class="muted">{{displayedAssetRoot||(selectedProject?(selectedProject.asset_root||selectedProject.root+'/assets'):'AIStudio/outputs')}}</small></div><button class="secondary" @click="loadAssets">↻ Rescan</button></div><div class="filters"><input v-model="query" placeholder="Search paths, names, revisions…" aria-label="Search assets"><select v-model="mediaType" aria-label="Media type"><option value="">All media</option><option value="image">Images</option><option value="video">Video</option><option value="audio">Audio</option></select></div><p class="muted small">{{loading?'Scanning…':assets.length+' of '+assetCount+' matches · '+scanned+' files inspected'}}{{truncated?' · scan capped':''}}</p></section>
      <div v-if="selectedAsset" class="panel preview"><div class="section-head"><h3>{{selectedAsset.name}}</h3><button class="secondary" @click="selectedAsset=null">Close</button></div><p class="path">{{selectedAsset.path}}</p><img v-if="selectedAsset.kind==='image'" :src="mediaURL(selectedAsset)" class="full-preview"><video v-else-if="selectedAsset.kind==='video'" :src="mediaURL(selectedAsset)" controls preload="metadata" class="full-preview"></video><audio v-else :src="mediaURL(selectedAsset)" controls></audio><p class="muted">{{bytes(selectedAsset.bytes)}} · {{new Date(selectedAsset.modified*1000).toLocaleString()}}</p><h3>Adjacent metadata / QC</h3><p v-if="detailLoading" class="muted">Loading reports…</p><p v-else-if="!detail?.reports.length" class="muted">No supported adjacent report found.</p><details v-for="r in detail?.reports||[]" :key="r.name"><summary>{{r.name}}</summary><pre>{{JSON.stringify(r.fields,null,2)}}</pre></details></div>
      <div class="asset-grid"><button v-for="a in assets" :key="a.path" class="asset-card" @click="openAsset(a)"><div class="thumbnail"><img v-if="a.kind==='image'" :src="mediaURL(a)" loading="lazy" alt=""><span v-else class="media-symbol">{{a.kind==='video'?'▷':'♫'}}</span></div><div class="asset-info"><strong>{{a.name}}</strong><small>{{a.category}} · {{bytes(a.bytes)}}</small><span class="asset-path" :title="a.path">{{a.path}}</span></div></button></div><p v-if="!loading&&!assets.length" class="empty">{{!assetDirectoryExists&&selectedProject?'No project asset directory found. Register an asset directory or create assets/ in the repository.':'No matching media files in this scope.'}}</p>
    </div>
    <ProductionWizard @auto-rig="openAutoRig" @rig-correction="correctRig" @animation-correction="correctAnimation" :initial-job-id="wizardJob" v-else-if="page==='wizard'" :project-id="projectId" :project-name="selectedProject?.name||null" @video="openWizardRoute('video',$event)" @rig="openWizardRoute('rig',$event)" @queue="navigate('queue')" />
    <AnimationGuide v-else-if="page==='animation-guide'" :project-id="projectId" :project-name="selectedProject?.name||null" @navigate="guideNavigate" />
    <CharacterLibrary v-else-if="page==='character-library'" :project-id="projectId" :project-name="selectedProject?.name||null" @open-editor="navigate('rig-editor')" />
    <CoverageWorkspace v-else-if="page==='coverage'" :project-id="projectId" :project-name="selectedProject?.name||null" />
    <AnimationEditor :correction-draft="animationDraft" v-else-if="page==='animation-editor'" :wizard-source="wizardSource" :project-id="projectId" :project-name="selectedProject?.name||null" @open-queue="navigate('queue')" />
    <RigAnimationEditor :auto-rig-path="autoRigPath" :correction-job="rigCorrection" v-else-if="page==='rig-editor'" :wizard-source="wizardSource" :project-id="projectId" :project-engine="selectedProject?.engine||'generic'" :initial-tab="initialAnimationTab" @open-queue="navigate('queue')" @open-video="navigate('animation-editor')" @open-coverage="navigate('coverage')" @open-characters="navigate('character-library')" @dirty="rigDirty=$event" />
    <StudioQueue @correct-image="correctImage" v-else-if="page==='queue'" :project-id="projectId" :project-name="selectedProject?.name||null" :engine-jobs="status?.jobs||[]" :engine-reachable="status?.phosphene.reachable===true&&!statusError" @open-validation="navigate('validation')" @open-animation-editor="navigate('rig-editor')" />
    <EngineTools v-else-if="page==='tools'" :project-id="projectId" :project-name="selectedProject?.name||null" />
    <PipelineSettings v-else-if="page==='settings'" :project-id="projectId" :projects="projects" />
    <ValidationWorkspace v-else-if="page==='validation'" :project-id="projectId" :project-name="selectedProject?.name||null" :project-engine="selectedProject?.engine||'generic'" />
    <div v-else-if="page==='jobs'" class="content">
      <div class="notice">External engine monitoring. Use Studio queue to submit and control jobs owned by AIStudio. Existing provider jobs remain independent.</div><section class="panel"><div class="section-head"><h3>Engine activity</h3><select v-model="jobGroup"><option value="all">All jobs</option><option value="current">Current</option><option value="queue">Queued</option><option value="history">History</option></select></div><div v-if="!jobs.length" class="empty">No jobs available.</div><div v-for="(j,i) in jobs" :key="j.id||i" class="job-row"><div class="job-main"><strong>{{j.title||j.id||'Untitled job'}}</strong><small>{{j.id}} · {{j.group}} · {{j.engine.engine||'Engine not reported'}}</small><div v-if="j.group==='current'" class="meter"><i :style="{width:pct(j)+'%'}"></i></div></div><div class="job-meta"><span class="tag" :class="{bad:j.has_error}">{{j.status||j.group}}</span><small>{{j.group==='current'?pct(j).toFixed(1)+'%':elapsed(j.elapsed_sec)}}</small></div></div></section>
    </div>
    <div v-else-if="page==='skills'" class="content">
      <section class="panel"><div class="section-head"><div><h3>Skill families · {{skills.length}} versioned skills</h3><p class="muted small">Recommendations for {{selectedProject?.name||'Shared studio'}} · {{engineName(selectedProject?.engine||'generic')}}</p></div><button class="secondary" @click="loadSkills">↻ Refresh</button></div><div class="skill-pack-grid"><button v-for="pack in skillPacks" :key="pack.id" class="pack-card" :class="{chosen:packFilter===pack.id}" @click="packFilter=pack.id"><strong>{{pack.name}}</strong><small>{{pack.skills.length}} skills · {{skills.filter(s=>s.pack===pack.id&&s.linked).length}} linked</small><p>{{pack.description}}</p><span v-if="recommendedPacks.includes(pack.id)" class="tag">Recommended</span></button></div><div class="filters"><input v-model="skillQuery" placeholder="Search skill names and descriptions…" aria-label="Search skills"><select v-model="packFilter" aria-label="Skill family"><option value="recommended">Recommended for project</option><option value="all">All families</option><option v-for="p in skillPacks" :key="p.id" :value="p.id">{{p.name}}</option></select></div><p class="muted small">Project selection recommends families; it does not hide or remove globally registered agent skills. Install selected families with ./install.sh --skills-only --engine &lt;engine&gt; or --pack &lt;family&gt;.</p></section><div v-if="selectedSkill" class="panel"><div class="section-head"><h3>{{selectedSkill.name}}</h3><button class="secondary" @click="selectedSkill=null">Close</button></div><pre class="skill-text">{{selectedSkill.markdown}}</pre></div><section v-for="group in skillGroups" :key="group.id" class="skill-family"><div class="section-head"><h3>{{group.name}} · {{group.items.length}}</h3><small class="muted">{{group.description}}</small></div><div class="skill-grid"><button v-for="s in group.items" :key="s.name" class="panel skill-card" @click="openSkill(s)"><div class="row"><strong>{{s.name}}</strong><span class="dot" :class="{offline:!s.linked}" :title="s.linked?'Global symlink verified':'Not linked'"></span></div><p>{{s.description}}</p><small>{{s.linked?'Linked globally':'Repository only'}}</small></button></div></section><p v-if="!filteredSkills.length" class="empty">No matching skills in this selection.</p>
    </div>
    <div v-else class="content">
      <section class="panel"><h3>System status</h3><dl><dt>Phosphene</dt><dd>{{status?.phosphene.reachable?'Connected':'Unavailable'}} · 127.0.0.1:8198</dd><dt>ACE-Step</dt><dd>{{status?.ace_step.reachable?'Connected':'Unavailable'}} · 127.0.0.1:8001</dd><dt>GPU scheduler</dt><dd>{{status?.scheduler||'Unknown'}} (lock observation only)</dd><dt>Memory pressure</dt><dd>{{mem.pressure_pct??'—'}}% · level {{mem.pressure_level??'—'}}</dd><dt>Disk free</dt><dd>{{status?.disk.free_gib??'—'}} GiB</dd><dt>Server</dt><dd>Loopback only · port 8420 by default</dd><dt>Last status update</dt><dd>{{stamp(status?.timestamp)}}</dd></dl></section><section class="panel"><h3>Milestone scope</h3><p>Live monitoring, project registration, media browsing, skill inspection and managed generation queue. Human approvals are revision-bound; no automatic publication.</p><p class="muted">External engine jobs and game-specific review workflows remain independent.</p></section>
    </div>
    <footer>AIStudio · local-first · Status refreshed {{stamp(status?.timestamp)}} · <span v-if="statusError">disconnected</span><span v-else>local workspace</span></footer>
  </main>
</div>
</template>
