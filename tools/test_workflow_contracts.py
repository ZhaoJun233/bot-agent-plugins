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

    def test_public_repository_event_policy(self):
        for name in ('validate', 'pr-signal', 'tooling', 'maintainer-review', 'governance-maintenance'):
            self.assertNotIn('pull_request_target', workflow(name)['on'],
                             'GitHub restricts pull_request_target on public repositories by default.')

    def test_signal_is_not_validation_or_approval(self):
        signal = workflow('pr-signal')
        self.assertEqual({'pull_request': {'branches': ['main'], 'types': ['opened', 'synchronize', 'reopened']}},
                         signal['on'])
        self.assertEqual({}, signal['permissions'])
        self.assertEqual({'signal': {'runs-on': 'ubuntu-latest', 'timeout-minutes': '1', 'steps': [
            {'run': "echo 'Await independent marketplace validation on the default branch'"}]}}, signal['jobs'])
        self.assertEqual({'workflow_run': {'workflows': [signal['name']], 'types': ['completed']}}, self.validate['on'])
        job = self.validate['jobs']['data-and-routing']
        snapshot, checkout, route = job['steps'][-3:]
        self.assertEqual('snapshot', snapshot['id'])
        self.assertEqual('python tools/marketplace_gate.py inspect-signal', snapshot['run'])
        self.assertEqual('${{ steps.snapshot.outputs.head_repository }}', checkout['with']['repository'])
        self.assertEqual(checkout['with']['repository'], job['outputs']['head_repository'])
        self.assertEqual('route', route['id'])
        self.assertNotIn('download-artifact', str(job))

    def test_trusted_routing(self):
        self.assertEqual({'data-and-routing', 'tooling'}, set(self.validate['jobs']))
        for caller, route, base, head in (
                (self.validate, 'data-and-routing', 'github.sha', 'github.event.workflow_run.head_sha'),
                (self.review, 'prepare', 'github.sha', 'inputs.candidate_sha')):
            self.assertEqual(READ, caller['permissions'])
            job = caller['jobs'][route]
            expected = {**READ, 'pull-requests': 'read'} if caller is self.validate else READ
            self.assertEqual(expected, job.get('permissions', READ))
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

    def check_cache_isolation(self, definition):
        self.assertEqual('none', definition.get('cache-mode'))
        for job in definition['jobs'].values():
            self.assertEqual('none', job.get('cache-mode', definition['cache-mode']))
            for step in job.get('steps', []):
                action = step.get('uses', '').split('@')[0].lower()
                self.assertFalse(action.startswith('actions/cache'))
                options = step.get('with', {})
                self.assertNotIn('cache', options)
                if action == 'actions/setup-node':
                    self.assertEqual('false', options.get('package-manager-cache'))

    def test_candidate_workflows_disable_cache_access(self):
        for name in ('validate', 'tooling', 'maintainer-review', 'pr-signal'):
            with self.subTest(name=name):
                self.check_cache_isolation(workflow(name))

    def test_cache_overrides_and_automatic_node_cache_are_rejected(self):
        for mode in ('write', 'write-only', 'read'):
            definition = copy.deepcopy(self.native)
            definition['jobs']['native-tooling']['cache-mode'] = mode
            with self.subTest(mode=mode), self.assertRaises(AssertionError):
                self.check_cache_isolation(definition)
        steps = self.native['jobs']['native-tooling']['steps']
        node, = [step for step in steps if step.get('uses', '').startswith('actions/setup-node@')]
        for options in ({}, {'package-manager-cache': 'true'}, {'package-manager-cache': 'false', 'cache': 'npm'}):
            node['with'] = options
            with self.subTest(options=options), self.assertRaises(AssertionError):
                self.check_cache_isolation(self.native)

    def test_review_run_name_binds_pr_and_full_candidate_for_maintenance(self):
        self.assertEqual('Review PR ${{ inputs.pr_number }} at ${{ inputs.candidate_sha }}', self.review['run-name'])
        self.assertIn('github.sha', self.review['jobs']['prepare']['steps'][1]['with']['ref'])

    def test_cache_access_cannot_be_restored_by_callers_or_extra_actions(self):
        for caller in (self.validate, self.review):
            definition = copy.deepcopy(caller)
            definition['jobs']['tooling']['cache-mode'] = 'write'
            with self.subTest(caller=caller['name']), self.assertRaises(AssertionError):
                self.check_cache_isolation(definition)
        for action in ('actions/cache/restore', 'actions/cache/save', 'Actions/Cache'):
            definition = copy.deepcopy(self.native)
            definition['jobs']['native-tooling']['steps'].append({'uses': action + '@v4'})
            with self.subTest(action=action), self.assertRaises(AssertionError):
                self.check_cache_isolation(definition)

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
