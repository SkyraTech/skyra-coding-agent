"""Native render boundary tests; real office smoke is an explicit separate gate."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'packages/file-skills/src'))
from skyra_file_skills.document_agent import DocumentAgent,DocumentAgentError,LibreOfficeRenderer
from skyra_file_skills.document_agent.render_worker import preflight,profile_xml
from skyra_file_skills.formats.word.author import create_word


@unittest.skipUnless(os.name=='nt','Native renderer adapter currently targets Windows')
class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.executable=self.root/'soffice.com';self.executable.write_bytes(b'NON_EXECUTED_SYNTHETIC_RENDERER')
        self.renderer=LibreOfficeRenderer(self.executable,sys.executable)
        self.data=create_word({'schema_version':1,'title':'Synthetic render boundary','blocks':[{'kind':'paragraph','runs':[{'text':'Render evidence'}]}]})
        pdf=b'%PDF-1.7\nSYNTHETIC decoder test only';png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        def artifact(format,media,data):return {'format':format,'media_type':media,'data':base64.b64encode(data).decode(),'sha256':hashlib.sha256(data).hexdigest()}
        self.value={'source_sha256':hashlib.sha256(self.data).hexdigest(),'engine':{'name':'LibreOffice','version':'LibreOffice 26.8.1.1 synthetic','executable_sha256':self.renderer.executable_sha256},
                    'coverage':{'total_pages':1,'preview_pages':[1],'previews_complete':True,'visual_verified':False,'pdf_fonts':['ArialMT'],'fonts_truncated':False,'font_substitution':'not_determined'},'warnings':['Synthetic decoder fixture, not a real conversion.'],
                    'artifacts':[artifact('pdf','application/pdf',pdf),artifact('png','image/png',png)]}
    def tearDown(self):self.temp.cleanup()
    def process(self,value=None):return SimpleNamespace(returncode=0,stdout=json.dumps(value or self.value).encode())

    def test_fixed_worker_private_job_cleanup_hashes_and_no_visual_claim(self):
        jobs=[]
        def call(command,**options):
            self.assertEqual([sys.executable,'-I','-m','skyra_file_skills.document_agent.render_worker'],command)
            request=json.loads(options['input']);job=Path(request['job_directory']);self.assertTrue(job.is_dir());self.assertEqual([],list(job.iterdir()));jobs.append(job)
            self.assertEqual(60,options['timeout']);self.assertNotIn('shell',options)
            return self.process()
        with patch('subprocess.run',side_effect=call):
            first=self.renderer.render(self.data,'report.docx');second=self.renderer.render(self.data,'report.docx')
        self.assertEqual(first.request_sha256,second.request_sha256);self.assertNotEqual(jobs[0],jobs[1]);self.assertTrue(all(not job.exists() for job in jobs))
        self.assertFalse(first.manifest()['render_verified']);self.assertTrue(first.manifest()['render_completed']);self.assertEqual([1],first.coverage['preview_pages'])

    def test_forged_identity_coverage_and_artifact_receipts_fail(self):
        values=[]
        for change in ({'source_sha256':'0'*64},{'coverage':{**self.value['coverage'],'visual_verified':True}},{'coverage':{**self.value['coverage'],'preview_pages':[2]}},{'engine':{**self.value['engine'],'version':'LibreOffice 25.2.0'}}):
            values.append({**self.value,**change})
        corrupt=copy.deepcopy(self.value);corrupt['artifacts'][0]['sha256']='0'*64;values.append(corrupt)
        for value in values:
            with patch('subprocess.run',return_value=self.process(value)),self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'report.docx')

    def test_timeout_is_not_retried_and_private_job_is_cleaned(self):
        jobs=[]
        def call(command,**options):jobs.append(Path(json.loads(options['input'])['job_directory']));raise subprocess.TimeoutExpired(command,60)
        with patch('subprocess.run',side_effect=call) as invoke,self.assertRaisesRegex(DocumentAgentError,'deadline'):self.renderer.render(self.data,'report.docx')
        self.assertEqual(1,invoke.call_count);self.assertFalse(jobs[0].exists())

    def test_safe_worker_failure_codes_do_not_reflect_untrusted_output(self):
        for body, expected in [({'error':'renderer_conversion_timeout'},'renderer_conversion_timeout'),
                               ({'error':'PRIVATE_SOURCE_PATH'},'renderer_process_failed'),
                               ({'error':['PRIVATE']},'renderer_process_failed')]:
            result=SimpleNamespace(returncode=1,stdout=json.dumps(body).encode())
            with patch('subprocess.run',return_value=result),self.assertRaises(DocumentAgentError) as caught:
                self.renderer.render(self.data,'report.docx')
            self.assertIn(expected,str(caught.exception));self.assertNotIn('PRIVATE',str(caught.exception))

    def test_office_probe_and_conversion_use_separate_private_profiles(self):
        from skyra_file_skills.document_agent.render_worker import run,RenderFailure
        with tempfile.TemporaryDirectory(prefix='skyra-render-') as folder:
            job=Path(folder).resolve()
            request={'data':base64.b64encode(self.data).decode(),'executable':str(self.executable.resolve()),
                'version':'26.8.1','executable_sha256':hashlib.sha256(self.executable.read_bytes()).hexdigest(),
                'previews':False,'job_directory':str(job),'policy':'native-word-render-v1'}
            calls=[]
            def invoke(command,**kwargs):
                calls.append(command)
                if '--version' in command:kwargs['stdout'].write(b'LibreOffice 26.8.1.1 Synthetic')
                return SimpleNamespace(returncode=0,stdout=b'LibreOffice 26.8.1.1 Synthetic')
            modules={'pypdf':SimpleNamespace(PdfReader=object),'pypdfium2':SimpleNamespace()}
            with patch.dict(sys.modules,modules),patch('subprocess.run',side_effect=invoke),self.assertRaises(RenderFailure) as caught:
                run(request)
            self.assertEqual('renderer_output_missing',caught.exception.code)
            self.assertEqual(2,len(calls));self.assertNotEqual(calls[0][1],calls[1][1])
            self.assertIn('version-profile',calls[0][1]);self.assertNotIn('version-profile',calls[1][1])

    def test_renderer_environment_allows_only_windows_runtime_and_profile_locations(self):
        environment={name:'synthetic' for name in ['SYSTEMROOT','WINDIR','TEMP','TMP','PATH','USERPROFILE','APPDATA','LOCALAPPDATA','GROQ_API_KEY','DATABASE_URL','UNRELATED']}
        def invoke(command,**kwargs):
            self.assertEqual(set(environment)-{'GROQ_API_KEY','DATABASE_URL','UNRELATED'},set(kwargs['env']))
            return self.process()
        with patch.dict(os.environ,environment,clear=True),patch('subprocess.run',side_effect=invoke):
            self.renderer._invoke(b'{}',self.value['source_sha256'],True,'render','a'*64)

    def test_version_probe_timeout_uses_file_not_pipe_and_never_starts_conversion(self):
        from skyra_file_skills.document_agent.render_worker import run,RenderFailure
        with tempfile.TemporaryDirectory(prefix='skyra-render-') as folder:
            request={'data':base64.b64encode(self.data).decode(),'executable':str(self.executable.resolve()),'version':'26.8.1','executable_sha256':hashlib.sha256(self.executable.read_bytes()).hexdigest(),'previews':False,'job_directory':str(Path(folder).resolve()),'policy':'native-word-render-v1'}
            def invoke(command,**kwargs):
                self.assertIn('--version',command);self.assertNotEqual(subprocess.PIPE,kwargs['stdout'])
                self.assertEqual(10,kwargs['timeout']);raise subprocess.TimeoutExpired(command,10)
            with patch.dict(sys.modules,{'pypdf':SimpleNamespace(PdfReader=object),'pypdfium2':SimpleNamespace()}),patch('subprocess.run',side_effect=invoke) as calls,self.assertRaises(RenderFailure) as caught:run(request)
            self.assertEqual('renderer_version_timeout',caught.exception.code);self.assertEqual(1,calls.call_count)

    def test_changed_executable_invalid_name_and_unconfigured_engine_cannot_render(self):
        self.executable.write_bytes(b'changed')
        with patch('subprocess.run',side_effect=AssertionError('Must not execute')):
            with self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'report.docx')
            with self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'../report.docx')
            with self.assertRaises(DocumentAgentError):DocumentAgent(sys.executable).render(self.data,'report.docx')

    def test_fields_and_external_relationships_are_denied_before_native_execution(self):
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.opc.constants import RELATIONSHIP_TYPE
        samples=[];doc=Document();doc.add_paragraph('Field').runs[0]._r.append(OxmlElement('w:instrText'));stream=io.BytesIO();doc.save(stream);samples.append(stream.getvalue())
        doc=Document();doc.add_paragraph('Link');doc.part.relate_to('https://example.invalid/never',RELATIONSHIP_TYPE.HYPERLINK,is_external=True);stream=io.BytesIO();doc.save(stream);samples.append(stream.getvalue())
        for data in samples:
            with self.assertRaises(ValueError):preflight(data)
            with patch('subprocess.run',side_effect=AssertionError('Must not execute')),self.assertRaises(DocumentAgentError):self.renderer.render(data,'report.docx')

    def test_configured_capabilities_and_pdf_only_conversion_are_explicit(self):
        agent=DocumentAgent(sys.executable,renderer=self.renderer);self.assertTrue(agent.capabilities()['formats']['docx']['render']);self.assertIn('pdf',agent.capabilities()['formats']['docx']['convert_to'])
        value=copy.deepcopy(self.value);value['artifacts']=value['artifacts'][:1];value['coverage'].update(preview_pages=[],previews_complete=False)
        with patch('subprocess.run',return_value=self.process(value)):
            result=agent.convert(self.data,'report.docx','pdf')
        self.assertEqual('convert',result.operation);self.assertEqual(1,len(result.artifacts));self.assertFalse(result.manifest()['render_verified'])
        self.assertIn('DisableMacrosExecution',profile_xml());self.assertIn('<value>3</value>',profile_xml())

    def test_invalid_resource_profiles_fail_before_applying_process_limits(self):
        from skyra_file_skills.worker_limits import apply_limits
        for options in ({'memory_bytes':True},{'memory_bytes':3*1024**3},{'cpu_seconds':0},{'cpu_seconds':True},{'cpu_seconds':61}):
            with self.assertRaises(ValueError):apply_limits(**options)

    def test_partial_preview_coverage_is_explicit_and_cannot_claim_complete(self):
        value=copy.deepcopy(self.value);value['coverage'].update(total_pages=11,preview_pages=list(range(1,11)),previews_complete=False)
        value['artifacts'].extend(copy.deepcopy(value['artifacts'][1]) for _ in range(9))
        with patch('subprocess.run',return_value=self.process(value)):
            result=self.renderer.render(self.data,'report.docx')
        self.assertEqual(11,result.coverage['total_pages']);self.assertFalse(result.coverage['previews_complete']);self.assertEqual(11,len(result.artifacts))
        value['coverage']['previews_complete']=True
        with patch('subprocess.run',return_value=self.process(value)),self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'report.docx')

    def test_boolean_page_and_oversized_preview_geometry_are_rejected(self):
        value=copy.deepcopy(self.value);value['coverage']['preview_pages']=[True]
        with patch('subprocess.run',return_value=self.process(value)),self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'report.docx')
        value=copy.deepcopy(self.value);content=bytearray(base64.b64decode(value['artifacts'][1]['data']));content[16:24]=struct.pack('>II',5000,5000)
        value['artifacts'][1].update(data=base64.b64encode(content).decode(),sha256=hashlib.sha256(content).hexdigest())
        with patch('subprocess.run',return_value=self.process(value)),self.assertRaises(DocumentAgentError):self.renderer.render(self.data,'report.docx')

    def test_package_relationship_escape_and_missing_target_are_rejected(self):
        import zipfile
        for target in ('../../outside.xml','https://example.invalid/x','missing.xml','..%2f..%2foutside.xml','file:///C:/outside.xml'):
            stream=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(self.data)) as source,zipfile.ZipFile(stream,'w') as output:
                for entry in source.infolist():
                    content=source.read(entry.filename)
                    if entry.filename=='word/_rels/document.xml.rels':
                        content=content.replace(b'Target="styles.xml"',('Target="'+target+'"').encode())
                    output.writestr(entry,content)
            with patch('subprocess.run',side_effect=AssertionError('Must not execute')),self.assertRaises(DocumentAgentError):self.renderer.render(stream.getvalue(),'report.docx')


if __name__=='__main__':unittest.main()
