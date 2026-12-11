<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
type Row={id:string;group:string;status:string;owner:string;detail:string;generation_engine:string;actual_engine:string}
type Source={id:string;name:string;reachable:boolean;mode?:string;running?:boolean;counts:Record<string,number>;rows:Row[];review_url:string|null;operations_url:string|null;error?:string;manifest_pending?:boolean;truncated?:boolean}
type EngineJob={id?:string;title?:string;status?:string;group:string;engine:Record<string,string>;progress:Record<string,number|string>}
const props=defineProps<{engineJobs:EngineJob[];engineReachable:boolean}>()
const sources=ref<Source[]>([]),error=ref(''),loaded=ref(false),search=ref('')
const engines=computed(()=>props.engineJobs.filter(j=>j.group==='current'||j.group==='queue'))
const groups=['Active','Owner actions','Queued','Review / validation','Registered / approved','Native reuse','Blocked / failed','Deferred']
let timer:ReturnType<typeof setInterval>|undefined,busy=false
async function refresh(){if(busy)return;busy=true;try{const r=await fetch('/api/external-queues');if(!r.ok)throw Error('External queue snapshot unavailable');const d=await r.json();sources.value=d.sources;error.value=d.error||'';loaded.value=true}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy=false}}
function rows(s:Source,g:string){const q=search.value.trim().toLowerCase();return s.rows.filter(r=>r.group===g&&(!q||(r.id+' '+r.status+' '+r.owner+' '+r.detail).toLowerCase().includes(q)))}
function categories(s:Source){return [...groups,...Object.keys(s.counts).filter(g=>!groups.includes(g))].filter(g=>s.counts[g])}
function nice(s:string){return s.replaceAll('_',' ')}
function pct(j:EngineJob){return Math.min(100,Math.max(0,Number(j.progress.pct)||0))}
onMounted(()=>{void refresh();timer=setInterval(refresh,10000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<section class="panel external-work">
 <div class="section-head"><div><h3>Live production workload</h3><p class="muted small">Existing controllers and engine jobs · live, externally managed</p></div><button class="secondary" @click="refresh">↻ Refresh</button></div>
 <div v-if="error" class="alert queue-alert">{{error}}</div>
 <div v-for="j in engines" :key="j.id" class="render external-render">
  <div class="row"><span class="tag">{{j.group==='current'?'Engine active':'Engine queued'}}</span><small>{{j.id}}</small></div>
  <h3>{{j.title||j.id||'Engine job'}}</h3><p class="muted">{{j.engine.engine||'Phosphene'}} · {{j.progress.phase_label||j.status}}</p>
  <template v-if="j.group==='current'"><div class="meter large"><i :style="{width:pct(j)+'%'}"></i></div><div class="row"><small>{{j.progress.pct===undefined?'Progress unavailable':pct(j).toFixed(1)+'%'}}</small><small class="muted">Provider telemetry</small></div></template>
 </div>
 <p v-if="!engines.length" class="muted small">{{engineReachable?'No active or queued Phosphene engine jobs reported.':'Phosphene telemetry unavailable; engine may still be active.'}}</p>
 <div v-if="sources.length" class="external-sources"><input v-model="search" placeholder="Find an existing production job…" aria-label="Filter external queue">
  <article v-for="s in sources" :key="s.id" class="external-source">
   <div class="section-head"><div><h3>{{s.name}}</h3><p class="muted small">{{s.reachable?s.mode:'Snapshot unavailable'}}</p></div><div class="queue-actions"><a v-if="s.review_url" class="secondary" :href="s.review_url" target="_blank" rel="noopener noreferrer">Review / approvals ↗</a><a v-if="s.operations_url" class="secondary" :href="s.operations_url" target="_blank" rel="noopener noreferrer">Operations ↗</a></div></div>
   <p v-if="s.error" class="alert queue-alert">{{s.error}}</p>
   <template v-if="s.reachable"><div class="queue-summary"><span v-for="g in categories(s)" :key="g" class="tag">{{s.counts[g]}} {{g}}</span></div><p v-if="s.manifest_pending" class="notice">Saved manifest changes are awaiting controller reload.</p><p v-if="s.truncated" class="muted small">Snapshot capped at 2,000 entries.</p>
   <details v-for="g in categories(s)" :key="g" :open="['Active','Owner actions','Queued'].includes(g)">
    <summary>{{g}} ({{rows(s,g).length}})</summary>
    <div v-for="(r,i) in rows(s,g)" :key="r.id" class="job-row"><span v-if="g==='Queued'||g==='Owner actions'" class="drag-handle">{{i+1}}</span><div class="job-main"><strong>{{nice(r.id)}}</strong><small>{{r.actual_engine||r.generation_engine||'Controller'}}<template v-if="r.owner"> · {{r.owner}}</template></small><small v-if="r.detail">{{r.detail}}</small></div><span class="tag">{{nice(r.status)}}</span></div>
   </details>
   </template>
  </article>
 </div>
 <p v-else-if="loaded" class="muted small">No external production controllers registered.</p>
 <p class="notice">Engine telemetry may describe the same render as a controller row. These existing jobs are shown without copying them into the new queue. Their original controller owns execution, priority and approvals.</p>
</section>
</template>
