"""Real parser and security tests using only synthetic local documents."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from skyra_file_skills import LocalFiles, FileTools, FileReadError, skill
from skyra_file_skills.documents import DocumentReader, validate_document

def office(extension):
    stream=io.BytesIO()
    if extension=='.docx':
        from docx import Document
        value=Document();value.add_paragraph('Synthetic document evidence')
        value.add_table(rows=1,cols=1).cell(0,0).text='Table evidence'
        value.save(stream)
    elif extension=='.xlsx':
        from openpyxl import Workbook
        value=Workbook();value.active.title='Budget';value.active['A1']='Synthetic cell evidence'
        value.active['B2']='=1+2';value.save(stream);value.close()
    else:
        from pptx import Presentation
        value=Presentation();slide=value.slides.add_slide(value.slide_layouts[1]);slide.shapes.title.text='Synthetic slide evidence';value.save(stream)
    return stream.getvalue()

def pdf():
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer=PdfWriter();page=writer.add_blank_page(width=500,height=500)
    font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
    stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 20 400 Td (Synthetic PDF evidence) Tj ET')
    page[NameObject('/Contents')]=writer._add_object(stream)
    writer.add_blank_page(width=500,height=500)
    output=io.BytesIO();writer.write(output);return output.getvalue()

@unittest.skipUnless(all(__import__('importlib.util',fromlist=['find_spec']).find_spec(name) for name in ('pypdf','docx','openpyxl','pptx')), 'Run with the isolated document-reader environment')
class DocumentTests(unittest.TestCase):
    def setUp(self):self.reader=DocumentReader(sys.executable)
    def test_office_real_provenance_and_unchanged_original(self):
        for extension,locator in [('.docx','body block 1'),('.xlsx','sheet Budget, cell A1'),('.pptx','slide 1')]:
            raw=office(extension);digest=hashlib.sha256(raw).hexdigest()
            result=self.reader.read(raw,'sample'+extension)
            self.assertIn('Synthetic',result['content']);self.assertIn(locator,result['content'])
            self.assertEqual(digest,result['sha256']);self.assertEqual(digest,hashlib.sha256(raw).hexdigest())
            self.assertIn('not original source lines',result['line_basis']);self.assertTrue(result['warnings'])
    def test_pdf_text_pages_and_empty_page_warning(self):
        result=self.reader.read(pdf(),'sample.pdf')
        self.assertIn('page 1',result['content']);self.assertIn('Synthetic PDF evidence',result['content'])
        self.assertTrue(any('Page 2' in warning and 'OCR' in warning for warning in result['warnings']))
    def test_formula_is_text_not_evaluated(self):
        result=self.reader.read(office('.xlsx'),'sample.xlsx')
        self.assertIn('cell B2: =1+2',result['content'])
    def test_unit_pagination(self):
        result=self.reader.read(office('.xlsx'),'sample.xlsx',start_line=2,max_lines=1)
        self.assertEqual(2,result['units'][0]['extracted_line']);self.assertIn('cell B2',result['units'][0]['locator']);self.assertTrue(result['truncated'])
    def test_document_not_silently_decoded_as_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'sample.docx').write_bytes(office('.docx'))
            with self.assertRaises(FileReadError):LocalFiles(root).read_bytes('sample.docx')
            source=LocalFiles(root,include_documents=True)
            self.assertEqual('sample.docx',source.list_files()['entries'][0]['path'])
            with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':sys.executable}):
                result=FileTools(source,lambda *args:True).execute('files.read_text',{'path':'sample.docx'})
            self.assertIn('Synthetic',result['content'])
            with self.assertRaises(FileReadError):FileTools(source,lambda *args:False).execute('files.read_text',{'path':'sample.docx'})
    def test_signatures_and_legacy_formats_fail_closed(self):
        for name,data in [('sample.pdf',b'hello'),('sample.docx',pdf()),('sample.xlsx',office('.docx')),('sample.doc',b'legacy')]:
            with self.subTest(name=name),self.assertRaises(FileReadError):self.reader.read(data,name)
    def test_archive_security_preflight(self):
        cases=[('../outside.xml',b'x'),('word/vbaProject.bin',b'x'),('word/embeddings/a.bin',b'x'),('word/entity.xml',b'<!DOCTYPE x [<!ENTITY a "x">]>'),('word/_rels/x.rels',b'<Relationships><Relationship TargetMode="External" Type="image" Target="https://example.invalid/x" /></Relationships>')]
        for name,content in cases:
            output=io.BytesIO()
            with zipfile.ZipFile(output,'w') as archive:
                archive.writestr('[Content_Types].xml','<Types/>');archive.writestr('word/document.xml','<doc/>');archive.writestr(name,content)
            with self.subTest(name=name),self.assertRaises(FileReadError):validate_document(output.getvalue(),'sample.docx')
    def test_archive_expansion_limit(self):
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('word/document.xml','x'*500000)
        with self.assertRaises(FileReadError):validate_document(output.getvalue(),'sample.docx')
    def test_encrypted_pdf_unavailable(self):
        from pypdf import PdfWriter
        writer=PdfWriter();writer.add_blank_page(width=500,height=500);writer.encrypt('synthetic')
        output=io.BytesIO();writer.write(output)
        with self.assertRaises(FileReadError):self.reader.read(output.getvalue(),'sample.pdf')
    def test_sensitive_document_text_redacted(self):
        from docx import Document
        value=Document();value.add_paragraph('password = DO_NOT_DISCLOSE');output=io.BytesIO();value.save(output)
        result=self.reader.read(output.getvalue(),'sample.docx');self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result));self.assertTrue(result['redacted'])
    def test_missing_runtime_and_deadline_are_safe(self):
        with self.assertRaises(FileReadError):DocumentReader('relative/python').read(pdf(),'sample.pdf')
        import subprocess
        with patch('skyra_file_skills.documents.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',15)):
            with self.assertRaisesRegex(FileReadError,'deadline'):self.reader.read(pdf(),'sample.pdf')
    def test_shared_skill(self):self.assertIn('Word page numbers are unavailable',skill('document-reading')['instructions'])

if __name__=='__main__':unittest.main()
