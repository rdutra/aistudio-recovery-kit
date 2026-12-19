<script setup lang="ts">
import {computed, ref, watch} from 'vue'
const props=defineProps<{projectId:number|null;projectName:string|null}>()
const emit=defineEmits<{(e:'navigate',page:string):void}>()
const steps=[
 {title:'Character artwork',description:'Generate a reference image or reuse an existing approved design. Keep the original image and prepare consistent directional poses.',page:'queue',action:'Open image generation',check:'Reference artwork and poses are ready'},
 {title:'Register the character',description:'Save the character, approved poses, palette and pinned style in the character library. For an existing character, verify the active revision.',page:'character-library',action:'Open character library',check:'Character revision is registered'},
 {title:'Create motion',description:'Choose a reusable rig and edit its keyframes, or author video motion when project policy permits. New weighted rigs require prepared layers and mesh weights.',page:'rig-editor',action:'Open animation editor',check:'Motion draft is ready'},
 {title:'Render and review',description:'Render the draft from the animation editor. Watch the actual playback, inspect joints, contacts and loop seams, then approve or correct the candidate.',page:'rig-editor',action:'Open review',check:'Exact rendered candidate approved'},
 {title:'Export to Godot',description:'Preview the publication plan and confirm the approved export. Direct exports contain media; gameplay bindings may still need implementation.',page:'rig-editor',action:'Open approved exports',check:'Approved asset exported'},
 {title:'Integrate and playtest',description:'Bind the animation to the actor and scene, check anchors and transitions, then record the in-game playtest in animation coverage.',page:'coverage',action:'Open animation coverage',check:'Gameplay binding and playtest verified'}
]
const step=ref(0), checked=ref<boolean[]>(steps.map(()=>false)), method=ref<'rig'|'video'>('rig'), storageError=ref('')
const key=computed(()=>'aistudio.animation-guide.v1.'+props.projectId)
watch(key,()=>{step.value=0;checked.value=steps.map(()=>false);storageError.value='';try{const saved=localStorage.getItem(key.value);if(saved){const data=JSON.parse(saved);if(Array.isArray(data.checked)&&data.checked.length===steps.length)checked.value=data.checked.map((v:unknown)=>v===true);if(Number.isInteger(data.step)&&data.step>=0&&data.step<steps.length)step.value=data.step;if(data.method==='video')method.value='video'}}catch{storageError.value='Progress storage is unavailable.'}},{immediate:true})
watch([step,checked,method],()=>{try{localStorage.setItem(key.value,JSON.stringify({step:step.value,checked:checked.value,method:method.value}))}catch{storageError.value='Progress storage is unavailable.'}},{deep:true})
const current=computed(()=>steps[step.value]!)
function open(){let page=current.value.page;if(step.value===2&&method.value==='video')page='animation-editor';if(step.value===0)page='queue-image';if(step.value===3)page=method.value==='video'?'validation':'rig-review';if(step.value===4)page=method.value==='video'?'validation':'rig-publish';emit('navigate',page)}
function next(){if(step.value<steps.length-1)step.value++}
function reset(){if(confirm('Reset this guide checklist? Existing assets and jobs will remain unchanged.')){checked.value=steps.map(()=>false);step.value=0}}
</script>
<template>
<div class="content">
<section class="hero"><div><h2>Create a character animation</h2><p>Follow the workflow from reference artwork to a playable game asset.</p></div></section>
<section v-if="projectId===null" class="panel"><h3>Select a project</h3><p>Use the project selector above to scope character references and exports.</p><button class="secondary" @click="emit('navigate','projects')">Manage projects</button></section>
<template v-else>
<section class="panel">
<div class="section-head"><h3>{{projectName}}</h3><span class="tag">{{checked.filter(Boolean).length}} of {{steps.length}} steps checked</span></div>
<div class="guide-steps"><button v-for="(s,i) in steps" :key="s.title" class="secondary" :class="{selected:step===i}" :aria-current="step===i?'step':undefined" @click="step=i">{{checked[i]?'✓':i+1}} · {{s.title}}</button></div>
</section>
<section class="panel">
<p class="muted">Step {{step+1}} of {{steps.length}}</p><h2>{{current.title}}</h2><p>{{current.description}}</p>
<label v-if="step>=2 && step<=4">Authoring method<select v-model="method"><option value="rig">Weighted rig</option><option value="video">H3 / LTX video</option></select></label>
<button class="primary" @click="open">{{method==='video'&&step===2?'Open video authoring':method==='video'&&(step===3||step===4)?'Open review and publication':current.action}}</button>
<label class="guide-check"><input type="checkbox" v-model="checked[step]"> {{current.check}}</label>
<div class="row"><button class="secondary" :disabled="step===0" @click="step--">Previous</button><button v-if="step<steps.length-1" class="secondary" @click="next">Next step</button><button v-else class="secondary" @click="step=0">Back to start</button></div>
</section>
<p class="muted small">Checklist progress is saved on this browser. Each workspace performs its own validation and approvals. {{storageError}}</p><button class="secondary" @click="reset">Reset checklist</button>
</template>
</div>
</template>
<style scoped>
.guide-steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:12px}
.guide-steps button{text-align:left}.guide-steps .selected{outline:2px solid #64b5f6}.guide-check{display:flex;align-items:center;gap:10px;margin:22px 0}.guide-check input{width:auto}
</style>
