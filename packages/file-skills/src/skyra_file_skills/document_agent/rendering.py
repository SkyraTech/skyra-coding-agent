"""Explicit host-configured native rendering; never enabled by document contents."""
import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import struct
import tempfile
from .client import Artifact,DocumentAgentError
from .render_errors import NativeRenderError
from ..documents import validate_document


@dataclass(frozen=True)
class RenderResult:
    operation:str
    source_sha256:str
    request_sha256:str
    artifacts:tuple[Artifact,...]
    engine:dict
    coverage:dict
    warnings:tuple[str,...]

    def manifest(self):
        return {'schema_version':1,'agent':'skyra-document-agent','engine_version':'0.1.0','operation':self.operation,'source_sha256':self.source_sha256,
                'request_sha256':self.request_sha256,'renderer':self.engine,'coverage':self.coverage,
                'render_verified':False,'render_completed':True,'content_policy':'original-content-render-v1','renderer_policy':'native-word-render-v1',
                'warnings':list(self.warnings),'artifacts':[{'format':item.format,'media_type':item.media_type,'size_bytes':len(item.data),'sha256':item.sha256} for item in self.artifacts]}


class LibreOfficeRenderer:
    """The executable/interpreter are trusted host configuration, not tool arguments."""
    def __init__(self,executable,python,*,version='26.8.1'):
        if os.name!='nt':raise DocumentAgentError('This native renderer adapter currently supports Windows only')
        if not isinstance(version,str) or not re.fullmatch(r'[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}',version):raise DocumentAgentError('Invalid renderer version')
        self.executable=Path(executable);self.python=Path(python);self.version=version
        if any(not path.is_absolute() or not path.is_file() or path.is_symlink() for path in (self.executable,self.python)) or self.executable.name.lower() not in {'soffice.com','soffice.exe'}:raise DocumentAgentError('Approved renderer runtime unavailable')
        self.executable_sha256=hashlib.sha256(self.executable.read_bytes()).hexdigest()

    def render(self,data,name,*,previews=True,operation='render'):
        if type(previews) is not bool or operation not in {'render','convert'}:raise DocumentAgentError('Invalid render operation')
        if not isinstance(data,bytes) or not isinstance(name,str) or not 1<=len(name)<=160 or Path(name).suffix.lower()!='.docx' or any(ord(c)<32 or c in '/\\:<>"|?*' for c in name):raise DocumentAgentError('Invalid render input')
        validate_document(data,name)
        from .render_worker import preflight
        try:preflight(data)
        except ValueError:raise DocumentAgentError('Document contains unsupported native-rendering content') from None
        try:unchanged=hashlib.sha256(self.executable.read_bytes()).hexdigest()==self.executable_sha256
        except OSError:raise DocumentAgentError('Renderer executable unavailable') from None
        if not unchanged:raise DocumentAgentError('Renderer executable changed')
        source=hashlib.sha256(data).hexdigest()
        request={'data':base64.b64encode(data).decode(),'executable':str(self.executable),'version':self.version,'executable_sha256':self.executable_sha256,'previews':previews,'policy':'native-word-render-v1'}
        request_hash=hashlib.sha256(json.dumps(request,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        try:
            with tempfile.TemporaryDirectory(prefix='skyra-render-') as temporary:
                job=Path(temporary).resolve()
                if not job.is_relative_to(Path(tempfile.gettempdir()).resolve()) or not job.name.startswith('skyra-render-') or job.is_symlink():raise DocumentAgentError('Invalid private render job')
                request['job_directory']=str(job)
                payload=json.dumps(request,sort_keys=True,separators=(',',':')).encode()
                return self._invoke(payload,source,previews,operation,request_hash)
        except OSError:raise DocumentAgentError('Private render job or cleanup unavailable') from None

    def _invoke(self,payload,source,previews,operation,request_hash):
        try:
            result=subprocess.run([str(self.python),'-I','-m','skyra_file_skills.document_agent.render_worker'],input=payload,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                # Office needs Windows profile locations even with an isolated
                # UserInstallation. Never inherit provider keys or arbitrary env.
                env={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','PATH','USERPROFILE','APPDATA','LOCALAPPDATA'}})
            if result.returncode:
                from .render_worker import ERROR_CODES
                code='renderer_process_failed'
                if len(result.stdout)<=4096:
                    try:
                        failure=json.loads(result.stdout)
                        if isinstance(failure,dict) and set(failure)=={'error'} and isinstance(failure['error'],str) and failure['error'] in ERROR_CODES:code=failure['error']
                    except (ValueError,TypeError,UnicodeDecodeError):pass
                raise NativeRenderError(code)
            if len(result.stdout)>32_000_000:raise DocumentAgentError('Native rendering failed within local limits')
            value=json.loads(result.stdout)
            if not isinstance(value,dict) or set(value)!={'source_sha256','engine','coverage','warnings','artifacts'} or value['source_sha256']!=source:raise DocumentAgentError('Render identity changed')
            engine=value['engine'];coverage=value['coverage'];warnings=value['warnings'];items=value['artifacts']
            if not isinstance(engine,dict) or set(engine)!={'name','version','executable_sha256'} or engine['name']!='LibreOffice' or not isinstance(engine['version'],str) or not engine['version'].startswith('LibreOffice '+self.version+'.') or len(engine['version'])>200 or engine['executable_sha256']!=self.executable_sha256:raise DocumentAgentError('Renderer identity changed')
            if not isinstance(coverage,dict) or set(coverage)!={'total_pages','preview_pages','previews_complete','visual_verified','pdf_fonts','fonts_truncated','font_substitution'} or type(coverage['total_pages']) is not int or not 1<=coverage['total_pages']<=40 or type(coverage['previews_complete']) is not bool or coverage['visual_verified'] is not False:raise DocumentAgentError('Invalid render coverage')
            if not isinstance(coverage['pdf_fonts'],list) or len(coverage['pdf_fonts'])>100 or any(not isinstance(font,str) or not 1<=len(font)<=120 or any(ord(c)<32 for c in font) for font in coverage['pdf_fonts']) or type(coverage['fonts_truncated']) is not bool or coverage['font_substitution']!='not_determined':raise DocumentAgentError('Invalid font evidence')
            expected=list(range(1,min(coverage['total_pages'],10)+1)) if previews else []
            if not isinstance(coverage['preview_pages'],list) or any(type(page) is not int for page in coverage['preview_pages']) or coverage['preview_pages']!=expected or coverage['previews_complete']!=(len(expected)==coverage['total_pages']):raise DocumentAgentError('Preview coverage changed')
            if not isinstance(warnings,list) or len(warnings)>10 or any(not isinstance(item,str) or len(item)>500 for item in warnings):raise DocumentAgentError('Invalid render warnings')
            if not isinstance(items,list) or len(items)!=1+len(expected):raise DocumentAgentError('Invalid render artifacts')
            artifacts=[];total=0
            for index,item in enumerate(items):
                format='pdf' if index==0 else 'png';media='application/pdf' if index==0 else 'image/png'
                if not isinstance(item,dict) or set(item)!={'format','media_type','data','sha256'} or item['format']!=format or item['media_type']!=media or not isinstance(item['data'],str) or len(item['data'])>12_000_000:raise DocumentAgentError('Invalid render artifact')
                content=base64.b64decode(item['data'],validate=True);total+=len(content)
                if not 1<=len(content)<=(8_000_000 if index==0 else 3_000_000) or total>20_000_000 or hashlib.sha256(content).hexdigest()!=item['sha256'] or not content.startswith(b'%PDF-' if index==0 else b'\x89PNG\r\n\x1a\n'):raise DocumentAgentError('Render artifact validation failed')
                if index:
                    if len(content)<33 or content[12:16]!=b'IHDR':raise DocumentAgentError('Invalid preview image')
                    width,height=struct.unpack('>II',content[16:24])
                    if not 1<=width<=8192 or not 1<=height<=8192 or width*height>4_000_000:raise DocumentAgentError('Preview geometry limit exceeded')
                artifacts.append(Artifact(format,media,content,item['sha256']))
            return RenderResult(operation,source,request_hash,tuple(artifacts),engine,coverage,tuple(warnings))
        except subprocess.TimeoutExpired:raise NativeRenderError('renderer_deadline_exceeded') from None
        except DocumentAgentError:raise
        except Exception:raise DocumentAgentError('Native rendering unavailable') from None
