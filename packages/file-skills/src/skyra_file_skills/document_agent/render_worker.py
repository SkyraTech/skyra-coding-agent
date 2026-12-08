"""Private Windows render job. Fixed office command, isolated profile, no caller paths."""
import base64
import hashlib
import io
import json
import os
import posixpath
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from urllib.parse import unquote
from defusedxml import ElementTree
from ..documents import validate_document
from ..worker_limits import apply_limits
from ..readers import linked,redact
from .render_errors import WORKER_RENDER_FAILURES

ERROR_CODES = WORKER_RENDER_FAILURES


class RenderFailure(ValueError):
    def __init__(self, code):
        if code not in ERROR_CODES:
            raise ValueError('Invalid renderer failure classification')
        self.code = code
        super().__init__(code)

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def preflight(data):
    validate_document(data,'source.docx')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names=set(archive.namelist())
        for name in archive.namelist():
            if name.lower().endswith(('.xml','.rels')):
                root=ElementTree.fromstring(archive.read(name))
                if name.lower().endswith('.rels'):
                    for node in root:
                        target=unquote(node.get('Target',''),errors='strict')
                        if node.get('TargetMode','').lower()=='external' or not target or len(target)>1024 or any(c in target for c in ':\\?#') or target.startswith('/'):raise ValueError('External relationships unavailable in native rendering')
                        resolved=posixpath.normpath(posixpath.join(posixpath.dirname(posixpath.dirname(name)),target))
                        if resolved.startswith('../') or resolved not in names:raise ValueError('Invalid package relationship')
                for node in root.iter():
                    if node.tag in {W+'instrText',W+'fldSimple',W+'altChunk',W+'object'}:raise ValueError('Active/field rendering requires a separately reviewed adapter')


def profile_xml():
    return '''<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
<prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop>
<prop oor:name="DisableOLEAutomation" oor:op="fuse"><value>true</value></prop>
<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
<prop oor:name="Field" oor:op="fuse"><value>false</value></prop>
<prop oor:name="Chart" oor:op="fuse"><value>false</value></prop>
</item></oor:items>'''


