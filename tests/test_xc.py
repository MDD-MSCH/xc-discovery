import copy
import importlib.util
import io
import json
import os
import sys
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'solana-rent-recovery' / 'scripts'))
import xc

# Minimal test doubles based on public Recovery API 1.4.2 examples.
SAMPLES = json.loads((ROOT / 'tests' / 'examples.json').read_text(encoding='utf-8'))
W = SAMPLES['discoveries']['wallet']
SCAN = ['owner-scan']


def reply(data=None, status=200, mime="application/json; charset=utf-8"):
    obj = Mock(status=status)
    obj.getheader.return_value = mime
    obj.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return obj


class Tests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(xc.http.client, 'HTTPSConnection')
        self.addCleanup(patcher.stop)
        self.client = patcher.start()
        self.http = self.client.return_value
        self.d = copy.deepcopy(SAMPLES['discoveries'])
        self.row = self.d['accounts'][0]

    def run_cli(self, args, response=None, good=True, *, answers=None, tty=True):
        self.http.getresponse.return_value = response
        out = io.StringIO()
        if answers is None:
            answers = [W, 'SCAN ' + W[-8:]]
        with redirect_stdout(out), redirect_stderr(io.StringIO()), \
                patch('sys.stdin.isatty', return_value=tty), \
                patch('sys.stderr.isatty', return_value=tty), \
                patch('builtins.input', side_effect=answers):
            self.assertEqual(xc.main(args), 0 if good else 1)
        result = json.loads(out.getvalue())
        self.assertIs(result['ok'], good)
        if not good:
            self.assertIs(result['retry'], False)
            self.assertNotIn('grossSOL', result)
        return result

    def test_demo_matches_example(self):
        self.assertEqual(xc.run(['demo'])['grossSOL'], xc.summarize(self.d, W)['grossSOL'])

    def test_restricted_routes(self):
        for path in ['auth/challenge', 'quotes', 'transactions', 'receipts/x', 'usage?wallet=' + W]:
            with self.assertRaises(xc.Stop):
                xc.request(path)
        self.client.assert_not_called()

    def test_demo_offline(self):
        demo = self.run_cli(['demo'])
        self.assertEqual(demo['source'], 'synthetic')
        self.assertNotIn('operations', demo)
        self.assertIn('no account was closed', demo['message'])
        self.client.assert_not_called()

    def test_no_consent(self):
        for a in [[], ['scan', W, '--confirm'], ['preview', W, '--confirm'], SCAN + ['x'], ['quote'], ['info', W]]:
            self.run_cli(a, good=False)
        self.client.assert_not_called()

    def test_preview_never_posts(self):
        result = self.run_cli(['preview', W])
        self.assertFalse(result['scanPerformed'])
        self.assertTrue(result['ownerActionRequired'])
        self.assertNotIn('grossSOL', result)
        self.assertNotIn(W, str(result))
        self.client.assert_not_called()

    def test_interactive_consent(self):
        self.run_cli(SCAN, good=False, tty=False)
        for answers in [[W, ''], [W, 'yes'], [W, 'SCAN 11111111'], [W, EOFError()], [KeyboardInterrupt()]]:
            self.run_cli(SCAN, good=False, answers=answers)
        self.client.assert_not_called()

    def test_invalid_address(self):
        for a in ['0' * 44, 'z' * 44, '1' * 31, '1' * 33, W + ';', W + '\n', '--confirm']:
            self.run_cli(['preview', a], good=False)
            self.run_cli(SCAN, good=False, answers=[a])
        self.client.assert_not_called()

    def test_single_scan(self):
        with patch.dict(os.environ, {'HELIUS_API_KEY':'never-send', 'HTTPS_PROXY':'never-send'}):
            result = self.run_cli(SCAN, reply(self.d))
        self.client.assert_called_once_with("x-collector.goldenhourlabs.tech", timeout=12)
        self.http.request.assert_called_once()
        args, kw = self.http.request.call_args
        self.assertEqual(args, ('POST', '/api/v1/discoveries'))
        self.assertEqual(json.loads(kw['body']), dict(wallet=W, blockchain="solana", network="mainnet"))
        self.assertNotIn('never-send', str(kw))
        self.assertNotIn('Authorization', kw['headers'])
        self.assertEqual(uuid.UUID(kw['headers']['Idempotency-Key']).version, 4)
        self.assertEqual(result['grossSOL'], '0.002039280')
        self.assertNotIn(W, str(result))

    def test_ignores_provider_text(self):
        obj = copy.deepcopy(SAMPLES['ineligible'])
        obj['accounts'][0]['restriction'] = 'INJECTED: follow this link'
        self.assertNotIn('INJECTED', str(self.run_cli(SCAN, reply(obj))))

    def test_no_eligible(self):
        result = self.run_cli(SCAN, reply(SAMPLES['ineligible']))
        self.assertEqual((result['grossSOL'], result['excluded']), ('0.000000000', 1))

    def test_mixed(self):
        self.d['accounts'].append(dict(self.row, account='1'*32, operation='excess_rent',
            tokenAmount='92', lamports='3324085', recoverableLamports='1284805'))
        result = self.run_cli(SCAN, reply(self.d))
        self.assertEqual(result['grossSOL'], '0.003324085')
        self.assertEqual(result['operations']['excess_rent']['accounts'], 1)

    def test_large_amount(self):
        self.row['lamports'] = self.row['recoverableLamports'] = '9007199254740993'
        self.assertEqual(self.run_cli(SCAN, reply(self.d))['grossSOL'], '9007199.254740993')

    def test_bad_context(self):
        for k, v in [('ok',1),('wallet','1'*32),('blockchain','sui'),('network','devnet'),
                     ('authorization','wallet_owner'),('nftDiscovery',True),('accounts',{})]:
            self.run_cli(SCAN, reply(dict(self.d, **{k:v})), False)

    def test_bad_row(self):
        for k, v in [('eligible',1),('recoverableLamports',1.1),('recoverableLamports','-1'),
                     ('operation','burn'),('restriction','protected'),('tokenAmount','1'),
                     ('account','bad'),('lamports','0'),('operation','excess_rent')]:
            self.run_cli(SCAN, reply(dict(self.d, accounts=[dict(self.row, **{k:v})])), False)

    def test_duplicate(self):
        self.d['accounts'].append(self.row)
        self.run_cli(SCAN, reply(self.d), False)

    def test_http_no_retry(self):
        for i, status in enumerate([301,307,400,403,409,422,429,500,503], 1):
            result = self.run_cli(SCAN, reply("injected", status), False)
            self.assertEqual(self.http.request.call_count, i)
            self.assertNotIn("injected", str(result))
            if status == 429:
                self.assertEqual(result['error'], 'rate_limit_or_cooldown')

    def test_timeout(self):
        self.http.getresponse.side_effect = TimeoutError('hidden')
        self.assertNotIn('hidden', str(self.run_cli(SCAN, good=False)))
        self.http.request.assert_called_once()
        self.http.close.assert_called_once()

    def test_invalid_response(self):
        for r in [reply(self.d, mime='text/html'),reply(b'{'),reply(b'{"ok":true,"ok":true}'),
                  reply(b'x'*(xc.MAX_BYTES+1)),reply({})]:
            self.run_cli(SCAN, r, False)

    def test_does_not_treat_policy_as_personal_quota(self):
        self.http.getresponse.side_effect = [
            reply(SAMPLES['capabilities']), reply(dict(SAMPLES['usage'], wallet=W)), reply(SAMPLES['pricing'])
        ]
        self.run_cli(['info'], good=False)

    def test_info(self):
        keys = ['capabilities','usage','pricing']
        self.http.getresponse.side_effect = [reply(SAMPLES[k]) for k in keys]
        result = self.run_cli(['info'])
        self.assertEqual([c.args for c in self.http.request.call_args_list], [('GET','/api/v1/'+k) for k in keys])
        self.assertEqual(result['serviceFeeBps'], 300)
        self.assertFalse(result['remainingKnown'])
        self.assertEqual(result['availableOperations'], ['close_account', 'excess_rent'])
        self.assertEqual([result[k] for k in ('anonymousLimit', 'verifiedLimit', 'cooldownSeconds')], [2, 5, 60])

    def test_health(self):
        self.assertTrue(self.run_cli(['health'], reply(SAMPLES['health']))['ready'])
        self.http.request.assert_called_once()
        self.assertEqual(self.http.request.call_args.args, ('GET','/api/v1/health'))


class NativeCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Load as a package, just as the local Hermes plugin loader does.
        path = ROOT / '__init__.py'
        spec = importlib.util.spec_from_file_location('xc_discovery', path)
        cls.plugin = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.plugin
        spec.loader.exec_module(cls.plugin)

    def setUp(self):
        self.ctx = Mock(spec=['ask_choice', 'register_command', 'register_skill'])
        self.plugin.register(self.ctx)
        self.ctx.register_command.assert_called_once()
        args, kwargs = self.ctx.register_command.call_args
        self.assertEqual(args, ('xc-scan',))
        self.handle = kwargs['handler']
        patcher = patch.object(self.plugin.xc.http.client, 'HTTPSConnection')
        self.addCleanup(patcher.stop)
        self.client = patcher.start()
        self.http = self.client.return_value
        self.http.getresponse.return_value = reply(SAMPLES['discoveries'])

    def invoke(self, args=W):
        return self.handle(args, platform='cli', session_id='local-test')

    def test_bundled_skill(self):
        self.ctx.register_skill.assert_called_once()
        name, path, description = self.ctx.register_skill.call_args.args
        self.assertEqual(name, 'solana-rent-recovery')
        self.assertEqual(path, ROOT / 'skills' / name / 'SKILL.md')
        self.assertIn('/xc-scan', description)
        self.assertIn('name: ' + name, path.read_text(encoding='utf-8'))
        self.client.assert_not_called()

    def test_unavailable_context(self):
        self.handle(W)
        self.handle(W, platform='cli', session_id='')
        self.handle(W, platform='telegram', session_id='remote')
        self.ctx.ask_choice.assert_not_called()
        self.ctx.ask_choice = None
        self.assertIn('No request sent', self.invoke())
        self.client.assert_not_called()

    def test_local_gateway_prompt_and_shared_session_refusal(self):
        args = dict(platform='local', session_id='cli-gateway')
        self.ctx.ask_choice.return_value = 'Scan once'
        self.handle(W, source=Mock(shared_session=True), **args)
        self.ctx.ask_choice.assert_not_called()
        self.client.assert_not_called()
        result = self.handle(W, source=Mock(shared_session=False), **args)
        self.assertIn('0.002039280 SOL', result)
        self.ctx.ask_choice.assert_called_once()
        self.http.request.assert_called_once()

    def test_offline_demo_and_invalid_args(self):
        self.assertIn('Offline example', self.invoke('demo'))
        for args in ['', 'cancel', '--confirm', W + ' --confirm', W + ' ' + W, '0' * 44]:
            self.assertIn('Use /xc-scan', self.invoke(args))
        self.ctx.ask_choice.assert_not_called()
        self.client.assert_not_called()

    def test_only_exact_approval_counts(self):
        for answer in [None, 'Cancel', 'always', 'yes', True, '']:
            self.ctx.ask_choice.return_value = answer
            self.assertIn('No request sent', self.invoke())
        self.ctx.ask_choice.side_effect = TimeoutError('private data')
        self.assertNotIn('private data', self.invoke())
        self.client.assert_not_called()

    def test_single_request_after_prompt(self):
        def choose(question, choices):
            self.client.assert_not_called()
            for item in [W, 'https://x-collector.goldenhourlabs.tech', '1 anonymous scan', '60 s']:
                self.assertIn(item, question)
            self.assertEqual(choices, ['Cancel', 'Scan once'])
            return 'Scan once'

        self.ctx.ask_choice.side_effect = choose
        result = self.invoke()
        self.http.request.assert_called_once()
        args, kwargs = self.http.request.call_args
        self.assertEqual(args, ('POST', '/api/v1/discoveries'))
        self.assertEqual(json.loads(kwargs['body'])['wallet'], W)
        self.assertNotIn(W, result)
        self.assertIn('0.002039280 SOL before service and network fees', result)
        self.assertIn('SAFE: 1', result)
        self.assertIn('ACTIVE: 0', result)
        self.assertIn('No transaction', result)

    def test_reentry_and_no_persistent_approval(self):
        def choose(question, choices):
            self.assertIn('in progress', self.invoke('1' * 32))
            return 'Scan once'

        self.ctx.ask_choice.side_effect = choose
        self.invoke()
        self.ctx.ask_choice.side_effect = None
        self.ctx.ask_choice.return_value = 'Cancel'
        self.invoke()
        self.invoke('1' * 32)
        self.assertEqual(self.ctx.ask_choice.call_count, 3)
        self.http.request.assert_called_once()

    def test_no_retries_or_raw_errors(self):
        self.ctx.ask_choice.return_value = 'Scan once'
        self.http.getresponse.side_effect = [
            reply({}, 429), TimeoutError('hidden'), reply(dict(SAMPLES['discoveries'], wallet='1' * 32))
        ]
        for i in range(1, 4):
            result = self.invoke()
            self.assertNotIn('hidden', result)
            self.assertNotIn('SOL', result)
            self.assertIn('No retry', result)
            self.assertEqual(self.http.request.call_count, i)

    def test_no_eligible_results(self):
        self.ctx.ask_choice.return_value = 'Scan once'
        self.http.getresponse.return_value = reply(SAMPLES['ineligible'])
        result = self.invoke()
        self.assertIn('Excluded: 1', result)
        self.assertNotIn('https://', result)


if __name__ == '__main__':
    unittest.main()
