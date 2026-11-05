import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('meeting_wrapper', Path(__file__).parents[1] / 'run_meeting.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class WrapperTests(unittest.TestCase):
    def test_ten_run_ordinal_rejected_before_work(self):
        with patch.object(r.subprocess, 'run') as execute:
            with self.assertRaises(SystemExit):
                r.main(['--ordinal', '--runs', '10', '--sync'])
            execute.assert_not_called()

    def test_preflight_is_readonly_and_returns_pinned_base(self):
        result = dict(base_root='/base', companion_models=['new_L3h'], ready=True)
        with patch.object(r.subprocess, 'run', return_value=SimpleNamespace(stdout=json.dumps(result))) as execute:
            got = r.ordinal_preflight(Path('/python'), Path('/tool'), Path('/pointer'), 5, Path('/repo'))
        self.assertEqual(got, result)
        self.assertEqual(execute.call_args.args[0], ['/python','/tool','preflight','--pointer','/pointer','--runs','5'])
        self.assertTrue(execute.call_args.kwargs['check'])

    def test_companion_only_prepares_requested_new_models_and_waits(self):
        config = dict(base_root='/base', companion_models=['new_L3h','new_L4h','new_L5h','new_L6h','new_L7h'])
        commands = r.ordinal_commands(Path('/python'),Path('/tool'),config,Path('/snapshot'),Path('/out'),['new_L0','new_L3h','new_L8h'])
        self.assertEqual(commands[0], ['/python','/tool','prepare','--base-root','/base','--snapshot','/snapshot','--output','/out/ordinal_companion','--models','new_L3h'])
        self.assertEqual(commands[1], ['/python','/tool','start-when-ready','--output','/out/ordinal_companion'])
        self.assertNotIn('new_L8h', commands[0])

    def test_no_additional_models_means_no_companion_process(self):
        self.assertEqual(r.ordinal_commands(Path('/python'),Path('/tool'),dict(base_root='/base',companion_models=['new_L3h']),Path('/s'),Path('/o'),['new_L0']), [])


if __name__ == '__main__':
    unittest.main()
