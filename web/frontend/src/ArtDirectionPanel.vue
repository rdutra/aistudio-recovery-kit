<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {libraryRequest,referenceUrl,type Style,type Library} from './characterLibrary'
import ReferenceImageImport from './ReferenceImageImport.vue'
type Direction={id:string;revision:string;digest:string;name:string;description:string;reference:{path:string;sha256:string}|null}
const props=defineProps<{projectId:number|null}>()
type TemplateSettings={template:string;finish:'project'|'clean_edges';digest:string}
const emit=defineEmits<{(e:'template-saved',settings:TemplateSettings):void}>()
const templateText=ref(''),defaultFinish=ref<'project'|'clean_edges'>('project'),templateBusy=ref(false),templateNotice=ref('')
const current=ref<Direction|null>(null),styles=ref<Style[]>([]),choice=ref(''),editing=ref(false)
const name=ref(''),description=ref(''),reference=ref(''),documentPath=ref('docs/art/art_direction.md'),busy=ref(false),error=ref(''),notice=ref('')
let sequence=0
const key=(s:{id:string;revision:string})=>s.id+'@'+s.revision
const selected=computed(()=>styles.value.find(s=>key(s)===choice.value))
async function request(path:string,body?:unknown){
 const r=await fetch('/api/projects/'+props.projectId+'/image-art-direction',body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Unable to save art direction');return d as Direction|null
}
async function templateRequest(body?:unknown):Promise<TemplateSettings>{
 const r=await fetch('/api/projects/'+props.projectId+'/image-prompt-template',body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Unable to save prompt template');return d
}
function acceptTemplate(t:TemplateSettings){templateText.value=t.template;defaultFinish.value=t.finish;emit('template-saved',t)}
async function saveTemplate(){
 if(props.projectId===null||templateBusy.value)return
 templateBusy.value=true;error.value='';templateNotice.value=''
 try{acceptTemplate(await templateRequest({template:templateText.value,finish:defaultFinish.value}));templateNotice.value='Project prompt template saved for new jobs.'}
 catch(e){error.value=String(e)}finally{templateBusy.value=false}
}
async function load(){
 const n=++sequence;templateText.value='';templateNotice.value='';current.value=null;styles.value=[];choice.value='';editing.value=false;error.value='';notice.value=''
 if(props.projectId===null)return
 busy.value=true
 try{const [d,l,t]=await Promise.all([request(''),libraryRequest<Library>(props.projectId),templateRequest()])
 if(n!==sequence)return
 acceptTemplate(t);current.value=d;styles.value=l.styles.filter(s=>s.healthy);choice.value=d?key(d):''
 }catch(e){if(n===sequence)error.value=String(e)}finally{if(n===sequence)busy.value=false}
}
watch(()=>props.projectId,()=>void load(),{immediate:true})
async function apply(clear=false){
 if(props.projectId===null||busy.value||(!clear&&!selected.value))return
 busy.value=true;error.value='';notice.value=''
 try{const s=selected.value;current.value=await request('',{style:clear?null:{id:s!.id,revision:s!.revision,digest:s!.digest}})
 choice.value=current.value?key(current.value):'';notice.value='Image guidance saved for new jobs.'
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
function start(){editing.value=true;name.value='';description.value='';reference.value='';error.value='';notice.value=''}
async function loadDocument(){
 if(props.projectId===null||busy.value)return
 busy.value=true;error.value=''
 try{
  const r=await fetch('/api/projects/'+props.projectId+'/image-art-direction/document?'+new URLSearchParams({path:documentPath.value}))
  const d=await r.json();if(!r.ok)throw Error(d.detail||'Unable to load guidelines')
  description.value=d.text;if(!name.value)name.value='Project art direction'
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
async function create(){
 if(props.projectId===null||busy.value||!name.value.trim()||!description.value.trim())return
 busy.value=true;error.value=''
 try{
  const id='art_'+crypto.randomUUID().replaceAll('-','')
  const result=await libraryRequest<{id:string;revision:string;digest:string}>(props.projectId,'/styles',{
   id,revision:'r001',name:name.value.trim(),description:description.value.trim(),
   authority:'Studio user supplied this image generation guidance.',activate:false,
   ...(reference.value?{reference:{path:reference.value}}:{})})
  await request('',{style:{id:result.id,revision:result.revision,digest:result.digest}})
  editing.value=false;await load();notice.value='Guidance created and applied to new image jobs.'
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
</script>
<template>
<section class="panel">
 <div class="section-head"><div><h3>Project art direction</h3><p class="muted">Shared guidance for new image generation jobs.</p></div>
 <button v-if="projectId!==null" class="secondary" :disabled="busy" @click="start">Add guidelines</button></div>
 <p v-if="projectId===null" class="muted">Select a project to configure its art direction.</p>
 <template v-else>
 <p v-if="error" class="alert" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <p v-if="current" class="notice"><strong>{{current.name}} · {{current.revision}}</strong><br>{{current.description}}</p>
 <p v-else class="muted">No default image guidance selected.</p>
 <div v-if="!editing" class="row">
 <label>Saved style<select v-model="choice"><option value="">Choose a style</option><option v-for="s in styles" :key="key(s)" :value="key(s)">{{s.name}} · {{s.revision}}</option></select></label>
 <button class="primary" :disabled="busy||!selected" @click="apply()">Use for image jobs</button>
 <button v-if="current" class="secondary" :disabled="busy" @click="apply(true)">Clear default</button>
 </div>
 <form v-else @submit.prevent="create">
 <label>Style name<input v-model="name" maxlength="160" required placeholder="Cinematic graphic novel"></label>
 <details><summary>Load guidelines from a project document</summary>
 <label>Markdown path within project<input v-model="documentPath"></label>
 <button type="button" class="secondary" :disabled="busy||!documentPath" @click="loadDocument">Load document</button>
 <p class="muted small">Review and edit the loaded text before saving.</p></details>
 <label>Art style guidelines<textarea v-model="description" rows="7" maxlength="4000" required placeholder="Describe shapes, shading, lighting, palette and what to avoid."></textarea></label>
 <label>Style reference path (optional)<input v-model="reference" placeholder="Project or Studio image path"></label>
 <ReferenceImageImport @selected="reference=$event" />
 <img v-if="reference" :src="referenceUrl(projectId,reference)" class="editor-reference" alt="Style reference">
 <div class="row"><button class="primary" :disabled="busy||!name.trim()||!description.trim()">Save and apply</button><button type="button" class="secondary" @click="editing=false">Cancel</button></div>
 </form>
 <details class="panel" v-if="templateText">
 <summary>Project prompt template</summary>
 <p class="muted">Use {subject} once. The wizard inserts your description and adds the selected style guide automatically.</p>
 <label>Template<textarea v-model="templateText" rows="6" maxlength="4000"></textarea></label>
 <label>Default finish<select v-model="defaultFinish"><option value="project">Project style</option><option value="clean_edges">Smooth flat illustration</option></select></label>
 <button class="secondary" :disabled="templateBusy||templateText.split('{subject}').length!==2" @click="saveTemplate">Save prompt template</button>
 <p v-if="templateNotice" class="notice" role="status">{{templateNotice}}</p>
 </details>
 <p class="muted small">Guidelines are added to image prompts. The optional style image is used when a job has no other reference. Character references retain priority. Existing queued image jobs keep their saved guidance.</p>
 </template>
</section>
</template>
