<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
type Row={id:string;title:string;kind:string;group:string;status:string;revision:string;owner:string;note:string;reviewable:boolean;has_evidence:boolean}
type Asset={path:string;label:string;role:string;sha256:string}
type Detail=Row&{assets:Asset[];digest:string;review_mode:string;summary:string;metadata:Record<string,unknown>;history:Record<string,unknown>[]}
type Source={id:string;name:string}
type Job={id:string;title:string;kind:string;status:string;attempt:number;project_id:number|null;project_name:string|null;artifact_digest:string|null;qa_status:string|null;artifacts:{path:string;bytes:number}[]|null;review_notes:string|null;message:string}
type Ops={time:string;controller:Record<string,unknown>;counts:Record<string,number>;budget:Record<string,unknown>;gpu:Record<string,unknown>;disk:Record<string,unknown>;warnings:string[];logs_authorized:boolean;logs:Record<string,string[]>}
const props=defineProps<{projectId:number|null;projectName:string|null}>()
const sources=ref<Source[]>([]),source=ref(''),rows=ref<Row[]>([]),jobs=ref<Job[]>([]),tab=ref(location.hash==='#validation/operations'?'operations':'production'),filter=ref('inbox'),search=ref(''),kind=ref(''),error=ref(''),message=ref(''),loading=ref(false),busy=ref(false),selected=ref<Detail|null>(null),selectedJob=ref<Job|null>(null),note=ref(''),pin=ref(''),replays=ref<Record<string,number>>({}),report=ref<{label:string;text:string}|null>(null),ops=ref<Ops|null>(null),logSource=ref('controller'),opsPin=ref('')
let detailSeq=0,catalogSeq=0,timer:ReturnType<typeof setInterval>|undefined
const inbox=computed(()=>rows.value.filter(r=>r.reviewable).length)
const runtime=computed(()=>rows.value.filter(r=>r.group==='In-game validation').length)
const technical=computed(()=>rows.value.filter(r=>r.status==='OWNER_APPROVED_NEEDS_LOOP'||(!r.reviewable&&r.group==='Review / validation')||r.group==='Blocked / failed').length)
const visible=computed(()=>rows.value.filter(r=>(!kind.value||r.kind===kind.value)&&(filter.value==='all'||filter.value==='runtime'&&r.group==='In-game validation'||filter.value==='inbox'&&r.reviewable||filter.value==='technical'&&(r.status==='OWNER_APPROVED_NEEDS_LOOP'||!r.reviewable&&r.group==='Review / validation'||r.group==='Blocked / failed')||filter.value==='approved'&&(r.group==='Registered / approved'||r.group==='Ambient evidence reviewed'||r.group==='Pose history'))&&(!search.value||(r.title+' '+r.status+' '+r.note).toLowerCase().includes(search.value.toLowerCase()))))
const managed=computed(()=>jobs.value.filter(j=>(props.projectId===null||j.project_id===props.projectId)&&['review','approved','rejected','failed','cancelled','blocked','completed','interrupted'].includes(j.status)))
const awaiting=computed(()=>managed.value.filter(j=>j.status==='review').length)
const images=computed(()=>selected.value?.assets.filter(a=>a.role!=='report')||[])
const documents=computed(()=>selected.value?.assets.filter(a=>a.role==='report')||[])
async function api<T>(path:string,body?:unknown):Promise<T>{
 const r=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 if(!r.ok){let msg='HTTP '+r.status;try{const d=await r.json();if(typeof d.detail==='string')msg=d.detail}catch{}throw Error(msg)}
 return r.json() as Promise<T>
}
function err(e:unknown){return e instanceof Error?e.message:String(e)}
function base(){return 'validation/'+encodeURIComponent(source.value)}
async function refreshCatalog(){
 if(!source.value)return
 const seq=++catalogSeq;loading.value=true;error.value=''
 try{const d=await api<{items:Row[]}>(base()+'/catalog');if(seq===catalogSeq)rows.value=d.items}catch(e){if(seq===catalogSeq){rows.value=[];error.value=err(e)}}finally{if(seq===catalogSeq)loading.value=false}
}
async function refreshJobs(){try{const d=await api<{jobs:Job[]}>('queue');jobs.value=d.jobs;if(selectedJob.value)selectedJob.value=jobs.value.find(j=>j.id===selectedJob.value?.id)||null}catch(e){error.value=err(e)}}
async function initial(){try{sources.value=await api<Source[]>('validation/sources');if(sources.value.length)source.value=sources.value[0].id;else tab.value='studio';await refreshJobs()}catch(e){error.value=err(e)}}
function clearDetail(){detailSeq++;selected.value=null;selectedJob.value=null;note.value='';pin.value='';report.value=null;replays.value={}}
watch(source,()=>{clearDetail();rows.value=[];ops.value=null;void refreshCatalog();if(tab.value==='operations')void refreshOps()})
function switchTab(t:string){tab.value=t;clearDetail();error.value='';message.value='';if(t==='studio')void refreshJobs();if(t==='production')void refreshCatalog();if(t==='operations')void refreshOps()}
async function inspect(r:Row){
 const seq=++detailSeq;selected.value=null;report.value=null;note.value='';pin.value='';loading.value=true;error.value=''
 try{const d=await api<Detail>(base()+'/detail?'+new URLSearchParams({item:r.id}));if(seq===detailSeq)selected.value=d}catch(e){if(seq===detailSeq)error.value=err(e)}finally{if(seq===detailSeq)loading.value=false}
}
function assetURL(a:Asset){return '/api/validation-media?'+new URLSearchParams({path:a.path,sha256:a.sha256,replay:String(replays.value[a.path]||0)})}
function replay(a:Asset){replays.value={...replays.value,[a.path]:(replays.value[a.path]||0)+1}}
async function readReport(a:Asset){
 if(!selected.value)return;const seq=detailSeq;error.value=''
 try{const r=await fetch('/api/'+base()+'/report?'+new URLSearchParams({item:selected.value.id,path:a.path,digest:selected.value.digest}));if(!r.ok)throw Error('Report unavailable ('+r.status+')');const text=await r.text();if(seq===detailSeq)report.value={label:a.label,text}}catch(e){error.value=err(e)}
}
async function decide(decision:'approve'|'reject'){
 const c=selected.value;if(!c||busy.value)return
 if(!/^(?:[0-9]{4}|[0-9]{8})$/.test(pin.value)){error.value='Enter your existing owner review PIN';return}
 if(decision==='reject'&&!note.value.trim()){error.value='A specific correction note is required';return}
 if(!confirm('Record '+decision+' for this exact '+(c.review_mode==='evidence'?'evidence bundle':'revision')+'? This does not publish assets.'))return
 busy.value=true;error.value=''
 try{const d=await api<{message:string}>(base()+'/decision',{id:c.id,digest:c.digest,decision,notes:note.value,pin:pin.value});message.value=d.message;clearDetail();await refreshCatalog()}catch(e){error.value=err(e)}finally{pin.value='';busy.value=false}
}
function chooseJob(j:Job){clearDetail();selectedJob.value=j}
function jobURL(j:Job,p:string){return '/api/queue/'+j.id+'/media?'+new URLSearchParams({path:p})}
async function decideJob(decision:'approve'|'reject'){
 const j=selectedJob.value;if(!j?.artifact_digest||busy.value)return
 if(!confirm('Record '+decision+' for this exact generated bundle?'))return
 busy.value=true;error.value=''
 try{await api('queue/'+j.id+'/review',{decision,artifact_digest:j.artifact_digest,notes:note.value});message.value='Studio decision recorded. No assets published.';await refreshJobs()}catch(e){error.value=err(e)}finally{busy.value=false}
}
async function refreshOps(unlock=false){if(!source.value||busy.value)return;busy.value=true;error.value='';try{ops.value=await api<Ops>(base()+'/operations',unlock?{pin:opsPin.value}:undefined)}catch(e){error.value=err(e)}finally{opsPin.value='';busy.value=false}}
function pretty(s:string){return s.replaceAll('_',' ')}
function json(v:unknown){return JSON.stringify(v,null,2)}
onMounted(()=>{void initial();timer=setInterval(()=>{if(tab.value==='studio'&&!busy.value)void refreshJobs()},10000)})
onUnmounted(()=>{clearInterval(timer);clearDetail()})
</script>
<template>
<div class="content validation-workspace">
 <section class="hero"><div><span class="eyebrow">QUALITY ASSURANCE / OWNER REVIEW</span><h2>Review &amp; Validation</h2><p>Inspect exact revisions, motion families, canonical poses, technical reports and review history.</p></div><button class="secondary" @click="tab==='production'?refreshCatalog():tab==='studio'?refreshJobs():refreshOps()">↻ Refresh</button></section>
 <div class="validation-tabs"><button :class="{active:tab==='production'}" class="secondary" @click="switchTab('production')">Production review · {{inbox}}</button><button :class="{active:tab==='studio'}" class="secondary" @click="switchTab('studio')">Studio candidates · {{awaiting}}</button><button :class="{active:tab==='operations'}" class="secondary" @click="switchTab('operations')">Operations &amp; diagnostics</button></div>
 <div v-if="error" class="alert queue-alert" role="alert">{{error}}</div><p v-if="message" class="notice" role="status">{{message}}</p>
 <template v-if="tab==='production'">
 <section class="panel"><div class="section-head"><h3>Project validation catalog</h3><select v-model="source" aria-label="Production source"><option value="" disabled>Select source</option><option v-for="s in sources" :key="s.id" :value="s.id">{{s.name}}</option></select></div><div class="queue-summary"><span class="tag">{{rows.length}} catalog entries</span><span class="tag">{{inbox}} decisions needed</span><span class="tag">{{technical}} technical / blocked</span><span class="tag">{{runtime}} in-game checks</span></div><div class="filters validation-filters"><input v-model="search" placeholder="Search character, motion, status…" aria-label="Search reviews"><select v-model="filter" aria-label="Review status"><option value="inbox">Decisions needed</option><option value="technical">Technical / blocked</option><option value="runtime">In-game validation</option><option value="approved">Approved / registered history</option><option value="all">All entries</option></select><select v-model="kind" aria-label="Review type"><option value="">All types</option><option value="animation">Animation</option><option value="pose">Pose</option><option value="pose_pair">Pose pair</option><option value="design">Design</option><option value="ambient">Ambient</option></select></div><p class="muted small">Playback approval, pose conditioning, technical QA and in-game acceptance are separate decisions.</p></section>
 <div class="validation-split"><section class="panel validation-list"><h3>{{visible.length}} entries</h3><p v-if="loading" class="muted">Loading review data…</p><p v-if="!visible.length&&!loading" class="empty">No matching entries. Choose Technical / blocked or In-game validation to inspect remaining work.</p><button v-for="r in visible" :key="r.id" class="validation-row" :class="{chosen:selected?.id===r.id}" @click="inspect(r)"><strong>{{r.title}}</strong><small>{{pretty(r.status)}} · {{r.revision||r.kind}}</small><span v-if="r.reviewable" class="tag">Decision required</span><span v-else class="muted small">{{r.group}}</span></button></section>
 <section class="panel validation-detail"><template v-if="selected"><div class="section-head"><div><h3>{{selected.title}}</h3><small class="muted">{{selected.revision}} · {{pretty(selected.status)}}</small></div><button class="secondary" @click="clearDetail">Close</button></div><p class="notice">{{selected.summary}}</p><p v-if="selected.note">{{selected.note}}</p><div v-if="images.length" class="review-assets"><article v-for="a in images" :key="a.path" class="review-asset"><h4>{{a.label}}</h4><video v-if="/\.(mp4|webm)$/i.test(a.path)" :src="assetURL(a)" controls preload="metadata"></video><img v-else :src="assetURL(a)" :alt="a.label" loading="lazy"><div class="queue-actions"><button v-if="a.path.endsWith('.gif')" class="secondary" @click="replay(a)">↻ Restart</button><a class="secondary" :href="assetURL(a)" target="_blank" rel="noopener noreferrer">Full size ↗</a></div></article></div><p v-else-if="selected.review_mode!=='runtime'" class="empty">No available preview for this entry.</p><div v-if="documents.length" class="report-links"><h3>Technical and semantic evidence</h3><button v-for="a in documents" :key="a.path" class="secondary" @click="readReport(a)">{{a.label}}</button></div><div v-if="report" class="panel"><div class="section-head"><h3>{{report.label}}</h3><button class="secondary" @click="report=null">Close</button></div><pre>{{report.text}}</pre></div><details open><summary>Validation metadata / constraints</summary><pre>{{json(selected.metadata)}}</pre></details><details v-if="selected.history.length"><summary>Original owner review history · {{selected.history.length}}</summary><pre>{{json(selected.history)}}</pre></details>
 <template v-if="selected.reviewable"><h3 class="decision-heading">{{selected.review_mode==='evidence'?'Evidence decision':selected.review_mode==='pose_pair'?'Canonical pose decision':'Owner playback decision'}}</h3><label>Owner review PIN<input v-model="pin" type="password" inputmode="numeric" autocomplete="off" maxlength="8"></label><label>Review / correction note<textarea v-model="note" rows="3" maxlength="1800" placeholder="Required for rejection"></textarea></label><div class="queue-actions"><button class="primary" :disabled="busy" @click="decide('approve')">{{selected.review_mode==='evidence'?'Accept evidence':'Approve displayed revision'}}</button><button class="secondary danger" :disabled="busy" @click="decide('reject')">{{selected.review_mode==='evidence'?'Reject evidence':'Reject &amp; request correction'}}</button></div></template>
 <p v-else-if="selected.review_mode!=='runtime'" class="notice">Read-only inspection. This revision is already decided, blocked, deferred, or not eligible for owner approval.</p></template><p v-else class="empty">Select an entry to inspect its evidence and available decisions.</p></section></div>
 </template>
 <template v-else-if="tab==='studio'"><div class="validation-split"><section class="panel validation-list"><h3>Managed attempts · {{managed.length}}</h3><p v-if="!managed.length" class="empty">No completed studio candidates in this scope.</p><button v-for="j in managed" :key="j.id" class="validation-row" :class="{chosen:selectedJob?.id===j.id}" @click="chooseJob(j)"><strong>{{j.title}}</strong><small>{{j.kind}} · attempt {{j.attempt}} · {{pretty(j.status)}}</small></button></section><section class="panel validation-detail"><template v-if="selectedJob"><h3>{{selectedJob.title}}</h3><p>{{selectedJob.message}}</p><p v-if="selectedJob.qa_status">Technical QC: {{selectedJob.qa_status}}</p><p v-if="selectedJob.review_notes">Review: {{selectedJob.review_notes}}</p><div class="review-assets"><article v-for="a in selectedJob.artifacts||[]" :key="a.path" class="review-asset"><h4>{{a.path}}</h4><img v-if="/\.(png|jpe?g|gif|webp)$/i.test(a.path)" :src="jobURL(selectedJob,a.path)" loading="lazy"><video v-else-if="/\.(mp4|webm)$/i.test(a.path)" :src="jobURL(selectedJob,a.path)" controls preload="metadata"></video><audio v-else :src="jobURL(selectedJob,a.path)" controls preload="none"></audio></article></div><template v-if="selectedJob.status==='review'"><label>Review notes<textarea v-model="note" rows="3"></textarea></label><div class="queue-actions"><button class="primary" :disabled="busy" @click="decideJob('approve')">Approve candidate</button><button class="secondary danger" :disabled="busy" @click="decideJob('reject')">Reject candidate</button></div></template></template><p v-else class="empty">Select a generated attempt to review.</p></section></div></template>
 <template v-else><section class="panel"><div class="section-head"><h3>Source operations</h3><select v-model="source" aria-label="Diagnostic source"><option v-for="s in sources" :key="s.id" :value="s.id">{{s.name}}</option></select></div><p class="muted">Original controller diagnostics and GPU telemetry. The Studio queue remains the authority for dispatch order.</p><div v-if="ops"><p>{{ops.time}}</p><p v-for="w in ops.warnings" :key="w" class="notice">{{w}}</p><div class="queue-summary"><span v-for="(n,k) in ops.counts" :key="k" class="tag">{{n}} {{k}}</span></div><details open><summary>Controller and GPU</summary><pre>{{json({controller:ops.controller,gpu:ops.gpu,disk:ops.disk,budget:ops.budget})}}</pre></details><form @submit.prevent="refreshOps(true)"><label>Owner review PIN for diagnostic logs<input v-model="opsPin" type="password" inputmode="numeric" autocomplete="off" maxlength="8" required></label><button class="primary" :disabled="busy">Unlock / refresh logs</button></form><template v-if="ops.logs_authorized"><label>Log source<select v-model="logSource"><option v-for="(_,key) in ops.logs" :key="key" :value="key">{{key}}</option></select></label><pre>{{(ops.logs[logSource]||[]).join('\n')}}</pre></template></div><p v-else class="empty">Select a source and refresh operations.</p></section></template>
</div>
</template>
