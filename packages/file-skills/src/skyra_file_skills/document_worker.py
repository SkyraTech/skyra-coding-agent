"""Private stdin/JSON worker; no user-provided filenames, imports or commands."""
import base64
import io
import json
import sys
import os
from pathlib import Path
from .documents import validate_document, page_window
from .spreadsheet import selection as sheet_selection

def extract(data,extension,window=None,sheet=None):
    if window is not None:window=page_window(extension,window.get("start_page"),window.get("max_pages"))
    units=[];warnings=[];truncated=False;coverage=None
    def add(locator,text):
        nonlocal truncated
        text=str(text)
        if not text.strip():return
        if len(units)>=500:truncated=True;return
        if len(text)>2000:truncated=True
        units.append({'locator':locator[:2000],'text':text[:2000]})
    if extension in {'.png','.jpg','.jpeg'}:
        from .image_ocr import extract_image
        return extract_image(data,extension)
    stream=io.BytesIO(data)
    if extension=='.pdf':
        from pypdf import PdfReader
        reader=PdfReader(stream,strict=True)
        if reader.is_encrypted:raise ValueError()
        root=reader.trailer['/Root']
        names=root.get('/Names',{})
        if hasattr(names,'get_object'):names=names.get_object()
        if any(key in root for key in ('/OpenAction','/AA')) or any(key in names for key in ('/EmbeddedFiles','/JavaScript')):raise ValueError()
        warnings.append('Text extraction only; page layout and images are not visually interpreted.')
        total=len(reader.pages);start=(window['start_page']-1) if window else 0
        requested=window['max_pages'] if window else 100
        end=min(total,start+requested);examined=[];missed=[];window_incomplete=False
        if start>=total:
            warnings.append('Requested page window is outside this PDF; no page was read.');truncated=True;window_incomplete=True
        ocr_pages=0
        for number in range(start,end):
            if len(units)>=500:truncated=True;window_incomplete=True;missed.append(number+1);break
            page=reader.pages[number];examined.append(number+1)
            if '/AA' in page:raise ValueError()
            text=page.extract_text() or ''
            if not text.strip():
                if not os.environ.get('SKYRA_OCR_EXECUTABLE'):
                    warnings.append('Page '+str(number+1)+' has no extractable text; local OCR is not configured.');truncated=True;window_incomplete=True;missed.append(number+1)
                elif ocr_pages>=2:
                    warnings.append('Page '+str(number+1)+' skipped: two-page OCR limit reached.');truncated=True;window_incomplete=True;missed.append(number+1)
                else:
                    ocr_pages+=1
                    try:
                        from .pdf_ocr import extract_page
                        result=extract_page(data,number)
                        for unit in result['units']:add(unit['locator'],unit['text'])
                        warnings.extend(result['warnings']);truncated=truncated or result['truncated']
                    except Exception:
                        warnings.append('Page '+str(number+1)+' OCR unavailable or failed within local limits.');truncated=True;window_incomplete=True;missed.append(number+1)
            for line,text in enumerate(text.splitlines(),1):
                add('page '+str(number+1)+', text line '+str(line),text)
                if len(units)>=500:truncated=True;break
        if truncated:window_incomplete=True
        next_page=missed[0] if missed else end+1 if end<total else None
        coverage={'total_pages':total,'requested_start_page':start+1,'requested_max_pages':requested,
            'start_page':examined[0] if examined else None,'end_page':examined[-1] if examined else None,
            'pages_examined':examined,'window_complete':not window_incomplete,'next_page':next_page}
        if start>0 or end<total:
            truncated=True;warnings.append('Only the requested PDF page window was examined; other pages are outside this evidence.')
    elif extension=='.docx':
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        document=Document(stream)
        warnings.append('Body text/tables only; page numbers, images, headers, footers and tracked changes are not interpreted.')
        for number,item in enumerate(document.iter_inner_content(),1):
            if len(units)>=500:truncated=True;break
            if isinstance(item,Paragraph):add('body block '+str(number)+', paragraph',item.text)
            elif isinstance(item,Table):
                for rownum,row in enumerate(item.rows,1):
                    for colnum,cell in enumerate(row.cells,1):
                        add(f'body block {number}, table row {rownum} cell {colnum}',cell.text)
                        if len(units)>=500:break
                    if len(units)>=500:truncated=True;break
    elif extension=='.xlsx':
        from .spreadsheet import extract as extract_spreadsheet
        return extract_spreadsheet(data,sheet)
    elif extension=='.pptx':
        from pptx import Presentation
        presentation=Presentation(stream)
        warnings.append('Slide text/tables only; images, charts, grouped shapes, speaker notes and animation are not interpreted.')
        for number,slide in enumerate(presentation.slides,1):
            if number>100 or len(units)>=500:truncated=True;break
            for shape_number,shape in enumerate(slide.shapes,1):
                if shape.has_text_frame:add(f'slide {number}, shape {shape_number}',shape.text)
                if shape.has_table:
                    for r,row in enumerate(shape.table.rows,1):
                        for c,cell in enumerate(row.cells,1):add(f'slide {number}, table {shape_number}, row {r} cell {c}',cell.text)
                if len(units)>=500:truncated=True;break
    return {'units':units,'warnings':warnings[:101],'truncated':truncated,'page_window':coverage}

def main():
    try:
        from .worker_limits import apply_limits
        apply_limits()
        request=json.loads(sys.stdin.buffer.read(1_400_000))
        data=base64.b64decode(request['data'],validate=True);extension=request['extension']
        validate_document(data,'document'+extension)
        if set(request)-{'extension','data','page_window','sheet_selection'}:raise ValueError('Invalid worker request')
        window=request.get('page_window')
        if window is not None and (type(window) is not dict or set(window)!={'start_page','max_pages'}):raise ValueError('Invalid page window')
        if window is not None:
            if type(window['start_page']) is not int or type(window['max_pages']) is not int:raise ValueError('Invalid page fields')
            window=page_window(extension,window['start_page'],window['max_pages'])
        sheet=request.get('sheet_selection')
        if sheet is not None:
            if type(sheet) is not dict or set(sheet)!={'sheet_name','cell_range'} or not isinstance(sheet['sheet_name'],str) or not isinstance(sheet['cell_range'],str):raise ValueError('Invalid worksheet request')
            sheet=sheet_selection(extension,sheet['sheet_name'],sheet['cell_range'])
        ocr_command=None
        if extension in {'.png','.jpg','.jpeg'} or extension=='.pdf' and os.environ.get('SKYRA_OCR_EXECUTABLE'):
            from PIL import Image,ImageOps
            from .image_ocr import command
            ocr_command=command()
        def audit(event,args):
            if event=='subprocess.Popen' and ocr_command is not None and args[0]==ocr_command[0] and args[1] in (ocr_command,__import__('subprocess').list2cmdline(ocr_command)) and args[2]==str(Path(ocr_command[0]).parent):return
            if event.startswith(('socket.','subprocess.')) or event in {'os.system','os.exec','os.posix_spawn','ctypes.dlopen'}:
                raise PermissionError('Document worker operation blocked')
        # Import native parser dependencies before blocking later dynamic loading.
        if extension=='.docx':import docx
        elif extension=='.xlsx':import openpyxl
        elif extension=='.pptx':import pptx
        elif extension=='.pdf':
            import pypdf
            if ocr_command is not None:import pypdfium2
        sys.addaudithook(audit)
        result=extract(data,extension,window,sheet)
    except Exception:result={'error':'Extraction failed'}
    sys.stdout.write(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':main()