def run(request):
    if os.name!='nt' or not isinstance(request,dict) or set(request)!={'data','executable','version','executable_sha256','previews','job_directory','policy'} or request['policy']!='native-word-render-v1':raise ValueError()
    if not isinstance(request['data'],str) or len(request['data'])>1_400_000 or type(request['previews']) is not bool:raise ValueError()
    data=base64.b64decode(request['data'],validate=True);preflight(data)
    executable=Path(request['executable'])
    if not executable.is_absolute() or not executable.is_file() or executable.is_symlink() or executable.name.lower() not in {'soffice.com','soffice.exe'} or hashlib.sha256(executable.read_bytes()).hexdigest()!=request['executable_sha256']:raise ValueError()
    if not isinstance(request['version'],str) or not re.fullmatch(r'[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}',request['version']):raise ValueError()
    from pypdf import PdfReader
    import pypdfium2 as pdfium
    job=Path(request['job_directory']);temp_root=Path(tempfile.gettempdir()).resolve()
    if not job.is_absolute() or not job.is_dir() or linked(job.lstat()) or job.resolve()!=job or not job.is_relative_to(temp_root) or not job.name.startswith('skyra-render-') or any(job.iterdir()):raise ValueError('Invalid temporary job root')
    source=job/'source.docx';source.write_bytes(data);output=job/'output';output.mkdir()
    profiles=[]
    for name in ('version-profile','profile'):
        profile=job/name;(profile/'user').mkdir(parents=True)
        (profile/'user/registrymodifications.xcu').write_text(profile_xml(),encoding='utf-8')
        profiles.append(profile)
    # Separate office processes must not contend for the same profile/IPC owner.
    # The short version process can still be tearing down when conversion starts.
    flags=['--headless','--nologo','--nodefault','--norestore','--nofirststartwizard']
    probe=[str(executable),'-env:UserInstallation='+profiles[0].as_uri(),*flags]
    base=[str(executable),'-env:UserInstallation='+profiles[1].as_uri(),*flags]
    # The Windows console launcher can leave a child holding stdout open after
    # timeout. A private file avoids an unbounded communicate() pipe drain.
    version_path=job/'version.txt'
    try:
        with version_path.open('xb') as stream:
            version=subprocess.run([*probe,'--version'],stdout=stream,stderr=subprocess.DEVNULL,cwd=job,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:raise RenderFailure('renderer_version_timeout') from None
    with version_path.open('rb') as stream:version_bytes=stream.read(201)
    if len(version_bytes)>200:raise RenderFailure('renderer_version_failed')
    renderer_version=version_bytes.decode('utf-8',errors='strict').strip()
    if version.returncode or not renderer_version.startswith('LibreOffice '+request['version']+'.') or len(renderer_version)>200:raise RenderFailure('renderer_version_failed')
    try:conversion=subprocess.run([*base,'--convert-to','pdf:writer_pdf_Export','--outdir',str(output),str(source)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=job,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:raise RenderFailure('renderer_conversion_timeout') from None
    if conversion.returncode:raise RenderFailure('renderer_conversion_failed')
    path=output/'source.pdf'
    try:info=path.lstat()
    except FileNotFoundError:raise RenderFailure('renderer_output_missing') from None
    if conversion.returncode or linked(job.lstat()) or linked(output.lstat()) or output.resolve()!=job/'output' or not stat.S_ISREG(info.st_mode) or linked(info) or info.st_nlink!=1 or not 1<=info.st_size<=8_000_000 or path.resolve().parent!=job/'output' or source.read_bytes()!=data:raise ValueError('Render output unavailable')
    pdf=path.read_bytes();reader=PdfReader(io.BytesIO(pdf),strict=True)
    if reader.is_encrypted or not 1<=len(reader.pages)<=40:raise ValueError('PDF output bounds')
    root=reader.trailer['/Root'];names=root.get('/Names',{})
    if hasattr(names,'get_object'):names=names.get_object()
    if any(key in root for key in ('/OpenAction','/AA')) or any(key in names for key in ('/JavaScript','/EmbeddedFiles')) or any('/AA' in page for page in reader.pages):raise ValueError('Active PDF output unavailable')
    fonts=set();fonts_limited=False
    for page in reader.pages:
        resources=page.get('/Resources',{})
        if hasattr(resources,'get_object'):resources=resources.get_object()
        entries=resources.get('/Font',{})
        if hasattr(entries,'get_object'):entries=entries.get_object()
        if len(entries)>100:fonts_limited=True
        for item in list(entries.values())[:100]:
            font=item.get_object() if hasattr(item,'get_object') else item
            label=redact(''.join(c for c in str(font.get('/BaseFont','')).lstrip('/') if ord(c)>=32))[:120]
            if label:
                if len(fonts)>=100:fonts_limited=True
                else:fonts.add(label)
    artifacts=[]
    def add(format,media,content):
        artifacts.append({'format':format,'media_type':media,'sha256':hashlib.sha256(content).hexdigest(),'data':base64.b64encode(content).decode()})
    add('pdf','application/pdf',pdf);pages=[];total=len(pdf)
    if request['previews']:
        document=pdfium.PdfDocument(pdf)
        try:
            for number in range(min(len(reader.pages),10)):
                page=document[number];bitmap=None;image=None
                try:
                    width,height=page.get_size();scale=110/72
                    if width<=0 or height<=0 or width*height*scale*scale>4_000_000:raise ValueError('Preview pixel bounds')
                    bitmap=page.render(scale=scale);image=bitmap.to_pil();buffer=io.BytesIO();image.save(buffer,format='PNG');content=buffer.getvalue();total+=len(content)
                    if len(content)>3_000_000 or total>20_000_000:raise ValueError('Preview byte bounds')
                    add('png','image/png',content);pages.append(number+1)
                finally:
                    if image is not None:image.close()
                    if bitmap is not None:bitmap.close()
                    page.close()
        finally:document.close()
    return {'source_sha256':hashlib.sha256(data).hexdigest(),'engine':{'name':'LibreOffice','version':renderer_version,'executable_sha256':request['executable_sha256']},
            'coverage':{'total_pages':len(reader.pages),'preview_pages':pages,'previews_complete':len(pages)==len(reader.pages),'visual_verified':False,'pdf_fonts':sorted(fonts),'fonts_truncated':fonts_limited,'font_substitution':'not_determined'},
            'warnings':['Rendered output contains original document content, not the sanitized reference representation.','Font substitution, layout and pagination may differ from Microsoft Word; rendered pages require visual review.','Native rendering is not an OS or network security sandbox. External relationships and fields are rejected.'], 'artifacts':artifacts}


def main():
    try:
        apply_limits(memory_bytes=1024*1024*1024,cpu_seconds=30);raw=sys.stdin.buffer.read(1_700_001)
        if len(raw)>1_700_000:raise ValueError()
        result=run(json.loads(raw));encoded=json.dumps(result,allow_nan=False).encode()
        if len(encoded)>32_000_000:raise ValueError()
        sys.stdout.buffer.write(encoded);return 0
    except RenderFailure as failure:sys.stdout.write(json.dumps({'error':failure.code}));return 1
    except Exception:sys.stdout.write('{"error":"native_rendering_unavailable"}');return 1


if __name__=='__main__':raise SystemExit(main())
