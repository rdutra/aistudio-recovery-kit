<script setup lang="ts">
import {computed,ref,watch} from 'vue'
type FileChange={path:string;operation:string;before:string|null;after:string;bytes:number}
type Plan={files:FileChange[];details:{mode:string;resource:string;binding:string;already_published?:boolean};plan_digest:string}
type Result={status:string;details:Plan['details'];receipt?:string;files:FileChange[]}
const props=defineProps<{projectId:number|null;engine:string;source:string;item:string;digest:string|null;eligible:boolean}>()
const plan=ref<Plan|null>(null),result=ref<Result|null>(null),busy=ref(false),error=ref('')
let sequence=0
const reason=computed(()=>props.projectId===null?'Select a registered project.':props.engine!=='godot'?'Publishing is currently available only for Godot projects.':!props.eligible||!props.digest?'A complete, approved revision is required.':'Preview the export and any explicitly mapped gameplay changes before publishing.')
const enabled=computed(()=>props.projectId!==null&&props.engine==='godot'&&props.eligible&&!!props.digest)
watch(()=>[props.projectId,props.engine,props.source,props.item,props.digest,props.eligible],()=>{sequence++;plan.value=null;result.value=null;error.value='';busy.value=false})
async function request<T>(op:string,body:Record<string,unknown>):Promise<T>{
 const r=await fetch('/api/projects/'+props.projectId+'/publishing/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 if(!r.ok){const d=await r.json().catch(()=>({}));throw Error(typeof d.detail==='string'?d.detail:'Publication request failed ('+r.status+')')}
 return r.json()
}
function payload(){return {source:props.source,item:props.item,digest:props.digest}}
async function preview(){
 if(!enabled.value||busy.value)return
 const seq=++sequence;busy.value=true;error.value='';plan.value=null;result.value=null
 try{const p=await request<Plan>('preview',payload());if(seq===sequence)plan.value=p}catch(e){if(seq===sequence)error.value=String(e)}finally{if(seq===sequence)busy.value=false}
}
async function apply(){
 const p=plan.value
 if(!enabled.value||!p||busy.value||!p.files.length)return
 if(!confirm('Publish this exact approved revision to the selected Godot project? '+p.files.length+' files will be written. Replaced files will be backed up.'))return
 const seq=++sequence;busy.value=true;error.value=''
 try{const r=await request<Result>('apply',{...payload(),plan_digest:p.plan_digest});if(seq===sequence){result.value=r;plan.value=null}}catch(e){if(seq===sequence){error.value=String(e);plan.value=null}}finally{if(seq===sequence)busy.value=false}
}
</script>
<template>
<section class="publish-panel">
 <div class="section-head"><div><h3>Publish to Godot</h3><p class="muted small">{{reason}}</p></div><button class="secondary" :disabled="!enabled||busy" @click="preview">{{busy?'Checking…':'Preview publication'}}</button></div>
 <p v-if="error" class="alert" role="alert">{{error}}</p>
 <template v-if="plan">
  <p class="notice">{{plan.details.binding}}</p><p class="path">{{plan.details.resource}}</p>
  <p v-if="!plan.files.length">This exact revision is already published.</p>
  <template v-else><div class="publish-files"><div v-for="f in plan.files" :key="f.path" class="engine-row"><small class="path">{{f.path}}</small><span class="tag">{{f.operation}}</span></div></div>
  <p class="muted small">{{plan.files.length}} files · Backups and publication receipt retained. Review the files before confirming; runtime playtesting is separate.</p>
  <div class="queue-actions"><button class="primary" :disabled="!enabled||busy" @click="apply">Publish to project</button><button class="secondary" :disabled="busy" @click="plan=null">Cancel</button></div></template>
 </template>
 <div v-if="result" class="notice" role="status"><strong>{{result.status==='published'?'Published to Godot':'Already published'}}</strong><p>{{result.details.binding}}. Reconcile Animation coverage and verify in game.</p><small v-if="result.receipt" class="path">{{result.receipt}}</small></div>
</section>
</template>
