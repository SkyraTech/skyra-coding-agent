"""Validated Word authoring. Returns new bytes and never overwrites an input path."""
import hashlib
import io
import re
from ...documents import validate_document

STYLES={'Title','Heading 1','Heading 2','Heading 3','Normal','List Bullet','List Number'}
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def fields(value,allowed,required=()):
    if not isinstance(value,dict) or set(value)-set(allowed) or set(required)-set(value):raise ValueError('Invalid authoring specification')


def string(value,limit=4000):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 and c not in '\n\t\r' for c in value):raise ValueError('Invalid document text')
    return value


def number(value,low,high):
    if type(value) not in (int,float) or not low<=value<=high:raise ValueError('Invalid document measurement')
    return value


def rgb(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-fA-F]{6}',value):raise ValueError('Invalid document color')
    return value.upper()


def family(value):
    value=string(value,80)
    if not value or any(c in value for c in '/\\:<>{}'):raise ValueError('Invalid font family')
    return value


def runs(value):
    if not isinstance(value,list) or not 1<=len(value)<=100:raise ValueError('Invalid paragraph runs')
    for item in value:
        fields(item,{'text','bold','italic','underline','font_family','size_pt','color'},{'text'});string(item['text'])
        for key in ('bold','italic','underline'):
            if key in item and type(item[key]) is not bool:raise ValueError('Invalid font toggle')
        if 'font_family' in item:family(item['font_family'])
        if 'size_pt' in item:number(item['size_pt'],6,72)
        if 'color' in item:rgb(item['color'])


def add_runs(paragraph,values):
    from docx.shared import Pt,RGBColor
    runs(values)
    for item in values:
        run=paragraph.add_run(item['text'])
        for key in ('bold','italic','underline'):
            if key in item:setattr(run,key,item[key])
        if 'font_family' in item:run.font.name=item['font_family']
        if 'size_pt' in item:run.font.size=Pt(item['size_pt'])
        if 'color' in item:run.font.color.rgb=RGBColor.from_string(rgb(item['color']))


def save(document):
    output=io.BytesIO();document.save(output);data=output.getvalue();validate_document(data,'output.docx');return data


def validate_create_spec(spec):
    """Pure admission validation shared by all callers; no document construction."""
    fields(spec,{'schema_version','title','theme','blocks'},{'schema_version','title','blocks'})
    if type(spec['schema_version']) is not int or spec['schema_version']!=1:raise ValueError('Unsupported specification version')
    title=string(spec['title'],200)
    if not title.strip():raise ValueError('Document title required')
    theme=spec.get('theme',{});fields(theme,{'font_family','body_size_pt','accent_color','margin_mm'})
    font=family(theme.get('font_family','Arial'));size=number(theme.get('body_size_pt',11),8,24);accent=rgb(theme.get('accent_color','2457C5'));margin=number(theme.get('margin_mm',22),10,40)
    blocks=spec['blocks']
    if not isinstance(blocks,list) or len(blocks)>200:raise ValueError('Document block limit')
    total=len(title);run_count=0
    # Validate all content before constructing output.
    for block in blocks:
        if not isinstance(block,dict):raise ValueError('Invalid document block')
        if block.get('kind')=='paragraph':
            fields(block,{'kind','style','runs'},{'kind','runs'});runs(block['runs'])
            if block.get('style','Normal') not in STYLES:raise ValueError('Unsupported paragraph style')
            total+=sum(len(run['text']) for run in block['runs']);run_count+=len(block['runs'])
        elif block.get('kind')=='table':
            fields(block,{'kind','headers','rows'},{'kind','headers','rows'})
            headers=block['headers'];rows=block['rows']
            if not isinstance(headers,list) or not 1<=len(headers)<=12 or not isinstance(rows,list) or len(rows)>100 or (len(rows)+1)*len(headers)>1000:raise ValueError('Table size limit')
            for row in [headers,*rows]:
                if not isinstance(row,list) or len(row)!=len(headers):raise ValueError('Table columns changed')
                for value in row:total+=len(string(value,1000))
        else:raise ValueError('Unsupported document block')
    if total>100000 or run_count>2000:raise ValueError('Document content limit')
    return title,font,size,accent,margin,blocks


