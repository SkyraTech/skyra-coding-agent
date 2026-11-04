"""Bounded local text evidence. No shell, network, parsing scripts or writes.

Authorization belongs to the caller. This boundary refuses linked files and detects
identity changes but is not a sandbox against a hostile concurrent OS-level actor.
"""
import hashlib
import os
from pathlib import Path
import re
import stat
import time
from collections import deque

TEXT_EXTENSIONS = frozenset({'.cs','.csproj','.sln','.ts','.tsx','.js','.mjs','.cjs','.py','.java','.go','.rs','.html',
    '.css','.md','.txt','.json','.yaml','.yml','.xml','.toml','.sql','.sh','.ps1','.props','.targets',
    '.csv','.jsx','.rb','.php','.c','.h','.cpp','.hpp','.kt','.swift','.vue','.svelte','.ini','.cfg'})
DOCUMENT_EXTENSIONS = frozenset({'.pdf','.docx','.xlsx','.pptx'})
IMAGE_EXTENSIONS = frozenset({'.png','.jpg','.jpeg'})
EXTRACTABLE_EXTENSIONS = DOCUMENT_EXTENSIONS | IMAGE_EXTENSIONS
PROTECTED = {'.git','.runtime','node_modules','venv','.venv','.aws','.ssh','.codex',
    'auth.json','connection.json','memory.json','api_keys.json','storage_state.json',
    'local.settings.json','credentials.json','token.json','core.sqlite3'}
RESERVED = {'CON','PRN','AUX','NUL',*('COM'+str(i) for i in range(1,10)),*('LPT'+str(i) for i in range(1,10))}
SENSITIVE = re.compile(r'password|secret|credential|connection.?string|api.?key|access.?key|accountkey|authorization|bearer|sharedaccesssignature|(?<![a-z])token\s*[:=]|sk-[A-Za-z0-9_-]{12}|nvapi-|gsk_|AIza|eyJ[A-Za-z0-9_-]{20}',re.I)

class FileReadError(ValueError):
    """Safe, content-free boundary or capability failure."""

def safe_name(name: str, *, documents: bool = False) -> bool:
    lower=name.lower()
    return not (lower in PROTECTED or name.startswith('.') or any(word in lower for word in
        ('secret','credential','password','token','env_variables','postman','storage-state'))
        or Path(name).suffix.lower() not in (TEXT_EXTENSIONS | EXTRACTABLE_EXTENSIONS if documents else TEXT_EXTENSIONS))

def redact(line: str) -> str:
    if SENSITIVE.search(line) or re.search(r'https?://[^\s]+(?:@|\?)[^\s]*',line,re.I):
        return '[redacted sensitive line]'
    return line[:360]

def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400)

def identity(info):
    # Windows may finalize file creation time between stat() and fstat(). Compare
    # stable file identity, size and modification time instead of creation time.
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)

def decode_text(data: bytes):
    try:
        encoding='utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
        text=data.decode(encoding)
    except UnicodeError:raise FileReadError('Unsupported text encoding') from None
    if any(ord(c)<32 and c not in '\t\n\r' for c in text):raise FileReadError('Binary content is not text')
    return text,encoding

