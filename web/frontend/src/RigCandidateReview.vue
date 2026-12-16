<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,watch} from 'vue'
import GodotPublishPanel from './GodotPublishPanel.vue'
type Artifact={path:string;sha256:string;bytes:number}
type Job={id:string;kind:string;title:string;project_id:number|null;project_name:string|null;status:string;attempt:number;message:string;qa_status:string|null;artifact_digest:string|null;artifacts:Artifact[]|null;review_notes:string|null}
const props=defineProps<{projectId:number|null;preferredId:string;mode?:'review'|'publish';projectEngine?:string}>()
const emit=defineEmits<{(e:'decision'):void;(e:'edit',id:string):void}>()
type ReviewFilter='review'|'approved'|'rejected'|'superseded'|'in_progress'|'all'
const filters:{value:ReviewFilter;label:string}[]=[{value:'review',label:'Awaiting review'},{value:'approved',label:'Approved'},{value:'rejected',label:'Rejected'},{value:'superseded',label:'Superseded'},{value:'in_progress',label:'In progress'},{value:'all',label:'All'}]
const filter=ref<ReviewFilter>(props.mode==='publish'?'approved':'review'),counts=ref<Partial<Record<ReviewFilter,number>>>({})
const jobs=ref<Job[]>([]),selected=ref(''),notes=ref(''),error=ref(''),notice=ref(''),busy=ref(false),paused=ref(true)
let timer:ReturnType<typeof setInterval>|undefined,seq=0,loading=false
const job=computed(()=>jobs.value.find(j=>j.id===selected.value))
const awaiting=computed(()=>counts.value.review??0)
const activeFilters=computed(()=>props.mode==='publish'?filters.filter(f=>f.value==='approved'):filters)
const previews=computed(()=>{const a=job.value?.artifacts||[];return ['preview.gif','game_scale_preview.gif','contact_sheet.png','sheet_rgba.png','first_frame_rgba.png','last_frame_rgba.png'].flatMap(name=>a.filter(x=>x.path.split('/').pop()===name))})
const canApprove=computed(()=>job.value?.status==='review'&&job.value.qa_status==='PASS'&&!!job.value.artifact_digest&&previews.value.some(a=>a.path.split('/').pop()==='preview.gif'))
async function api<T>(path:string,body?:unknown):Promise<T>{const r=await fetch('/api/queue'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.detail||'Request failed');return d}
async function refresh(force=false){if((loading||busy.value)&&!force)return;loading=true;const n=++seq;const scope=new URLSearchParams({status:filter.value,...(props.projectId===null?{}:{project_id:String(props.projectId)})});try{const r=await fetch('/api/rig-editor/reviews?'+scope);const d=await r.json() as {queue:{paused:number};jobs:Job[];counts:Record<ReviewFilter,number>;detail?:string};if(!r.ok)throw Error(d.detail||'Request failed');if(n!==seq)return;paused.value=!!d.queue.paused;counts.value=d.counts;jobs.value=d.jobs;if(!jobs.value.some(j=>j.id===selected.value))selected.value=jobs.value.find(j=>j.id===props.preferredId)?.id||jobs.value[0]?.id||'';error.value=''}catch(e){if(n===seq)error.value=e instanceof Error?e.message:String(e)}finally{if(n===seq)loading=false}}
function changeFilter(value:ReviewFilter){if(filter.value===value)return;filter.value=value;selected.value='';jobs.value=[];notes.value='';notice.value='';void refresh(true)}
function media(a:Artifact){return '/api/queue/'+job.value!.id+'/media?'+new URLSearchParams({path:a.path})+'&v='+a.sha256}
async function review(decision:'approve'|'reject'){const j=job.value;if(!j||j.status!=='review'||!j.artifact_digest||busy.value||decision==='approve'&&!canApprove.value)return;if(decision==='reject'&&!notes.value.trim()){error.value='Enter a reason for rejection.';return}if(decision==='approve'&&!confirm('Approve this exact rendered revision? This records visual approval only; it does not publish to the game.'))return;busy.value=true;error.value='';notice.value='';try{await api('/'+j.id+'/review',{decision,artifact_digest:j.artifact_digest,notes:notes.value});await refresh(true);emit('decision');notice.value=decision==='approve'?'Visual approval recorded. Not published.':'Rejection recorded. Original candidate preserved.'}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}}
watch(selected,()=>{notes.value=''})
watch(()=>props.projectId,()=>{selected.value='';jobs.value=[];counts.value={};notes.value='';notice.value='';filter.value=props.mode==='publish'?'approved':'review';void refresh(true)})
watch(()=>props.preferredId,id=>{if(id){selected.value=id;void refresh(true)}})
watch(()=>props.mode,()=>{selected.value='';jobs.value=[];filter.value=props.mode==='publish'?'approved':'review';void refresh(true)})
onMounted(()=>{void refresh();timer=setInterval(()=>void refresh(),4000)})
onUnmounted(()=>{seq++;clearInterval(timer)})
</script>
<template>
<section class="panel rig-review">
 <div class="section-head"><div><h3>{{mode==='publish'?'Approved media export':'Review inbox'}}</h3><p class="muted">{{awaiting}} awaiting visual approval · {{paused?'Queue paused':'Queue enabled'}}</p></div><button class="secondary" @click="refresh()" :disabled="busy">Refresh</button></div>
 <p class="muted small">{{mode==='publish'?'Export an exact approved render into a registered Godot project. This does not replace gameplay bindings. Previously integrated assets may also appear here.':'Watch the actual rendered animation. Approve if the motion and character look correct, or reject with specific feedback. Approval does not change your game.'}}</p>
 <p v-if="error" class="alert" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <div class="review-filters" role="group" aria-label="Filter candidate status"><button v-for="f in activeFilters" :key="f.value" type="button" :class="filter===f.value?'primary':'secondary'" :aria-pressed="filter===f.value" :disabled="busy" @click="changeFilter(f.value)">{{f.label}} ({{counts[f.value]??'…'}})</button></div>
 <p v-if="!jobs.length" class="muted">{{filter==='review'?'No candidates awaiting review. Previously reviewed candidates are available in the history filters.':'No candidates match this filter.'}}</p>
 <template v-else><label>Candidate<select v-model="selected" :disabled="busy"><option v-for="j in jobs" :key="j.id" :value="j.id">{{j.title}} · {{j.project_name||'Shared studio'}} · {{j.status==='review'?'Awaiting review':j.status}} · attempt {{j.attempt}}</option></select></label>
 <template v-if="job"><div class="row"><strong>{{job.title}}</strong><span class="tag">{{job.status==='review'?'Awaiting visual approval':job.status}}</span><span v-if="job.qa_status" class="tag">QC {{job.qa_status}}</span></div><p class="muted">{{job.message}}</p><p v-if="job.kind==='rig_import'" class="notice">Imported game atlas · exact source frames, read-only baseline. No editable rig conversion or new rendering is implied.</p>
 <div v-if="previews.length" class="review-grid"><figure v-for="a in previews.filter(p=>p.path.endsWith('preview.gif')||p.path.endsWith('contact_sheet.png'))" :key="a.path"><img :src="media(a)" :alt="a.path.endsWith('.gif')?'Rendered motion playback':'Contact sheet'"><figcaption>{{a.path.endsWith('game_scale_preview.gif')?'Game-scale playback':a.path.endsWith('.gif')?'Rendered playback':'Frame contact sheet'}}</figcaption></figure></div>
 <details v-if="previews.some(a=>a.path.endsWith('sheet_rgba.png'))"><summary>Atlas and endpoints</summary><div class="review-grid"><figure v-for="a in previews.filter(p=>!p.path.endsWith('preview.gif')&&!p.path.endsWith('contact_sheet.png'))" :key="a.path"><img :src="media(a)" :alt="a.path.split('/').pop()" loading="lazy"><figcaption>{{a.path.split('/').pop()}}</figcaption></figure></div></details>
 <template v-if="job.status==='review'"><label>Review notes<textarea v-model="notes" maxlength="4000" rows="3" placeholder="Motion, deformation, silhouette, continuity…"/></label><div class="row"><button class="primary" :disabled="busy||!canApprove" @click="review('approve')">Approve candidate</button><button class="secondary danger" :disabled="busy||!notes.trim()" @click="review('reject')">Reject candidate</button></div></template>
 <p v-else-if="job.review_notes" class="muted">Review notes: {{job.review_notes}}</p>
 <button v-if="job.status==='rejected'&&job.kind==='rig'" class="secondary" @click="emit('edit',job.id)">Edit this animation</button>
 <GodotPublishPanel v-if="mode==='publish'&&job.status==='approved'" :project-id="projectId" :engine="projectEngine||'generic'" source="studio" :item="job.id" :digest="job.artifact_digest" :eligible="job.project_id===projectId&&job.qa_status==='PASS'" />
 <p v-if="job.status==='queued'&&paused" class="notice">This candidate is queued. Resume the Studio queue when you want to render pending jobs.</p>
 </template></template>
</section>
</template>
<style scoped>
.review-filters{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.review-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;margin:12px 0}.review-grid figure{margin:0;min-width:0}.review-grid img{display:block;width:100%;max-height:480px;object-fit:contain;background:#292e35;border-radius:8px;image-rendering:pixelated}.review-grid figcaption{font-size:12px;margin:6px 0;color:#8995a5}.rig-review select,.rig-review textarea{width:100%}.rig-review label{margin:12px 0}@media(max-width:850px){.review-grid{grid-template-columns:1fr}}
</style>
