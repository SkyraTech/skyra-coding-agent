"""Private local PNG/JPEG OCR adapter using Pillow and a host-selected Tesseract."""
import csv
import io
import os
from pathlib import Path
import subprocess
import warnings

def image_input(data,extension):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS=4_000_000
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data),formats=['PNG','JPEG']) as source:
            if source.format!=('PNG' if extension=='.png' else 'JPEG') or getattr(source,'n_frames',1)!=1:
                raise ValueError('Unsupported image')
            if not 1<=source.width*source.height<=4_000_000:raise ValueError('Image pixel limit')
            source.load();image=ImageOps.exif_transpose(source).convert('RGB')
            image.info.clear()
            output=io.BytesIO();image.save(output,format='PNG')
            return output.getvalue(),image.size

def command():
    executable=os.environ.get('SKYRA_OCR_EXECUTABLE','')
    if not executable or not Path(executable).is_absolute() or not Path(executable).is_file():raise ValueError('OCR unavailable')
    return [executable,'stdin','stdout','-l','eng','--psm','6','tsv']

def extract_image(data,extension,*,timeout=8):
    normalized,(width,height)=image_input(data,extension)
    argv=command()
    result=subprocess.run(argv,executable=argv[0],cwd=str(Path(argv[0]).parent),input=normalized,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
        env={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','PATH'}})
    if result.returncode or len(result.stdout)>1_000_000:raise ValueError('OCR failed')
    rows=csv.DictReader(io.StringIO(result.stdout.decode('utf-8')),delimiter='\t',quoting=csv.QUOTE_NONE)
    lines={};count=0;truncated=False
    for row in rows:
        count+=1
        if count>10000:truncated=True;break
        if row['level']!='5' or not row['text'].strip():continue
        x,y,w,h=(int(row[key]) for key in ('left','top','width','height'));confidence=float(row['conf'])
        if not 0<=x<=width or not 0<=y<=height or not 0<=w<=width-x or not 0<=h<=height-y or not 0<=confidence<=100:raise ValueError('Invalid OCR geometry')
        key=(row['page_num'],row['block_num'],row['par_num'],row['line_num'])
        if key not in lines:
            if len(lines)>=500:truncated=True;break
            lines[key]=[]
        if len(lines[key])>=200:truncated=True;continue
        lines[key].append((row['text'][:500],x,y,x+w,y+h,confidence))
    units=[]
    for number,words in enumerate(lines.values(),1):
        x=min(word[1] for word in words);y=min(word[2] for word in words)
        right=max(word[3] for word in words);bottom=max(word[4] for word in words)
        confidence=sum(word[5] for word in words)/len(words)
        text=' '.join(word[0] for word in words)
        if len(text)>2000:truncated=True
        units.append({'locator':f'image 1, OCR line {number}, pixels ({x},{y},{right-x},{bottom-y}), engine confidence {confidence:.1f}/100','text':text[:2000]})
    notices=['English OCR only; recognized text may contain errors. Engine confidence is not a guarantee of correctness.',
        f'Image size after orientation: {width} x {height} pixels. Coordinates use this orientation.',
        'OCR does not interpret objects, charts, colors, layout or visual meaning. Image metadata is not returned.']
    if not units:notices.append('No text recognized. This does not establish that the image contains no text.')
    return {'units':units,'warnings':notices,'truncated':truncated}