class LocalFiles:
    def __init__(self, root: Path, *, max_file_bytes: int = 1_048_576, include_documents: bool = False):
        if type(max_file_bytes) is not int or not 1<=max_file_bytes<=1_048_576:
            raise FileReadError('Invalid reader byte limit')
        original=Path(root).absolute()
        try:
            for parent in (original,*original.parents):
                if linked(parent.lstat()):raise FileReadError('Linked root unavailable')
            info=original.stat()
            if not stat.S_ISDIR(info.st_mode):raise FileReadError('Folder unavailable')
        except OSError:raise FileReadError('Folder unavailable') from None
        self.include_documents=include_documents
        self.root=original.resolve();self.root_id=(info.st_dev,info.st_ino);self.max_file_bytes=max_file_bytes

    def _path(self, name: str) -> Path:
        if not isinstance(name,str) or not name or len(name)>512 or any(c in name for c in '\\:<>"|?*'):
            raise FileReadError('Invalid relative file path')
        parts=name.split('/')
        for part in parts:
            lower=part.lower()
            if (part in {'','.','..'} or part.endswith((' ','.')) or any(ord(c)<32 for c in part)
                or lower in PROTECTED or lower.startswith('.env') or part.upper().split('.')[0] in RESERVED
                or any(word in lower for word in ('secret','credential','password','token','env_variables'))):
                raise FileReadError('Protected or invalid path')
        if not safe_name(parts[-1],documents=self.include_documents):raise FileReadError('Unsupported or protected file type')
        try:
            info=self.root.lstat()
            if linked(info) or (info.st_dev,info.st_ino)!=self.root_id:raise FileReadError('Folder identity changed')
            path=self.root
            for index,part in enumerate(parts):
                path=path/part;info=path.lstat()
                if linked(info):raise FileReadError('Linked path unavailable')
                if index<len(parts)-1 and not stat.S_ISDIR(info.st_mode):raise FileReadError('Invalid parent directory')
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:raise FileReadError('Regular unlinked file required')
            if not path.resolve().is_relative_to(self.root):raise FileReadError('Path outside folder')
            return path
        except OSError:raise FileReadError('File unavailable') from None

    def directory(self, name: str = '') -> Path:
        if not isinstance(name,str) or len(name)>512:raise FileReadError('Invalid directory')
        parts=name.split('/') if name else []
        path=self.root
        try:
            info=path.lstat()
            if linked(info) or (info.st_dev,info.st_ino)!=self.root_id:raise FileReadError('Folder identity changed')
            for part in parts:
                if (not part or part in {'.','..'} or part.startswith('.') or part.endswith((' ','.'))
                    or any(ord(c)<32 or c in '\\:<>"|?*' for c in part)
                    or part.lower() in PROTECTED or part.upper().split('.')[0] in RESERVED
                    or any(word in part.lower() for word in ('secret','credential','password','token','env_variables'))):
                    raise FileReadError('Protected or invalid directory')
                path=path/part;info=path.lstat()
                if linked(info) or not stat.S_ISDIR(info.st_mode):raise FileReadError('Directory unavailable')
            return path
        except OSError:raise FileReadError('Directory unavailable') from None

    def list_files(self, path: str = '') -> dict:
        directory=self.directory(path);entries=[];examined=0;limited=False
        try:
            with os.scandir(directory) as stream:
                for entry in stream:
                    examined+=1
                    if examined>1000 or len(entries)>=200:limited=True;break
                    name=entry.name;lower=name.lower()
                    if (name.startswith('.') or lower in PROTECTED or lower in {'dist','build','target','bin','obj','coverage','logs','reports','downloads'}
                        or any(word in lower for word in ('secret','credential','password','token','env_variables'))):continue
                    rel=(directory/name).relative_to(self.root).as_posix()
                    try:
                        if entry.is_dir(follow_symlinks=False):self.directory(rel);entries.append({'path':rel,'type':'directory'})
                        elif safe_name(name,documents=self.include_documents):self._path(rel);entries.append({'path':rel,'type':'file'})
                    except (OSError,FileReadError):continue
            self.directory(path)
        except OSError:raise FileReadError('Directory unavailable') from None
        return {'path':path,'entries':sorted(entries,key=lambda row:row['path']),'truncated':limited}

    def search_tree(self, query: str, path: str = '') -> dict:
        if not isinstance(query,str) or not query.strip() or len(query)>256:raise FileReadError('Invalid search query')
        self.directory(path);pending=deque([path]);matches=[];searched=0;used=0;complete=True;dirs=0;skipped=0
        deadline=time.monotonic()+3
        while pending:
            if dirs>=200 or searched>=1000 or used>=8_388_608 or time.monotonic()>deadline:complete=False;break
            folder=pending.popleft();listing=self.list_files(folder);dirs+=1;complete&=not listing['truncated']
            for entry in listing['entries']:
                if time.monotonic()>deadline or searched>=1000 or used>=8_388_608:complete=False;break
                if entry['type']=='directory':pending.append(entry['path']);continue
                try:
                    data,text,_encoding=self._text(entry['path']);used+=len(data);searched+=1
                except FileReadError:skipped+=1;continue
                for number,line in enumerate(text.splitlines(),1):
                    rendered=redact(line)
                    if rendered!='[redacted sensitive line]' and query.casefold() in line.casefold():
                        matches.append({'path':entry['path'],'line':number,'text':rendered,'sha256':hashlib.sha256(data).hexdigest()})
                        break
                if len(matches)>=12:complete=False;pending.clear();break
            if len(matches)>=12:break
        return {'query':query,'path':path,'matches':matches,'files_searched':searched,'files_skipped':skipped,'truncated':not complete}

    def read_bytes(self, name: str) -> bytes:
        path=self._path(name)
        try:
            before=path.stat()
            if before.st_size>self.max_file_bytes:raise FileReadError('File exceeds byte limit')
            with path.open('rb') as stream:
                opened=os.fstat(stream.fileno())
                if (identity(before)!=identity(opened) or not stat.S_ISREG(opened.st_mode)
                    or opened.st_nlink!=1 or opened.st_size>self.max_file_bytes):raise FileReadError('File identity changed')
                data=stream.read(self.max_file_bytes+1)
                after=os.fstat(stream.fileno())
            if len(data)>self.max_file_bytes:raise FileReadError('File exceeds byte limit')
            if identity(opened)!=identity(after) or identity(after)!=identity(self._path(name).stat()):
                raise FileReadError('File changed while reading')
            return data
        except OSError:raise FileReadError('File unavailable') from None

    def _text(self, name):
        if not safe_name(Path(name).name):raise FileReadError("Use document extraction for this format")
        data=self.read_bytes(name)
        text,encoding=decode_text(data)
        return data,text,encoding

    def read_text(self, name: str, *, start_line: int = 1, max_lines: int = 80) -> dict:
        if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=200:
            raise FileReadError('Invalid line range')
        data,text,encoding=self._text(name);lines=text.splitlines();end=min(len(lines),start_line-1+max_lines)
        selected=lines[start_line-1:end];rendered=[redact(line) for line in selected]
        return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'encoding':encoding,'total_lines':len(lines),
            'start_line':start_line if selected else None,'end_line':end if selected else None,
            'content':'\n'.join(rendered),'redacted':any(b=='[redacted sensitive line]' for b in rendered),
            'truncated':end<len(lines) or start_line>1 or any(len(line)>360 for line in selected)}

    def search_text(self, name: str, query: str, *, max_matches: int = 20) -> dict:
        if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:
            raise FileReadError('Invalid search request')
        data,text,encoding=self._text(name);matches=[];truncated=False
        for number,line in enumerate(text.splitlines(),1):
            value=redact(line)
            if value=='[redacted sensitive line]' or query.casefold() not in line.casefold():continue
            if len(matches)>=max_matches:truncated=True;break
            matches.append({'line':number,'text':value,'line_truncated':len(line)>360})
        return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'encoding':encoding,'matches':matches,'truncated':truncated}
