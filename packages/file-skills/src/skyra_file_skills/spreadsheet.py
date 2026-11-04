"""Bounded XLSX selection and local openpyxl adapter; no formula execution."""
import io
import re
from .readers import FileReadError, redact

def range_bounds(value: str, *, enforce_limit: bool = True) -> tuple[int,int,int,int]:
    if not isinstance(value,str) or len(value)>32:raise FileReadError('Invalid cell range')
    match=re.fullmatch(r'([A-Za-z]{1,3})([1-9][0-9]{0,6})(?::([A-Za-z]{1,3})([1-9][0-9]{0,6}))?',value)
    if not match:raise FileReadError('Use a bounded A1 cell or rectangular range')
    def column(text: str) -> int:
        number=0
        for character in text.upper():number=number*26+ord(character)-64
        return number
    c1,r1,c2,r2=match.groups();left=column(c1);top=int(r1);right=column(c2 or c1);bottom=int(r2 or r1)
    if not 1<=left<=right<=16384 or not 1<=top<=bottom<=1048576:
        raise FileReadError('Cell range exceeds spreadsheet bounds')
    if enforce_limit and (bottom-top+1>200 or right-left+1>50 or (bottom-top+1)*(right-left+1)>500):
        raise FileReadError('Cell range exceeds extraction limit')
    return left,top,right,bottom

def selection(extension: str,sheet_name: str | None,cell_range: str | None) -> dict | None:
    if sheet_name is None and cell_range is None:return None
    if extension!='.xlsx' or not isinstance(sheet_name,str) or not sheet_name.strip() or len(sheet_name)>31 or any(ord(c)<32 or c in '[]:*?/\\' for c in sheet_name):
        raise FileReadError('A valid XLSX worksheet name is required')
    cell_range='A1:T25' if cell_range is None else cell_range
    range_bounds(cell_range)
    return {'sheet_name':sheet_name,'cell_range':cell_range.upper()}

def extract(data: bytes,scope: dict | None) -> dict:
    from openpyxl import load_workbook
    from .table_catalogue import discover
    tables,tables_truncated=discover(data)
    workbook=load_workbook(io.BytesIO(data),read_only=True,data_only=False,keep_links=False)
    units=[];warnings=['Cell values/formula text only; formulas are not evaluated. Charts, images, formatting and cached results are not interpreted.']
    limited=False;examined=0;sheet_count=0;selected=None
    try:
        sheets=[{'name':sheet.title,'state':sheet.sheet_state,'max_row':sheet.max_row,'max_column':sheet.max_column} for sheet in workbook.worksheets[:20]]
        if scope is not None:
            selected={'requested_sheet':scope['sheet_name'],'requested_range':scope['cell_range'],
                'sheet_name':None,'sheet_state':None,'range':None,'cells_examined':0,'nonempty_cells':0,'formula_cells':0,'range_complete':False}
            if scope['sheet_name'] not in workbook.sheetnames:
                warnings.append('Requested worksheet is unavailable; no other worksheet was read.');limited=True;targets=[]
            else:
                sheet=workbook[scope['sheet_name']];targets=[sheet]
                selected.update(sheet_name=sheet.title,sheet_state=sheet.sheet_state,range=scope['cell_range'])
                if sheet.sheet_state!='visible':warnings.append('The explicitly selected worksheet is hidden; its hidden state is retained in metadata.')
            warnings.append('Only the selected worksheet range was examined; other workbook cells are outside this evidence.')
        else:targets=workbook.worksheets[:20]
        for sheet in targets:
            sheet_count+=1
            if scope is not None:left,top,right,bottom=range_bounds(scope['cell_range'])
            else:
                left,top=1,1;right=min(sheet.max_column or 100,100);bottom=min(sheet.max_row or 2000,2000)
                if (sheet.max_column or 0)>100 or (sheet.max_row or 0)>2000:limited=True
                if sheet.sheet_state!='visible':warnings.append('Legacy extraction includes a hidden worksheet; inspect worksheet state before drawing conclusions.')
            before=examined;expected=(right-left+1)*(bottom-top+1)
            for row in sheet.iter_rows(min_row=top,max_row=bottom,min_col=left,max_col=right):
                for cell in row:
                    if examined>=500:limited=True;break
                    examined+=1
                    if selected is not None:selected['cells_examined']+=1
                    if cell.value is None:continue
                    if selected is not None:
                        selected['nonempty_cells']+=1
                        if cell.data_type=='f':selected['formula_cells']+=1
                    value=str(cell.value)
                    if len(value)>2000:limited=True
                    units.append({'locator':'sheet '+sheet.title+', cell '+cell.coordinate,'text':value[:2000]})
                if examined>=500:break
            if examined-before<expected:limited=True
            if selected is not None:
                selected['range_complete']=selected['cells_examined']==(right-left+1)*(bottom-top+1) and not limited
            if examined>=500:
                if sheet_count<len(targets):limited=True
                break
        if scope is None and len(workbook.worksheets)>20:limited=True
        if scope is None and limited:warnings.append('Legacy workbook extraction is partial; select a named worksheet and small cell range for later evidence.')
        metadata={'total_sheets':len(workbook.worksheets),'sheets':sheets,'sheets_truncated':len(workbook.worksheets)>20,
                  'selection':selected,'cells_examined':examined,'sheets_examined':sheet_count,'tables':tables,'tables_truncated':tables_truncated}
        # A selected range is never a claim about the whole workbook.
        return {'units':units,'warnings':warnings,'truncated':limited or scope is not None,'workbook':metadata}
    finally:workbook.close()


