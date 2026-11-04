"""Bounded YAML node selection; no constructors or alias expansion."""
import json
from pathlib import Path
import tempfile
import unittest
import test_project_chat
from skyra_file_skills import FileTools,LocalFiles,FileReadError
from skyra_file_skills.yaml_reader import read,search,selection


def sample():return b'name: first\n---\nservices:\n  - name: earlier\n  - name: YAML_SELECTED_EVIDENCE\n    date: 2026-10-28\n    enabled: yes\npassword:\n  nested: DO_NOT_DISCLOSE\n'


class YamlTests(unittest.TestCase):
    def test_exact_document_path_and_scalar_spellings(self):
        result=read(sample(),'data.yaml',yaml_selection={'document':2,'path':['services',1]})
        self.assertIn('YAML_SELECTED_EVIDENCE',result['content']);self.assertNotIn('earlier',result['content'])
        self.assertEqual(['str','timestamp','bool'],[u['scalar_tag'] for u in result['units']])
        self.assertEqual('yes',result['units'][2]['text']);self.assertEqual(5,result['units'][0]['source_line'])
    def test_missing_null_and_empty_document_are_distinct(self):
        self.assertTrue(read(b'a: null\n','x.yml',yaml_selection={'path':['a']})['yaml_selection']['found'])
        self.assertEqual([],read(b'a: null\n','x.yml',yaml_selection={'path':['missing']})['units'])
        self.assertEqual([],read(sample(),'x.yaml',yaml_selection={'document':3})['units'])
        self.assertEqual([],read(b'  \n','x.yaml',yaml_selection={})['units'])
    def test_sensitive_ancestors_stay_unavailable(self):
        for path in ([],['password'],['password','nested']):
            scope={'document':2,'path':path};result=read(sample(),'x.yaml',yaml_selection=scope)
            self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result))
            self.assertEqual([],search(sample(),'x.yaml','DO_NOT_DISCLOSE',yaml_selection=scope)['matches'])
        self.assertTrue(read(sample(),'x.yaml',yaml_selection={'document':2,'path':['password','nested']})['yaml_selection']['protected'])
    def test_unsafe_or_ambiguous_documents_fail(self):
        for raw in (b'a: !!python/object/apply:os.system ["DO_NOT_RUN"]',b'a: &x 1\nb: *x',b'a: !custom x',
                    b'a: !!binary eA==',b'a: 1\na: 2',b'yes: x',b'1: x',b'? [a,b]\n: value',b'<<: {a: 1}',b'a: [unterminated'):
            with self.subTest(raw=raw),self.assertRaises(FileReadError):read(raw,'x.yaml',yaml_selection={})
    def test_depth_document_and_node_limits(self):
        for raw in (b'['*65+b'x'+b']'*65,(b'---\na\n')*21,b'['+b'x,'*20001+b']'):
            with self.subTest(size=len(raw)),self.assertRaises(FileReadError):read(raw,'x.yaml',yaml_selection={})
    def test_search_then_read_preserves_local_scope(self):
        scope={'document':2,'path':['services']}
        match=search(sample(),'x.yaml','YAML_SELECTED_EVIDENCE',yaml_selection=scope)['matches'][0]
        result=read(sample(),'x.yaml',yaml_selection=scope,start_line=match['extracted_line'],max_lines=1)
        self.assertEqual(match['locator'],result['units'][0]['locator'])
    def test_wrong_types_paths_and_formats_fail(self):
        for scope in (None,[],{'extra':1},{'document':True},{'document':0},{'document':21},{'path':[True]},
                      {'path':[-1]},{'path':[20001]},{'path':['x']*33},{'path':['x\n']}):
            with self.subTest(scope=scope),self.assertRaises(FileReadError):selection(scope)
        with self.assertRaises(FileReadError):read(sample(),'x.json',yaml_selection={})
    def test_keys_are_exact_strings_and_indexes_are_integers(self):
        raw=b'"1": value\nlist: [a,b]\n'
        self.assertIn('value',read(raw,'x.yaml',yaml_selection={'path':['1']})['content'])
        self.assertFalse(read(raw,'x.yaml',yaml_selection={'path':[1]})['yaml_selection']['found'])
        self.assertFalse(read(raw,'x.yaml',yaml_selection={'path':['list','0']})['yaml_selection']['found'])
    def test_partial_evidence_and_later_direct_selection(self):
        raw=('items: ['+','.join('x'+str(i) for i in range(501))+']').encode()
        result=read(raw,'x.yaml',yaml_selection={})
        self.assertEqual(500,result['total_lines']);self.assertFalse(result['yaml_selection']['selection_complete'])
        self.assertIn('x500',read(raw,'x.yaml',yaml_selection={'path':['items',500]})['content'])
    def test_originals_and_revalidated_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'x.yaml';file.write_bytes(sample());calls=[]
            tools=FileTools(LocalFiles(Path(directory)),lambda *args:calls.append(args) or True)
            result=tools.execute('files.read_text',{'path':'x.yaml','yaml_selection':{'document':2,'path':['services',1]}})
            self.assertIn('YAML_SELECTED_EVIDENCE',result['content']);self.assertEqual(2,len(calls));self.assertEqual(sample(),file.read_bytes())
            with self.assertRaises(FileReadError):tools.execute('files.read_text',{'path':'x.yaml','yaml_selection':{},'xml_path':[]})


if __name__=='__main__':unittest.main()
