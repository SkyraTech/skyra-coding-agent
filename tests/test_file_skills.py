"""Shared package tests, independent of the Jarvis/coding engine and any model."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from skyra_file_skills import LocalFiles, FileTools, FileReadError, skill

class FileSkillTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.reader=LocalFiles(self.root)
    def tearDown(self):self.temp.cleanup()
    def write(self,path,data):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data if isinstance(data,bytes) else data.encode());return p
    def test_line_evidence_and_original_hash_without_writes(self):
        p=self.write('src/main.ts','first\r\nsecond\r\nthird\r\n');original=p.read_bytes()
        result=self.reader.read_text('src/main.ts',start_line=2,max_lines=1)
        self.assertEqual(('second',2,2,3),(result['content'],result['start_line'],result['end_line'],result['total_lines']))
        self.assertEqual(hashlib.sha256(original).hexdigest(),result['sha256'])
        self.assertTrue(result['truncated']);self.assertEqual(original,p.read_bytes())
    def test_empty_and_out_of_range_have_no_invented_line_numbers(self):
        self.write('empty.txt','')
        r=self.reader.read_text('empty.txt',start_line=90)
        self.assertIsNone(r['start_line']);self.assertIsNone(r['end_line']);self.assertEqual('',r['content'])
    def test_utf8_and_bom_utf16(self):
        for n,encoding in enumerate(['utf-8-sig','utf-16']):
            name=str(n)+'.txt';self.write(name,'Hello \u4e16\u754c'.encode(encoding))
            self.assertEqual('Hello \u4e16\u754c',self.reader.read_text(name)['content'])
    def test_secret_lines_never_return_as_search_evidence(self):
        self.write('sample.py','password = "DO_NOT_DISCLOSE"\n# checkout completed\n')
        r=self.reader.read_text('sample.py');self.assertNotIn('DO_NOT_DISCLOSE',str(r));self.assertTrue(r['redacted'])
        self.assertEqual([],self.reader.search_text('sample.py','DO_NOT_DISCLOSE')['matches'])
        self.assertEqual(2,self.reader.search_text('sample.py','CHECKOUT')['matches'][0]['line'])
    def test_url_credentials_and_query_are_redacted(self):
        self.write('sample.txt','https://user:private@example.invalid\nhttps://example.invalid?key=private\n')
        self.assertNotIn('private',str(self.reader.read_text('sample.txt')))
    def test_invalid_and_protected_paths(self):
        for name in ['../outside.txt','/file.txt','C:/file.txt','a\\file.txt','a/../file.txt','.env','a/.env.local',
                     '.git/config.txt','a/credentials.json','NUL.txt','a/file.txt:stream','a./file.txt','a\x00.txt']:
            with self.subTest(name=name),self.assertRaises(FileReadError):self.reader.read_text(name)
    def test_unsupported_binary_and_invalid_encoding(self):
        for name,data in [('image.png',b'PNG'),('fake.txt',b'abc\x00def'),('bad.txt',b'\x80\x81')]:
            self.write(name,data)
            with self.subTest(name=name),self.assertRaises(FileReadError):self.reader.read_text(name)
    def test_file_and_output_limits(self):
        self.write('large.txt','x'*1000)
        with self.assertRaises(FileReadError):LocalFiles(self.root,max_file_bytes=100).read_text('large.txt')
        result=self.reader.read_text('large.txt');self.assertEqual(360,len(result['content']));self.assertTrue(result['truncated'])
        for options in [{'start_line':False},{'start_line':0},{'max_lines':201},{'max_lines':True}]:
            with self.assertRaises(FileReadError):self.reader.read_text('large.txt',**options)
    def test_literal_search_has_no_regex_execution_and_bounded_matches(self):
        self.write('text.txt','a.*b\na.*b\na.*b\nother\n')
        r=self.reader.search_text('text.txt','a.*b',max_matches=2)
        self.assertEqual([1,2],[m['line'] for m in r['matches']]);self.assertTrue(r['truncated'])
        with self.assertRaises(FileReadError):self.reader.search_text('text.txt','',max_matches=2)
    def test_hardlink_is_rejected(self):
        source=self.write('original.txt','private')
        try:os.link(source,self.root/'linked.txt')
        except OSError:self.skipTest('Hardlink unavailable')
        with self.assertRaises(FileReadError):self.reader.read_text('linked.txt')
    def test_symlink_is_rejected(self):
        self.write('original.txt','private')
        try:(self.root/'linked.txt').symlink_to(self.root/'original.txt')
        except OSError:self.skipTest('Symlink creation unavailable')
        with self.assertRaises(FileReadError):self.reader.read_text('linked.txt')
    def test_root_replacement_invalidates_reader(self):
        self.write('source.txt','before');moved=self.root.parent/(self.root.name+'-old')
        self.root.rename(moved)
        try:
            self.root.mkdir();self.write('source.txt','after')
            with self.assertRaises(FileReadError):self.reader.read_text('source.txt')
        finally:
            import shutil
            shutil.rmtree(moved)
    def test_two_hosts_use_same_package_but_separate_authority(self):
        self.write('source.txt','allowed')
        coding=FileTools(self.reader,lambda tool,path:True)
        jarvis=FileTools(self.reader,lambda tool,path:False)
        self.assertEqual('allowed',coding.execute('files.read_text',{'path':'source.txt'})['content'])
        with self.assertRaises(FileReadError):jarvis.execute('files.read_text',{'path':'source.txt'})
    def test_revocation_during_read_discards_result(self):
        self.write('source.txt','private');checks=iter([True,False])
        tools=FileTools(self.reader,lambda tool,path:next(checks))
        with self.assertRaises(FileReadError):tools.execute('files.read_text',{'path':'source.txt'})
    def test_tool_schema_rejects_unimplemented_actions_and_extra_authority(self):
        tools=FileTools(self.reader,lambda tool,path:True)
        for name,args in [('files.write',{'path':'x.txt'}),('files.read_text',{'path':'x.txt','root':'C:/'}),
                          ('files.search_text',{'path':'x.txt'}),('files.read_text',{'path':42})]:
            with self.subTest(name=name,args=args),self.assertRaises(FileReadError):tools.execute(name,args)
    def test_skill_resources_are_portable_and_unknown_skills_rejected(self):
        for name in ['file-understanding','text-code-reading']:
            entry=skill(name);self.assertEqual('0.1.0',entry['version'])
            self.assertIn('name: '+name,entry['instructions']);self.assertIn('files.read_text',entry['tools'])
        with self.assertRaises(ValueError):skill('../outside')
    def test_directory_and_tree_search_share_boundaries_and_report_coverage(self):
        self.write('a/one.ts','// renewal routes to a/two.ts\n')
        self.write('a/two.ts','// retention = 14\n')
        self.write('.env','renewal NEVER_ENV')
        self.write('secrets/private.txt','renewal NEVER_SECRET')
        tools=FileTools(self.reader,lambda tool,path:True)
        listing=tools.execute('files.list',{'path':''})
        self.assertEqual([{'path':'a','type':'directory'}],listing['entries'])
        result=tools.execute('files.search_tree',{'path':'','query':'renewal'})
        self.assertEqual(['a/one.ts'],[row['path'] for row in result['matches']])
        self.assertEqual(2,result['files_searched']);self.assertFalse(result['truncated'])
        for name in ['../','secrets','.git','C:/']:
            with self.assertRaises(FileReadError):tools.execute('files.list',{'path':name})
    def test_tree_search_match_limit_is_explicit(self):
        for n in range(15):self.write(f'{n}.txt','needle')
        result=self.reader.search_tree('needle')
        self.assertEqual(12,len(result['matches']));self.assertTrue(result['truncated'])

if __name__=='__main__':unittest.main()
