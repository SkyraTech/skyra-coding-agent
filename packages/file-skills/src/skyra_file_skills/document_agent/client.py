"""Path-free input/output API over an isolated, resource-limited format worker."""
import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
from ..documents import validate_document

MAX_REQUEST=1_700_000
MAX_RESPONSE=2_400_000


class DocumentAgentError(ValueError):pass


@dataclass(frozen=True)
class Artifact:
    format:str
    media_type:str
    data:bytes
    sha256:str


@dataclass(frozen=True)
class DocumentResult:
    operation:str
    source_sha256:str|None
    document:dict
    artifacts:tuple[Artifact,...]
    request_sha256:str

    def manifest(self):
        return {'schema_version':1,'agent':'skyra-document-agent','engine_version':'0.1.0',
                'operation':self.operation,'source_sha256':self.source_sha256,'render_verified':False,
                'request_sha256':self.request_sha256,'reference_policy':'word-reference-v1','format_engine':self.document['engine'],
                'inspection_truncated':self.document['coverage']['truncated'],
                'artifacts':[{'format':item.format,'media_type':item.media_type,'size_bytes':len(item.data),'sha256':item.sha256} for item in self.artifacts]}


class DocumentAgent:
    def __init__(self,python=None,*,renderer=None):
        self.python=python or os.environ.get('SKYRA_FILE_READER_PYTHON');self.renderer=renderer

    def capabilities(self):
        return {'schema_version':1,'agent':'skyra-document-agent','formats':{'docx':{
                'inspect':True,'read':True,'create':True,'edit':'plain body paragraphs with expected hashes',
                'convert_to':['md','json']+(['pdf'] if self.renderer is not None else []),'render':self.renderer is not None,'visual_verify':False}},
                'limits':{'input_bytes':1048576,'body_blocks':200,'runs':2000,'table_cells':1000,'deadline_seconds':20},
                'render_limits':({'deadline_seconds':60,'memory_bytes':1073741824,'cpu_seconds':30,'pdf_pages':40,'pdf_bytes':8000000,'preview_pages':10,'preview_dpi':110,'preview_pixels_per_page':4000000,'artifact_bytes_total':20000000} if self.renderer is not None else None),
                'authority':'Host supplies approved bytes and controls output publication; no arbitrary paths or model calls.',
                'mcp_available':False}

    def inspect(self,data,name):return self._call('inspect',data,name)
    def read(self,data,name):return self._call('read',data,name,target='md')
    def create(self,spec):return self._call('create',spec=spec)
    def edit(self,data,name,changes):return self._call('edit',data,name,spec=changes)
    def render(self,data,name):
        if self.renderer is None:raise DocumentAgentError('Native renderer is not configured')
        return self.renderer.render(data,name)
    def convert(self,data,name,target):
        if target=='pdf' and self.renderer is not None:return self.renderer.render(data,name,previews=False,operation='convert')
        if target not in ('md','json'):raise DocumentAgentError('Conversion unavailable; no verified engine for this input/output pair')
        return self._call('convert',data,name,target=target)

    def _call(self,operation,data=None,name=None,*,spec=None,target=None):
        if data is not None:
            if not isinstance(data,bytes) or not isinstance(name,str) or not 1<=len(name)<=160 or any(ord(c)<32 or c in '/\\:<>"|?*' for c in name) or Path(name).suffix.lower()!='.docx':raise DocumentAgentError('Invalid Word input')
            validate_document(data,name)
        source=hashlib.sha256(data).hexdigest() if data is not None else None
        if not self.python or not Path(self.python).is_absolute() or not Path(self.python).is_file():raise DocumentAgentError('Document agent runtime is not configured')
        request={'operation':operation,'input':base64.b64encode(data).decode() if data is not None else None,'spec':spec,'target':target}
        try:payload=json.dumps(request,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()
        except (ValueError,TypeError,UnicodeError):raise DocumentAgentError('Invalid document request') from None
        if len(payload)>MAX_REQUEST:raise DocumentAgentError('Document request limit exceeded')
        try:
            process=subprocess.run([str(self.python),'-I','-m','skyra_file_skills.document_agent.worker'],input=payload,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                env={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','PATH'}})
            if process.returncode or len(process.stdout)>MAX_RESPONSE:raise DocumentAgentError('Document operation unavailable')
            result=json.loads(process.stdout)
            if not isinstance(result,dict) or set(result)!={'schema_version','operation','source_sha256','document','artifacts'} or result['schema_version']!=1 or result['operation']!=operation or result['source_sha256']!=source:raise DocumentAgentError('Document result identity changed')
            document=result['document'];items=result['artifacts']
            if not isinstance(document,dict) or document.get('schema_version')!=1 or document.get('format')!='docx' or not isinstance(document.get('coverage'),dict) or type(document['coverage'].get('truncated')) is not bool or document['coverage'].get('rendered') is not False:raise DocumentAgentError('Invalid document inspection')
            if document.get('engine')!={'name':'python-docx','version':'1.2.0'}:raise DocumentAgentError('Document engine version changed')
            expected=[] if operation=='inspect' else ['docx'] if operation in ('create','edit') else [target]
            if not isinstance(items,list) or len(items)!=len(expected):raise DocumentAgentError('Invalid document artifacts')
            artifacts=[]
            types={'docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','md':'text/markdown','json':'application/json'}
            for item,format in zip(items,expected):
                if not isinstance(item,dict) or set(item)!={'format','media_type','data','sha256'} or item['format']!=format or item['media_type']!=types[format] or not isinstance(item['data'],str) or len(item['data'])>2_000_000:raise DocumentAgentError('Invalid document artifact')
                content=base64.b64decode(item['data'],validate=True);digest=hashlib.sha256(content).hexdigest()
                if item['sha256']!=digest:raise DocumentAgentError('Document artifact hash changed')
                if format=='docx':validate_document(content,'output.docx')
                else:content.decode('utf-8')
                artifacts.append(Artifact(format,item['media_type'],content,digest))
            expected_hash=artifacts[0].sha256 if operation in ('create','edit') else source
            if document.get('source_sha256')!=expected_hash:raise DocumentAgentError('Inspection source identity changed')
            return DocumentResult(operation,source,document,tuple(artifacts),hashlib.sha256(payload).hexdigest())
        except subprocess.TimeoutExpired:raise DocumentAgentError('Document operation deadline exceeded') from None
        except DocumentAgentError:raise
        except Exception:raise DocumentAgentError('Document operation failed safely') from None
