<script setup lang="ts">
import {ref,watch,onBeforeUnmount,nextTick,computed} from 'vue'
type Motion={frames:number;fps:number;loop:boolean;reverse:boolean}
type Catalog={cell:number[];columns:number;motions:Record<string,Motion>}
const props=defineProps<{projectId:number;path:string}>()
const data=ref<Catalog|null>(null), selected=ref(''), frame=ref(0), playing=ref(false), loop=ref(false)
const canvas=ref<HTMLCanvasElement|null>(null), referenceCanvas=ref<HTMLCanvasElement|null>(null), error=ref('')
const reference=ref(''), guides=ref(true)
let image:HTMLImageElement|null=null, refImage:HTMLImageElement|null=null, timer:ReturnType<typeof setInterval>|undefined, sequence=0, imageSequence=0, refSequence=0
const motion=computed(()=>data.value?.motions[selected.value])
const references=computed(()=>Object.keys(data.value?.motions||{}).filter(k=>k.startsWith('still_')||k==='restaurant_idle'||k==='seated_back'))
function stop(){playing.value=false;if(timer!==undefined)clearInterval(timer);timer=undefined}
function guide(ctx:CanvasRenderingContext2D,w:number){
 if(!guides.value)return
 ctx.strokeStyle='rgba(100,190,235,.75)';ctx.lineWidth=2;ctx.setLineDash([8,8])
 for(const y of [171,324,521]){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke()}
 ctx.setLineDash([])
}
function draw(){
 const d=data.value,m=motion.value,c=canvas.value
 if(!d||!m||!c||!image||!image.complete||!image.naturalWidth)return
 const [w,h]=d.cell, i=m.reverse?m.frames-1-frame.value:frame.value
 c.width=w;c.height=h
 const ctx=c.getContext('2d');if(!ctx)return
 ctx.imageSmoothingEnabled=false
 ctx.drawImage(image,(i%d.columns)*w,Math.floor(i/d.columns)*h,w,h,0,0,w,h)
 guide(ctx,w)
}
function drawReference(){
 const d=data.value,c=referenceCanvas.value,m=d?.motions[reference.value]
 if(!d||!c||!m||!refImage||!refImage.complete||!refImage.naturalWidth)return
 const [w,h]=d.cell,i=m.reverse?m.frames-1:0
 c.width=w;c.height=h
 const ctx=c.getContext('2d');if(!ctx)return
 ctx.imageSmoothingEnabled=false
 ctx.drawImage(refImage,(i%d.columns)*w,Math.floor(i/d.columns)*h,w,h,0,0,w,h)
 guide(ctx,w)
}
async function load(){
 const n=++sequence;stop();data.value=null;selected.value='';reference.value='';frame.value=0;image=null;refImage=null;refSequence++;error.value=''
 try{const q=new URLSearchParams({path:props.path})
  const r=await fetch('/api/projects/'+props.projectId+'/sprite-corrections/motions?'+q)
  const d=await r.json();if(!r.ok)throw new Error(d.detail||'Could not load motions')
  if(n!==sequence)return
  data.value=d;selected.value=Object.keys(d.motions)[0]||''
 }catch(e){if(n===sequence)error.value=String(e)}
}
watch(()=>[props.projectId,props.path],()=>{void load()},{immediate:true})
watch(selected,()=>{
 stop();frame.value=0;image=null;const n=++imageSequence
 if(!selected.value||!motion.value)return
 loop.value=motion.value.loop
 const name=selected.value
 const direction=['front','right','left','back'].find(d=>name.includes(d))
 const preferred=name.startsWith('restaurant_')?'restaurant_idle':
  name==='sit_back'||name==='seated_back'?'still_back':direction?'still_'+direction:''
 reference.value=references.value.includes(preferred)?preferred:references.value[0]||''
 const im=new Image()
 im.onload=async()=>{if(n!==imageSequence)return;image=im;await nextTick();draw()}
 im.onerror=()=>{if(n===imageSequence)error.value='Could not load the registered sheet.'}
 im.src='/api/projects/'+props.projectId+'/sprite-corrections/motion-media?'+new URLSearchParams({path:props.path,key:selected.value})
})
watch(frame,draw)
watch(reference,()=>{
 refImage=null;const n=++refSequence
 if(!reference.value)return
 const im=new Image()
 im.onload=async()=>{if(n!==refSequence)return;refImage=im;await nextTick();drawReference()}
 im.onerror=()=>{if(n===refSequence)error.value='Could not load the reference sheet.'}
 im.src='/api/projects/'+props.projectId+'/sprite-corrections/motion-media?'+new URLSearchParams({path:props.path,key:reference.value})
})
watch(guides,()=>{draw();drawReference()})
function play(){
 if(playing.value){stop();return}
 const m=motion.value;if(!m||m.frames<2)return
 if(frame.value>=m.frames-1)frame.value=0
 playing.value=true
 timer=setInterval(()=>{
  if(frame.value>=m.frames-1){if(loop.value)frame.value=0;else stop()}
  else frame.value++
 },1000/m.fps)
}
function step(n:number){stop();const m=motion.value;if(m)frame.value=Math.max(0,Math.min(m.frames-1,frame.value+n))}
onBeforeUnmount(()=>{stop();sequence++;imageSequence++;refSequence++})
</script>
<template>
 <section v-if="data||error" class="panel">
  <h3>Game motion library</h3>
  <p class="muted">Preview the exact registered game sheets and their playback order.</p>
  <p v-if="error" class="alert" role="alert">{{error}}</p>
  <template v-if="data&&motion">
   <label>Motion<select v-model="selected"><option v-for="(_,name) in data.motions" :key="name" :value="name">{{name}}</option></select></label>
   <label>Comparison reference<select v-model="reference"><option v-for="name in references" :key="name" :value="name">{{name}}</option></select></label>
   <label><input type="checkbox" v-model="guides"> Show height and anchor guides</label>
   <div style="display:flex;justify-content:center;gap:16px;padding:12px;background:#30343b">
    <div style="text-align:center;flex:0 1 192px"><small>Motion</small><canvas ref="canvas" :width="data.cell[0]" :height="data.cell[1]" style="width:100%;height:auto;image-rendering:pixelated"></canvas></div>
    <div v-if="reference" style="text-align:center;flex:0 1 192px"><small>Reference</small><canvas ref="referenceCanvas" :width="data.cell[0]" :height="data.cell[1]" style="width:100%;height:auto;image-rendering:pixelated"></canvas></div>
   </div>
   <div class="queue-actions">
    <button class="secondary" :disabled="motion.frames<2" @click="play">{{playing?'Pause':'Play'}}</button>
    <button class="secondary" @click="step(-1)">Previous</button>
    <button class="secondary" @click="step(1)">Next</button>
    <label><input type="checkbox" v-model="loop"> Loop</label>
   </div>
   <input type="range" min="0" :max="motion.frames-1" v-model.number="frame" @input="stop">
   <small>{{frame+1}} / {{motion.frames}} · {{motion.fps}} fps</small>
  </template>
 </section>
</template>
