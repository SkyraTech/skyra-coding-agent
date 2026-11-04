"""Real synthetic Word engine tests. No client files, render claims or model calls."""
import hashlib
import base64
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'packages/file-skills/src'))
from skyra_file_skills import skill
from skyra_file_skills.document_agent import DocumentAgent,DocumentAgentError


def spec():
    return {'schema_version':1,'title':'Synthetic project report','theme':{'font_family':'Arial','body_size_pt':11,'accent_color':'2457C5','margin_mm':22},'blocks':[
        {'kind':'paragraph','style':'Heading 1','runs':[{'text':'Project status'}]},
        {'kind':'paragraph','runs':[{'text':'Verified text ','bold':True,'color':'008080'},{'text':'and details','italic':True}]},
        {'kind':'table','headers':['Item','Status'],'rows':[['Engine','In progress'],['Visual review','Pending']]}]}


class DocumentAgentTests(unittest.TestCase):
    def setUp(self):self.agent=DocumentAgent(sys.executable)
    def created(self):return self.agent.create(spec()).artifacts[0].data

    def test_create_real_docx_with_styling_and_independent_content_checks(self):
        from docx import Document
        result=self.agent.create(spec());self.assertIsNone(result.source_sha256);self.assertEqual('docx',result.artifacts[0].format)
        doc=Document(io.BytesIO(result.artifacts[0].data));self.assertEqual('Synthetic project report',doc.paragraphs[0].text)
        self.assertEqual('000000',str(doc.styles['Title'].font.color.rgb));self.assertEqual('Arial',doc.styles['Normal'].font.name)
        self.assertTrue(doc.paragraphs[2].runs[0].bold);self.assertEqual('008080',str(doc.paragraphs[2].runs[0].font.color.rgb));self.assertTrue(doc.paragraphs[2].runs[1].italic)
        self.assertEqual('Pending',doc.tables[0].cell(2,1).text)
        self.assertFalse(result.manifest()['render_verified']);self.assertNotIn('data',result.manifest()['artifacts'][0])
        self.assertEqual(64,len(result.manifest()['request_sha256']));self.assertEqual({'name':'python-docx','version':'1.2.0'},result.manifest()['format_engine'])

    def test_inspect_declared_styles_sections_theme_and_exact_source_identity(self):
        data=self.created();result=self.agent.inspect(data,'report.docx');document=result.document
        self.assertEqual(hashlib.sha256(data).hexdigest(),result.source_sha256);self.assertEqual(result.source_sha256,document['source_sha256'])
        self.assertEqual('Title',document['blocks'][0]['style_id']);self.assertEqual('body/block/3',document['blocks'][2]['locator'])
        self.assertEqual('008080',document['blocks'][2]['runs'][0]['font']['color']['rgb'])
        self.assertAlmostEqual(595.276,document['sections'][0]['page_width'],delta=1)
        self.assertIn('accent1',document['theme']['colors']);self.assertIn('full style cascade',document['coverage']['unsupported']);self.assertEqual((),result.artifacts)
        self.assertEqual('2457C5',document['theme']['colors']['accent1']);self.assertEqual({'majorFont':'Arial','minorFont':'Arial'},document['theme']['fonts'])

    def test_read_and_conversion_keep_source_unchanged_and_escape_active_markup(self):
        value=spec();value['blocks'][1]['runs']=[{'text':'<script>alert(1)</script> | **literal**'}]
        data=self.agent.create(value).artifacts[0].data;before=hashlib.sha256(data).hexdigest()
        read=self.agent.read(data,'report.docx');md=read.artifacts[0].data.decode()
        self.assertIn('\\<script\\>',md);self.assertIn('| Column 1 | Column 2 |',md);self.assertIn('Pending',md)
        structured=self.agent.convert(data,'report.docx','json');self.assertEqual(before,json.loads(structured.artifacts[0].data)['source_sha256'])
        self.assertEqual(before,hashlib.sha256(data).hexdigest())

    def test_theme_reference_headers_and_merged_cells_are_not_flattened_into_false_visual_claims(self):
        from docx import Document
        from docx.enum.dml import MSO_THEME_COLOR_INDEX
        from docx.oxml.ns import qn
        doc=Document();p=doc.add_paragraph('Theme text');p.runs[0].font.color.theme_color=MSO_THEME_COLOR_INDEX.ACCENT_1
        p.runs[0]._r.rPr.color.set(qn('w:themeTint'),'80')
        doc.sections[0].header.paragraphs[0].text='Synthetic header'
        table=doc.add_table(rows=1,cols=2);table.cell(0,0).merge(table.cell(0,1)).text='Merged evidence'
        stream=io.BytesIO();doc.save(stream);result=self.agent.inspect(stream.getvalue(),'theme.docx').document
        color=result['blocks'][0]['runs'][0]['font']['color'];self.assertIn('ACCENT_1',color['theme']);self.assertEqual('80',color['theme_tint'])
        self.assertEqual('Synthetic header',result['sections'][0]['header']['paragraphs'][0]['text'])
        self.assertEqual(result['blocks'][1]['rows'][0]['cells'][0]['locator'],result['blocks'][1]['rows'][0]['cells'][1]['alias_of']);self.assertFalse(result['coverage']['rendered'])

    def test_edit_targets_exact_paragraph_and_preserves_other_content(self):
        from docx import Document
        data=self.created();inspection=self.agent.inspect(data,'report.docx').document;target=inspection['blocks'][2]
        request={'expected_sha256':hashlib.sha256(data).hexdigest(),'changes':[{'locator':target['locator'],'expected_text_sha256':target['text_sha256'],'runs':[{'text':'Updated safely','italic':True}]}]}
        result=self.agent.edit(data,'report.docx',request);doc=Document(io.BytesIO(result.artifacts[0].data))
        self.assertEqual('Updated safely',doc.paragraphs[2].text);self.assertTrue(doc.paragraphs[2].runs[0].italic)
        self.assertEqual('Project status',doc.paragraphs[1].text);self.assertEqual('In progress',doc.tables[0].cell(1,1).text)
        self.assertEqual(hashlib.sha256(data).hexdigest(),result.source_sha256);self.assertNotEqual(data,result.artifacts[0].data)
        request['expected_sha256']='0'*64
        with self.assertRaises(DocumentAgentError):self.agent.edit(data,'report.docx',request)

    def test_complex_paragraph_edits_are_rejected(self):
        from docx import Document
        from docx.oxml import OxmlElement
        doc=Document();p=doc.add_paragraph('Keep this field');p.runs[0]._r.append(OxmlElement('w:fldChar'));stream=io.BytesIO();doc.save(stream);data=stream.getvalue()
        request={'expected_sha256':hashlib.sha256(data).hexdigest(),'changes':[{'locator':'body/block/1','expected_text_sha256':hashlib.sha256(p.text.encode()).hexdigest(),'runs':[{'text':'replacement'}]}]}
        with self.assertRaises(DocumentAgentError):self.agent.edit(data,'field.docx',request)

    def test_unrelated_embedded_image_is_preserved_during_plain_paragraph_edit(self):
        from docx import Document
        doc=Document();doc.add_paragraph('Change only this text')
        image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        doc.add_picture(io.BytesIO(image));stream=io.BytesIO();doc.save(stream);data=stream.getvalue()
        before=self.agent.inspect(data,'image.docx').document
        request={'expected_sha256':hashlib.sha256(data).hexdigest(),'changes':[{'locator':'body/block/1','expected_text_sha256':before['blocks'][0]['text_sha256'],'runs':[{'text':'Changed text'}]}]}
        after=self.agent.edit(data,'image.docx',request)
        self.assertEqual(before['images'],after.document['images']);self.assertEqual(hashlib.sha256(image).hexdigest(),after.document['images'][0]['sha256'])
        request['changes'][0]['expected_text_sha256']='0'*64
        with self.assertRaises(DocumentAgentError):self.agent.edit(data,'image.docx',request)

    def test_limits_unknown_fields_and_unsupported_conversion_never_claim_success(self):
        for mutate in (lambda s:s.update(output_path='C:/unapproved.docx'),lambda s:s['theme'].update(body_size_pt=1000),lambda s:s['blocks'].append({'kind':'script','code':'bad'}),lambda s:s.update(blocks=[{'kind':'paragraph','runs':[{'text':'x'*4001}]}])):
            value=spec();mutate(value)
            with self.assertRaises(DocumentAgentError):self.agent.create(value)
        with self.assertRaises(DocumentAgentError):self.agent.convert(self.created(),'report.docx','pdf')
        self.assertFalse(self.agent.capabilities()['formats']['docx']['render']);self.assertFalse(self.agent.capabilities()['mcp_available'])

    def test_active_document_parts_and_invalid_paths_fail_before_worker_dispatch(self):
        data=self.created();output=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source,zipfile.ZipFile(output,'w') as target:
            for item in source.infolist():target.writestr(item,source.read(item.filename))
            target.writestr('word/vbaProject.bin',b'synthetic')
        with patch('subprocess.run',side_effect=AssertionError('Must not dispatch')):
            with self.assertRaises(ValueError):self.agent.inspect(output.getvalue(),'report.docx')
            with self.assertRaises(DocumentAgentError):self.agent.inspect(data,'../report.docx')

    def test_worker_blocks_filesystem_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            marker=Path(folder)/'must-not-exist.txt'
            script="import sys;from skyra_file_skills.document_agent import worker;worker.run=lambda request:open(sys.argv[1],'w').write('bad');sys.exit(worker.main())"
            result=subprocess.run([sys.executable,'-I','-c',script,str(marker)],input=b'{}',capture_output=True,timeout=20)
            self.assertNotEqual(0,result.returncode);self.assertFalse(marker.exists());self.assertNotIn(b'Traceback',result.stdout)

    def test_worker_blocks_socket_creation_without_a_network_request(self):
        script="import sys,socket;from skyra_file_skills.document_agent import worker;worker.run=lambda request:socket.socket();sys.exit(worker.main())"
        result=subprocess.run([sys.executable,'-I','-c',script],input=b'{}',capture_output=True,timeout=20)
        self.assertNotEqual(0,result.returncode);self.assertIn(b'document_operation_unavailable',result.stdout)

    def test_deadline_failure_does_not_retry(self):
        data=self.created()
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('synthetic-worker',20)) as call:
            with self.assertRaisesRegex(DocumentAgentError,'deadline'):self.agent.inspect(data,'report.docx')
            self.assertEqual(1,call.call_count)

    def test_sensitive_lines_are_redacted_in_reference_outputs(self):
        value=spec();value['blocks'][1]['runs']=[{'text':'password=PRIVATE_CANARY'}]
        data=self.agent.create(value).artifacts[0].data
        result=self.agent.read(data,'report.docx');self.assertNotIn('PRIVATE_CANARY',json.dumps(result.document));self.assertNotIn(b'PRIVATE_CANARY',result.artifacts[0].data)

    def test_split_runs_and_sensitive_table_labels_do_not_leak_values(self):
        from docx import Document
        from docx.enum.style import WD_STYLE_TYPE
        from docx.oxml.ns import qn
        doc=Document();p=doc.add_paragraph();p.add_run('pass');p.add_run('word=');p.add_run('SPLIT_CANARY')
        table=doc.add_table(rows=2,cols=2);table.cell(0,0).text='Name';table.cell(0,1).text='Password';table.cell(1,0).text='Person';table.cell(1,1).text='COLUMN_CANARY'
        form=doc.add_table(rows=1,cols=2);form.cell(0,0).text='API key';form.cell(0,1).text='FORM_CANARY'
        style=doc.styles.add_style('Neutral style',WD_STYLE_TYPE.PARAGRAPH);style._element.set(qn('w:styleId'),'secret=STYLE_CANARY');doc.add_paragraph('Styled text',style=style)
        stream=io.BytesIO();doc.save(stream);result=self.agent.read(stream.getvalue(),'report.docx');evidence=json.dumps(result.document)+result.artifacts[0].data.decode()
        for value in ('SPLIT_CANARY','COLUMN_CANARY','FORM_CANARY','STYLE_CANARY'):self.assertNotIn(value,evidence)
        self.assertTrue(result.document['blocks'][0]['redacted']);self.assertIn('Person',evidence)

    def test_invalid_worker_identity_cannot_publish_an_artifact(self):
        data=self.created()
        fake=SimpleNamespace(returncode=0,stdout=json.dumps({'schema_version':1,'operation':'inspect','source_sha256':'wrong','document':{},'artifacts':[]}).encode())
        with patch('subprocess.run',return_value=fake),self.assertRaises(DocumentAgentError):self.agent.inspect(data,'report.docx')

    def test_skill_describes_capabilities_and_still_requires_a_host_adapter(self):
        value=skill('document-agent');self.assertTrue(value['requires_host_adapter']);self.assertEqual(['.docx'],value['implemented_formats'])
        self.assertIn('documents.edit',value['tools'])
        # The optional local MCP implementation exists now; the explicit host
        # adapter requirement above must remain true rather than asserting its
        # old "not yet available" prose.


if __name__=='__main__':unittest.main()
