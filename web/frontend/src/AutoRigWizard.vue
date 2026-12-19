<script setup lang="ts">
import {computed,nextTick,ref,watch} from 'vue'
type Point=[number,number]
type Analysis={size:Point;bbox:number[];landmarks:Record<string,Point>;warnings:string[];method:string;mask_png:string}
const props=defineProps<{jobId?:string;importName?:string;projectId:number;title:string}>()
const emit=defineEmits<{(e:'created',path:string):void;(e:'cancel'):void}>()
const analysis=ref<Analysis|null>(null),points=ref<Record<string,Point>>({}),character=ref('')
const garment=ref<'trousers'|'skirt'>('trousers'),busy=ref(false),error=ref('')
const mode=ref<'joints'|'mask'>('joints'),brush=ref<'keep'|'remove'>('remove'),radius=ref(16)
const canvas=ref<HTMLCanvasElement|null>(null)
const imageUrl=computed(()=>props.importName
 ? '/api/rig-imports/'+encodeURIComponent(props.importName)+'/image?project_id='+props.projectId
 : '/api/queue/'+props.jobId+'/media?path=candidate.png')
const endpoint=computed(()=>props.importName
 ? '/api/rig-imports/'+encodeURIComponent(props.importName)
 : '/api/queue/'+props.jobId)
let drag:{name:string;pointer:number;svg:SVGSVGElement}|null=null
let painting:number|null=null
async function load(){
 busy.value=true;error.value='';analysis.value=null;mode.value='joints'
 try{
  const url=endpoint.value+(props.importName?'/landmarks':'/rig-landmarks')+'?project_id='+props.projectId
  const r=await fetch(url);const d=await r.json();if(!r.ok)throw Error(d.detail||'Unable to analyze reference')
  analysis.value=d;savedMask=d.mask_png;points.value=JSON.parse(JSON.stringify(d.landmarks))
  character.value=props.title.toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'').slice(0,60)||'character'
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
watch(()=>[props.jobId,props.importName,props.projectId],()=>{void load()},{immediate:true})
async function initMask(){
 mode.value='mask';await nextTick()
 const c=canvas.value,a=analysis.value;if(!c||!a)return
 const src=savedMask||a.mask_png
 await new Promise<void>((resolve,reject)=>{
  const im=new Image()
  im.onload=()=>{const ctx=c.getContext('2d');if(ctx){ctx.imageSmoothingEnabled=false;ctx.drawImage(im,0,0)};resolve()}
  im.onerror=()=>reject(Error('Unable to display foreground mask'))
  im.src='data:image/png;base64,'+src
 })
}

function begin(e:PointerEvent,name:string){
 if(e.button!==0)return
 const circle=e.currentTarget as SVGCircleElement,svg=circle.ownerSVGElement
 if(!svg)return
 drag={name,pointer:e.pointerId,svg};circle.setPointerCapture(e.pointerId);e.preventDefault()
}
function move(e:PointerEvent){
 if(!drag||e.pointerId!==drag.pointer||!analysis.value)return
 const m=drag.svg.getScreenCTM();if(!m)return
 const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(m.inverse())
 const [l,t,r,b]=analysis.value.bbox
 points.value[drag.name]=[Math.round(Math.max(l,Math.min(r-1,p.x))*10)/10,Math.round(Math.max(t,Math.min(b-1,p.y))*10)/10]
}
function paint(e:PointerEvent){
 const c=canvas.value;if(!c||painting!==e.pointerId)return
 const rect=c.getBoundingClientRect(),ctx=c.getContext('2d');if(!ctx)return
 const x=(e.clientX-rect.left)*c.width/rect.width,y=(e.clientY-rect.top)*c.height/rect.height
 ctx.fillStyle=brush.value==='keep'?'white':'black'
 ctx.beginPath();ctx.arc(x,y,radius.value*c.width/rect.width,0,Math.PI*2);ctx.fill()
}
function startPaint(e:PointerEvent){if(e.button!==0)return;painting=e.pointerId;(e.currentTarget as HTMLCanvasElement).setPointerCapture(e.pointerId);paint(e)}
function finish(){drag=null;painting=null}
function resetMask(){void editMask()}
async function build(){
 if(!analysis.value)return
 busy.value=true;error.value=''
 try{
  const c=canvas.value
  // Capture the mask even when unchanged so the reviewed segmentation is reproducible.
  const mask=mode.value==='mask'&&c?c.toDataURL('image/png').split(',')[1]:undefined
  if(mask) savedMask=mask
  const url=endpoint.value+(props.importName?'/build':'/build-rig')
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},
   body:JSON.stringify({project_id:props.projectId,character:character.value,garment:garment.value,
    landmarks:points.value,mask_png:savedMask||undefined,...(props.importName?{reviewed:true}:{})})})
  const d=await r.json();if(!r.ok)throw Error(d.detail||'Rig build failed')
  emit('created',d.clip)
 }catch(e){error.value=String(e)}finally{busy.value=false}
}
let savedMask:string|undefined
function backToJoints(){
 const c=canvas.value;if(c)savedMask=c.toDataURL('image/png').split(',')[1]
 mode.value='joints'
}
async function editMask(){try{await initMask()}catch(e){error.value=String(e)}}

