"""Local document boundary. No URI conversion, cloud service or executable plugins.

The worker is process-isolated for deadlines, not an OS security sandbox. Hosts
must select a trusted interpreter with this package and pinned parser dependencies.
"""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import zipfile
from .readers import FileReadError, redact, EXTRACTABLE_EXTENSIONS, IMAGE_EXTENSIONS
from .spreadsheet import selection as sheet_selection

MAX_BYTES=1_048_576

def validate_document(data: bytes, name: str):
    extension=Path(name).suffix.lower()
    if extension not in EXTRACTABLE_EXTENSIONS or not 1<=len(data)<=MAX_BYTES:
        raise FileReadError('Unsupported document or byte limit')
    if extension in IMAGE_EXTENSIONS:
        if not data.startswith(b'\x89PNG\r\n\x1a\n' if extension=='.png' else b'\xff\xd8\xff'):raise FileReadError('Image signature mismatch')
        return extension
    if extension=='.pdf':
        if not data.startswith(b'%PDF-'):raise FileReadError('Document signature mismatch')
        return extension
    if not data.startswith(b'PK\x03\x04'):raise FileReadError('Document signature mismatch')
    required={'.docx':'word/document.xml','.xlsx':'xl/workbook.xml','.pptx':'ppt/presentation.xml'}[extension]
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries=archive.infolist();names=set();expanded=0
            if len(entries)>2000:raise FileReadError('Document archive entry limit')
            for entry in entries:
                path=PurePosixPath(entry.filename);lower=entry.filename.lower()
                if (entry.filename in names or path.is_absolute() or '..' in path.parts
                    or '\\' in entry.filename or ':' in entry.filename or entry.flag_bits&1
                    or (entry.external_attr>>16)&0o170000==0o120000):
                    raise FileReadError('Unsafe document archive')
                names.add(entry.filename);expanded+=entry.file_size
                if expanded>16_777_216 or entry.file_size>4_194_304 or entry.file_size>max(1024,entry.compress_size)*200:
                    raise FileReadError('Document expansion limit')
                if any(part in lower for part in ('vbaproject','/embeddings/','activex','externallinks/')):
                    raise FileReadError('Active or embedded document content unsupported')
                if lower.endswith(('.xml','.rels')):
                    content=archive.read(entry)
                    # Detect declarations even in UTF-16 XML, before parser ingestion.
                    normalized=content.replace(b'\x00',b'').upper()
                    if b'<!DOCTYPE' in normalized or b'<!ENTITY' in normalized:
                        raise FileReadError('Document XML declarations unsupported')
                    if lower.endswith('.rels'):
                        from defusedxml import ElementTree
                        for rel in ElementTree.fromstring(content):
                            if rel.attrib.get('TargetMode','').lower()=='external' and not rel.attrib.get('Type','').endswith('/hyperlink'):
                                raise FileReadError('External document resources unsupported')
            if required not in names or '[Content_Types].xml' not in names:
                raise FileReadError('Document package type mismatch')
    except FileReadError:raise
    except Exception:raise FileReadError('Invalid document archive') from None
    return extension

def page_window(extension: str, start_page: int | None, max_pages: int | None) -> dict | None:
    if start_page is None and max_pages is None:return None
    if extension!='.pdf' or type(start_page) is not int or not 1<=start_page<=1_000_000 or type(max_pages) is not int or not 1<=max_pages<=2:
        raise FileReadError('Invalid PDF page window')
    return {'start_page':start_page,'max_pages':max_pages}

