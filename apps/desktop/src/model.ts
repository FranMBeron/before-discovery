export type View = 'viewer'|'graph'|'files'|'agents'|'compute'|'papers'
export type PointId = 'E1'|'E2'|'E3'
export const points = [
 {id:'E1', label:'Candidate', x:318,y:196},
 {id:'E2', label:'Reference', x:172,y:124},
 {id:'E3', label:'Control', x:447,y:274}
] as const
export type Link = {point:PointId, select:(id:PointId)=>void, open:(view:View)=>void}
export type Profile = {kind:'local'|'vps'|'tailscale',label:string,cores:number,memory:number}
export type Snapshot = {revision:number,notes:[string,string,string],profiles:Profile[]}
export type Arm = 'A'|'B'|'C'
export type EventItem = {
  id:number, text:string, view:View, point:PointId,
  file?:number, arm?:Arm, profile?:Profile['kind']
}
export type Limits = {tokens:number,cost:number,data_bytes:number,memory_bytes:number,wall_seconds:number,cpu_seconds:number,gpu_seconds:number}
