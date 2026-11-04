/** Bounded verified byte delivery shared by uploaded and generated chat files. */
export async function verifiedDownload(
 file:{size_bytes:number;sha256:string},read:(offset:number)=>Promise<unknown>,signal?:AbortSignal,
){
 if(!Number.isSafeInteger(file.size_bytes)||file.size_bytes<1||file.size_bytes>24000000||typeof file.sha256!=='string'||!/^[a-f0-9]{64}$/.test(file.sha256))throw new Error('Invalid download metadata.');
 const check=()=>{if(signal?.aborted)throw new DOMException('Download cancelled','AbortError');};
 check();const bytes=new Uint8Array(file.size_bytes);let offset=0;
 while(offset<bytes.length){
  check();const row=await read(offset) as Record<string,unknown>;check();
  if(!row||row.offset!==offset||row.size_bytes!==bytes.length||row.sha256!==file.sha256||typeof row.data!=='string'||row.data.length>43692||row.data.length%4!==0||/[^A-Za-z0-9+/=]/.test(row.data))throw new Error('Download response identity changed.');
  const binary=atob(row.data),next=offset+binary.length;
  if(btoa(binary)!==row.data||!binary.length||binary.length>32768||next>bytes.length||row.next_offset!==next||row.complete!==(next===bytes.length))throw new Error('Invalid download progress.');
  bytes.set(Uint8Array.from(binary,c=>c.charCodeAt(0)),offset);offset=next;
 }
 check();const actual=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes.buffer)),n=>n.toString(16).padStart(2,'0')).join('');check();
 if(actual!==file.sha256)throw new Error('Downloaded bytes failed integrity verification.');
 return bytes;
}
