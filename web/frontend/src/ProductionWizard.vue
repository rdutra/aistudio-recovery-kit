<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import ReferenceImageImport from './ReferenceImageImport.vue'
import AutoRigWizard from './AutoRigWizard.vue'
import ArtDirectionPanel from './ArtDirectionPanel.vue'
type Job={kind:string;id:string;title:string;status:string;attempt:number;lineage:string;project_id:number|null;params:{prompt:string;seed:number;aspect:string;preset?:string;render_finish?:'project'|'clean_edges';art_direction?:{name:string}};artifact_digest:string|null;review_notes:string|null;artifacts:{path:string}[]|null}
type Source={path:string;title:string;sha256:string}
const props=defineProps<{projectId:number|null;projectName:string|null;initialJobId?:string}>()
const emit=defineEmits<{(e:'video',source:Source):void;(e:'rig',source:Source):void;(e:'queue'):void;(e:'rig-correction',id:string):void;(e:'animation-correction',id:string):void;(e:'auto-rig',path:string):void}>()
const jobs=ref<Job[]>([]),selectedId=ref(''),busy=ref(false),error=ref(''),notice=ref(''),notes=ref(''),prompt=ref(''),seed=ref(42),preset=ref<'flux3_base_q4'|'flux3_distilled_q4'>('flux3_base_q4'),aspect=ref('9:16s'),title=ref(''),reference=ref(''),creating=ref(false),route=ref<'video'|'rig'>('video')
const finish=ref<'project'|'clean_edges'>('project'),projectFinish=ref<'project'|'clean_edges'>('project')
function updateProjectFinish(t:{finish:'project'|'clean_edges'}){projectFinish.value=t.finish;if(!creating.value&&!selectedId.value)finish.value=t.finish}
const buildingRig=ref(false),importingRig=ref(false),importPath=ref(''),importReviewed=ref(false)
const filter=ref<'attention'|'approved'|'all'>('attention')
const selected=computed(()=>jobs.value.find(j=>j.id===selectedId.value))
const latest=computed(()=>jobs.value.filter(j=>!jobs.value.some(n=>n.lineage===j.lineage&&n.attempt>j.attempt)))
const visible=computed(()=>latest.value.filter(j=>filter.value==='all'||(filter.value==='approved'?j.status==='approved':['rejected','review','queued','running','failed','interrupted'].includes(j.status))))
const preview=(j:Job)=>'/api/queue/'+j.id+'/media?'+new URLSearchParams({path:j.artifacts?.find(a=>/\.(png|mp4|webm)$/i.test(a.path))?.path||'candidate.png'})
async function request<T>(path:string,body?:unknown):Promise<T>{
 const r=await fetch('/api/queue'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Request failed');return d
}
async function refresh(){try{jobs.value=await request<Job[]>('/wizard-images'+(props.projectId===null?'':'?project_id='+props.projectId));if(props.initialJobId&&!selectedId.value){const j=jobs.value.find(x=>x.id===props.initialJobId);if(j)choose(j)}}catch(e){error.value=String(e)}}
function freshSeed(){const values=new Uint32Array(1);crypto.getRandomValues(values);let next=values[0]&0x7fffffff;if(next===seed.value)next=(next+1)&0x7fffffff;seed.value=next}
function cleanImagePrompt(j:Job){let text=(j.params.prompt||'').split('\nCorrection requested:')[0].trim();if(j.params.art_direction)text=text.replace(/2D graphic novel (?:game )?character art/gi,'character art');return text}
function choose(j:Job){selectedId.value=j.id;prompt.value=j.status==='rejected'&&j.kind==='image'?cleanImagePrompt(j):(j.params.prompt||'');seed.value=j.params.seed??42;finish.value=j.params.render_finish||projectFinish.value;preset.value=j.params.preset==='flux3_base_q4'||j.params.preset==='flux3_distilled_q4'?j.params.preset:(j.params.art_direction?'flux3_base_q4':'flux3_distilled_q4');if(j.status==='rejected'&&j.kind==='image')freshSeed();aspect.value=j.params.aspect||'9:16s';notes.value='';creating.value=false;buildingRig.value=false;importingRig.value=false;error.value='';notice.value=''}
async function run(action:()=>Promise<void>){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{await action()}catch(e){error.value=String(e)}finally{busy.value=false}}
async function submitNew(){await run(async()=>{const j=await request<Job>('/submit',{title:title.value,kind:'image',project_id:props.projectId,params:{prompt:prompt.value,seed:seed.value,aspect:aspect.value,reference:reference.value||null,preset:preset.value,render_finish:finish.value}});await refresh();choose(j);notice.value='Image queued. Review it when rendering finishes.'})}
async function correct(){const j=selected.value;if(!j)return;await run(async()=>{const n=await request<Job>('/'+j.id+'/media-correction',{prompt:prompt.value,seed:seed.value,...(j.kind==='image'?{preset:preset.value,render_finish:finish.value}:{})});await refresh();choose(n);notice.value='Corrected revision queued. The original review remains in history.'})}
async function review(decision:'approve'|'reject'){const j=selected.value;if(!j?.artifact_digest)return;if(decision==='reject'&&!notes.value.trim()){error.value='Describe what needs correcting.';return}await run(async()=>{await request('/'+j.id+'/review',{decision,artifact_digest:j.artifact_digest,notes:notes.value});await refresh();notice.value=decision==='approve'?'Reference approved. Choose a motion route.':'Rejection saved. Edit the prompt and queue a correction.'})}
async function handoff(){const j=selected.value;if(!j||props.projectId===null)return;if(route.value==='rig'){importingRig.value=false;buildingRig.value=true;return}await run(async()=>{const source=await request<Source>('/'+j.id+'/approved-image');emit('video',source)})}
function startNew(){selectedId.value='';creating.value=true;title.value='';prompt.value='';reference.value='';seed.value=42;finish.value=projectFinish.value;preset.value='flux3_base_q4';aspect.value='9:16s';error.value='';notice.value=''}
watch(()=>props.projectId,()=>{projectFinish.value='project';finish.value='project';selectedId.value='';creating.value=false;importingRig.value=false;buildingRig.value=false;importPath.value='';importReviewed.value=false;void refresh()})
let timer:ReturnType<typeof setInterval>|undefined
onMounted(()=>{void refresh();timer=setInterval(()=>{void refresh()},5000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="content">
 <section class="hero"><div><span class="eyebrow">CHARACTER PRODUCTION</span><h2>Production wizard</h2><p>Generate a reference, review corrections, then choose video or rigged motion.</p></div><button class="secondary" @click="emit('queue')">Studio queue</button></section>
 <p v-if="error" class="alert" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <ArtDirectionPanel :project-id="projectId" @template-saved="updateProjectFinish" />
 <section v-if="projectId!==null" class="panel">
 <div class="section-head"><h3>Rig existing FLUX artwork</h3><button class="secondary" @click="importingRig=!importingRig;buildingRig=false">{{importingRig?'Close':'Import image'}}</button></div>
 <template v-if="importingRig">
 <p class="muted">Choose a flat PNG, JPEG or WebP character image. Review it before generating a rig.</p>
 <ReferenceImageImport @selected="importPath=$event;importReviewed=false;buildingRig=false" />
 <template v-if="importPath">
 <img :src="'/api/rig-imports/'+importPath.split('/').pop()+'/image?project_id='+projectId" class="editor-reference" alt="Imported character">
 <label class="rig-inline"><input type="checkbox" v-model="importReviewed"> I have reviewed this reference for rigging</label>
 <button class="primary" :disabled="!importReviewed" @click="buildingRig=true">Prepare automatic rig</button>
 </template>
 </template>
 </section>
 <AutoRigWizard v-if="importingRig&&buildingRig&&importPath&&projectId!==null" :key="importPath" :import-name="importPath.split('/').pop()!" :project-id="projectId" title="flux_character" @cancel="buildingRig=false" @created="emit('auto-rig',$event)" />
 <section class="panel"><div class="section-head"><h3>1 · Production and correction queue</h3><div class="row"><button class="secondary" @click="refresh">Refresh</button><button class="primary" @click="startNew">New reference</button></div></div>
 <p class="muted">{{projectName||'Shared studio'}} · Rejected images can be revised here. Shared references can be used in the selected project.</p>
 <label>Show<select v-model="filter"><option value="attention">Needs attention</option><option value="approved">Approved</option><option value="all">All current attempts</option></select></label>
 <p class="notice">Correction queue · {{latest.filter(j=>j.status==='rejected').length}} awaiting revision</p><p v-if="!latest.length" class="muted">No image attempts in this scope.</p>
 <div v-for="j in visible" :key="j.id" class="job-row"><button class="text-button" @click="choose(j)">{{j.title}}</button><span class="tag">{{j.kind}} · {{j.status}} · r{{j.attempt}}</span></div></section>
 <section v-if="creating||selected" class="panel">
 <h3>2 · {{creating?'Generate reference':selected?.status==='rejected'?'Correct reference':'Review reference'}}</h3>
 <video v-if="selected?.kind==='video'&&['review','approved','rejected'].includes(selected.status)" :src="preview(selected)" controls class="editor-reference"></video>
 <img v-else-if="selected&&['review','approved','rejected'].includes(selected.status)&&selected.kind==='image'" :src="preview(selected)" class="editor-reference" alt="Generated character reference">
 <template v-if="creating"><label>Title<input v-model="title" maxlength="160"></label><label>Style reference (optional)<input v-model="reference" placeholder="Project or Studio image path"></label><ReferenceImageImport @selected="reference=$event" /></template>
 <template v-if="creating||(selected?.status==='rejected'&&['image','video'].includes(selected.kind))">
 <p v-if="selected?.review_notes" class="notice">Previous review: {{selected.review_notes}}</p>
 <p v-if="selected?.status==='rejected'&&selected.kind==='image'" class="muted">Previous correction text is cleared and the project art direction is added automatically. Review the description before queuing.</p>
 <label>Generation prompt<textarea v-model="prompt" rows="7" maxlength="12000"></textarea></label>
 <label v-if="creating||selected?.kind==='image'">Rendering finish<select v-model="finish"><option value="project">Project style</option><option value="clean_edges">Smooth flat illustration</option></select></label>
 <p v-if="creating||selected?.kind==='image'" class="muted">The project template and style guide are applied automatically. Smooth flat illustration adapts pixel edges for a smoother result.</p>
 <label v-if="creating||selected?.kind==='image'">Flex3 model<select v-model="preset"><option value="flux3_base_q4">Base Q4 · style guidance · 50 steps</option><option value="flux3_distilled_q4">Distilled Q4 · faster · 16 steps</option></select></label>
 <div class="form-grid"><div><label>Seed<input v-model.number="seed" type="number" min="0" max="2147483647"></label><button v-if="creating||selected?.kind==='image'" type="button" class="secondary" @click="freshSeed">New seed</button></div><label v-if="creating||selected?.kind==='image'">Aspect<select v-model="aspect" :disabled="!creating"><option>9:16s</option><option>1:1s</option><option>16:9s</option></select></label></div>
 <button v-if="creating" class="primary" :disabled="busy||!title.trim()||!prompt.trim()" @click="submitNew">Queue reference</button>
 <button v-else class="primary" :disabled="busy||!prompt.trim()" @click="correct">Queue corrected revision</button>
 </template>
 <div v-if="selected?.status==='rejected'&&['rig','animation'].includes(selected.kind)" class="notice">
 <p>{{selected.review_notes||'Review feedback is available in the job history.'}}</p>
 <button class="primary" @click="selected.kind==='rig'?emit('rig-correction',selected.id):emit('animation-correction',selected.id)">Open {{selected.kind==='rig'?'rig':'video'}} correction workspace</button>
 </div>
 <button v-if="selected?.status==='review'&&['rig','animation'].includes(selected.kind)" class="secondary" @click="emit('queue')">Review rendered motion in Jobs</button>
 <template v-if="selected?.status==='review'&&['image','video'].includes(selected.kind)"><label>Review feedback<textarea v-model="notes" rows="3" maxlength="4000"></textarea></label><div class="queue-actions"><button class="primary" :disabled="busy" @click="review('approve')">Approve reference</button><button class="secondary danger" :disabled="busy" @click="review('reject')">Reject for correction</button></div></template>
 <p v-if="selected&&['queued','running','failed','interrupted'].includes(selected.status)" class="muted">Status · {{selected.status}}. Refresh to check progress. Inspect the Studio queue for execution details.</p>
 </section>
 <AutoRigWizard v-if="!importingRig&&buildingRig&&selected&&projectId!==null" :key="selected.id" :job-id="selected.id" :project-id="projectId" :title="selected.title" @cancel="buildingRig=false" @created="emit('auto-rig',$event)" />
 <section v-else-if="selected?.status==='approved'&&selected.kind==='image'" class="panel"><h3>3 · Choose motion route</h3>
 <label>Authoring method<select v-model="route"><option value="video">Video generation · LTX / H3</option><option value="rig">Rigged animation · weighted mesh</option></select></label>
 <p class="muted">{{route==='video'?'Open video authoring with this approved image as the starting pose. Set the motion and palette, validate, then queue.':'Propose layers and continuous weighted meshes from this front-facing image. Adjust the joints before creating an editable idle draft.'}}</p>
 <p v-if="projectId===null" class="notice">Select a project in the header before authoring motion.</p>
 <button class="primary" :disabled="busy||projectId===null" @click="handoff">{{route==='video'?'Continue to video authoring':'Prepare automatic rig'}}</button>
 </section>
</div>
</template>
