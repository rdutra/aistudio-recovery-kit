<script setup lang="ts">
import {ref} from 'vue'
const emit=defineEmits<{(e:'selected',path:string):void}>()
const busy=ref(false),error=ref(''),label=ref('')
async function select(event:Event){
 const input=event.target as HTMLInputElement;const file=input.files?.[0];if(!file)return
 busy.value=true;error.value='';label.value=''
 try{
  if(file.size>50*1024**2)throw Error('Image exceeds 50 MiB')
  const response=await fetch('/api/reference-images/import?'+new URLSearchParams({name:file.name}),{method:'POST',headers:{'X-AIStudio':'1','Content-Type':'application/octet-stream'},body:file})
  const result=await response.json();if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Import failed')
  label.value=file.name;emit('selected',result.path)
 }catch(e){error.value=e instanceof Error?e.message:String(e)}
 finally{busy.value=false;input.value=''}
}
</script>
<template>
<div class="reference-import"><label>Choose local image<input type="file" accept=".png,.jpg,.jpeg,.webp" :disabled="busy" @change="select"></label><small v-if="busy">Importing…</small><small v-else-if="label">Imported {{label}} into studio outputs.</small><small v-if="error" class="alert" role="alert">{{error}}</small></div>
</template>
<style scoped>
.reference-import{margin:8px 0}.reference-import input{display:block;max-width:100%}.reference-import small{display:block}
</style>