def create_word(spec):
    title,font,size,accent,margin,blocks=validate_create_spec(spec)
    from docx import Document
    from docx.shared import Pt,Mm,RGBColor
    document=Document();document.core_properties.title=title
    # Make inherited theme fonts agree with the selected brand, not only direct
    # style attributes. Otherwise table/body runs can still render in Calibri.
    from docx.opc.constants import RELATIONSHIP_TYPE
    from lxml import etree
    theme_part=document.part.part_related_by(RELATIONSHIP_TYPE.THEME)
    theme_xml=etree.fromstring(theme_part.blob,parser=etree.XMLParser(resolve_entities=False,no_network=True))
    a='{http://schemas.openxmlformats.org/drawingml/2006/main}'
    for group in ('majorFont','minorFont'):
        latin=theme_xml.find('.//'+a+'fontScheme/'+a+group+'/'+a+'latin')
        if latin is not None:latin.set('typeface',font)
    accent_node=theme_xml.find('.//'+a+'clrScheme/'+a+'accent1/'+a+'srgbClr')
    if accent_node is not None:accent_node.set('val',accent)
    theme_part._blob=etree.tostring(theme_xml,xml_declaration=True,encoding='UTF-8',standalone=True)
    section=document.sections[0];section.page_width=Mm(210);section.page_height=Mm(297)
    section.top_margin=section.bottom_margin=section.left_margin=section.right_margin=Mm(margin)
    normal=document.styles['Normal'];normal.font.name=font;normal.font.size=Pt(size);normal.paragraph_format.space_after=Pt(6)
    for label in ('Title','Heading 1','Heading 2','Heading 3'):
        style=document.styles[label];style.font.name=font;style.font.color.rgb=RGBColor.from_string('000000' if label=='Title' else accent)
        style.font.size=Pt({'Title':22,'Heading 1':16,'Heading 2':13,'Heading 3':12}[label]);style.paragraph_format.keep_with_next=True
    document.add_paragraph(title,'Title')
    for block in blocks:
        if block['kind']=='paragraph':add_runs(document.add_paragraph(style=block.get('style','Normal')),block['runs'])
        else:
            table=document.add_table(rows=1,cols=len(block['headers']));table.style='Table Grid'
            for cell,value in zip(table.rows[0].cells,block['headers']):cell.text=value;cell.paragraphs[0].runs[0].bold=True
            for values in block['rows']:
                for cell,value in zip(table.add_row().cells,values):cell.text=value
    return save(document)


def edit_word(data,request):
    from docx import Document
    from docx.text.paragraph import Paragraph
    validate_document(data,'input.docx')
    fields(request,{'expected_sha256','changes'},{'expected_sha256','changes'})
    if request['expected_sha256']!=hashlib.sha256(data).hexdigest():raise ValueError('Source document changed')
    changes=request['changes']
    if not isinstance(changes,list) or not 1<=len(changes)<=20:raise ValueError('Edit count limit')
    document=Document(io.BytesIO(data));blocks=list(document.iter_inner_content());targets=[];seen=set();total=0
    for change in changes:
        fields(change,{'locator','expected_text_sha256','runs'},{'locator','expected_text_sha256','runs'})
        locator=change['locator']
        if not isinstance(locator,str) or not re.fullmatch(r'body/block/[1-9][0-9]{0,5}',locator) or locator in seen:raise ValueError('Invalid edit locator')
        seen.add(locator);index=int(locator.rsplit('/',1)[1])-1
        if index>=len(blocks) or not isinstance(blocks[index],Paragraph):raise ValueError('Edit target is not a paragraph')
        p=blocks[index]
        if change['expected_text_sha256']!=hashlib.sha256(p.text.encode()).hexdigest():raise ValueError('Target paragraph changed')
        # Do not erase fields, links, drawings, comments, revisions or unknown XML.
        for child in p._p:
            if child.tag not in {W+'pPr',W+'r'}:raise ValueError('Complex paragraph editing unavailable')
            if child.tag==W+'r' and any(node.tag not in {W+'rPr',W+'t',W+'tab',W+'br'} for node in child):raise ValueError('Complex run editing unavailable')
        runs(change['runs']);total+=sum(len(run['text']) for run in change['runs']);targets.append((p,change['runs']))
    if total>100000:raise ValueError('Edit content limit')
    for paragraph,values in targets:
        for run in list(paragraph.runs):paragraph._p.remove(run._r)
        add_runs(paragraph,values)
    return save(document)
