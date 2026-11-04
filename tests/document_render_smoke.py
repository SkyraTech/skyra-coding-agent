"""Explicit native acceptance with generated data only; writes ignored QA artifacts."""
import argparse
from datetime import datetime,timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'packages/file-skills/src'))
from skyra_file_skills.document_agent import DocumentAgent,LibreOfficeRenderer


def main():
    from docx import Document
    from pypdf import PdfReader
    from PIL import Image
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--renderer',type=Path,required=True);args=parser.parse_args()
    renderer=LibreOfficeRenderer(args.renderer.resolve(),sys.executable);agent=DocumentAgent(sys.executable,renderer=renderer)
    created=agent.create({'schema_version':1,'title':'Document agent rendering verification','theme':{'font_family':'Arial','body_size_pt':11,'accent_color':'2457C5','margin_mm':22},'blocks':[
        {'kind':'paragraph','runs':[{'text':'This synthetic report checks Word creation, PDF export and page previews. It contains no client information. The page images must be reviewed before visual quality is accepted.'}]},
        {'kind':'paragraph','style':'Heading 1','runs':[{'text':'Rendering checks'}]},
        {'kind':'paragraph','runs':[{'text':'Styled output ','bold':True},{'text':'uses a black title, blue headings, readable body text and a structured table.','italic':True}]},
        {'kind':'table','headers':['Check','Expected result'],'rows':[['Source identity','Original bytes remain unchanged'],['Table content','Rows and columns stay readable'],['Page previews','Every fixture page has a PNG'],['Verification','Rendering does not imply visual approval']]}]})
    doc=Document(io.BytesIO(created.artifacts[0].data));doc.add_page_break();doc.add_heading('Second page verification',level=1)
    doc.add_paragraph('This second page verifies the explicit page break, complete preview coverage and retained text. A real reviewer checks spacing, clipping, table flow and fonts in the rendered images.')
    stream=io.BytesIO();doc.save(stream);source=stream.getvalue();before=hashlib.sha256(source).hexdigest()
    started=time.monotonic();result=agent.render(source,'synthetic.docx');elapsed=time.monotonic()-started
    pdf=result.artifacts[0].data;reader=PdfReader(io.BytesIO(pdf),strict=True)
    assert len(reader.pages)==2,result.coverage
    assert 'Document agent rendering verification' in reader.pages[0].extract_text()
    assert 'Second page verification' in reader.pages[1].extract_text()
    assert result.coverage['preview_pages']==[1,2] and result.coverage['previews_complete']
    assert result.coverage['pdf_fonts'] and all('Arial' in name for name in result.coverage['pdf_fonts']),result.coverage
    assert before==result.source_sha256==hashlib.sha256(source).hexdigest()
    converted=agent.convert(source,'synthetic.docx','pdf')
    assert converted.operation=='convert' and len(converted.artifacts)==1
    assert converted.coverage['preview_pages']==[] and not converted.coverage['previews_complete']
    assert len(PdfReader(io.BytesIO(converted.artifacts[0].data),strict=True).pages)==2
    runtime=(ROOT/'.runtime').resolve();output=(runtime/('document-render-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:8])).resolve()
    assert output.is_relative_to(runtime);output.mkdir(mode=0o700)
    (output/'source.docx').write_bytes(source);(output/'render.pdf').write_bytes(pdf)
    for page,artifact in enumerate(result.artifacts[1:],1):
        image=Image.open(io.BytesIO(artifact.data));gray=image.convert('L')
        assert image.width*image.height<=4_000_000 and gray.getextrema()[0]<200
        gray.close();image.close();(output/f'page-{page}.png').write_bytes(artifact.data)
    (output/'manifest.json').write_text(json.dumps(result.manifest(),indent=2),encoding='utf-8')
    report={'native_render_completed':True,'pdf_text_and_page_checks':True,'source_preserved':True,'preview_pages':[1,2],
            'renderer':result.engine,'coverage':result.coverage,'elapsed_seconds':round(elapsed,3),'pdf_only_conversion_verified':True,'visual_review':'pending','external_model_calls':0,'artifacts':str(output)}
    (output/'acceptance.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))


if __name__=='__main__':main()
