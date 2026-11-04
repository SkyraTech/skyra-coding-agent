import {identifier} from '../../../packages/client/src/index.ts';

export type ChatIntent={provider:string;content:string;mode:'chat';request_id:string;attachment_ids:string[];dispatch_authorized:boolean;draft_sha256?:string;turn_id?:string};
export const chatKey=(project:string,session:string)=>`skyra.code.chat-turn.v1.${identifier(project)}.${identifier(session)}`;
export function parseIntent(raw:string):ChatIntent{
 if(raw.length>60000)throw new Error('Saved message is too large. It was preserved.');
 const value:unknown=JSON.parse(raw);
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Saved message is invalid. It was preserved.');
 const v=value as Record<string,unknown>;
 if(Object.keys(v).some(key=>!['provider','content','mode','request_id','attachment_ids','dispatch_authorized','draft_sha256','turn_id'].includes(key))||
  typeof v.provider!=='string'||!/^catalogue_[a-zA-Z0-9_-]{1,54}$/.test(v.provider)||
  typeof v.content!=='string'||!v.content.trim()||v.content.length>8000||new TextEncoder().encode(v.content).length>12000||
  v.mode!=='chat'||typeof v.request_id!=='string'||!v.request_id.length||v.request_id.length>128||/[\x00-\x1f]/.test(v.request_id)||
  typeof v.dispatch_authorized!=='boolean'||!Array.isArray(v.attachment_ids)||v.attachment_ids.length>5||
  v.attachment_ids.some(id=>typeof id!=='string'||!/^[a-f0-9]{32}$/.test(id))||new Set(v.attachment_ids).size!==v.attachment_ids.length||
  v.draft_sha256!==undefined&&(typeof v.draft_sha256!=='string'||!/^[a-f0-9]{64}$/.test(v.draft_sha256))||
  v.turn_id!==undefined&&(typeof v.turn_id!=='string'||!identifier(v.turn_id)))throw new Error('Saved message is invalid. It was preserved.');
 return v as ChatIntent;
}
export function saveIntent(key:string,value:ChatIntent,expected:string|null){
 if(localStorage.getItem(key)!==expected)throw new Error('This message changed in another window. Existing data was preserved.');
 const raw=JSON.stringify(value);parseIntent(raw);localStorage.setItem(key,raw);return raw;
}
