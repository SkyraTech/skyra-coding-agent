"""Record-aware CSV evidence using the standard parser; never evaluate cells."""
import csv
import hashlib
import io
import json
from pathlib import Path
from .readers import FileReadError, decode_text, redact


def selection(value):
    allowed={'start_record','max_records','columns','delimiter','has_header'}
    if type(value) is not dict or set(value)-allowed:raise FileReadError('Invalid CSV selection')
    result={'start_record':1,'max_records':10,'columns':None,'delimiter':',','has_header':True,**value}
    if type(result['start_record']) is not int or not 1<=result['start_record']<=10000:raise FileReadError('Invalid CSV record offset')
    if type(result['max_records']) is not int or not 1<=result['max_records']<=20:raise FileReadError('Invalid CSV record count')
    if not isinstance(result['delimiter'],str) or result['delimiter'] not in {',',';','\t','|'} or type(result['has_header']) is not bool:raise FileReadError('Invalid CSV dialect')
    columns=result['columns']
    if columns is not None:
        if type(columns) is not list or not 1<=len(columns)<=25 or any(type(c) is not int or not 1<=c<=100 for c in columns) or len(set(columns))!=len(columns):raise FileReadError('Invalid CSV columns')
        result['columns']=sorted(columns)
    return result


def _evidence(data,name,csv_selection):
    scope=selection(csv_selection)
    if Path(name).suffix.lower()!='.csv' or type(data) is not bytes or not 0<len(data)<=1_048_576:raise FileReadError('CSV selector requires bounded CSV bytes')
    text,_=decode_text(data);reader=csv.reader(io.StringIO(text,newline=''),delimiter=scope['delimiter'],strict=True)
    units=[];headers=[];scanned=0;cells=0;selected=0;complete=True;next_record=None;last_line=0
    requested_end=scope['start_record']+scope['max_records']-1
    columns=scope['columns'];width=None
    try:
        if scope['has_header']:
            headers=next(reader,[]);last_line=reader.line_num
            if len(headers)>100 or any(len(cell)>32768 for cell in headers):raise FileReadError('CSV header exceeds limits')
            width=len(headers)
        for record,row in enumerate(reader,1):
            scanned+=1;cells+=len(row)
            if scanned>10000 or cells>100000:complete=False;break
            if len(row)>100 or any(len(cell)>32768 for cell in row):raise FileReadError('CSV record exceeds limits')
            first_line=last_line+1;last_line=reader.line_num
            if width is None:width=len(row)
            if record<scope['start_record']:continue
            if record>requested_end:next_record=record;break
            selected+=1
            chosen=columns if columns is not None else list(range(1,min(width,25)+1))
            if columns is None and len(row)>len(chosen):complete=False
            for column in chosen:
                header=headers[column-1] if column<=len(headers) else None
                missing=column>len(row)
                raw=row[column-1] if not missing else ''
                protected=header is not None and redact(header+':')=='[redacted sensitive line]'
                rendered='[redacted sensitive line]' if protected else redact(json.dumps(raw,ensure_ascii=False))
                if len(json.dumps(raw,ensure_ascii=False))>360 or (header is not None and len(header)>360):complete=False
                units.append({'locator':f'CSV record {record}, column {column}, source lines {first_line}-{last_line}',
                              'record':record,'column':column,'header':redact(header) if header is not None else None,
                              'missing':missing,'text':'[missing cell]' if missing else rendered})
    except (csv.Error,UnicodeError):raise FileReadError('CSV could not be parsed safely') from None
    # Empty/out-of-range requests do not fall back to earlier records.
    metadata={**scope,'records_returned':selected,'records_scanned':scanned,'next_record':next_record,
              'selection_complete':complete,'header_columns':len(headers),'total_records_known':None}
    warnings=['CSV record/cell evidence; quoted multiline values are one record. Record numbers exclude the header when has_header is true.',
              'Only selected records/columns are evidence. Cells remain text; formulas are not evaluated. No dialect/header inference.']
    if not selected:warnings.append('No records in the requested window; no other records were returned.')
    if not complete:warnings.append('Some columns, values or later records are outside bounded evidence; narrow the selection.')
    return units,metadata,warnings


def read(data,name,*,csv_selection,start_line=1,max_lines=16):
    if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=16:raise FileReadError('Invalid CSV evidence range')
    units,scope,warnings=_evidence(data,name,csv_selection)
    rows=[{'extracted_line':start_line+i,**unit} for i,unit in enumerate(units[start_line-1:start_line-1+max_lines])]
    return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'format':'csv',
            'line_basis':'extracted units, not original source lines','csv_selection':scope,'total_lines':len(units),
            'start_line':start_line if rows else None,'end_line':start_line+len(rows)-1 if rows else None,
            'units':rows,'content':'\n'.join(row['locator']+': '+row['text'] for row in rows),'warnings':warnings,
            'truncated':True}


def search(data,name,query,*,csv_selection,max_matches=12):
    if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:raise FileReadError('Invalid CSV search')
    units,scope,warnings=_evidence(data,name,csv_selection);matches=[];limited=False;digest=hashlib.sha256(data).hexdigest()
    for number,unit in enumerate(units,1):
        if unit['missing'] or unit['text']=='[redacted sensitive line]' or query.casefold() not in unit['text'].casefold():continue
        if len(matches)>=max_matches:limited=True;break
        matches.append({'path':name,'sha256':digest,'extracted_line':number,**unit})
    return {'path':name,'sha256':digest,'format':'csv','line_basis':'extracted units, not original source lines',
            'csv_selection':scope,'matches':matches,'warnings':warnings,'truncated':True,
            'matches_truncated':limited,'coverage':'bounded selected CSV records/columns','units_available':len(units)}
