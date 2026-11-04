"""Synthetic-only official-stdio acceptance host; never use as product config."""
import asyncio
from pathlib import Path
import sys
from skyra_file_skills.document_agent import DocumentAgent, DocumentArtifactStore, DocumentJobs, DocumentBinding, DocumentInput
from skyra_file_skills.document_agent.mcp_server import create_local_server, serve_stdio
from skyra_file_skills.formats.word.author import create_word


def main():
    root = Path(sys.argv[1]).resolve()
    data = create_word({'schema_version': 1, 'title': 'Synthetic stdio input', 'blocks': []})
    def authorize(actor, project):
        return 'c' * 64 if (actor, project) == ('a' * 32, 'b' * 32) and not (root / 'revoked').exists() else None
    store = DocumentArtifactStore(root / 'artifacts', authorize)
    with DocumentJobs(root / 'jobs', DocumentAgent(sys.executable), store) as jobs:
        binding = DocumentBinding(jobs, 'a' * 32, 'b' * 32, inputs=(DocumentInput('9' * 32, 'synthetic.docx', data),),
            allowed_operations=frozenset({'inspect', 'read', 'create', 'edit', 'convert'}), allow_stop=True)
        asyncio.run(serve_stdio(create_local_server(binding)))


if __name__ == '__main__': main()
