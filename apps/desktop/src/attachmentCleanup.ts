import {identifier} from '../../../packages/client/src/index.ts';
import type {TaskTransport} from '../../../packages/client/src/tasks.ts';

type CleanupItem={attachment_id:string;original_name:string;state:'uploading'|'failed'|'removed';stored_bytes:number};
export type CleanupReview={before:number;sha256:string;has_more:boolean;next_after:string;items:CleanupItem[]};
const id=/^[a-f0-9]{32}$/,hash=/^[a-f0-9]{64}$/;
export async function reviewCleanup(transport:TaskTransport,chat:string,after=''):Promise<CleanupReview>{
 if(after&&!id.test(after))throw new Error('Invalid cleanup cursor.');
 const result=await transport.post(`/v1/conversations/${identifier(chat)}/attachments/cleanup-preview`,{after}) as CleanupReview;
 if(!result||!Number.isFinite(result.before)||result.before<0||!hash.test(result.sha256)||typeof result.has_more!=='boolean'||typeof result.next_after!=='string'||(result.has_more?!id.test(result.next_after)||result.next_after<=after:result.next_after!=='')||!Array.isArray(result.items)||result.items.length>20)throw new Error('Invalid cleanup review.');
 for(const row of result.items)if(!row||!id.test(row.attachment_id)||typeof row.original_name!=='string'||row.original_name.length<1||row.original_name.length>160||/[\\/:<>"|?*\x00-\x1f]/.test(row.original_name)||!['uploading','failed','removed'].includes(row.state)||!Number.isSafeInteger(row.stored_bytes)||row.stored_bytes<0||row.stored_bytes>1048576)throw new Error('Invalid cleanup item.');
 if(new Set(result.items.map(row=>row.attachment_id)).size!==result.items.length)throw new Error('Duplicate cleanup item.');
 return {before:result.before,sha256:result.sha256,has_more:result.has_more,next_after:result.next_after,items:result.items.map(row=>({attachment_id:row.attachment_id,original_name:row.original_name,state:row.state,stored_bytes:row.stored_bytes}))};
}
export async function applyCleanup(transport:TaskTransport,chat:string,review:CleanupReview){
 if(!review.items.length||review.items.length>20||!hash.test(review.sha256)||!Number.isFinite(review.before))throw new Error('Review old uploads before cleanup.');
 const ids=review.items.map(row=>row.attachment_id);if(new Set(ids).size!==ids.length||ids.some(value=>!id.test(value)))throw new Error('Invalid cleanup selection.');
 const result=await transport.post(`/v1/conversations/${identifier(chat)}/attachments/cleanup`,{before:review.before,ids,sha256:review.sha256}) as {removed:string[];pending:string[]};
 if(!result||!Array.isArray(result.removed)||!Array.isArray(result.pending))throw new Error('Cleanup receipt unavailable. Review again to reconcile.');
 const all=[...result.removed,...result.pending];if(all.length!==ids.length||new Set(all).size!==all.length||all.some(value=>!ids.includes(value)))throw new Error('Cleanup receipt scope changed.');
 return {removed:result.removed,pending:result.pending};
}
