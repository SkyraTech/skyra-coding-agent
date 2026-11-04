"""CSV record fidelity, bounds, privacy and host authority."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import test_project_chat
from skyra_file_skills import FileTools, LocalFiles, FileReadError
from skyra_file_skills.csv_reader import read, search, selection


def sample():
    return b'name,note,password,total\r\nfirst,"quoted, value",DO_NOT_DISCLOSE,12\r\nlater,"two\r\nlines",ALSO_PRIVATE,=D1*2\r\nshort,,\r\n'


class CsvTests(unittest.TestCase):
    def test_multiline_record_and_exact_source_spans(self):
        result=read(sample(),'data.csv',csv_selection={'start_record':2,'max_records':1,'columns':[1,2,4]})
        self.assertIn('CSV record 2, column 2, source lines 3-4: "two\\r\\nlines"',result['content'])
        self.assertIn('=D1*2',result['content']);self.assertNotIn('first',result['content'])
        self.assertTrue(result['csv_selection']['selection_complete']);self.assertEqual(3,result['csv_selection']['next_record'])
    def test_search_then_read_preserves_extracted_scope(self):
        scope={'start_record':2,'max_records':1,'columns':[1,2]}
        match=search(sample(),'data.csv','two',csv_selection=scope)['matches'][0]
        result=read(sample(),'data.csv',csv_selection=scope,start_line=match['extracted_line'],max_lines=1)
        self.assertEqual(match['locator'],result['units'][0]['locator']);self.assertEqual(2,result['units'][0]['record'])
    def test_sensitive_headers_and_values_are_never_searchable(self):
        for scope in ({},{'columns':[3]}):
            result=read(sample(),'data.csv',csv_selection=scope)
            self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result));self.assertNotIn('ALSO_PRIVATE',json.dumps(result))
            self.assertEqual([],search(sample(),'data.csv','PRIVATE',csv_selection=scope)['matches'])
        result=read(b'name,note\nx,Bearer HIDDEN_VALUE\n','data.csv',csv_selection={})
        self.assertNotIn('HIDDEN_VALUE',json.dumps(result))
    def test_missing_and_empty_cells_are_distinct(self):
        result=read(sample(),'data.csv',csv_selection={'start_record':3,'max_records':1,'columns':[2,4]})
        self.assertFalse(result['units'][0]['missing']);self.assertEqual('""',result['units'][0]['text'])
        self.assertTrue(result['units'][1]['missing']);self.assertEqual('[missing cell]',result['units'][1]['text'])
    def test_headerless_and_explicit_dialects(self):
        for delimiter in (';','\t','|',','):
            data=(f'a{delimiter}b\nx{delimiter}y\n').encode()
            result=read(data,'data.csv',csv_selection={'has_header':False,'delimiter':delimiter,'columns':[2]})
            self.assertEqual('"b"',result['units'][0]['text']);self.assertIsNone(result['units'][0]['header'])
            self.assertEqual(0,result['csv_selection']['header_columns'])
    def test_duplicate_headers_use_index_not_ambiguous_name(self):
        result=read(b'name,name\na,b\n','data.csv',csv_selection={'columns':[2]})
        self.assertEqual(2,result['units'][0]['column']);self.assertEqual('"b"',result['units'][0]['text'])
    def test_late_and_out_of_range_do_not_fall_back(self):
        data=('name\n'+''.join(f'row-{i}\n' for i in range(1,1001))).encode()
        result=read(data,'data.csv',csv_selection={'start_record':1000,'max_records':1})
        self.assertIn('row-1000',result['content']);self.assertIsNone(result['csv_selection']['next_record'])
        result=read(data,'data.csv',csv_selection={'start_record':1001})
        self.assertEqual([],result['units']);self.assertEqual(0,result['csv_selection']['records_returned'])
    def test_bad_or_unbounded_selectors_fail(self):
        for value in (None,[],{'unknown':1},{'start_record':True},{'start_record':0},{'start_record':10001},
                      {'max_records':21},{'delimiter':'::'},{'delimiter':[]},{'has_header':1},
                      {'columns':[]},{'columns':[1,1]},{'columns':[True]},{'columns':[101]}, {'columns':list(range(1,27))}):
            with self.subTest(value=value),self.assertRaises(FileReadError):selection(value)
        self.assertEqual([1,3],selection({'columns':[3,1]})['columns'])
    def test_malformed_large_cells_and_wrong_format_fail(self):
        for data,name in ((b'a,b\n"unterminated','data.csv'),(b'a\n'+b'x'*32769,'data.csv'),(b'a\n1','data.json'),(b'x'*1048577,'data.csv')):
            with self.subTest(name=name,size=len(data)),self.assertRaises(FileReadError):read(data,name,csv_selection={})
    def test_unicode_bom_and_formula_text_are_preserved(self):
        data='name,note\r\nCafe,=1+1\r\n'.encode('utf-16')
        self.assertIn('=1+1',read(data,'data.csv',csv_selection={})['content'])
    def test_large_window_remains_bounded_and_partial(self):
        data=(','.join(f'h{i}' for i in range(30))+'\n'+('\n'.join(','.join('x' for _ in range(30)) for _ in range(21)))).encode()
        result=read(data,'data.csv',csv_selection={'max_records':20})
        self.assertEqual(500,result['total_lines']);self.assertFalse(result['csv_selection']['selection_complete'])
        self.assertEqual(21,result['csv_selection']['next_record']);self.assertTrue(result['truncated'])
    def test_original_bytes_and_authorization_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'data.csv';path.write_bytes(sample());calls=[]
            tools=FileTools(LocalFiles(Path(directory)),lambda *args:calls.append(args) or len(calls)==1)
            with self.assertRaises(FileReadError):tools.execute('files.read_text',{'path':'data.csv','csv_selection':{}})
            self.assertEqual(2,len(calls));self.assertEqual(sample(),path.read_bytes())
            result=read(sample(),'data.csv',csv_selection={})
            self.assertEqual(hashlib.sha256(sample()).hexdigest(),result['sha256'])


if __name__=='__main__':unittest.main()
