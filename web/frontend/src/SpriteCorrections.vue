<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import CharacterMotionPlayer from './CharacterMotionPlayer.vue'
type Transform={scale:number;dx:number;dy:number}
type Entry={path:string;frames:number;start:Transform;end?:Transform;start_group?:string;end_group?:string}
type Profile={name:string;cell:number[];anchor:number[];entries:Entry[]}
type Catalog={path:string;name:string;entries:number}
type Report={entries:{path:string;height_range:number[];width_range:number[]}[]}
const props=defineProps<{projectId:number|null}>()
const catalogs=ref<Catalog[]>([]), selected=ref(''), profile=ref<Profile|null>(null)
const digest=ref(''), current=ref(0), runId=ref(''), report=ref<Report|null>(null)
const busy=ref(false), error=ref(''), output=ref('')
const entry=computed(()=>profile.value?.entries[current.value])
let sequence=0
async function request<T>(route:string,body?:unknown):Promise<T>{
 const r=await fetch('/api/projects/'+props.projectId+'/sprite-corrections/'+route,
  body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 const d=await r.json()
 if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail))
 return d as T
}
function clear(){runId.value='';report.value=null;output.value=''}
function sync(which:'start'|'end'){
 const e=entry.value,p=profile.value
 if(!e||!p||!e[which])return
 const group=which==='start'?e.start_group:e.end_group
 if(!group)return
 const value={...e[which]!}
 for(const item of p.entries){
  if(item.start_group===group)item.start={...value}
  if(item.end_group===group)item.end={...value}
 }
}
async function init(){
 const n=++sequence;catalogs.value=[];selected.value='';profile.value=null;clear();error.value=''
 if(props.projectId===null)return
 try{const list=await request<Catalog[]>('catalogs');if(n!==sequence)return;catalogs.value=list
  if(list.length){selected.value=list[0].path;await load()}
 }catch(e){if(n===sequence)error.value=String(e)}
}
async function load(){
 const n=++sequence;profile.value=null;clear();error.value='';current.value=0
 if(!selected.value)return
 try{const d=await request<{profile:Profile;sha256:string}>('profile?'+new URLSearchParams({path:selected.value}))
  if(n!==sequence)return;profile.value=d.profile;digest.value=d.sha256
 }catch(e){if(n===sequence)error.value=String(e)}
}
watch(()=>props.projectId,()=>{void init()},{immediate:true})
watch(profile,()=>clear(),{deep:true})
async function preview(){
 if(!profile.value)return
 busy.value=true;error.value='';clear()
 try{const overrides=Object.fromEntries(profile.value.entries.map(e=>[e.path,{start:e.start,...(e.end?{end:e.end}:{})}]))
  const d=await request<{id:string;report:Report}>('preview',{path:selected.value,digest:digest.value,overrides})
  runId.value=d.id;report.value=d.report
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
async function save(){
 if(!runId.value)return
 busy.value=true;error.value=''
 try{output.value=(await request<{output:string}>('save',{id:runId.value})).output}
 catch(e){error.value=String(e)}finally{busy.value=false}
}
const previewUrl=computed(()=>'/api/projects/'+props.projectId+'/sprite-corrections/contact-sheet?id='+runId.value)
</script>
<template>
 <section class="panel sprite-corrections">
  <div class="section-head"><div><h3>Sprite consistency</h3><p>Normalize registered sheets with a fixed palette and uniform scale.</p></div>
   <button class="secondary" :disabled="busy" @click="init">Refresh</button></div>
  <p v-if="error" role="alert" class="alert">{{error}}</p>
  <p v-if="!catalogs.length" class="muted">No character correction profiles found for this project.</p>
  <fieldset v-else class="editor-fields" :disabled="busy">
   <label>Character profile<select v-model="selected" @change="load"><option v-for="c in catalogs" :key="c.path" :value="c.path">{{c.name}} · {{c.entries}} sheets</option></select></label>
   <template v-if="profile">
    <p>Cell {{profile.cell.join(' × ')}} · Anchor {{profile.anchor.join(', ')}} · Fixed palette</p>
    <label>Sheet<select v-model.number="current"><option v-for="(e,i) in profile.entries" :key="e.path" :value="i">{{e.path}} · {{e.frames}} frames</option></select></label>
    <div v-if="entry" class="form-grid">
     <label>Start scale<input v-model.number="entry.start.scale" @change="sync('start')" type="number" min=".5" max="2" step=".001"></label>
     <label>Start X offset<input v-model.number="entry.start.dx" @change="sync('start')" type="number" step=".1"></label>
     <label>Start Y offset<input v-model.number="entry.start.dy" @change="sync('start')" type="number" step=".1"></label>
     <template v-if="entry.end">
      <label>End scale<input v-model.number="entry.end.scale" @change="sync('end')" type="number" min=".5" max="2" step=".001"></label>
      <label>End X offset<input v-model.number="entry.end.dx" @change="sync('end')" type="number" step=".1"></label>
      <label>End Y offset<input v-model.number="entry.end.dy" @change="sync('end')" type="number" step=".1"></label>
     </template>
    </div>
    <p class="muted">Scale is uniform around the anchor. Linked sheets share adjustments. Transition endpoints interpolate smoothly. Changes affect the previewed copies.</p>
    <button class="primary" @click="preview">{{busy?'Processing…':'Preview all sheets'}}</button>
   </template>
  </fieldset>
  <template v-if="report&&runId">
   <h4>Correction preview</h4>
   <img :src="previewUrl" alt="Representative corrected frames" style="width:100%;height:auto">
   <details><summary>Dimensions by sheet</summary><p v-for="e in report.entries" :key="e.path">{{e.path}} · height {{e.height_range.join('–')}} · width {{e.width_range.join('–')}}</p></details>
   <button v-if="!output" class="primary" :disabled="busy" @click="save">Save corrected copies</button>
   <p v-else class="notice">Saved to {{output}}</p>
  </template>
 </section>
 <CharacterMotionPlayer v-if="projectId!==null&&selected" :project-id="projectId" :path="selected" />
</template>
