"""Real bounded document search and local scanned PDF OCR; synthetic inputs only."""
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from skyra_file_skills import LocalFiles, FileTools, FileReadError
from skyra_file_skills.documents import DocumentReader
from test_documents import office,pdf

OCR='C:/Program Files/Tesseract-OCR/tesseract.exe'

def scanned_pdf(pages=1):
    from PIL import Image,ImageDraw,ImageFont
    image=Image.new('RGB',(1200,400),'white')
    ImageDraw.Draw(image).text((30,80),'SKYRA SCANNED INVOICE 142',font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',48),fill='black')
    output=io.BytesIO();image.save(output,format='PDF',save_all=True,append_images=[image]*(pages-1),resolution=100)
    return output.getvalue()

@unittest.skipUnless(all(__import__('importlib.util',fromlist=['find_spec']).find_spec(name) for name in ('pypdf','docx','openpyxl','pptx','pypdfium2')), 'Run with isolated document-reader runtime')
class SearchTests(unittest.TestCase):
    def setUp(self):self.reader=DocumentReader(sys.executable)
    def test_office_and_pdf_literal_search_return_provenance_and_hash(self):
        for name,data,query,location in [('notes.docx',office('.docx'),'SYNTHETIC','body block'),('budget.xlsx',office('.xlsx'),'cell evidence','cell A1'),('slides.pptx',office('.pptx'),'slide evidence','slide 1'),('notes.pdf',pdf(),'PDF evidence','page 1')]:
            with self.subTest(name=name):
                result=self.reader.search(data,name,query)
                self.assertEqual(1,len(result['matches']));match=result['matches'][0]
                self.assertIn(location,match['locator']);self.assertEqual(result['sha256'],match['sha256'])
                self.assertEqual('bounded extracted units',result['coverage'])
    def test_authorized_project_document_search(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':sys.executable}):
            root=Path(folder);(root/'notes.docx').write_bytes(office('.docx'))
            tools=FileTools(LocalFiles(root,include_documents=True),lambda *args:True)
            self.assertIn('body block',tools.execute('files.search_text',{'path':'notes.docx','query':'Table evidence'})['matches'][0]['locator'])
    def test_search_redaction_and_truncation(self):
        from docx import Document
        document=Document();document.add_paragraph('password = PRIVATE_SEARCH');document.add_paragraph('visible evidence');document.add_paragraph('visible evidence')
        output=io.BytesIO();document.save(output);raw=output.getvalue()
        result=self.reader.search(raw,'notes.docx','PRIVATE_SEARCH');self.assertEqual([],result['matches']);self.assertNotIn('PRIVATE_SEARCH',str(result))
        limited=self.reader.search(raw,'notes.docx','visible',max_matches=1);self.assertEqual(1,len(limited['matches']));self.assertTrue(limited['truncated'])
    def test_search_invalid_arguments_fail_before_extraction(self):
        for query,limit in [('',12),('x',False),('x',0),('x'*257,12)]:
            with self.assertRaises(FileReadError):self.reader.search(b'invalid','notes.pdf',query,max_matches=limit)
    @unittest.skipUnless(Path(OCR).is_file(),'Local English OCR unavailable')
    def test_actual_scanned_pdf_ocr_and_named_search(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':OCR}):
            raw=scanned_pdf();result=self.reader.read(raw,'scan.pdf')
            self.assertIn('SKYRA SCANNED INVOICE 142',result['content']);self.assertIn('page 1, rendered image 1',result['content'])
            found=self.reader.search(raw,'scan.pdf','INVOICE 142');self.assertEqual(1,len(found['matches']))
            self.assertIn('pixels',found['matches'][0]['locator'])
            self.assertTrue(any('may contain errors' in warning for warning in result['warnings']))
    @unittest.skipUnless(Path(OCR).is_file(),'Local English OCR unavailable')
    def test_scan_page_limit_is_explicit_and_no_hit_is_partial(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':OCR}):
            result=self.reader.search(scanned_pdf(3),'scan.pdf','not present')
            self.assertEqual([],result['matches']);self.assertTrue(result['truncated'])
            self.assertTrue(any('Page 3 skipped' in warning for warning in result['warnings']))
    def test_scanned_pdf_without_ocr_remains_honestly_partial(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':''}):
            result=self.reader.search(scanned_pdf(),'scan.pdf','invoice')
            self.assertEqual([],result['matches']);self.assertTrue(result['truncated']);self.assertTrue(any('not configured' in warning for warning in result['warnings']))
    def test_active_pdf_rejected_before_rendering(self):
        from pypdf import PdfWriter
        writer=PdfWriter();writer.add_blank_page(width=500,height=500);writer.add_js('app.alert("synthetic")')
        output=io.BytesIO();writer.write(output)
        # JavaScript name tree must never be treated as document text.
        with self.assertRaises(FileReadError):self.reader.read(output.getvalue(),'active.pdf')

if __name__=='__main__':unittest.main()
