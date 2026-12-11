<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
type Row={id:string;group:string;status:string;owner:string;detail:string;generation_engine:string;actual_engine:string;lane:string;provider_job_id:string;actions:string[]}
type Source={id:string;name:string;reachable:boolean;mode?:string;running?:boolean;counts:Record<string,number>;rows:Row[];review_url:string|null;operations_url:string|null;error?:string;manifest_pending?:boolean;truncated?:boolean;capabilities:string[];token:string;resume_pending?:boolean;unified?:boolean;validation_available?:boolean}
type EngineJob={id?:string;title?:string;status?:string;group:string;engine:Record<string,string>;progress:Record<string,number|string>}
const props=defineProps<{engineJobs:EngineJob[];engineReachable:boolean}>()
const emit=defineEmits<{(e:'open-validation'):void}>()
const sources=ref<Source[]>([]),error=ref(''),loaded=ref(false),search=ref(''),actionBusy=ref(false),actionMessage=ref(''),dragged=ref<{source:string;id:string;lane:string}|null>(null)
type Candidate={job_id:string;revision:string;digest:string;previews:{path:string;label:string}[]}
const reviewCandidate=ref<Candidate|null>(null),reviewSource=ref(''),reviewPIN=ref(''),reviewNote=ref('')
const engines=computed(()=>props.engineJobs.filter(j=>j.group==='current'||j.group==='queue'))
const groups=['Active','Owner actions','Queued','Review / validation','In-game validation','Registered / approved','Native reuse','Blocked / failed','Studio held','Deferred']
let timer:ReturnType<typeof setInterval>|undefined,busy=false
async function refresh(){if(busy||actionBusy.value)return;busy=true;try{const r=await fetch('/api/external-queues');if(!r.ok)throw Error('External queue snapshot unavailable');const d=await r.json();sources.value=d.sources;error.value=d.error||'';loaded.value=true}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy=false}}
async function control(s:Source,action:string,job?:Row,target?:Row){
 if(actionBusy.value)return
 if(action==='hold'&&!confirm('Hold this pending job? Its source and review history will be preserved.'))return
 if(action==='cancel_active'&&!confirm('Stop this exact active render and pause production? The unfinished revision will be preserved and held for inspection.'))return
 actionBusy.value=true;error.value='';actionMessage.value=''
 try{const r=await fetch('/api/external-queues/'+encodeURIComponent(s.id)+'/action',{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify({action,token:s.token,job_id:job?.id||null,target_id:target?.id||null})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Controller action failed');actionMessage.value=d.message||'Saved'}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{actionBusy.value=false;await refresh()}
}
async function openCandidate(s:Source,r:Row){
 if(actionBusy.value)return;actionBusy.value=true;error.value='';reviewCandidate.value=null;reviewPIN.value='';reviewNote.value=''
 try{const response=await fetch('/api/external-queues/'+encodeURIComponent(s.id)+'/candidate?'+new URLSearchParams({job_id:r.id}));const d=await response.json();if(!response.ok)throw Error(typeof d.detail==='string'?d.detail:'Candidate unavailable');reviewSource.value=s.id;reviewCandidate.value=d}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{actionBusy.value=false}
}
async function decide(decision:'approve'|'reject'){
 const c=reviewCandidate.value;if(!c||actionBusy.value)return
 if(!/^([0-9]{4}|[0-9]{8})$/.test(reviewPIN.value)){error.value='Enter the existing owner review PIN';return}
 if(decision==='reject'&&!reviewNote.value.trim()){error.value='Rejection requires a specific correction note';return}
 if(decision==='approve'&&!confirm('Record visual approval for this exact playback revision? Technical gates remain in force.'))return
 actionBusy.value=true;error.value=''
 try{const r=await fetch('/api/external-queues/'+encodeURIComponent(reviewSource.value)+'/action',{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify({action:'review',job_id:c.job_id,digest:c.digest,decision,notes:reviewNote.value,pin:reviewPIN.value})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Review failed');actionMessage.value=d.message;reviewCandidate.value=null}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{reviewPIN.value='';actionBusy.value=false;await refresh()}
}
function previewURL(path:string){return '/api/assets/media?'+new URLSearchParams({path})}
function laneRows(s:Source,r:Row){return s.rows.filter(x=>x.lane===r.lane&&x.actions.includes('reorder'))}
function neighbor(s:Source,r:Row,delta:number){const lane=laneRows(s,r);return lane[lane.findIndex(x=>x.id===r.id)+delta]}
function move(s:Source,r:Row,delta:number){const t=neighbor(s,r,delta);if(t)void control(s,'reorder',r,t)}
function drop(s:Source,r:Row){const d=dragged.value;dragged.value=null;if(!d||d.source!==s.id||d.lane!==r.lane||d.id===r.id)return;const from=s.rows.find(x=>x.id===d.id);if(from)void control(s,'reorder',from,r)}
function reviewLink(s:Source,r:Row){return s.review_url?s.review_url+'#job-'+encodeURIComponent(r.id):'#'}
function rows(s:Source,g:string){const q=search.value.trim().toLowerCase();return s.rows.filter(r=>r.group===g&&(!q||(r.id+' '+r.status+' '+r.owner+' '+r.detail).toLowerCase().includes(q)))}
function categories(s:Source){return [...groups,...Object.keys(s.counts).filter(g=>!groups.includes(g))].filter(g=>s.counts[g]&&!(s.unified&&['Owner actions','Queued'].includes(g)))}
function nice(s:string){return s.replaceAll('_',' ')}
function pct(j:EngineJob){return Math.min(100,Math.max(0,Number(j.progress.pct)||0))}
onMounted(()=>{void refresh();timer=setInterval(refresh,10000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<section class="panel external-work">
 <div class="section-head"><div><h3>Production catalog &amp; provider telemetry</h3><p class="muted small">Existing asset history and review decisions · dispatch is managed above</p></div><button class="secondary" @click="refresh">↻ Refresh</button></div>
 <div v-if="error" class="alert queue-alert">{{error}}</div><p v-if="actionMessage" class="notice">{{actionMessage}}</p>
 <div v-for="j in engines" :key="j.id" class="render external-render">
  <div class="row"><span class="tag">{{j.group==='current'?'Engine active':'Engine queued'}}</span><small>{{j.id}}</small></div>
  <h3>{{j.title||j.id||'Engine job'}}</h3><p class="muted">{{j.engine.engine||'Phosphene'}} · {{j.progress.phase_label||j.status}}</p>
  <template v-if="j.group==='current'"><div class="meter large"><i :style="{width:pct(j)+'%'}"></i></div><div class="row"><small>{{j.progress.pct===undefined?'Progress unavailable':pct(j).toFixed(1)+'%'}}</small><small class="muted">Provider telemetry</small></div></template>
 </div>
 <p v-if="!engines.length" class="muted small">{{engineReachable?'No active or queued Phosphene engine jobs reported.':'Phosphene telemetry unavailable; engine may still be active.'}}</p>
 <div v-if="sources.length" class="external-sources"><input v-model="search" placeholder="Find an existing production job…" aria-label="Filter external queue">
  <article v-for="s in sources" :key="s.id" class="external-source">
   <div class="section-head"><div><h3>{{s.name}}</h3><p class="muted small">{{s.reachable?(s.unified?'Unified dispatch · legacy scheduler disabled':s.mode):'Snapshot unavailable'}}<template v-if="s.resume_pending"> · safe restart scheduled</template></p></div><div class="queue-actions"><button v-if="s.reachable&&s.capabilities.includes('pause')&&(s.resume_pending||(s.running&&!s.mode?.startsWith('PAUSING')))" class="secondary" :disabled="actionBusy" @click="control(s,'pause')">Pause after active job</button><button v-if="s.reachable&&s.capabilities.includes('resume')&&(!s.running||s.mode?.startsWith('PAUSING'))&&!s.resume_pending" class="primary" :disabled="actionBusy" @click="control(s,'resume')">Resume production</button><button v-if="s.validation_available" class="secondary" @click="emit('open-validation')">Review &amp; Validation</button><a v-else-if="s.review_url" class="secondary" :href="s.review_url" target="_blank" rel="noopener noreferrer">Review / approvals ↗</a><a v-if="!s.validation_available&&s.operations_url" class="secondary" :href="s.operations_url" target="_blank" rel="noopener noreferrer">Operations ↗</a></div></div>
   <p v-if="s.error" class="alert queue-alert">{{s.error}}</p>
   <template v-if="s.reachable"><div class="queue-summary"><span v-for="g in categories(s)" :key="g" class="tag">{{s.counts[g]}} {{g}}</span></div><p v-if="s.manifest_pending" class="notice">Saved manifest changes are awaiting controller reload.</p><p v-if="s.truncated" class="muted small">Snapshot capped at 2,000 entries.</p>
   <details v-for="g in categories(s)" :key="g" :open="['Active','Owner actions','Queued'].includes(g)">
    <summary>{{g}} ({{rows(s,g).length}})</summary>
    <div v-for="(r,i) in rows(s,g)" :key="r.id" class="job-row" :draggable="r.actions.includes('reorder')" @dragstart="dragged={source:s.id,id:r.id,lane:r.lane}" @dragend="dragged=null" @dragover.prevent @drop.prevent="drop(s,r)"><span v-if="g==='Queued'||g==='Owner actions'" class="drag-handle">{{i+1}}</span><div class="job-main"><strong>{{nice(r.id)}}</strong><small>{{r.actual_engine||r.generation_engine||'Controller'}}<template v-if="r.owner"> · {{r.owner}}</template></small><small v-if="r.detail">{{r.detail}}</small><small v-if="r.lane">Scheduling phase: {{r.lane}}</small></div><div class="job-meta"><span class="tag">{{nice(r.status)}}</span><div class="queue-actions"><button v-if="r.actions.includes('reorder')" class="secondary" aria-label="Move up within scheduling phase" :disabled="actionBusy||!neighbor(s,r,-1)" @click="move(s,r,-1)">↑</button><button v-if="r.actions.includes('reorder')" class="secondary" aria-label="Move down within scheduling phase" :disabled="actionBusy||!neighbor(s,r,1)" @click="move(s,r,1)">↓</button><button v-if="r.actions.includes('hold')" class="secondary" :disabled="actionBusy" @click="control(s,'hold',r)">Hold</button><button v-if="r.actions.includes('cancel_active')&&engineReachable&&engines.some(j=>j.group==='current'&&j.id===r.provider_job_id)" class="secondary danger" :disabled="actionBusy" @click="control(s,'cancel_active',r)">Cancel render &amp; pause</button><button v-if="!s.validation_available&&r.actions.includes('review')" class="primary" :disabled="actionBusy" @click="openCandidate(s,r)">Review candidate</button><button v-if="r.actions.includes('release')" class="secondary" :disabled="actionBusy" @click="control(s,'release',r)">Release</button><button v-if="s.validation_available&&['Review / validation','In-game validation','Blocked / failed','Owner actions'].includes(g)" class="secondary" @click="emit('open-validation')">Inspect in validation</button><a v-else-if="s.review_url&&['Review / validation','Blocked / failed','Owner actions'].includes(g)" class="secondary" :href="reviewLink(s,r)" target="_blank" rel="noopener noreferrer">Review ↗</a></div></div></div>
   </details>
   </template>
  </article>
 </div>
 <p v-else-if="loaded" class="muted small">No external production controllers registered.</p>
 <div v-if="reviewCandidate" class="panel"><div class="section-head"><h3>{{nice(reviewCandidate.job_id)}} · {{reviewCandidate.revision}}</h3><button class="secondary" @click="reviewCandidate=null;reviewPIN=''">Close review</button></div><div class="candidate-grid"><article v-for="p in reviewCandidate.previews" :key="p.path" class="candidate"><img :src="previewURL(p.path)" :alt="p.label"><small class="path">{{p.label}}</small></article></div><p class="notice">Visual review uses the original production ledger, not studio publication approval.</p><label>Owner review PIN<input v-model="reviewPIN" type="password" inputmode="numeric" autocomplete="off" maxlength="8"></label><label>Review notes<textarea v-model="reviewNote" maxlength="1800" rows="3" placeholder="Required for rejection; describe specific corrections"></textarea></label><div class="queue-actions"><button class="primary" :disabled="actionBusy" @click="decide('approve')">Approve visual playback</button><button class="secondary danger" :disabled="actionBusy" @click="decide('reject')">Reject &amp; request correction</button></div></div>
 <p class="notice">Pending production work is imported into the unified queue above. This catalog preserves existing revision-bound reviews, registered assets, deferred work and blocked attempts. Provider telemetry may describe the same render as a catalog row.</p>
</section>
</template>