function resetAll(){savedMask=undefined;void load()}
</script>
<template>
<section class="panel">
 <div class="section-head"><h3>4 · Build a front-facing rig</h3><button class="secondary" @click="emit('cancel')">Back</button></div>
 <p class="muted">Generate a weighted skeleton and artwork layers from a standing, front-facing character. Check the mask and joint positions before building.</p>
 <p v-if="error" class="alert" role="alert">{{error}}</p>
 <p v-if="busy" class="muted">Preparing rig proposal…</p>
 <template v-if="analysis">
 <div class="split"><div>
 <div class="row"><button class="secondary" :disabled="mode==='joints'" @click="backToJoints">Joint positions</button>
 <button class="secondary" :disabled="mode==='mask'" @click="editMask">Correct mask</button></div>
 <template v-if="mode==='joints'">
 <svg :viewBox="'0 0 '+analysis.size.join(' ')" style="width:100%;max-height:560px;background:#20252b;touch-action:none" @pointermove="move" @pointerup="finish" @pointercancel="finish">
 <image :href="imageUrl" :width="analysis.size[0]" :height="analysis.size[1]"/>
 <g v-for="(p,name) in points" :key="name">
 <circle :cx="p[0]" :cy="p[1]" :r="Math.max(5,analysis.size[0]/100)" fill="#64e6cb" stroke="#14262a" stroke-width="2" style="cursor:grab" @pointerdown="begin($event,name)"/>
 <text :x="p[0]+9" :y="p[1]-8" fill="white" stroke="#172028" stroke-width="3" paint-order="stroke" :font-size="Math.max(12,analysis.size[0]/65)" pointer-events="none">{{name.replaceAll('_',' ')}}</text>
 </g></svg>
 </template>
 <template v-else>
 <p class="muted">White is kept. Black is removed. Paint over the mask to repair missing limbs or background.</p>
 <div class="row"><button class="secondary" @click="brush='keep'" :disabled="brush==='keep'">Keep</button><button class="secondary" @click="brush='remove'" :disabled="brush==='remove'">Remove</button></div>
 <label>Brush size<input type="range" min="2" max="80" v-model.number="radius"></label>
 <img :src="imageUrl" alt="Original for mask comparison" style="width:44%;max-height:400px;object-fit:contain;vertical-align:top">
 <canvas ref="canvas" :width="analysis.size[0]" :height="analysis.size[1]" style="display:inline-block;width:44%;height:auto;vertical-align:top;background:#111;touch-action:none" @pointerdown="startPaint" @pointermove="paint" @pointerup="finish" @pointercancel="finish"/>
 <button class="secondary" @click="savedMask=undefined;resetMask()">Reset automatic mask</button>
 </template>
 </div><div>
 <p class="muted">Mask method · {{analysis.method}}</p>
 <p>Drag the joint markers onto the character. Left and right refer to the screen.</p>
 <label>Character ID<input v-model="character" maxlength="60" pattern="[A-Za-z0-9_-]+"></label>
 <label>Lower garment<select v-model="garment"><option value="trousers">Trousers</option><option value="skirt">Skirt</option></select></label>
 <button class="primary" :disabled="busy||mode==='mask'||!/^[A-Za-z0-9_-]{1,60}$/.test(character)" @click="build">Create editable weighted rig</button>
 <button class="secondary" :disabled="busy" @click="resetAll">Reset proposal</button>
 <ul><li v-for="w in analysis.warnings" :key="w">{{w}}</li></ul>
 <p class="notice">The draft includes a subtle idle. Inspect the layers and motion before rendering. Large rotations may expose hidden areas that need artwork.</p>
 </div></div>
 </template>
</section>
</template>