def validate_metadata(workbook: object,sheet: dict | None) -> dict:
    if type(workbook) is not dict or set(workbook)!={'total_sheets','sheets','sheets_truncated','selection','cells_examined','sheets_examined','tables','tables_truncated'}:raise FileReadError('Invalid workbook metadata')
    if type(workbook['total_sheets']) is not int or workbook['total_sheets']<0 or type(workbook['sheets']) is not list or len(workbook['sheets'])>20 or type(workbook['sheets_truncated']) is not bool:raise FileReadError('Invalid worksheet catalogue')
    if any(type(workbook[field]) is not int or not 0<=workbook[field]<=500 for field in ('cells_examined','sheets_examined')):raise FileReadError('Invalid workbook coverage')
    for item in workbook['sheets']:
        if type(item) is not dict or set(item)!={'name','state','max_row','max_column'} or not isinstance(item['name'],str) or len(item['name'])>31 or not isinstance(item['state'],str) or item['state'] not in {'visible','hidden','veryHidden'}:raise FileReadError('Invalid worksheet metadata')
        for field in ('max_row','max_column'):
            if item[field] is not None and (type(item[field]) is not int or item[field]<0):raise FileReadError('Invalid worksheet dimensions')
    if len(workbook['sheets'])!=min(20,workbook['total_sheets']) or workbook['sheets_truncated']!=(workbook['total_sheets']>20):raise FileReadError('Incomplete worksheet catalogue')
    if len({item['name'] for item in workbook['sheets']})!=len(workbook['sheets']):raise FileReadError('Ambiguous worksheet catalogue')
    current=workbook['selection']
    if sheet is None:
        if current is not None:raise FileReadError('Unexpected worksheet selection')
    else:
        fields={'requested_sheet','requested_range','sheet_name','sheet_state','range','cells_examined','nonempty_cells','formula_cells','range_complete'}
        if type(current) is not dict or set(current)!=fields or current['requested_sheet']!=sheet['sheet_name'] or current['requested_range']!=sheet['cell_range']:raise FileReadError('Worksheet scope changed')
        left,top,right,bottom=range_bounds(sheet['cell_range']);count=(right-left+1)*(bottom-top+1)
        for field in ('cells_examined','nonempty_cells','formula_cells'):
            if type(current[field]) is not int or not 0<=current[field]<=count:raise FileReadError('Invalid range coverage')
        if not current['formula_cells']<=current['nonempty_cells']<=current['cells_examined'] or type(current['range_complete']) is not bool:raise FileReadError('Invalid cell counts')
        if current['sheet_name'] is None:
            if any(current[field] is not None for field in ('sheet_state','range')) or current['cells_examined'] or current['range_complete']:raise FileReadError('Invalid missing worksheet evidence')
        elif current['sheet_name']!=sheet['sheet_name'] or current['range']!=sheet['cell_range'] or not isinstance(current['sheet_state'],str) or current['sheet_state'] not in {'visible','hidden','veryHidden'}:raise FileReadError('Worksheet scope changed')
        if workbook['cells_examined']!=current['cells_examined'] or workbook['sheets_examined']!=(0 if current['sheet_name'] is None else 1):raise FileReadError('Worksheet coverage changed')
        if current['range_complete'] and current['cells_examined']!=count:raise FileReadError('Incomplete range evidence')
    from .table_catalogue import validate
    validate(workbook['tables'],workbook['tables_truncated'])
    # Names are untrusted text too. Do not expose sensitive names via metadata.
    for item in workbook['sheets']:item['name']=redact(item['name'])
    if current:
        current['requested_sheet']=redact(current['requested_sheet'])
        if current['sheet_name'] is not None:current['sheet_name']=redact(current['sheet_name'])
    return workbook
