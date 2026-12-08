"""Read-only source/comment/Git inspection boundaries using temporary fixtures."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib
ROOT=Path(__file__).resolve().parents[1]
for folder in [ROOT/'services/coding/src',ROOT.parent/'skyra-jarvis/services/core/src',ROOT.parent/'skyra-jarvis/workers/coding/src',ROOT.parent/'skyra-jarvis/packages/agent-runtime/src']:sys.path.insert(0,str(folder))
from skyra_coding_service.project_inspection import inspect

def object_file(repo,kind,body):
    data=(kind+' '+str(len(body))+'\0').encode()+body;sha=hashlib.sha1(data).hexdigest()
    path=repo/'.git/objects'/sha[:2]/sha[2:];path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(zlib.compress(data));return sha

def history_fixture(repo):
    # Write fixture object data directly: never stage or commit a user's working tree.
    meta=repo/'.git';(meta/'refs/heads').mkdir(parents=True);(meta/'objects').mkdir()
    (meta/'HEAD').write_text('ref: refs/heads/main\n');(meta/'config').write_text('[core]\nrepositoryformatversion = 0\nbare = false\n')
    blob=object_file(repo,'blob',b'// INT041 previously forwarded from source to destination\n')
    tree=object_file(repo,'tree',b'100644 historical.cs\0'+bytes.fromhex(blob))
    commit=object_file(repo,'commit',('tree '+tree+'\nauthor Fixture <fixture@example.invalid> 1700000000 +0000\ncommitter Fixture <fixture@example.invalid> 1700000000 +0000\n\nINT041 historic routing comment\n').encode())
    (meta/'refs/heads/main').write_text(commit+'\n');return commit

class InspectionTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def write(self,path,text):
        target=self.root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8');return target
    def test_search_crosses_components_past_old_150_file_boundary_and_preserves_comments(self):
        for n in range(170):self.write('Collector/generated_'+str(n)+'.cs','class Unrelated {}')
        for part,num in [('Collector','041'),('Transformer','394'),('Dispatcher','395'),('Router','396')]:
            self.write(part+'/Source/'+part+'Service.cs','// Integration INT'+num+' Cority source to destination\nclass '+part+'Service {}\n')
        result=inspect(self.root,'Check Cority integrations 041 394 395 396 in collector transformer dispatcher router')
        paths=[row['path'] for row in result['source_excerpts']]
        for part in ['Collector','Transformer','Dispatcher','Router']:self.assertTrue(any(path.startswith(part+'/') for path in paths),paths)
        self.assertIn('INT394',json.dumps(result));self.assertGreater(result['coverage']['eligible_files_indexed'],150)
        self.assertTrue(result['source_contents_read'])
    def test_unrelated_architecture_uses_request_without_inventing_component_terms(self):
        for part in ['desktop-shell','billing-jobs','packages/shared','tests/contracts']:
            self.write(part+'/subscription.ts','// renewal-window coordinates invoice retention\nexport const renewalWindow = 14;\n')
        self.write('overview.md','renewal-window product overview\n')
        result=inspect(self.root,'Explain renewal-window')
        paths=[row['path'] for row in result['source_excerpts']]
        for part in ['desktop-shell','billing-jobs','packages/shared','tests/contracts']:
            self.assertTrue(any(path.startswith(part+'/') for path in paths),paths)
        self.assertIn('overview.md',paths)
        self.assertEqual(['renewal-window'],result['query_terms'])

    def test_no_special_component_boost_or_query_expansion(self):
        for n in range(14):
            self.write('feature_'+str(n).zfill(2)+'.ts','// router feature matching request\n')
        self.write('RouterService.cs','// unrelated implementation\n')
        result=inspect(self.root,'Explain router')
        self.assertEqual(['router'],result['query_terms'])
        self.assertNotIn('RouterService.cs',[row['path'] for row in result['source_excerpts']])
        self.assertTrue(all('router feature' in row['content'] for row in result['source_excerpts']))

    def test_sensitive_values_and_outside_links_do_not_enter_evidence(self):
        self.write('Cority.cs','// INT041 Cority\nvar password = "NEVER_DISCLOSE";\nvar x = "sk-abcdefghijklmnopqrstuvwxyz";\n// destination router-outbox\n')
        self.write('.env','INT041 Cority NEVER_ENV');self.write('credentials.json','INT041 Cority NEVER_CREDENTIAL')
        outside=self.root.parent/(self.root.name+'-outside.cs');outside.write_text('// INT041 NEVER_OUTSIDE')
        try:
            try:os.link(outside,self.root/'linked.cs')
            except OSError:pass
            data=json.dumps(inspect(self.root,'INT041 Cority'))
            for value in ['NEVER_DISCLOSE','NEVER_ENV','NEVER_CREDENTIAL','NEVER_OUTSIDE','sk-abcdefghijklmnopqrstuvwxyz']:self.assertNotIn(value,data)
            self.assertIn('redacted',data)
        finally:outside.unlink()
    @unittest.skipUnless(shutil.which('git'),'Local Git required')
    def test_local_commit_messages_and_old_comments_are_available_without_tree_changes(self):
        repo=self.root/'Router';repo.mkdir();commit=history_fixture(repo)
        self.write('Router/RouterService.cs','// INT041 current router\n')
        before={str(path.relative_to(self.root)):hashlib.sha256(path.read_bytes()).hexdigest() for path in self.root.rglob('*') if path.is_file()}
        result=inspect(self.root,'INT041 router')
        self.assertEqual(1,result['git_history']['repositories_checked'])
        self.assertTrue(any(item['commit']==commit for item in result['git_history']['commits']))
        self.assertTrue(any('previously forwarded' in item['content'] for item in result['git_history'].get('source_excerpts',[])))
        after={str(path.relative_to(self.root)):hashlib.sha256(path.read_bytes()).hexdigest() for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(before,after)
    def test_no_external_search_binary_still_searches_source(self):
        self.write('Router/RouterService.cs','// INT396 Cority routing\n')
        with patch('skyra_coding_service.project_inspection.shutil.which',return_value=None):result=inspect(self.root,'INT396 Cority router')
        self.assertEqual('bounded-python',result['coverage']['search_engine']);self.assertIn('INT396',json.dumps(result))
    def test_context_is_bounded_without_claiming_all_evidence_fits(self):
        for n in range(30):self.write('P'+str(n)+'/Cority.cs','// INT041 Cority\n'+'// source destination '+('x'*300)+'\n'*2)
        result=inspect(self.root,'INT041 Cority')
        from skyra_coding_service.canonical import encode
        self.assertLessEqual(len(encode(result).encode()),11500)

    def test_accelerated_mode_parity_with_ripgrep_stub(self):
        for n in range(6):
            self.write(f'feature_{n:02d}.ts', '// router feature matching request\n')
        self.write('RouterService.cs', '// unrelated implementation\n')
        fake_matches = [{'path': f'feature_{n:02d}.ts', 'start_line': 1, 'end_line': 1, 'content': '// router feature matching request', 'score': 2} for n in range(6)]
        with patch('skyra_coding_service.project_inspection.fast_search', return_value={'matches': fake_matches, 'searched': 7, 'complete': True}):
            result = inspect(self.root, 'Explain router')
        paths = [row['path'] for row in result['source_excerpts']]
        self.assertNotIn('RouterService.cs', paths)
        self.assertEqual(6, len(paths))
        self.assertTrue(all('router feature' in row['content'] for row in result['source_excerpts']))

    def test_fallback_zero_matches_provides_sample_context_with_filename_boost(self):
        for n in range(5):
            self.write(f'module_{n:02d}.ts', '// generic unrelated code\n')
        self.write('unmatched_tool.ts', '// generic code without query word\n')
        with patch('skyra_coding_service.project_inspection.fast_search', return_value=None):
            result = inspect(self.root, 'Find unmatched_tool')
        paths = [row['path'] for row in result['source_excerpts']]
        self.assertIn('unmatched_tool.ts', paths)
        self.assertEqual('unmatched_tool.ts', paths[0])
        self.assertEqual(6, len(paths))

    def test_fallback_partial_content_matches_excludes_non_matching_filler(self):
        self.write('src/auth.ts', '// login telemetry verification\n')
        self.write('src/session.ts', '// session telemetry handling\n')
        for n in range(8):
            self.write(f'unrelated_{n:02d}.ts', '// unrelated payload\n')
        with patch('skyra_coding_service.project_inspection.fast_search', return_value=None):
            result = inspect(self.root, 'telemetry verification')
        paths = [row['path'] for row in result['source_excerpts']]
        self.assertEqual(['src/auth.ts', 'src/session.ts'], sorted(paths))
        self.assertEqual(2, len(paths))

    def test_repeated_query_deterministic_ordering_and_no_tree_changes(self):
        for n in range(5):
            self.write(f'service_{n:02d}.ts', f'// telemetry dispatcher step {n}\n')
        before = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        res1 = inspect(self.root, 'telemetry dispatcher')
        res2 = inspect(self.root, 'telemetry dispatcher')
        from skyra_coding_service.canonical import encode
        self.assertEqual(encode(res1), encode(res2))
        after = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_unicode_content_and_normalized_path_separators(self):
        self.write('src/components/unicode_widget.tsx', '// telemetry \U0001f680 \u2705 verified pipeline\n')
        result = inspect(self.root, 'verified pipeline')
        self.assertTrue(any(row['path'] == 'src/components/unicode_widget.tsx' for row in result['source_excerpts']))
        self.assertTrue(all('\\' not in row['path'] for row in result['source_excerpts']))
        self.assertTrue(any('\U0001f680' in row['content'] for row in result['source_excerpts']))

    def test_malformed_accelerated_search_falls_back_safely(self):
        self.write('app.ts', '// INT999 robust fallback test\n')
        with patch('skyra_coding_service.project_inspection.fast_search', return_value={'matches': [], 'searched': 0, 'complete': False}):
            result = inspect(self.root, 'INT999 robust')
        self.assertTrue(any(row['path'] == 'app.ts' for row in result['source_excerpts']))
        self.assertTrue(result['coverage']['truncated'])
