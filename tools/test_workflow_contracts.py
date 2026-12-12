import copy
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1] / '.github/workflows'
READ = {'contents': 'read'}


class WorkflowLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError('duplicate workflow key')
        return mapping


def workflow(name):
    return yaml.load((ROOT / (name + '.yml')).read_text(encoding='utf-8'), Loader=WorkflowLoader)


class WorkflowContracts(unittest.TestCase):
    def setUp(self):
        self.validate = workflow('validate')
        self.review = workflow('maintainer-review')
        self.native = workflow('tooling')

    def check_call(self, caller, route, native):
        job = caller['jobs']['tooling']
        self.assertEqual({'needs', 'uses', 'permissions', 'with'}, set(job))
        self.assertEqual(route, job['needs'])
        self.assertEqual('./.github/workflows/tooling.yml', job['uses'])
        self.assertEqual(READ, job['permissions'])
        self.assertEqual(READ, native['permissions'])
        inputs = {'candidate_sha', 'candidate_repository'}
        self.assertEqual({'inputs': {key: {'type': 'string', 'required': 'true'} for key in inputs}},
                         native['on']['workflow_call'])
        self.assertEqual(inputs, set(job['with']))
        for value in job['with'].values():
            self.assertTrue(value.startswith('${{ needs.' + route + ".outputs.lane == 'tooling' && "))
            self.assertNotIn('secrets.', value)
            self.assertIn(' || ', value)

    def test_reusable_contract_both_callers(self):
        self.check_call(self.validate, 'data-and-routing', self.native)
        self.check_call(self.review, 'prepare', self.native)

    def test_invalid_reusable_calls_rejected_before_jobs(self):
        for mutate in (lambda job: job.update(uses='./.github/workflows/tooling.yml@main'),
                       lambda job: job.update(secrets='inherit'), lambda job: job.update(steps=[]),
                       lambda job: job['with'].pop('candidate_sha'), lambda job: job['with'].update(extra='1'),
                       lambda job: job.update(permissions={'contents': 'write'})):
            caller = copy.deepcopy(self.validate)
            mutate(caller['jobs']['tooling'])
            with self.assertRaises(AssertionError):
                self.check_call(caller, 'data-and-routing', self.native)
        self.native['on']['workflow_call']['inputs']['candidate_sha']['type'] = 'boolean'
        with self.assertRaises(AssertionError):
            self.check_call(self.validate, 'data-and-routing', self.native)

    def test_duplicate_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            yaml.load('jobs: {}\njobs: {}', Loader=WorkflowLoader)

    def test_trusted_routing(self):
        self.assertEqual({'pull_request_target': {'types': ['opened', 'synchronize', 'reopened']}}, self.validate['on'])
        self.assertEqual({'data-and-routing', 'tooling'}, set(self.validate['jobs']))
        for caller, route, base, head in (
                (self.validate, 'data-and-routing', 'github.event.pull_request.base.sha', 'github.event.pull_request.head.sha'),
                (self.review, 'prepare', 'github.sha', 'inputs.candidate_sha')):
            self.assertEqual(READ, caller['permissions'])
            job = caller['jobs'][route]
            self.assertEqual(READ, job.get('permissions', READ))
            self.assertEqual('trusted', job['defaults']['run']['working-directory'])
            checkouts = [step['with'] for step in job['steps'] if step.get('uses', '').startswith('actions/checkout@')]
            self.assertEqual([('trusted', '${{ ' + base + ' }}'), ('candidate', '${{ ' + head + ' }}')],
                             [(step['path'], step['ref']) for step in checkouts])
            for checkout in checkouts:
                for key in ('persist-credentials', 'submodules', 'lfs'):
                    self.assertEqual('false', checkout[key])
            step = job['steps'][-1]
            self.assertEqual('route', step['id'])
            self.assertEqual('', step['env']['PYTHONPATH'])
            self.assertEqual('python tools/marketplace_gate.py validate --base . --candidate ../candidate', step['run'])
            self.assertEqual('${{ steps.route.outputs.lane }}', job['outputs']['lane'])

    def test_native_is_read_only_and_complete(self):
        self.assertEqual({'push', 'workflow_call'}, set(self.native['on']))
        self.assertEqual({'native-tooling'}, set(self.native['jobs']))
        job = self.native['jobs']['native-tooling']
        self.assertEqual(READ, job.get('permissions', READ))
        self.assertNotIn('environment', job)
        self.assertNotIn('secrets.', str(job))
        steps = job['steps']
        self.assertEqual('${{ inputs.candidate_sha || github.sha }}', steps[0]['with']['ref'])
        self.assertEqual('${{ inputs.candidate_repository || github.repository }}', steps[0]['with']['repository'])
        self.assertEqual(5, sum(step.get('uses', '').startswith('actions/upload-artifact@') for step in steps))
        for step in steps:
            self.assertNotIn('continue-on-error', step)
            self.assertNotIn('if', step)
            if step.get('uses', '').startswith('actions/checkout@'):
                self.assertEqual('false', step['with']['persist-credentials'])

    def test_approval_is_separate_and_has_no_checkout(self):
        self.assertEqual({'workflow_dispatch'}, set(self.review['on']))
        self.assertEqual({'prepare', 'tooling', 'approve-candidate'}, set(self.review['jobs']))
        approval = self.review['jobs']['approve-candidate']
        self.assertEqual(['prepare', 'tooling'], approval['needs'])
        self.assertEqual("needs.prepare.result == 'success' && needs.tooling.result == 'success'", approval['if'])
        self.assertEqual('marketplace-review', approval['environment'])
        self.assertEqual({'contents': 'read', 'pull-requests': 'read', 'statuses': 'write'}, approval['permissions'])
        writer, = approval['steps']
        self.assertNotIn('uses', writer)
        self.assertIn("request('/statuses/' + head", writer['run'])

    def test_governance_is_main_only(self):
        maintenance = workflow('governance-maintenance')
        self.assertEqual({'schedule', 'workflow_dispatch'}, set(maintenance['on']))
        self.assertEqual({}, maintenance['permissions'])
        self.assertEqual({'prepare'}, set(maintenance['jobs']))
        job = maintenance['jobs']['prepare']
        self.assertEqual("github.ref == 'refs/heads/main'", job['if'])
        self.assertEqual({key: 'write' for key in ('contents', 'pull-requests', 'actions', 'issues')}, job['permissions'])
        self.assertEqual('${{ github.sha }}', job['steps'][0]['with']['ref'])
        self.assertEqual('false', job['steps'][0]['with']['persist-credentials'])
        self.assertEqual('python tools/governance_maintenance.py --repository "$GITHUB_REPOSITORY"', job['steps'][-1]['run'])
