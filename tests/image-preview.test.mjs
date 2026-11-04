import {test} from 'node:test';
import assert from 'node:assert/strict';
import {rasterType} from '../apps/desktop/src/imagePreview.ts';

const png=()=>Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=','base64'));
test('bounded raster header accepts a real PNG and minimal JPEG frame',()=>{
 assert.equal(rasterType(png()),'image/png');
 assert.equal(rasterType(Uint8Array.from([255,216,255,192,0,8,8,0,1,0,2,1,255,217])),'image/jpeg');
});
test('oversized dimensions and zero dimensions are refused before decoding',()=>{
 for(const [width,height] of [[10000,10000],[2001,2000],[0,1]]){
  const bytes=png(),view=new DataView(bytes.buffer);view.setUint32(16,width);view.setUint32(20,height);
  assert.throws(()=>rasterType(bytes),/megapixel/);
 }
});
test('truncated, invalid, active and oversized payloads are rejected',()=>{
 for(const bytes of [new Uint8Array(),png().slice(0,20),new TextEncoder().encode('<svg onload="alert(1)"/>'),new Uint8Array(1048577),Uint8Array.from([255,216,255,192,0,255,1,1])])assert.throws(()=>rasterType(bytes));
});
test('JPEG segment traversal respects bounds and ignores metadata as dimensions',()=>{
 const bytes=Uint8Array.from([255,216,255,224,0,4,1,2,255,192,0,8,8,0,2,0,3,1,255,217]);
 assert.equal(rasterType(bytes),'image/jpeg');
 assert.throws(()=>rasterType(Uint8Array.from([255,216,255,224,0,0,255,192,0,8,8,0,2,0,3,1])));
});
test('animated PNG is refused instead of expanding unbounded frame memory',()=>{
 const image=png(),control=Buffer.from([0,0,0,0,97,99,84,76,0,0,0,0]);
 const animated=Uint8Array.from(Buffer.concat([image.subarray(0,33),control,image.subarray(33)]));
 assert.throws(()=>rasterType(animated),/Animated PNG/);
});
