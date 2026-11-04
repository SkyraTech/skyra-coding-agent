"""Safe XML parsing, exact scope, namespace and mixed-content fidelity."""
import json
from pathlib import Path
import tempfile
import unittest
import test_project_chat
from skyra_file_skills import FileTools,LocalFiles,FileReadError
from skyra_file_skills.xml_reader import read,search,selection


def sample():return b'<root xmlns="urn:skyra:test"><item id="1">first</item><item id="2">XML_SELECTED_EVIDENCE<part>inside</part>after</item><password><nested>DO_NOT_DISCLOSE</nested></password><add key="api_key" value="HIDDEN_VALUE"/></root>'


class XmlTests(unittest.TestCase):
    def test_exact_child_and_namespace(self):
        result=read(sample(),'data.xml',xml_path=[2])
        self.assertIn('{urn:skyra:test}item',result['content']);self.assertIn('XML_SELECTED_EVIDENCE',result['content'])
        self.assertNotIn('first',result['content']);self.assertEqual([2,1],result['xml_selection']['children'][0]['path'])
        self.assertTrue(result['xml_selection']['selection_complete'])
    def test_mixed_content_order_is_preserved(self):
        texts=[row['text'] for row in read(sample(),'data.xml',xml_path=[2])['units']]
        self.assertEqual(['2','XML_SELECTED_EVIDENCE','inside','after'],texts)
        self.assertNotIn('after',read(sample(),'data.xml',xml_path=[2,1])['content'])
    def test_ancestor_and_named_secret_fields_cannot_be_bypassed(self):
        for scope in ([],[3],[3,1],[4]):
            result=read(sample(),'data.xml',xml_path=scope)
            self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(result));self.assertNotIn('HIDDEN_VALUE',json.dumps(result))
            self.assertEqual([],search(sample(),'data.xml','DO_NOT_DISCLOSE',xml_path=scope)['matches'])
        self.assertTrue(read(sample(),'data.xml',xml_path=[3,1])['xml_selection']['protected'])
    def test_missing_does_not_fall_back(self):
        result=read(sample(),'data.xml',xml_path=[8])
        self.assertFalse(result['xml_selection']['found']);self.assertEqual([],result['units'])
    def test_search_and_read_keep_same_scope(self):
        match=search(sample(),'data.xml','inside',xml_path=[2])['matches'][0]
        result=read(sample(),'data.xml',xml_path=[2],start_line=match['extracted_line'],max_lines=1)
        self.assertEqual(match['locator'],result['units'][0]['locator'])
    def test_dtd_entity_and_malformed_documents_fail(self):
        for data in (b'<!DOCTYPE root><root/>',b'<!DOCTYPE root [<!ENTITY a "expanded">]><root>&a;</root>',
                     b'<!DOCTYPE root SYSTEM "http://127.0.0.1:1/secret"><root/>',b'<root><bad></root>',
                     b'<a>'*65+b'</a>'*65,b'<r>'+b'<a/>'*20000+b'</r>'):
            with self.subTest(data=data[:60]),self.assertRaises(FileReadError):read(data,'data.xml',xml_path=[])
    def test_xinclude_is_only_data_and_comments_are_omitted(self):
        raw=b'<r xmlns:x="http://www.w3.org/2001/XInclude"><!-- ignored --><?test ignored?><x:include href="file:///DO_NOT_OPEN"/></r>'
        result=read(raw,'data.xml',xml_path=[])
        self.assertIn('file:///DO_NOT_OPEN',result['content']);self.assertNotIn('ignored',result['content'])
        self.assertEqual([1],result['xml_selection']['children'][0]['path'])
    def test_invalid_paths_and_wrong_format(self):
        for value in (None,{},'//root',[-1],[0],[True],[20001],[1]*33):
            with self.subTest(value=value),self.assertRaises(FileReadError):selection(value)
        with self.assertRaises(FileReadError):read(sample(),'data.json',xml_path=[])
    def test_wide_and_long_evidence_is_partial(self):
        result=read(b'<r>'+b'<a>text</a>'*501+b'</r>','data.xml',xml_path=[])
        self.assertEqual(500,result['total_lines']);self.assertTrue(result['truncated']);self.assertFalse(result['xml_selection']['selection_complete'])
        self.assertTrue(result['xml_selection']['children_truncated'])
        result=read(b'<r>'+b'x'*400+b'</r>','data.xml',xml_path=[])
        self.assertFalse(result['xml_selection']['selection_complete'])
    def test_empty_utf16_and_sensitive_attributes(self):
        result=read('<r><empty/><a password="VALUE_NOT_VISIBLE">hidden</a></r>'.encode('utf-16'),'data.xml',xml_path=[])
        self.assertNotIn('VALUE_NOT_VISIBLE',json.dumps(result));self.assertNotIn('hidden',result['content'])
        self.assertEqual('',result['units'][0]['text'])
    def test_authority_and_original_bytes_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'data.xml';file.write_bytes(sample());calls=[]
            tools=FileTools(LocalFiles(Path(directory)),lambda *args:calls.append(args) or True)
            result=tools.execute('files.read_text',{'path':'data.xml','xml_path':[2]})
            self.assertIn('XML_SELECTED_EVIDENCE',result['content']);self.assertEqual(2,len(calls));self.assertEqual(sample(),file.read_bytes())
            with self.assertRaises(FileReadError):tools.execute('files.read_text',{'path':'data.xml','xml_path':[],'json_pointer':''})


if __name__=='__main__':unittest.main()
