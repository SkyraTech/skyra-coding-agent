"""Bounded declared Word structure/styles, not a claim of rendered appearance."""
import hashlib
import io
import re
import zipfile
from defusedxml import ElementTree
from ...documents import validate_document
from ...readers import redact,SENSITIVE

NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def inspect_word(data):
    validate_document(data,'input.docx')
    from docx import Document
    from docx.text.paragraph import Paragraph
    from docx.table import Table
    document=Document(io.BytesIO(data));used={};budget={'runs':0,'cells':0,'chars':0};limited=False
    def text(value,maximum=4000):
        nonlocal limited
        value=str(value);remaining=max(0,100000-budget['chars']);take=min(maximum,remaining)
        if len(value)>take:limited=True
        value=value[:take];budget['chars']+=len(value)
        if any(len(line)>360 for line in value.split('\n')):limited=True
        return '\n'.join(redact(line) for line in value.split('\n'))
    def measure(value):return round(value.pt,3) if value is not None else None
    def color(font):
        c=font.color;element=font._element
        node=element.find('.//'+W+'color')
        for attribute in ('themeTint','themeShade'):
            if node is not None and node.get(W+attribute) is not None and not re.fullmatch('[0-9a-fA-F]{2}',node.get(W+attribute)):raise ValueError('Invalid theme color modifier')
        return {'type':str(c.type) if c.type is not None else None,'rgb':str(c.rgb) if c.rgb is not None else None,
                'theme':str(c.theme_color) if c.theme_color is not None else None,
                'theme_tint':node.get(W+'themeTint') if node is not None else None,
                'theme_shade':node.get(W+'themeShade') if node is not None else None}
    def font(value):
        return {'family':text(value.name,80) if value.name else None,'size_pt':measure(value.size),
                'bold':value.bold,'italic':value.italic,'underline':str(value.underline) if value.underline is not None else None,
                'strike':value.strike,'color':color(value),'highlight':str(value.highlight_color) if value.highlight_color is not None else None}
    def register(style):
        nonlocal limited
        chain=set()
        while style is not None and len(chain)<20:
            key=style.style_id
            if key in chain:break
            chain.add(key)
            if key not in used:
                if len(used)>=200:limited=True;break
                used[key]={'id':text(key,160),'name':text(style.name,160),'base_style_id':text(style.base_style.style_id,160) if style.base_style else None,'font':font(style.font)}
            style=style.base_style
    def paragraph(p,locator,protected=False):
        nonlocal limited
        protected=protected or any(redact(line)=='[redacted sensitive line]' for line in p.text.split('\n'))
        register(p.style);runs=[]
        for run in p.runs:
            if budget['runs']>=2000:limited=True;break
            budget['runs']+=1
            if run.style:register(run.style)
            runs.append({'text':text('[redacted sensitive paragraph]' if protected else run.text),'style_id':text(run.style.style_id,160) if run.style else None,'font':font(run.font)})
        f=p.paragraph_format
        return {'kind':'paragraph','locator':locator,'text':'[redacted sensitive paragraph]' if protected else text(p.text),'redacted':bool(protected),'text_sha256':hashlib.sha256(p.text.encode()).hexdigest(),
                'style_id':text(p.style.style_id,160) if p.style else None,'alignment':str(p.alignment) if p.alignment is not None else None,
                'format':{'space_before_pt':measure(f.space_before),'space_after_pt':measure(f.space_after),'left_indent_pt':measure(f.left_indent),'right_indent_pt':measure(f.right_indent),'first_line_indent_pt':measure(f.first_line_indent),'keep_with_next':f.keep_with_next,'page_break_before':f.page_break_before},'runs':runs}
    blocks=[]
    for index,item in enumerate(document.iter_inner_content(),1):
        if index>200:limited=True;break
        locator='body/block/'+str(index)
        if isinstance(item,Paragraph):blocks.append(paragraph(item,locator))
        elif isinstance(item,Table):
            register(item.style);rows=[];origins={}
            sensitive=lambda value:bool(SENSITIVE.search(value) or re.search(r'\btoken\b',value,re.I))
            columns={index for index,cell in enumerate(item.rows[0].cells) if sensitive(cell.text)} if len(item.rows) else set()
            protected_cells=set();scanned=0
            for row in item.rows:
                if scanned>=1000:break
                label=sensitive(row.cells[0].text) if row.cells else False
                for index,cell in enumerate(row.cells):
                    if scanned>=1000:break
                    scanned+=1
                    if index in columns or label:protected_cells.add(cell._tc)
            for r,row in enumerate(item.rows,1):
                if budget['cells']>=1000:limited=True;break
                cells=[]
                for c,cell in enumerate(row.cells,1):
                    if budget['cells']>=1000:limited=True;break
                    budget['cells']+=1;here=f'{locator}/row/{r}/cell/{c}'
                    if cell._tc in origins:cells.append({'locator':here,'alias_of':origins[cell._tc]});continue
                    origins[cell._tc]=here
                    cells.append({'locator':here,'width_pt':measure(cell.width),'protected':cell._tc in protected_cells,'paragraphs':[paragraph(p,here+'/paragraph/'+str(n),cell._tc in protected_cells) for n,p in enumerate(cell.paragraphs[:50],1)],'nested_tables':len(cell.tables)})
                    if len(cell.paragraphs)>50:limited=True
                rows.append({'cells':cells})
            blocks.append({'kind':'table','locator':locator,'style_id':text(item.style.style_id,160) if item.style else None,'rows':rows})
    sections=[]
    for number,section in enumerate(document.sections,1):
        if number>20:limited=True;break
        item={'locator':'section/'+str(number),'orientation':str(section.orientation),
              **{name:measure(getattr(section,name)) for name in ('page_width','page_height','top_margin','bottom_margin','left_margin','right_margin','header_distance','footer_distance')},'units':'points'}
        for kind in ('header','footer','first_page_header','first_page_footer','even_page_header','even_page_footer'):
            part=getattr(section,kind);item[kind]={'linked_to_previous':part.is_linked_to_previous}
            if not part.is_linked_to_previous:
                item[kind]['paragraphs']=[paragraph(p,f'section/{number}/{kind}/paragraph/{n}') for n,p in enumerate(part.paragraphs[:30],1)]
                item[kind]['tables_not_inspected']=len(part.tables)
                if len(part.paragraphs)>30:limited=True
        sections.append(item)
    theme={'colors':{},'fonts':{}}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if 'word/theme/theme1.xml' in archive.namelist():
            root=ElementTree.fromstring(archive.read('word/theme/theme1.xml'))
            scheme=root.find('.//a:clrScheme',NS)
            if scheme is not None:
                for child in list(scheme)[:20]:
                    entry=next(iter(child),None)
                    value=entry.get('lastClr',entry.get('val','')) if entry is not None else ''
                    if re.fullmatch('[0-9a-fA-F]{6}',value):theme['colors'][child.tag.rsplit('}',1)[-1]]=value.upper()
            for label in ('majorFont','minorFont'):
                node=root.find('.//a:fontScheme/a:'+label+'/a:latin',NS)
                if node is not None:theme['fonts'][label]=text(node.get('typeface',''),80)
    images=[]
    for index,part in enumerate(document.part.package.image_parts):
        if index>=50:limited=True;break
        media=part.content_type if part.content_type in {'image/png','image/jpeg','image/gif','image/bmp','image/tiff','image/x-emf','image/x-wmf','image/svg+xml'} else 'application/octet-stream'
        images.append({'sha256':hashlib.sha256(part.blob).hexdigest(),'media_type':media,'size_bytes':len(part.blob)})
    return {'schema_version':1,'format':'docx','engine':{'name':'python-docx','version':__import__('docx').__version__},'source_sha256':hashlib.sha256(data).hexdigest(),'blocks':blocks,'styles':list(used.values()),'sections':sections,'theme':theme,'images':images,
            'coverage':{'truncated':limited,'rendered':False,'style_values':'declared properties; null means inherited or unspecified','theme_colors':'base values and references; tint/shade/effective appearance unresolved','unsupported':['tracked changes','comments','fields and computed values','floating layout','charts','nested tables','header/footer tables','image meaning','full style cascade','pagination']},
            'warnings':['Reference text uses shared sensitive-line rules plus conservative paragraph/table protection. Original bytes remain authoritative.','Markdown/JSON inspection is not a lossless document or visual verification.','Page layout, effective fonts/colors and all complex Word constructs require a separate renderer and deeper inspection.']}


def markdown(document):
    def escape(value):
        return re.sub(r'([\\`*_{}\[\]<>()!|#])',r'\\\1',value).replace('\r','')
    lines=[]
    for block in document['blocks']:
        if block['kind']=='paragraph':
            style=block['style_id'];prefix='# ' if style=='Title' else '## ' if style=='Heading1' else '### ' if style=='Heading2' else ''
            lines.extend([prefix+escape(block['text']),''])
        else:
            count=max((len(row['cells']) for row in block['rows']),default=0)
            if count:
                lines.append('Table rows with generated column labels')
                lines.extend(['| '+' | '.join('Column '+str(index+1) for index in range(count))+' |','| '+' | '.join('---' for _ in range(count))+' |'])
            for row in block['rows']:
                cells=[' '.join(p['text'] for p in cell.get('paragraphs',[])) if 'alias_of' not in cell else '[merged cell]' for cell in row['cells']]
                cells+=['']*(count-len(cells));lines.append('| '+' | '.join(escape(value).replace('\n',' / ') for value in cells)+' |')
            lines.append('')
    lines.extend(['---','Extraction notes',*['- '+escape(value) for value in document['warnings']]])
    return '\n'.join(lines)
