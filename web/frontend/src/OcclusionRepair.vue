<script setup lang="ts">
import {ref, onMounted, onUnmounted} from 'vue'
const props=defineProps<{source:string;digest:string;projectId:number|null;part:string;url:string}>()
const emit=defineEmits<{(e:'saved',path:string):void;(e:'close'):void}>()
const canvas=ref<HTMLCanvasElement|null>(null), busy=ref(false),error=ref(''),notice=ref(''),color=ref('#555555'),tool=ref<'brush'|'erase'|'sample'>('sample'),size=ref(3),zoom=ref(3),added=ref(0),stress=ref<{poses:{bone:string;angle:number;enclosed_transparent_pixels:number;geometry_issues:string[]}[];preview:string|null}|null>(null)
let original:ImageData|undefined,undo:ImageData[]=[];let active=false,last:[number,number]|null=null
function context(){return canvas.value?.getContext('2d',{willReadFrequently:true})}
function loadImage(src:string){return new Promise<void>((resolve,reject)=>{const im=new Image();im.onload=()=>{const c=canvas.value,ctx=context();if(!c||!ctx){reject(Error('Canvas unavailable'));return}c.width=im.width;c.height=im.height;ctx.clearRect(0,0,c.width,c.height);ctx.imageSmoothingEnabled=false;ctx.drawImage(im,0,0);resolve()};im.onerror=()=>reject(Error('Could not load layer'));im.src=src})}
function saveUndo(){const c=canvas.value,ctx=context();if(c&&ctx){undo.push(ctx.getImageData(0,0,c.width,c.height));if(undo.length>24)undo.shift()}}
function back(){const x=undo.pop();if(x)context()?.putImageData(x,0,0)}
function reset(){if(original){saveUndo();context()?.putImageData(original,0,0);added.value=0}}
async function request(operation:string,png?:string){const r=await fetch('/api/rig-editor/occlusion',{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify({source:props.source,source_digest:props.digest,project_id:props.projectId,part:props.part,operation,png})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Repair request failed');return d}
async function act(operation:'suggest'|'stress'|'save'){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{if(operation==='suggest'){const d=await request(operation);saveUndo();await loadImage('data:image/png;base64,'+d.image);added.value=d.added;notice.value=d.added+' hidden pixels proposed. Inspect and touch up before saving.'}else if(operation==='stress'){stress.value=await request(operation);notice.value='Stress test of saved artwork. Save a repair to test the edited layer.'}else{const png=canvas.value?.toDataURL('image/png').split(',')[1];if(!png)throw Error('Layer unavailable');const d=await request(operation,png);stress.value=d.report.stress;notice.value='Saved '+d.report.changed_pixels+' changed pixels in '+d.revision;emit('saved',d.path)}}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}}
function xy(e:PointerEvent):[number,number]{const c=canvas.value!,r=c.getBoundingClientRect();return [Math.floor((e.clientX-r.left)*c.width/r.width),Math.floor((e.clientY-r.top)*c.height/r.height)]}
function paint(p:[number,number]){const ctx=context();if(!ctx)return;const [x,y]=p;const a=Math.floor(size.value/2);if(tool.value==='erase')ctx.clearRect(x-a,y-a,size.value,size.value);else{ctx.fillStyle=color.value;ctx.fillRect(x-a,y-a,size.value,size.value)}}
function start(e:PointerEvent){if(busy.value||e.button!==0)return;const ctx=context();if(!ctx)return;const p=xy(e);if(tool.value==='sample'){const d=ctx.getImageData(p[0],p[1],1,1).data;if(d[3]){color.value='#'+Array.from(d.slice(0,3)).map(n=>n.toString(16).padStart(2,'0')).join('');tool.value='brush'}return}saveUndo();active=true;last=p;canvas.value?.setPointerCapture(e.pointerId);paint(p)}
function move(e:PointerEvent){if(!active||!last)return;const p=xy(e),n=Math.max(Math.abs(p[0]-last[0]),Math.abs(p[1]-last[1]),1);for(let i=1;i<=n;i++)paint([Math.round(last[0]+(p[0]-last[0])*i/n),Math.round(last[1]+(p[1]-last[1])*i/n)]);last=p}
function end(){active=false;last=null}
onMounted(async()=>{try{await loadImage(props.url);const c=canvas.value,ctx=context();if(c&&ctx)original=ctx.getImageData(0,0,c.width,c.height)}catch(e){error.value=String(e)}})
onUnmounted(end)
</script>
<template>
<section class="panel repair">
 <div class="section-head"><div><h3>Occlusion repair · {{part}}</h3><p class="muted">Rebuild artwork hidden by the arm. This isolates the actual texture, not the animated pose.</p></div><button class="secondary" :disabled="busy" @click="emit('close')">Close</button></div>
 <p v-if="error" class="alert">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p>
 <div class="row"><button class="primary" :disabled="busy" @click="act('suggest')">Suggest hidden pixels</button><button class="secondary" :disabled="busy" @click="act('stress')">Stress test saved rig</button><button class="secondary" :disabled="busy" @click="back">Undo</button><button class="secondary" :disabled="busy" @click="reset">Restore original</button></div>
 <p class="muted small">Suggestion is a conservative palette-matched reconstruction, not generative artwork. It replaces this session's edits (Undo restores them). Sample an existing color before painting; missing outlines may need manual correction.</p>
 <div class="row controls"><label>Tool<select v-model="tool"><option value="sample">Sample color</option><option value="brush">Pixel brush</option><option value="erase">Eraser</option></select></label><label>Color <span class="swatch" :style="{background:color}">{{color}}</span></label><label>Brush size<input type="number" min="1" max="24" v-model.number="size"></label><label>Zoom<input type="range" min="1" max="6" v-model.number="zoom"></label></div>
 <div class="layer-scroll"><canvas ref="canvas" :style="{width:canvas?canvas.width*zoom+'px':'auto',height:canvas?canvas.height*zoom+'px':'auto'}" @pointerdown="start" @pointermove="move" @pointerup="end" @pointercancel="end" @lostpointercapture="end"/></div>
 <div class="row"><button class="primary" :disabled="busy" @click="act('save')">Save repaired rig revision</button><small>Original rig and review decisions remain unchanged.</small></div>
 <template v-if="stress"><h4>Arm pose stress test</h4><p class="muted small">Extreme joint poses expose occlusion issues. Enclosed transparency counts are diagnostic, not a pass/fail verdict (leg gaps can be intentional).</p><img v-if="stress.preview" class="stress" :src="'data:image/png;base64,'+stress.preview" alt="Arm pose stress test"><div v-for="(p,i) in stress.poses" :key="i" class="small">{{p.bone}} {{p.angle}}° · {{p.enclosed_transparent_pixels}} enclosed transparent pixels {{p.geometry_issues.join(', ')}}</div></template>
</section>
</template>
<style scoped>
.repair .row{flex-wrap:wrap;margin:10px 0}.controls{align-items:end}.controls label{max-width:150px}.swatch{padding:8px;color:white;display:block;border:1px solid #8993a5;border-radius:4px;text-shadow:0 1px 2px black}.layer-scroll{height:470px;overflow:auto;border:1px solid #435163;background:#292e35}.layer-scroll canvas{display:block;image-rendering:pixelated;touch-action:none;cursor:crosshair;background:repeating-conic-gradient(#343b44 0% 25%,#424a54 0% 50%) 0 0 / 16px 16px}.stress{max-width:100%;image-rendering:pixelated;background:#292e35}
</style>
