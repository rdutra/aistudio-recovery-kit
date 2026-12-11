<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
type Engine={installed?:boolean;enabled?:boolean;owned?:boolean;reachable?:boolean;state:string;models_initialized?:boolean|null}
const props=defineProps<{projectId:number|null;projectName:string|null}>()
const engines=ref<Record<string,Engine>>({}),error=ref(''),message=ref(''),busy=ref(false),loaded=ref(false)
const kind=ref<'music'|'sfx'>('music'),title=ref(''),prompt=ref(''),duration=ref(30)
const selected=computed(()=>engines.value[kind.value])
let timer:ReturnType<typeof setInterval>|undefined,refreshing=false
async function request<T>(path:string,body?:unknown):Promise<T>{
 const r=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 if(!r.ok){const d=await r.json();throw Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail))}
 return r.json() as Promise<T>
}
async function refresh(){if(refreshing)return;refreshing=true;try{engines.value=await request('engines');loaded.value=true}catch(e){error.value=String(e)}finally{refreshing=false}}
async function control(engine:string,operation:string){
 if(busy.value)return
 busy.value=true;error.value='';message.value=''
 try{const r=await request<{message:string}>('engines/'+engine+'/action',{operation});message.value=r.message;await refresh()}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}
}
function choose(k:'music'|'sfx'){kind.value=k;duration.value=k==='music'?30:5}
async function submit(){
 if(busy.value)return;busy.value=true;error.value='';message.value=''
 try{await request('queue/submit',{title:title.value,kind:kind.value,project_id:props.projectId,params:{prompt:prompt.value,duration:duration.value}});message.value='Added to the unified queue. Start the engine if required and resume the queue to execute.';title.value='';prompt.value=''}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}
}
onMounted(()=>{void refresh();timer=setInterval(refresh,6000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="content">
 <section class="hero"><div><span class="eyebrow">ENGINE MANAGEMENT</span><h2>Audio &amp; generation tools</h2><p>Start local services, enable on-demand generators and submit prompts to the unified queue.</p></div><button class="secondary" @click="refresh">↻ Refresh</button></section>
 <div v-if="error" class="alert queue-alert" role="alert">{{error}}</div><p v-if="message" class="notice" role="status">{{message}}</p>
 <div v-if="!loaded" class="panel muted">Checking installed tools…</div>
 <div v-else class="tool-grid">
 <article class="panel tool-card"><div class="row"><h3>Music · ACE-Step 1.5</h3><span class="tag">{{engines.music?.state}}</span></div><p class="muted">Persistent local REST service · MLX · lazy model loading</p><p>Installation: {{engines.music?.installed?'Installed':'Missing'}} · dispatch {{engines.music?.enabled?'enabled':'disabled'}}</p><p class="muted small">Models: {{engines.music?.models_initialized===true?'Loaded':engines.music?.models_initialized===false?'Load on first request':'Not reported'}}. Stop only affects a service started by AIStudio.</p><div class="queue-actions"><button class="primary" :disabled="busy||!engines.music?.installed||(engines.music?.reachable&&engines.music?.enabled)" @click="control('music','start')">Start / enable</button><button class="secondary" :disabled="busy||(!engines.music?.owned&&engines.music?.reachable)||(!engines.music?.enabled&&!engines.music?.owned)" @click="control('music','stop')">Stop / disable</button><button class="secondary" @click="choose('music')">Create music</button></div></article>
 <article class="panel tool-card"><div class="row"><h3>Sound effects · AudioGen</h3><span class="tag">{{engines.sfx?.state}}</span></div><p class="muted">On-demand local process · no permanent server</p><p>Installation: {{engines.sfx?.installed?'Installed':'Missing'}}</p><p class="muted small">Enable allows queued jobs to run. Disable prevents new dispatch; active audio finishes or drains through the queue's Cancel action.</p><div class="queue-actions"><button class="primary" :disabled="busy||!engines.sfx?.installed||engines.sfx?.enabled" @click="control('sfx','start')">Enable</button><button class="secondary" :disabled="busy||!engines.sfx?.enabled" @click="control('sfx','stop')">Disable</button><button class="secondary" @click="choose('sfx')">Create sound effect</button></div></article>
 <article class="panel tool-card"><div class="row"><h3>Phosphene · Image &amp; video</h3><span class="tag">{{engines.phosphene?.reachable?'Connected':'Unavailable'}}</span></div><p class="muted">Managed by Pinokio. Keep the existing provider and cache configuration intact.</p><p>Use Pinokio to start or stop the panel; submit image, video and registered animations in Studio queue.</p><a class="secondary" href="http://127.0.0.1:8198" target="_blank" rel="noopener noreferrer">Open provider ↗</a></article>
 </div>
 <section class="panel"><div class="section-head"><h3>New audio job</h3><span class="tag">{{projectName||'Shared studio'}}</span></div><form @submit.prevent="submit"><div class="form-grid"><label>Generator<select :value="kind" @change="choose(($event.target as HTMLSelectElement).value as 'music'|'sfx')"><option value="music">Music · ACE-Step</option><option value="sfx">Sound effect · AudioGen</option></select></label><label>Duration (seconds)<input v-model.number="duration" required type="number" :min="kind==='music'?5:.5" :max="kind==='music'?120:15" step=".5"></label></div><label>Job title<input v-model="title" required maxlength="160" :placeholder="kind==='music'?'Atmospheric laboratory theme':'Metallic door closing'"></label><label>Prompt<textarea v-model="prompt" required rows="5" maxlength="12000" :placeholder="kind==='music'?'Describe mood, instrumentation, genre, tempo and texture…':'Describe the sound source, material, environment and dynamics…'"></textarea></label><p v-if="kind==='sfx'" class="notice">AudioGen model weights have non-commercial restrictions. Check licensing before commercial use.</p><p v-if="selected&&!selected.enabled" class="muted small">This engine is disabled. The job can be queued but will wait for the engine to be enabled.</p><button class="primary" :disabled="busy">Add {{kind==='music'?'music':'sound effect'}} to unified queue</button></form></section>
</div>
</template>
