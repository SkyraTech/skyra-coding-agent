"""JSON Pointer fidelity, privacy, limits and shared source authority."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import test_project_chat  # Configures local package imports, without starting a host.
from skyra_file_skills import FileTools, LocalFiles, FileReadError
from skyra_file_skills.structured import read, search


class StructuredTests(unittest.TestCase):
    def data(self):return json.dumps({'items':[{'name':'first'},{'name':'later','active':True}],
        'a/b':{'~name':None},'password':{'nested':'DO_NOT_DISCLOSE'},'safe':{}}).encode()
    def test_exact_pointer_and_escaped_keys(self):
        result=read(self.data(),'data.json',json_pointer='/items/1')
        self.assertIn('/items/1/name: "later"',result['content']);self.assertNotIn('first',result['content'])
        self.assertIn('/items/1/active: true',result['content']);self.assertTrue(result['json_selection']['selection_complete'])
        self.assertIn('null',read(self.data(),'data.json',json_pointer='/a~1b/~0name')['content'])
        self.assertEqual('{}',read(self.data(),'data.json',json_pointer='/safe')['units'][0]['text'])
    def test_missing_pointer_and_null_are_distinct(self):
        result=read(self.data(),'data.json',json_pointer='/missing')
        self.assertFalse(result['json_selection']['found']);self.assertEqual([],result['units'])
        self.assertTrue(read(self.data(),'data.json',json_pointer='/a~1b/~0name')['json_selection']['found'])
    def test_sensitive_ancestors_cannot_be_bypassed(self):
        for scope in ('','/password','/password/nested'):
            result=read(self.data(),'data.json',json_pointer=scope)
            self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result))
            self.assertEqual([],search(self.data(),'data.json','DO_NOT_DISCLOSE',json_pointer=scope)['matches'])
        self.assertTrue(read(self.data(),'data.json',json_pointer='/password/nested')['json_selection']['protected'])
    def test_sensitive_values_and_urls_stay_redacted(self):
        data=json.dumps({'note':'Bearer TOP_SECRET_VALUE','url':'https://example.test/?key=HIDDEN','normal':'ok'}).encode()
        result=read(data,'data.json',json_pointer='')
        self.assertNotIn('TOP_SECRET_VALUE',json.dumps(result));self.assertNotIn('HIDDEN',json.dumps(result))
    def test_search_and_read_offsets_have_same_scope(self):
        match=search(self.data(),'data.json','later',json_pointer='/items')['matches'][0]
        result=read(self.data(),'data.json',json_pointer='/items',start_line=match['extracted_line'],max_lines=1)
        self.assertEqual(match['locator'],result['units'][0]['locator'])
        self.assertEqual(hashlib.sha256(self.data()).hexdigest(),result['sha256'])
    def test_ambiguous_malformed_deep_and_nonfinite_fail_safely(self):
        for data in (b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":1e999}',b'{broken',b'['*65+b'0'+b']'*65,b'['+b'0,'*20000+b'0]'):
            with self.subTest(data=data[:24]),self.assertRaises(FileReadError):read(data,'data.json',json_pointer='')
    def test_invalid_selectors_do_not_execute(self):
        for scope in (None,True,'$.items','/a~2b','/a\n','/'+('a'*256)):
            with self.subTest(scope=scope),self.assertRaises(FileReadError):read(self.data(),'data.json',json_pointer=scope)
        with self.assertRaises(FileReadError):read(self.data(),'data.yaml',json_pointer='')
        for scope in ('/items/01','/items/-','/items/-1','/items/99999999999999999999'):
            self.assertFalse(read(self.data(),'data.json',json_pointer=scope)['json_selection']['found'])
    def test_wide_root_is_partial_but_later_pointer_is_accessible(self):
        data=json.dumps({'items':list(range(700))}).encode()
        result=read(data,'data.json',json_pointer='')
        self.assertEqual(500,result['total_lines']);self.assertTrue(result['truncated'])
        self.assertFalse(result['json_selection']['selection_complete'])
        self.assertIn('699',read(data,'data.json',json_pointer='/items/699')['content'])
    def test_source_authorization_revalidated_and_originals_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'data.json';path.write_bytes(self.data());calls=[]
            tools=FileTools(LocalFiles(Path(directory)),lambda *args:calls.append(args) or True)
            result=tools.execute('files.read_text',{'path':'data.json','json_pointer':'/items/1'})
            self.assertIn('later',result['content']);self.assertEqual(2,len(calls));self.assertEqual(self.data(),path.read_bytes())
            with self.assertRaises(FileReadError):tools.execute('files.read_text',{'path':'data.json','json_pointer':'','start_page':1})
            deny=FileTools(LocalFiles(Path(directory)),lambda *args:False)
            with self.assertRaises(FileReadError):deny.execute('files.read_text',{'path':'data.json','json_pointer':''})


if __name__=='__main__':unittest.main()
