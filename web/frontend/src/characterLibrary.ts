export type Registration={width:number;height:number;anchor_type:string;x:number;y:number;scale:number;auto_fit:boolean;fps:number;columns:number}
export type Palette={path:string;source_path?:string;sha256?:string;maturity:string;note:string;version?:string;colors?:number[][]}
export type Pose={id:string;label:string;direction:string;status:string;evidence:string;registration:Registration;path:string;sha256?:string;source_path?:string}
export type Revision={id:string;revision:string;name:string;authority:string;digest:string;active:boolean;healthy:boolean;created_at:string;palette:Palette|null}
export type Style=Revision&{kind:'style';description:string;motion_standard:string;transition_standard:string}
export type Character=Revision&{kind:'character';description:string;identity_constraints:string;mirroring:string;mirror_note:string;style_id:string;style_revision:string;style_digest?:string;poses:Pose[]}
export type Library={characters:Character[];styles:Style[]}
export async function libraryRequest<T>(projectId:number,path='',body?:unknown):Promise<T>{
 const r=await fetch('/api/projects/'+projectId+'/library'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-AIStudio':'1'},body:JSON.stringify(body)})
 const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail));return d
}
export function referenceUrl(projectId:number,path:string){return '/api/animation-editor/image?'+new URLSearchParams({project_id:String(projectId),path})}
