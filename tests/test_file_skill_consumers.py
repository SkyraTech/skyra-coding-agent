"""Both agent hosts consume the same maintained skill resources, not copied text."""
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
for path in (ROOT/'services/coding/src',ROOT.parent/'skyra-jarvis/packages/agent-runtime/src',
             ROOT.parent/'skyra-jarvis/services/core/src',ROOT.parent/'skyra-jarvis/workers/coding/src'):
    sys.path.insert(0,str(path))
from skyra_file_skills import skill
from jarvis_runtime.skills import load_skills
from skyra_coding_service.project_chat import SYSTEM

class SharedConsumerTests(unittest.TestCase):
    def test_jarvis_explicit_builtin_and_coding_chat_use_identical_instructions(self):
        for name in ('file-understanding','text-code-reading','document-reading','image-text-reading'):
            shared=skill(name);loaded=load_skills([{'builtin':name}])[0]
            self.assertEqual(shared['instructions'],loaded.instructions)
            self.assertEqual(shared['version'],loaded.version)
            self.assertIn(loaded.instructions,SYSTEM)
            self.assertEqual(64,len(loaded.record()['sha256']))
    def test_existing_hosts_do_not_implicitly_activate_file_skills(self):
        self.assertEqual([],load_skills([]))
        with self.assertRaises(ValueError):load_skills([{'builtin':'file-understanding'},{'builtin':'file-understanding'}])
