import importlib.util
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github/workflows'
TEST_COMMAND = 'python3 -m unittest discover -s tests'


def jobs(name):
    text = (WORKFLOWS / name).read_text().split('\njobs:\n', 1)[1]
    parts = re.split(r'^  ([\w-]+):\n', text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def needs(job):
    block = re.search(r'^    needs:\n((?:    - .+\n)+)', job, re.M)
    return re.findall(r'- (\S+)', block.group(1)) if block else []


class WorkflowTests(unittest.TestCase):
    def assert_calls_tests(self, job):
        self.assertIn('    uses: ./.github/workflows/test.yaml\n', job)

    def test_pushes_and_pull_requests_run_the_tests(self):
        text = (WORKFLOWS / 'test.yaml').read_text()
        for event in ('push', 'pull_request', 'workflow_call'):
            self.assertRegex(text, rf'(?m)^  {event}:')
        self.assertIn(TEST_COMMAND, text)

    def test_update_merges_only_the_commit_that_passed(self):
        update = jobs('update.yaml')
        merging = [name for name, job in update.items() if 'gh pr merge' in job]
        self.assertEqual(merging, ['merge'])
        self.assertEqual(needs(update['merge']), ['update', 'test'])
        self.assert_calls_tests(update['test'])
        self.assertIn('ref: ${{ needs.update.outputs.head_sha }}', update['test'])
        self.assertIn('HEAD_SHA: ${{ needs.update.outputs.head_sha }}', update['merge'])
        self.assertIn('--match-head-commit "$HEAD_SHA"', update['merge'])

    def test_publish_builds_only_after_the_tests(self):
        publish = jobs('publish.yaml')
        self.assert_calls_tests(publish['test'])
        self.assertIn('test', needs(publish['build']))
        self.assertIn('build', needs(publish['publish']))

    def test_pull_request_body_says_the_update_merges_itself(self):
        spec = importlib.util.spec_from_file_location('update', ROOT / '.github/scripts/update.py')
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        body = update.format_body({
            'owner': 'owner', 'repository': 'repository', 'source_sha': '0' * 40,
            'original_content': '', 'updated_content': '', 'inventory': [],
            'unmanaged_inputs': [], 'can_apply': True,
            'changes': [{'arg': 'UV_VERSION', 'current': '1.0.0', 'version': '1.0.1', 'notes': '',
                         'url': 'https://example.com', 'status': 'update', 'history_complete': True}],
        })
        self.assertNotIn('never merges', body)
        self.assertNotIn('merge when ready', body)
        self.assertIn('merges this pull request after the tests pass', body)


if __name__ == '__main__':
    unittest.main()
