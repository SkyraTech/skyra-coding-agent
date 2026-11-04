"""Real XLSX selection, fidelity, resource and provenance tests; synthetic files."""
import io
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from skyra_file_skills import LocalFiles, FileTools, FileReadError
from skyra_file_skills.documents import DocumentReader
from skyra_file_skills.spreadsheet import selection,range_bounds

def workbook_bytes():
    from openpyxl import Workbook
    book=Workbook();book.active.title='Overview';book.active['A1']='Overview only'
    sales=book.create_sheet('Sales');sales['A10']='password = DO_NOT_DISCLOSE'
    sales['A5000']='NATIVE_WORKSHEET_EVIDENCE order A';sales['B5000']=1200;sales['C5000']='=B5000*2'
    sales['A5001']='second transaction';sales['B5001']=125;sales['C5001']='=B5001*2';sales['A6000']='different later range'
    archive=book.create_sheet('Archive');archive.sheet_state='hidden';archive['A1']='Hidden sample evidence'
    output=io.BytesIO();book.save(output);book.close();return output.getvalue()

@unittest.skipUnless(__import__('importlib.util',fromlist=['find_spec']).find_spec('openpyxl'),'Run with isolated document runtime')
class SpreadsheetTests(unittest.TestCase):
    def setUp(self):self.reader=DocumentReader(sys.executable)
    def test_named_later_range_and_formula_fidelity_without_writes(self):
        raw=workbook_bytes();result=self.reader.read(raw,'sales.xlsx',sheet_name='Sales',cell_range='A5000:C5001')
        self.assertIn('NATIVE_WORKSHEET_EVIDENCE',result['content']);self.assertIn('cell C5000: =B5000*2',result['content'])
        self.assertNotIn('Overview only',result['content']);self.assertNotIn('2400',result['content'])
        selected=result['workbook']['selection'];self.assertEqual(6,selected['cells_examined']);self.assertEqual(2,selected['formula_cells'])
        self.assertTrue(selected['range_complete']);self.assertTrue(result['truncated']);self.assertEqual(hashlib.sha256(raw).hexdigest(),result['sha256'])
    def test_discovery_catalogue_and_legacy_budget_are_bounded(self):
        result=self.reader.read(workbook_bytes(),'sales.xlsx')
        self.assertEqual(3,result['workbook']['total_sheets']);self.assertLessEqual(result['workbook']['cells_examined'],500)
        self.assertTrue(result['truncated']);self.assertEqual('hidden',result['workbook']['sheets'][2]['state'])
    def test_missing_worksheet_does_not_fall_back(self):
        result=self.reader.read(workbook_bytes(),'sales.xlsx',sheet_name='Missing',cell_range='A1:B2')
        self.assertEqual('',result['content']);self.assertIsNone(result['workbook']['selection']['sheet_name'])
        self.assertEqual(0,result['workbook']['cells_examined']);self.assertTrue(result['truncated'])
    def test_hidden_sheet_is_explicit_and_formulas_never_evaluate(self):
        result=self.reader.read(workbook_bytes(),'sales.xlsx',sheet_name='Archive',cell_range='A1')
        self.assertIn('Hidden sample evidence',result['content']);self.assertEqual('hidden',result['workbook']['selection']['sheet_state'])
        self.assertTrue(any('hidden' in warning for warning in result['warnings']))
    def test_search_offsets_preserve_the_same_range(self):
        raw=workbook_bytes();found=self.reader.search(raw,'sales.xlsx','second transaction',sheet_name='Sales',cell_range='A5000:C5001')
        self.assertEqual(4,found['matches'][0]['extracted_line'])
        result=self.reader.read(raw,'sales.xlsx',sheet_name='Sales',cell_range='A5000:C5001',start_line=4,max_lines=1)
        self.assertIn('cell A5001: second transaction',result['content']);self.assertEqual(found['sha256'],result['sha256'])
    def test_empty_cells_are_counted_without_inventing_values(self):
        result=self.reader.read(workbook_bytes(),'sales.xlsx',sheet_name='Sales',cell_range='D9000:E9001')
        self.assertEqual('',result['content']);self.assertEqual(0,result['workbook']['selection']['nonempty_cells'])
        self.assertLessEqual(result['workbook']['selection']['cells_examined'],4)
    def test_invalid_unbounded_or_executable_ranges_fail_closed(self):
        for value in ['A:A','1:10','A1:XFD1048576','A0','XFE1','A1048577','B2:A1','A1,B2','Sales!A1','$A$1','=WEBSERVICE("https://example.invalid")','A1:AY11','A1:A201']:
            with self.subTest(value=value),self.assertRaises(FileReadError):selection('.xlsx','Sales',value)
        for extension,sheet in [('.pdf','Sales'),('.xlsx',None),('.xlsx',False),('.xlsx','bad/name'),('.xlsx','a'*32)]:
            with self.assertRaises(FileReadError):selection(extension,sheet,'A1')
        self.assertEqual('A1:T25',selection('.xlsx','Sales',None)['cell_range']);self.assertEqual((16384,1048576,16384,1048576),range_bounds('XFD1048576'))
    def test_secret_cells_are_not_returned_by_read_or_search(self):
        raw=workbook_bytes();result=self.reader.read(raw,'sales.xlsx',sheet_name='Sales',cell_range='A10')
        self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result));self.assertTrue(result['redacted'])
        self.assertEqual([],self.reader.search(raw,'sales.xlsx','DO_NOT_DISCLOSE',sheet_name='Sales',cell_range='A10')['matches'])
    def test_project_tools_keep_authority_and_canonicalize_range(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':sys.executable}):
            root=Path(folder);original=workbook_bytes();(root/'sales.xlsx').write_bytes(original)
            tools=FileTools(LocalFiles(root,include_documents=True),lambda *args:True)
            result=tools.execute('files.read_text',{'path':'sales.xlsx','sheet_name':'Sales','cell_range':'a5000:c5001'})
            self.assertEqual('A5000:C5001',result['workbook']['selection']['range']);self.assertEqual(original,(root/'sales.xlsx').read_bytes())
            with self.assertRaises(FileReadError):FileTools(tools.source,lambda *args:False).execute('files.read_text',{'path':'sales.xlsx','sheet_name':'Sales'})
    def test_worker_cannot_return_a_different_sheet(self):
        from types import SimpleNamespace
        from skyra_file_skills.spreadsheet import extract
        raw=workbook_bytes();result=extract(raw,selection('.xlsx','Sales','A5000'))
        result['workbook']['selection']['sheet_name']='Overview'
        with patch('skyra_file_skills.documents.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(result).encode())):
            with self.assertRaises(FileReadError):self.reader.read(raw,'sales.xlsx',sheet_name='Sales',cell_range='A5000')

if __name__=='__main__':unittest.main()
