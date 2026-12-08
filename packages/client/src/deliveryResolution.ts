/** Recovery is independent observation evidence, not a rewritten attempt state. */
export type DeliveryResolution={id:string;request_id:string;classification:'tested_version'|'baseline_version';current_matches:boolean};
export function checkedResolution(value:unknown):DeliveryResolution{
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid source-recovery evidence.');
 const p=value as Record<string,unknown>;
 if(typeof p.id!=='string'||p.id.length!==32||!/^[a-f0-9]{32}$/.test(p.id)||typeof p.request_id!=='string'||p.request_id.length!==32||!/^[a-f0-9]{32}$/.test(p.request_id)||p.classification!=='tested_version'&&p.classification!=='baseline_version'||typeof p.current_matches!=='boolean')throw new Error('Invalid source-recovery identity.');
 return {id:p.id,request_id:p.request_id,classification:p.classification,current_matches:p.current_matches};
}
