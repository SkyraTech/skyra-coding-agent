/** Inspect bounded raster headers before handing local bytes to the WebView decoder. */
export function rasterType(bytes:Uint8Array):'image/png'|'image/jpeg'{
  const dimension=(width:number,height:number)=>{
    if(!width||!height||width>8192||height>8192||width*height>4_000_000)throw new Error('Image preview exceeds the four-megapixel limit.');
  };
  if(bytes.length<1||bytes.length>1048576)throw new Error('Image preview exceeds the byte limit.');
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  if(bytes.length>=33&&[137,80,78,71,13,10,26,10].every((value,index)=>bytes[index]===value)){
    if(view.getUint32(8)!==13||String.fromCharCode(...bytes.subarray(12,16))!=='IHDR')throw new Error('Invalid PNG header.');
    dimension(view.getUint32(16),view.getUint32(20));
    let offset=8,ended=false;
    while(offset+12<=bytes.length){
      const size=view.getUint32(offset),type=String.fromCharCode(...bytes.subarray(offset+4,offset+8));
      if(size>bytes.length-offset-12)throw new Error('Truncated PNG chunk.');
      if(type==='acTL')throw new Error('Animated PNG preview is unsupported.');
      offset+=size+12;
      if(type==='IEND'){ended=size===0&&offset===bytes.length;break;}
    }
    if(!ended)throw new Error('Incomplete PNG image.');
    return 'image/png';
  }
  if(bytes[0]===255&&bytes[1]===216){
    let offset=2;
    const frames=new Set([0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf]);
    while(offset+3<bytes.length){
      if(bytes[offset++]!==255)break;
      while(bytes[offset]===255)offset++;
      const marker=bytes[offset++];
      if(marker===0xda||marker===0xd9)break;
      if(marker===0x01||(marker>=0xd0&&marker<=0xd7))continue;
      if(offset+2>bytes.length)break;
      const size=view.getUint16(offset);
      if(size<2||offset+size>bytes.length)break;
      if(frames.has(marker)){
        if(size<8)break;
        dimension(view.getUint16(offset+5),view.getUint16(offset+3));return 'image/jpeg';
      }
      offset+=size;
    }
  }
  throw new Error('A valid PNG or JPEG header is required for image preview.');
}
