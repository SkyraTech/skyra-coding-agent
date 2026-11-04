"""Bounded XLSX named-table discovery via actual worksheet relationships."""
import io
import posixpath
import zipfile
from defusedxml import ElementTree as SafeTree
from defusedxml.common import DefusedXmlException
from .readers import FileReadError,redact

MAIN='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL='{http://schemas.openxmlformats.org/package/2006/relationships}'
RID='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
TYPE='http://schemas.openxmlformats.org/officeDocument/2006/relationships/'


def _target(owner,value,prefix):
    if not isinstance(value,str) or not value or '\\' in value or ':' in value:raise FileReadError('Invalid table relationship')
    result=posixpath.normpath(value.lstrip('/') if value.startswith('/') else posixpath.join(posixpath.dirname(owner),value))
    if not result.startswith(prefix) or not result.endswith('.xml'):raise FileReadError('Table relationship outside workbook')
    return result


def _discover(data):
    from .documents import validate_document
    from .spreadsheet import range_bounds
    validate_document(data,'workbook.xlsx')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        def parse(name):return SafeTree.fromstring(archive.read(name),forbid_dtd=True,forbid_entities=True,forbid_external=True)
        def relations(owner):
            name=posixpath.join(posixpath.dirname(owner),'_rels',posixpath.basename(owner)+'.rels')
            if name not in archive.namelist():return {}
            result={}
            for item in parse(name).findall(REL+'Relationship'):
                key=item.get('Id')
                if not key or key in result or item.get('TargetMode')=='External':raise FileReadError('Ambiguous table relationship')
                result[key]=item
            return result
        workbook='xl/workbook.xml';links=relations(workbook);tables=[];names=set()
        for sheet in parse(workbook).findall(MAIN+'sheets/'+MAIN+'sheet'):
            link=links.get(sheet.get(RID))
            if link is None or link.get('Type')!=TYPE+'worksheet':continue
            owner=_target(workbook,link.get('Target'),'xl/worksheets/');sheet_links=relations(owner)
            for part in parse(owner).findall(MAIN+'tableParts/'+MAIN+'tablePart'):
                link=sheet_links.get(part.get(RID))
                if link is None or link.get('Type')!=TYPE+'table':raise FileReadError('Unresolved table relationship')
                table=parse(_target(owner,link.get('Target'),'xl/tables/'))
                if table.tag!=MAIN+'table':raise FileReadError('Invalid table definition')
                name=table.get('displayName');ref=table.get('ref');title=sheet.get('name')
                if not isinstance(name,str) or not 1<=len(name)<=255 or any(ord(c)<32 for c in name) or name.casefold() in names or not isinstance(title,str):raise FileReadError('Invalid named table')
                range_bounds(ref,enforce_limit=False);names.add(name.casefold())
                if len(tables)>=20:return tables,True
                tables.append({'name':name,'sheet_name':title,'range':ref.upper()})
        return tables,False


def discover(data):
    try:return _discover(data)
    except FileReadError:raise
    except (KeyError,ValueError,OSError,zipfile.BadZipFile,SafeTree.ParseError,DefusedXmlException):
        raise FileReadError('Named tables could not be discovered safely') from None


def validate(tables,truncated):
    from .spreadsheet import range_bounds
    if type(tables) is not list or len(tables)>20 or type(truncated) is not bool:raise FileReadError('Invalid table catalogue')
    names=set()
    for item in tables:
        if type(item) is not dict or set(item)!={'name','sheet_name','range'} or any(not isinstance(v,str) for v in item.values()):raise FileReadError('Invalid table metadata')
        if not 1<=len(item['name'])<=255 or not 1<=len(item['sheet_name'])<=31 or item['name'].casefold() in names:raise FileReadError('Invalid table identity')
        range_bounds(item['range'],enforce_limit=False);names.add(item['name'].casefold())
        item['name']=redact(item['name']);item['sheet_name']=redact(item['sheet_name'])