class DocumentReader:
    def __init__(self, python=None):
        self.python=python or os.environ.get('SKYRA_FILE_READER_PYTHON')

    def _extract(self,data:bytes,name:str,*,start_page=None,max_pages=None,sheet_name=None,cell_range=None):
        extension=validate_document(data,name)
        window=page_window(extension,start_page,max_pages)
        sheet=sheet_selection(extension,sheet_name,cell_range)
        if not self.python or not Path(self.python).is_absolute() or not Path(self.python).is_file():
            raise FileReadError('Local document reader is not configured')
        request=json.dumps({'extension':extension,'data':__import__('base64').b64encode(data).decode(),'page_window':window,'sheet_selection':sheet}).encode()
        try:
            result=subprocess.run([str(self.python),'-I','-m','skyra_file_skills.document_worker'],
                input=request,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                env={key:value for key,value in os.environ.items() if key.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','PATH','SKYRA_OCR_EXECUTABLE'}})
            if result.returncode or len(result.stdout)>600_000:raise FileReadError('Document extraction unavailable')
            extracted=json.loads(result.stdout)
            if extracted.get('error'):raise FileReadError('Document could not be extracted safely')
            units=extracted['units'];warnings=extracted['warnings']
            if not isinstance(units,list) or len(units)>500 or not isinstance(warnings,list) or len(warnings)>101 or any(not isinstance(w,str) or len(w)>2000 for w in warnings):raise ValueError()
            for unit in units:
                if set(unit)!={'locator','text'} or not all(isinstance(v,str) and len(v)<=2000 for v in unit.values()):raise ValueError()
        except subprocess.TimeoutExpired:raise FileReadError('Document extraction deadline exceeded') from None
        except FileReadError:raise
        except Exception:raise FileReadError('Document extraction unavailable') from None
        coverage=extracted.get('page_window')
        if extension=='.pdf':
            expected=window or {'start_page':1,'max_pages':100}
            fields={'total_pages','requested_start_page','requested_max_pages','start_page','end_page','pages_examined','window_complete','next_page'}
            if type(coverage) is not dict or set(coverage)!=fields:raise FileReadError('Invalid document page coverage')
            total=coverage['total_pages'];pages=coverage['pages_examined']
            if type(total) is not int or total<0 or type(pages) is not list or len(pages)>expected['max_pages'] or type(coverage['window_complete']) is not bool:
                raise FileReadError('Invalid document page coverage')
            for field in ('requested_start_page','requested_max_pages','start_page','end_page'):
                if coverage[field] is not None and type(coverage[field]) is not int:raise FileReadError('Invalid page metadata type')
            if coverage['requested_start_page']!=expected['start_page'] or coverage['requested_max_pages']!=expected['max_pages']:
                raise FileReadError('Document page window changed')
            if any(type(page) is not int or not expected['start_page']<=page<=min(total,expected['start_page']+expected['max_pages']-1) for page in pages):
                raise FileReadError('Document page evidence outside requested window')
            if pages!=list(range(expected['start_page'],expected['start_page']+len(pages))) or coverage['start_page']!=(pages[0] if pages else None) or coverage['end_page']!=(pages[-1] if pages else None):
                raise FileReadError('Invalid document page order')
            count=max(0,min(total-expected['start_page']+1,expected['max_pages']))
            if coverage['window_complete'] and (not count or len(pages)!=count):raise FileReadError('Incomplete document window')
            next_page=coverage['next_page']
            if next_page is not None and (type(next_page) is not int or not 1<=next_page<=total):raise FileReadError('Invalid next page')
        elif coverage is not None:raise FileReadError('Unexpected document page coverage')
        workbook=extracted.get('workbook')
        if extension=='.xlsx':
            from .spreadsheet import validate_metadata
            workbook=validate_metadata(workbook,sheet)
        elif workbook is not None:raise FileReadError('Unexpected workbook metadata')
        return extension,units,warnings,bool(extracted.get('truncated')),coverage,workbook

    def read(self,data:bytes,name:str,*,start_line=1,max_lines=16,start_page=None,max_pages=None,sheet_name=None,cell_range=None):
        if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=200:
            raise FileReadError('Invalid document range')
        extension,units,warnings,limited,coverage,workbook=self._extract(data,name,start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range)
        selected=units[start_line-1:start_line-1+max_lines]
        rows=[{'extracted_line':start_line+index,'locator':redact(unit['locator']),'text':redact(unit['text'])} for index,unit in enumerate(selected)]
        return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'format':extension[1:],
            'line_basis':'extracted units, not original source lines','page_window':coverage,'workbook':workbook,'total_lines':len(units),
            'start_line':start_line if rows else None,'end_line':start_line+len(rows)-1 if rows else None,
            'units':rows,'content':'\n'.join(row['locator']+': '+row['text'] for row in rows),
            'warnings':warnings,'redacted':any('[redacted sensitive line]' in str(row) for row in rows),
            'truncated':limited or any(len(unit['text'])>360 or len(unit['locator'])>360 for unit in selected) or start_line>1 or start_line-1+max_lines<len(units)}


    def search(self,data:bytes,name:str,query:str,*,max_matches=12,start_page=None,max_pages=None,sheet_name=None,cell_range=None):
        if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:
            raise FileReadError('Invalid document search')
        extension,units,warnings,limited,coverage,workbook=self._extract(data,name,start_page=start_page,max_pages=max_pages,sheet_name=sheet_name,cell_range=cell_range)
        matches=[];examined=0;digest=hashlib.sha256(data).hexdigest()
        for number,unit in enumerate(units,1):
            examined+=1
            text=redact(unit['text']);locator=redact(unit['locator'])
            limited=limited or len(unit['text'])>360 or len(unit['locator'])>360
            if text=='[redacted sensitive line]' or locator=='[redacted sensitive line]' or query.casefold() not in text.casefold():continue
            if len(matches)>=max_matches:limited=True;break
            matches.append({'path':name,'sha256':digest,'extracted_line':number,'locator':locator,'text':text})
        return {'path':name,'sha256':digest,'format':extension[1:],'line_basis':'extracted units, not original source lines',
            'page_window':coverage,'workbook':workbook,'matches':matches,'warnings':warnings,'truncated':limited,'coverage':'bounded extracted units','units_searched':examined,'units_available':len(units)}
