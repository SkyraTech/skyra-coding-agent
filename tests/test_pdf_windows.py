"""Physical-page selection, coverage integrity and real later-page OCR."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from skyra_file_skills import LocalFiles, FileTools, FileReadError
from skyra_file_skills.documents import DocumentReader
from test_document_search import OCR

def page_pdf(scanned=False):
    if scanned:
        from PIL import Image, ImageDraw, ImageFont
        pages=[]
        for number in range(1,5):
            image=Image.new('RGB',(1200,400),'white')
            ImageDraw.Draw(image).text((30,80),f'SKYRA PAGE {number} INVOICE {number*111}',font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',48),fill='black')
            pages.append(image)
        output=io.BytesIO();pages[0].save(output,format='PDF',save_all=True,append_images=pages[1:],resolution=100)
        return output.getvalue()
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
    writer=PdfWriter()
    font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    reference=writer._add_object(font)
    for number in range(1,5):
        page=writer.add_blank_page(width=500,height=500)
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):reference})})
        stream=DecodedStreamObject();stream.set_data(f'BT /F1 12 Tf 20 400 Td (Page {number} evidence) Tj ET'.encode())
        page[NameObject('/Contents')]=writer._add_object(stream)
    output=io.BytesIO();writer.write(output);return output.getvalue()

@unittest.skipUnless(__import__('importlib.util',fromlist=['find_spec']).find_spec('pypdf'),'Run in isolated document runtime')
class PdfWindowTests(unittest.TestCase):
    def setUp(self):self.reader=DocumentReader(sys.executable)
    def test_later_digital_pages_only_and_continuation(self):
        raw=page_pdf();result=self.reader.read(raw,'source.pdf',start_page=3,max_pages=1)
        self.assertIn('Page 3 evidence',result['content']);self.assertNotIn('Page 1 evidence',result['content'])
        coverage=result['page_window'];self.assertEqual([3],coverage['pages_examined']);self.assertEqual(4,coverage['total_pages'])
        self.assertTrue(coverage['window_complete']);self.assertTrue(result['truncated']);self.assertEqual(4,coverage['next_page'])
    def test_search_offsets_are_relative_to_the_same_page_window(self):
        raw=page_pdf();found=self.reader.search(raw,'source.pdf','Page 4',start_page=3,max_pages=2)
        self.assertEqual(2,found['matches'][0]['extracted_line'])
        read=self.reader.read(raw,'source.pdf',start_page=3,max_pages=2,start_line=2,max_lines=1)
        self.assertIn('Page 4 evidence',read['content']);self.assertEqual(found['sha256'],read['sha256'])
    def test_out_of_range_never_falls_back_to_first_page(self):
        result=self.reader.read(page_pdf(),'source.pdf',start_page=10,max_pages=2)
        self.assertEqual('',result['content']);self.assertEqual([],result['page_window']['pages_examined'])
        self.assertIsNone(result['page_window']['start_page']);self.assertFalse(result['page_window']['window_complete'])
        self.assertTrue(result['truncated']);self.assertTrue(any('outside this PDF' in value for value in result['warnings']))
    def test_invalid_page_fields_and_non_pdf_fail_before_worker(self):
        for options in ({'start_page':0,'max_pages':1},{'start_page':True,'max_pages':1},{'start_page':1,'max_pages':3},{'start_page':1},{'max_pages':1},{'start_page':1_000_001,'max_pages':1}):
            with self.subTest(options=options),self.assertRaises(FileReadError):self.reader.read(page_pdf(),'source.pdf',**options)
        with self.assertRaises(FileReadError):self.reader.read(b'\x89PNG\r\n\x1a\n','image.png',start_page=1,max_pages=1)
    def test_shared_tool_and_authorization_boundary(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':sys.executable}):
            root=Path(folder);(root/'source.pdf').write_bytes(page_pdf())
            tools=FileTools(LocalFiles(root,include_documents=True),lambda *args:True)
            result=tools.execute('files.search_text',{'path':'source.pdf','query':'Page 4','start_page':4,'max_pages':1})
            self.assertEqual([4],result['page_window']['pages_examined'])
            with self.assertRaises(FileReadError):FileTools(tools.source,lambda *args:False).execute('files.read_text',{'path':'source.pdf','start_page':4,'max_pages':1})
    @unittest.skipUnless(Path(OCR).is_file(),'Local OCR unavailable')
    def test_actual_scan_page_three_is_read_and_first_pages_are_not(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':OCR}):
            result=self.reader.read(page_pdf(True),'scan.pdf',start_page=3,max_pages=1)
        self.assertIn('PAGE 3 INVOICE 333',result['content']);self.assertNotIn('INVOICE 111',result['content'])
        self.assertIn('page 3, rendered',result['content']);self.assertEqual([3],result['page_window']['pages_examined'])
    @unittest.skipUnless(Path(OCR).is_file(),'Local OCR unavailable')
    def test_legacy_scan_continuation_points_to_skipped_page(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':OCR}):result=self.reader.read(page_pdf(True),'scan.pdf')
        self.assertEqual(3,result['page_window']['next_page']);self.assertFalse(result['page_window']['window_complete'])
        self.assertTrue(result['truncated'])
    def test_worker_cannot_return_a_different_page_window(self):
        from types import SimpleNamespace
        payload={'units':[{'locator':'page 1','text':'wrong page'}],'warnings':[],'truncated':False,'page_window':{
            'total_pages':4,'requested_start_page':3,'requested_max_pages':1,'start_page':1,'end_page':1,
            'pages_examined':[1],'window_complete':True,'next_page':4}}
        with patch('skyra_file_skills.documents.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode())):
            with self.assertRaises(FileReadError):self.reader.read(page_pdf(),'source.pdf',start_page=3,max_pages=1)

if __name__=='__main__':unittest.main()
