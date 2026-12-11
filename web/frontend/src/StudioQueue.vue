<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import ExternalQueues from './ExternalQueues.vue'
type Artifact={path:string;bytes:number;sha256:string}
type StudioJob={id:string;lineage:string;attempt:number;parent_id:string|null;project_name:string|null;title:string;kind:string;status:string;position:number;created_at:string;updated_at:string;message:string;params:Record<string,unknown>;inputs:string[];artifacts:Artifact[]|null;artifact_digest:string|null;qa_status:string|null;review_notes:string|null}
type QueueState={paused:number;hold:string;heartbeat:string|null;worker_message:string}
type QueueResponse={queue:QueueState;jobs:StudioJob[]}
type Event={seq:number;at:string;event:string;detail:string}
const props=defineProps<{projectId:number|null;projectName:string|null;engineJobs:{id?:string;title?:string;status?:string;group:string;engine:Record<string,string>;progress:Record<string,number|string>}[];engineReachable:boolean}>()
const emit=defineEmits<{(e:'open-validation'):void}>()
const data=ref<QueueResponse|null>(null), error=ref(''), busy=ref(false), selectedId=ref<string|null>(null), events=ref<Event[]>([]), log=ref(''), notes=ref(''), drag=ref<string|null>(null), filter=ref('all'), showSubmit=ref(true)
const form=ref({title:'',kind:'image',prompt:'',seed:42,aspect:'1:1s',reference:'',mode:'t2v',duration:5,width:512,height:320,quality:'balanced',h3_quality:'draft',h3_length:'3s',image:'',start_image:'',end_image:'',spec_path:''})
const queue=computed(()=>data.value?.jobs.filter(j=>j.status==='queued')||[])
const active=computed(()=>data.value?.jobs.filter(j=>['running','cancel_requested'].includes(j.status))||[])
const history=computed(()=>data.value?.jobs.filter(j=>!['queued','running','cancel_requested'].includes(j.status)&&(filter.value==='all'||j.status===filter.value))||[])
const reviewCount=computed(()=>data.value?.jobs.filter(j=>j.status==='review').length||0)
const selected=computed(()=>data.value?.jobs.find(j=>j.id===selectedId.value))
const workerOnline=computed(()=>!!data.value?.queue.heartbeat&&Date.now()-Date.parse(data.value.queue.heartbeat)<35000&&data.value.queue.worker_message!=='Worker stopped')
const playable=computed(()=> (selected.value?.artifacts||[]).filter(a=>/\.(png|jpe?g|webp|gif|mp4|webm|mp3|wav|ogg|flac)$/i.test(a.path)))
let timer:ReturnType<typeof setInterval>|undefined,refreshing=false,sequence=0
async function api<T>(path:string,body?:unknown):Promise<T>{
 const r=await fetch('/api/queue'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 if(!r.ok){let msg='Request failed: '+r.status;try{const d=await r.json();msg=typeof d.detail==='string'?d.detail:JSON.stringify(d.detail)}catch{}throw Error(msg)}
 return r.json() as Promise<T>
}
function err(e:unknown){return e instanceof Error?e.message:String(e)}
async function refresh(){if(refreshing||busy.value)return;refreshing=true;try{data.value=await api<QueueResponse>('')}catch(e){error.value=err(e)}finally{refreshing=false}}
async function mutate(path:string,body:unknown={}){if(busy.value)return;busy.value=true;error.value='';try{const result=await api<StudioJob|QueueResponse>(path,body);data.value=await api<QueueResponse>('');return result}catch(e){error.value=err(e);try{data.value=await api<QueueResponse>('')}catch{} }finally{busy.value=false}}
function kindChanged(){form.value.duration=form.value.kind==='music'?30:5}
async function submit(){
 const f=form.value;let params:Record<string,unknown>
 if(f.kind==='image')params={prompt:f.prompt,seed:f.seed,aspect:f.aspect,reference:f.reference||null}
 else if(f.kind==='video')params={prompt:f.prompt,mode:f.mode,seed:f.seed,duration:f.duration,width:f.width,height:f.height,quality:f.quality,h3_quality:f.h3_quality,h3_length:f.h3_length,image:f.mode==='i2v'?f.image:null,start_image:f.mode==='keyframe'?f.start_image:null,end_image:f.mode==='keyframe'?f.end_image:null}
 else if(f.kind==='animation')params={spec_path:f.spec_path}
 else params={prompt:f.prompt,duration:f.duration}
 const result=await mutate('/submit',{title:f.title,kind:f.kind,project_id:props.projectId,params})
 if(result&&'id' in result){form.value.title='';await inspect(result.id)}
}
async function move(from:string,to:string){
 const ids=queue.value.map(j=>j.id),a=ids.indexOf(from),b=ids.indexOf(to)
 if(a<0||b<0||a===b)return
 ids.splice(a,1);ids.splice(b,0,from);await mutate('/reorder',{ids})
}
function drop(id:string){if(drag.value)void move(drag.value,id);drag.value=null}
async function inspect(id:string){selectedId.value=id;notes.value='';events.value=[];log.value='';await loadDetail()}
async function loadDetail(){const id=selectedId.value;if(!id)return;const seq=++sequence;try{const [e,l]=await Promise.all([api<Event[]>('/'+id+'/events'),api<{log:string}>('/'+id+'/log')]);if(seq===sequence&&selectedId.value===id){events.value=e;log.value=l.log}}catch(e){error.value=err(e)}}
async function cancel(j:StudioJob){if(j.status==='queued'||confirm('Request cancellation of this attempt? Active audio jobs may need to finish before the queue can continue.'))await mutate('/'+j.id+'/cancel')}
async function retry(j:StudioJob){const r=await mutate('/'+j.id+'/retry');if(r&&'id' in r)await inspect(r.id)}
async function review(decision:'approve'|'reject'){const j=selected.value;if(!j?.artifact_digest)return;if(decision==='approve'&&!confirm('Approve this exact artifact bundle? This records human approval; it does not publish to the game.'))return;const r=await mutate('/'+j.id+'/review',{decision,artifact_digest:j.artifact_digest,notes:notes.value});if(r)await loadDetail()}
async function resume(){const hold=data.value?.queue.hold;if(hold&&!confirm('Recovery hold: confirm that previous generator processes and provider jobs have been inspected and are safe to continue.'))return;await mutate('/resume',{reconciled:!!hold})}
function src(a:Artifact){return '/api/queue/'+selectedId.value+'/media?'+new URLSearchParams({path:a.path})}
function label(s:string){return ({review:'Awaiting review',cancel_requested:'Cancelling / draining',interrupted:'Recovery required'} as Record<string,string>)[s]||s.replaceAll('_',' ')}
function canRetry(j:StudioJob){return ['failed','cancelled','rejected','interrupted','blocked'].includes(j.status)&&!data.value?.jobs.some(x=>x.lineage===j.lineage&&x.attempt>j.attempt)}
function date(t:string){return new Date(t).toLocaleString()}
onMounted(()=>{void refresh();timer=setInterval(()=>{void refresh();if(selectedId.value&&active.value.some(j=>j.id===selectedId.value))void loadDetail()},3000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="content studio-queue">
 <section class="panel"><div class="section-head"><div><h3>Unified studio queue</h3><p class="muted small">One ordered dispatch queue · production tasks and all generation engines</p></div><div class="row"><button class="secondary" @click="refresh">↻ Refresh</button><button v-if="data?.queue.paused" class="primary" :disabled="busy" @click="resume">Resume queue</button><button v-else class="secondary" :disabled="busy||!data" @click="mutate('/pause')">Pause queue</button></div></div>
 <div class="queue-summary"><span class="tag">{{data?.queue.paused?'Paused':'Enabled'}}</span><span class="tag">{{workerOnline?'Worker connected':'Worker unavailable'}}</span><span>{{queue.length}} queued</span><span>{{active.length}} active</span><span>{{reviewCount}} awaiting review</span></div>
 <p class="muted">{{data?.queue.worker_message||'Connecting to worker…'}}</p><p v-if="data?.queue.hold" class="alert queue-alert">{{data.queue.hold}}</p><p v-if="!workerOnline" class="muted small">Start the independent worker using ./studio.sh worker-start.</p>
 </section>
 <div v-if="error" class="alert queue-alert" role="alert">{{error}}</div>
 <section class="panel"><div class="section-head"><h3>Submit generation</h3><button class="text-button" @click="showSubmit=!showSubmit">{{showSubmit?'Hide form':'Show form'}}</button></div>
 <form v-if="showSubmit" @submit.prevent="submit" class="submit-form">
 <div class="form-grid"><label>Asset / job title<input v-model="form.title" required maxlength="160" placeholder="Character idle, scene concept, ambient cue…"></label><label>Generation type<select v-model="form.kind" @change="kindChanged"><option value="image">Image · FLUX 3</option><option value="video">Video · LTX / H3</option><option value="animation">Registered animation · JSON spec</option><option value="music">Music · ACE-Step</option><option value="sfx">Sound FX · AudioGen</option></select></label></div>
 <p class="muted small">Project: {{projectName||'Shared studio'}}. Input paths must be absolute or ~/ paths inside the selected project or studio outputs. Submitted files are snapshotted.</p>
 <template v-if="form.kind==='animation'"><label>Animation specification (.json)<input v-model="form.spec_path" required placeholder="~/dev/game/production/animation.json"></label><p class="muted small">Uses the existing animation schema, registered sprite processor and technical QC. No automatic publication.</p></template>
 <template v-else><label>Prompt<textarea v-model="form.prompt" required maxlength="12000" rows="4" placeholder="Describe the desired result…"></textarea></label>
 <template v-if="form.kind==='image'"><div class="form-grid"><label>Aspect<select v-model="form.aspect"><option>1:1s</option><option>9:16s</option><option>16:9s</option></select></label><label>Seed<input v-model.number="form.seed" type="number" min="0" max="2147483647" required></label></div><label>Reference image (optional)<input v-model="form.reference" placeholder="~/AIStudio/outputs/reference.png"></label></template>
 <template v-if="form.kind==='video'"><div class="form-grid"><label>Mode<select v-model="form.mode"><option value="t2v">LTX text to video</option><option value="i2v">LTX image to video</option><option value="keyframe">H3 start/end keyframes</option></select></label><label>Seed<input v-model.number="form.seed" type="number" min="0" max="2147483647" required></label></div>
 <template v-if="form.mode==='keyframe'"><div class="form-grid"><label>H3 quality<select v-model="form.h3_quality"><option v-for="q in ['ultra_draft','fast_draft','draft','standard','high','best','fast_hd']" :key="q">{{q}}</option></select></label><label>H3 length<select v-model="form.h3_length"><option v-for="l in ['3s','5s','10s','10s_dense','15s']" :key="l">{{l}}</option></select></label></div><label>Start image<input v-model="form.start_image" required></label><label>End image<input v-model="form.end_image" required></label><p class="muted small">Live engine capability determines valid dimensions and frames.</p></template>
 <template v-else><div class="form-grid"><label>Duration (s)<input v-model.number="form.duration" type="number" min="1" max="15" step=".5" required></label><label>Quality<select v-model="form.quality"><option v-for="q in ['quick','balanced','standard','high']" :key="q">{{q}}</option></select></label><label>Width<input v-model.number="form.width" type="number" min="256" max="768" step="32" required></label><label>Height<input v-model.number="form.height" type="number" min="256" max="768" step="32" required></label></div><label v-if="form.mode==='i2v'">Input image<input v-model="form.image" required></label></template></template>
 <label v-if="form.kind==='music'||form.kind==='sfx'">Duration (seconds)<input v-model.number="form.duration" type="number" :min="form.kind==='music'?5:.5" :max="form.kind==='music'?120:15" step=".5" required></label><p v-if="form.kind==='sfx'" class="notice">AudioGen model weights have non-commercial restrictions; review licensing before release.</p></template>
 <button class="primary" :disabled="busy">Add to queue</button></form></section>
 <section class="panel"><div class="section-head"><h3>Active attempts</h3><small class="muted">Cannot reorder active work</small></div><p v-if="!active.length" class="empty">No active studio attempts.</p><div v-for="j in active" :key="j.id" class="job-row"><div class="job-main"><button class="text-button" @click="inspect(j.id)">{{j.title}}</button><small>{{j.kind==='production'?(j.params.operation||'Production') : j.kind}} · attempt {{j.attempt}} · {{j.project_name||'Shared studio'}}</small><span class="tag">{{label(j.status)}}</span><small>{{j.message}}</small></div><button class="secondary danger" :disabled="busy||j.status==='cancel_requested'" @click="cancel(j)">Cancel</button></div></section>
 <section class="panel"><div class="section-head"><h3>Queue order · {{queue.length}}</h3><small class="muted">Drag or move with arrows</small></div><p v-if="!queue.length" class="empty">No pending tasks. Submit a new generation or review a production candidate.</p><div v-for="(j,i) in queue" :key="j.id" class="job-row queue-row" :class="{dragging:drag===j.id}" draggable="true" @dragstart="drag=j.id" @dragend="drag=null" @dragover.prevent @drop.prevent="drop(j.id)"><span class="drag-handle">⠿ {{i+1}}</span><div class="job-main"><button class="text-button" @click="inspect(j.id)">{{j.title}}</button><small>{{j.kind==='production'?(j.params.operation||'Production') : j.kind}} · attempt {{j.attempt}} · {{j.project_name||'Shared studio'}}</small></div><div class="queue-actions"><button class="secondary" :disabled="busy||i===0" aria-label="Move job up" @click="move(j.id,queue[i-1].id)">↑</button><button class="secondary" :disabled="busy||i===queue.length-1" aria-label="Move job down" @click="move(j.id,queue[i+1].id)">↓</button><button class="secondary danger" :disabled="busy" @click="cancel(j)">Cancel</button></div></div></section>
 <section class="panel"><div class="section-head"><h3>Review & history</h3><select v-model="filter" aria-label="Filter attempts"><option value="all">All terminal attempts</option><option v-for="s in ['review','approved','rejected','failed','cancelled','interrupted','completed','blocked','superseded']" :key="s" :value="s">{{label(s)}}</option></select></div><p v-if="!history.length" class="empty">No completed attempts yet.</p><div v-for="j in history" :key="j.id" class="job-row"><div class="job-main"><button class="text-button" @click="inspect(j.id)">{{j.title}}</button><small>{{j.kind==='production'?(j.params.operation||'Production') : j.kind}} · attempt {{j.attempt}} · {{j.project_name||'Shared studio'}} · {{date(j.updated_at)}}</small><small>{{j.message}}</small></div><div class="job-meta"><span class="tag" :class="{bad:['failed','interrupted','rejected'].includes(j.status)}">{{label(j.status)}}</span><button v-if="canRetry(j)" class="secondary" :disabled="busy" @click="retry(j)">Retry</button><button v-if="j.status==='review'" class="secondary" @click="inspect(j.id)">Review</button></div></div></section>
 <section v-if="selected" class="panel"><div class="section-head"><div><h3>{{selected.title}} · attempt {{selected.attempt}}</h3><small class="muted">{{selected.id}} · {{label(selected.status)}}</small></div><button class="secondary" @click="selectedId=null">Close details</button></div><p class="muted">{{selected.message}}</p><p v-if="selected.qa_status">Technical QC: <strong>{{selected.qa_status}}</strong></p><p v-if="selected.review_notes">Review notes: {{selected.review_notes}}</p>
 <div v-if="playable.length" class="candidate-grid"><article v-for="a in playable" :key="a.path" class="candidate"><img v-if="/\.(png|jpe?g|gif|webp)$/i.test(a.path)" :src="src(a)" loading="lazy" alt="Candidate preview"><video v-else-if="/\.(mp4|webm)$/i.test(a.path)" :src="src(a)" controls preload="metadata"></video><audio v-else :src="src(a)" controls preload="none"></audio><small class="path">{{a.path}}</small></article></div>
 <template v-if="selected.status==='review'"><p class="notice">Approval records the exact generated bundle. It does not certify licensing, replace semantic review, or publish assets.</p><label>Review notes<textarea v-model="notes" rows="3" maxlength="4000" placeholder="Quality, continuity, and any required changes…"></textarea></label><div class="queue-actions"><button class="primary" :disabled="busy" @click="review('approve')">Approve candidate</button><button class="secondary danger" :disabled="busy" @click="review('reject')">Reject candidate</button></div></template>
 <details><summary>Attempt configuration</summary><pre>{{JSON.stringify(selected.params,null,2)}}</pre></details><details><summary>Event history · {{events.length}}</summary><pre>{{events.map(e=>date(e.at)+' '+e.event+' '+e.detail).join('\n')}}</pre></details><details><summary>Execution log</summary><button class="text-button" @click="loadDetail">Refresh log</button><pre>{{log||'No execution log yet.'}}</pre></details>
 </section>
 <ExternalQueues :engine-jobs="engineJobs" :engine-reachable="engineReachable" @open-validation="emit('open-validation')" />
</div>
</template>
