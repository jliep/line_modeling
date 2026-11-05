#!/usr/bin/env python3
"""Offline integration tests: fake Slurm commands, no real jobs or network."""
import csv
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent
FEEDER = HERE / 'heuristic_sweep_feeder_20261023.py'
MAPS = [
    'no_line_1', 'no_line_2', 'no_line_3',
    'yes_line_7', 'yes_line_8', 'yes_line_9', 'yes_line_10',
    '7esque', '9esque', '10esque', 'maybe_4', 'maybe_5', 'maybe_6',
    'new_maybe_1', 'new_maybe_2', 'new_maybe_3', 'new_maybe_4',
    'new_maybe_5', 'new_maybe_6', 'no_line_A', 'no_line_B', 'no_line_C',
    'no_line_D', 'yes_line_B', 'yes_line_C', 'yes_line_D', 'yes_line_E',
    'yes_line_F',
]
CHECKPOINT = '2622435000000000000000000000000000000000'


class FeederFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='lines-feeder-test-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / 'checkout'
        (self.repo / 'src').mkdir(parents=True)
        source = 'const CANONICAL_MAP_FILES = [\n' + ''.join(
            f'    "{m}.pddl",\n' for m in MAPS
        ) + ']\n'
        (self.repo / 'src/main.jl').write_text(source)
        self.logs = self.repo / 'logs'
        self.logs.mkdir()
        self.runtime = self.logs / 'feeder_20261023'
        self.runtime.mkdir()
        self.mockbin = self.base / 'bin'
        self.mockbin.mkdir()
        self.calls = self.base / 'calls.jsonl'
        self.helper_calls = self.base / 'helper_calls.jsonl'
        self.queue_file = self.base / 'queue.txt'
        self.queue_file.write_text('')
        self.accounting_file = self.base / 'accounting.txt'
        self.accounting_file.write_text('')
        for command in ('git', 'squeue', 'sacct'):
            self.write_mock(command)
        self.helper = self.base / 'helper.sh'
        self.helper_mode = self.base / 'helper_mode.json'
        self.helper_mode.write_text(json.dumps({'mode': 'qos'}))
        self.helper.write_text('''#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import os,json,sys
from pathlib import Path
from datetime import datetime,timezone
calls=Path(CALLS_PATH)
with calls.open('a') as f:
    f.write(json.dumps({'args':sys.argv[1:],'env':{k:v for k,v in os.environ.items() if k.startswith('SWEEP_')}})+'\\n')
config=json.loads(Path(MODE_PATH).read_text())
mode=config['mode']
if mode=='busy':
    print('Submission lock busy.',file=sys.stderr)
    raise SystemExit(75)
n=int(os.environ.get('SWEEP_MODELS','0'))
name='L0' if n==0 else f'L{n}h'
receipt={'model':n,'model_name':name,'jobid':'99001','cells':config.get('cells',[0]),
         'submitted_at':datetime.now(timezone.utc).isoformat()}
intent=Path(REPO_PATH)/'logs/submission_intent.json'
if mode=='qos':
    intent.write_text(json.dumps(dict(receipt,status='qos_rejected')))
    print('sbatch: error: QOSMaxSubmitJobPerUserLimit',file=sys.stderr)
    raise SystemExit(1)
if mode=='uncertain':
    intent.write_text(json.dumps(dict(receipt,status='uncertain',jobid=None)))
    print('submission outcome uncertain',file=sys.stderr)
    raise SystemExit(2)
intent.write_text(json.dumps(dict(receipt,status='accepted')))
Path(os.environ['SWEEP_RECEIPT_PATH']).write_text(json.dumps(receipt))
print(f'{name}: submitted 99001')
PY
'''.replace('CALLS_PATH', repr(str(self.helper_calls)))
            .replace('MODE_PATH', repr(str(self.helper_mode)))
            .replace('REPO_PATH', repr(str(self.repo))))
        self.helper.chmod(0o755)
        self.env = os.environ.copy()
        self.env['PATH'] = str(self.mockbin) + os.pathsep + self.env['PATH']
        for key in list(self.env):
            if key.startswith('SWEEP_'):
                self.env.pop(key)

    def write_mock(self, command):
        code = (
            '#!/usr/bin/env python3\n'
            'import json,sys\nfrom pathlib import Path\n'
            f'base=Path({str(self.base)!r})\n'
            f'command={command!r}\n'
            'with (base/"calls.jsonl").open("a") as f:'
            'f.write(json.dumps({"command":command,"args":sys.argv[1:]})+"\\n")\n'
            'if (base/(command+".fail")).exists():\n'
            ' print(command+": temporary test failure",file=sys.stderr);raise SystemExit(1)\n'
            'if command=="git":\n'
            ' if "rev-parse" in sys.argv:print("' + CHECKPOINT + '")\n'
            'elif command=="squeue":\n'
            ' print((base/"queue.txt").read_text(),end="")\n'
            'elif command=="sacct":\n'
            ' print((base/"accounting.txt").read_text(),end="")\n'
        )
        path = self.mockbin / command
        path.write_text(code)
        path.chmod(0o755)

    def run_once(self, *extra, check=False):
        result = subprocess.run(
            [sys.executable, str(FEEDER), 'run', '--repo', str(self.repo),
             '--helper', str(self.helper), '--once', '--accounting-grace', '0',
             *extra],
            env=self.env, capture_output=True, text=True, timeout=20,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def state(self):
        path = self.runtime / 'state.json'
        return json.loads(path.read_text()) if path.exists() else {}

    def invocations(self, path=None):
        path = path or self.helper_calls
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def write_csv(self, n, cell, failed=False):
        block, within = divmod(cell,140)
        mi, r = within//5, within%5+5*block
        m = MAPS[mi]
        name = 'L0' if n == 0 else f'L{n}h'
        path = (self.repo / 'data/simulations' /
                f'{name}_ghost_2622435_20261023' / f'{m}_run{r}/raw/{m}.csv')
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(map=m, run=r+1, seed=1234+10000*(mi+1)+r+1,
                   n_agents=8, time_max=1000,
                   level=max(n-1, 0), depth=0 if n == 0 else 1,
                   zap='false', temperature=.0001, order='[1,2,3,4,5,6,7,8]',
                   stuck_patience=3, fallback_penalty='Inf',
                   eval_stepcost='false', tiebreak='first', run_elapsed_seconds=10)
        row.update({f'agent_{i}': -1 if failed and i == 8 else i+20 for i in range(1, 9)})
        with path.open('w') as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            writer.writeheader()
            writer.writerow(row)
        return path

    def complete_all(self, except_cell=None, failed=True):
        for n in range(8):
            for cell in range(140):
                if (n, cell) != except_cell:
                    self.write_csv(n, cell, failed=failed)

    def accounting(self, cell=1, state='TIMEOUT', exitcode='0:0', n=6, job=9001):
        (self.logs / 'high_jobids.txt').write_text(f'{job}\n')
        self.accounting_file.write_text(
            f'{job}_{cell}|L{n}h-high|{state}|{exitcode}|'
            '2026-10-23T10:00:00|2026-10-23T10:30:00\n'
        )

    def test_soft_cap_defers_submission(self):
        self.queue_file.write_text(''.join(
            f'99100|{i}|unrelated|PENDING\n' for i in range(447)
        ))
        result = self.run_once(check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertEqual(self.state().get('outstanding'), 447)

    def test_complete_results_with_negative_outcomes_are_done(self):
        self.complete_all(failed=True)
        result = self.run_once(check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertEqual(self.state().get('phase'), 'DONE')
        for counts in self.state()['modelcounts'].values():
            self.assertEqual(counts['complete'], 140)
            self.assertEqual(counts['failed_runs'], 140)

    def test_valid_result_supersedes_old_timeout(self):
        self.complete_all()
        self.accounting()
        result = self.run_once(check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertEqual(self.state().get('phase'), 'DONE')

    def test_new_active_attempt_supersedes_old_timeout(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting()
        self.queue_file.write_text('9002|1|L6h-high|RUNNING\n')
        result = self.run_once(check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertFalse(self.state().get('blocked_models'))

    def test_latest_submission_timestamp_supersedes_larger_old_jobid(self):
        self.complete_all(except_cell=(6, 1))
        (self.logs / 'high_jobids.txt').write_text('9001\n9002\n')
        self.accounting_file.write_text(
            '9002_1|L6h-high|TIMEOUT|0:0|2026-10-22T10:00:00|2026-10-22T10:30:00\n'
            '9001_1|L6h-high|RUNNING|0:0|2026-10-23T10:00:00|Unknown\n'
        )
        result = self.run_once('--accounting-grace', '600', check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertFalse(self.state().get('blocked_models'))

    def test_terminal_timeout_is_not_automatically_retried(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting(state='TIMEOUT')
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')
        self.assertTrue(self.state().get('blocked_models'))

    def test_terminal_oom_is_not_automatically_retried(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting(state='OUT_OF_MEMORY', exitcode='0:125')
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertTrue(self.state().get('blocked_models'))

    def test_terminal_failed_is_not_automatically_retried(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting(state='FAILED', exitcode='1:0')
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertTrue(self.state().get('blocked_models'))

    def test_completed_missing_result_is_not_automatically_retried(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting(state='COMPLETED')
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertTrue(self.state().get('blocked_models'))

    def test_completed_result_has_a_filesystem_grace_period(self):
        self.complete_all(except_cell=(6, 1))
        self.accounting(state='COMPLETED')
        now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        self.accounting_file.write_text(
            f'9001_1|L6h-high|COMPLETED|0:0|{now}|{now}\n'
        )
        result = self.run_once('--accounting-grace', '600', check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertFalse(self.state().get('blocked_models'))

    def test_accounting_delay_does_not_resubmit_unknown_cell(self):
        self.complete_all(except_cell=(6, 1))
        (self.logs / 'high_jobids.txt').write_text('9001\n')
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')

    def test_queue_query_failure_is_fail_closed(self):
        (self.base / 'squeue.fail').touch()
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')

    def test_accounting_query_failure_is_fail_closed(self):
        self.complete_all(except_cell=(6, 1))
        (self.logs / 'high_jobids.txt').write_text('9001\n')
        (self.base / 'sacct.fail').touch()
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')

    def test_stop_marker_is_respected_without_submission(self):
        (self.runtime / 'STOP').touch()
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertEqual(self.state().get('phase'), 'STOPPED')

    def test_stop_uses_shared_marker_for_controller_on_another_host(self):
        (self.runtime / 'state.json').write_text(json.dumps({
            'host': 'some-other-login-host', 'pid': 999999,
            'phase': 'WAITING',
        }))
        result = subprocess.run(
            [sys.executable, str(FEEDER), 'stop', '--repo', str(self.repo),
             '--helper', str(self.helper)],
            env=self.env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.runtime / 'STOP').is_file())
        self.assertFalse(self.invocations())

    def test_detached_start_status_and_stop(self):
        self.queue_file.write_text(''.join(
            f'99100|{i}|unrelated|PENDING\n' for i in range(447)
        ))
        options = ['--repo', str(self.repo), '--helper', str(self.helper)]
        start = subprocess.run(
            [sys.executable, str(FEEDER), 'start', *options],
            env=self.env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(start.returncode, 0, start.stdout + start.stderr)
        match = re.search(r'detached feeder PID (\d+)', start.stdout)
        self.assertIsNotNone(match, start.stdout)
        pid = int(match.group(1))
        try:
            self.assertEqual(os.getsid(pid), pid)
            status = subprocess.run(
                [sys.executable, str(FEEDER), 'status', *options],
                env=self.env, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertEqual(json.loads(status.stdout)['pid'], pid)
            stopped = subprocess.run(
                [sys.executable, str(FEEDER), 'stop', *options],
                env=self.env, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            deadline = time.monotonic() + 7
            while self.state().get('phase') != 'STOPPED' and time.monotonic() < deadline:
                time.sleep(.1)
            self.assertEqual(self.state().get('phase'), 'STOPPED')
            self.assertFalse(self.invocations())
        finally:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def test_second_controller_cannot_take_daemon_lock(self):
        with (self.runtime / 'daemon.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_once()
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.invocations(), result.stdout + result.stderr)

    def test_room_allows_one_submission(self):
        self.helper_mode.write_text(json.dumps({'mode': 'success'}))
        result = self.run_once('--max-outstanding', '1', check=True)
        calls = self.invocations()
        self.assertEqual(len(calls), 1, result.stdout + result.stderr)
        self.assertEqual(calls[0]['env']['SWEEP_MODELS'], '0')
        self.assertEqual(calls[0]['args'], ['auto'])

    def test_individual_model_pilot_must_finish_before_submission(self):
        self.complete_all(except_cell=(3, 20))
        result = self.run_once(check=True)
        # The real helper owns the pilot gate; the controller may call it,
        # but must never mark the still-missing pilot as completed.
        self.assertNotEqual(self.state().get('phase'), 'DONE')
        self.assertFalse(self.state().get('blocked_models'))

    def test_individual_model_can_submit_when_its_pilots_pass(self):
        self.complete_all(except_cell=(3, 1))
        self.helper_mode.write_text(json.dumps({'mode': 'success', 'cells': [1]}))
        result = self.run_once(check=True)
        calls = self.invocations()
        self.assertEqual(len(calls), 1, result.stdout + result.stderr)
        self.assertEqual(calls[0]['env']['SWEEP_MODELS'], '3')

    def test_accepted_intent_without_jobid_ledger_is_recovered(self):
        self.complete_all(except_cell=(6, 1))
        (self.logs/'submission_intent.json').write_text(json.dumps({
            'status':'accepted', 'model':6, 'model_name':'L6h',
            'cells':[1], 'jobid':'9002', 'sourcecommit':CHECKPOINT,
            'submitted_at':'2026-10-23T10:00:00+00:00',
        }))
        result = self.run_once('--accounting-grace', '600')
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')
        self.assertFalse(self.state().get('blocked_models'))

    def test_partial_csv_for_active_job_is_deferred(self):
        self.complete_all(except_cell=(6, 1))
        path = self.write_csv(6, 1)
        path.write_text('map,run,agent_1\nno_line_1,2,')
        self.queue_file.write_text('9002|1|L6h-auto|RUNNING\n')
        result = self.run_once(check=True)
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertFalse(self.state().get('blocked_models'))

    def test_failure_on_one_model_does_not_stop_other_ready_models(self):
        self.complete_all(except_cell=(6, 1))
        missing = self.write_csv(7, 1)
        missing.unlink()
        self.accounting(state='FAILED', exitcode='1:0')
        self.helper_mode.write_text(json.dumps({'mode': 'success', 'cells': [1]}))
        result = self.run_once()
        calls = self.invocations()
        self.assertEqual(len(calls), 1, result.stdout + result.stderr)
        self.assertEqual(calls[0]['env']['SWEEP_MODELS'], '7')
        self.assertTrue(self.state().get('blocked_models'))

    def test_qos_error_does_not_tightly_retry(self):
        result = self.run_once(check=True)
        self.assertEqual(len(self.invocations()), 1, result.stdout + result.stderr)
        self.assertNotEqual(self.state().get('phase'), 'DONE')

    def test_restart_respects_saved_cursor_and_qos_batch_reduction(self):
        self.run_once(check=True)
        self.run_once(check=True)
        calls = self.invocations()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]['env']['SWEEP_MODELS'], '0')
        self.assertEqual(calls[0]['env']['SWEEP_BATCH_SIZE'], '25')
        self.assertEqual(calls[1]['env']['SWEEP_MODELS'], '1')
        self.assertEqual(calls[1]['env']['SWEEP_BATCH_SIZE'], '12')

    def test_persisted_ten_run_target_cannot_restart_as_five(self):
        (self.runtime/'persistent.json').write_text(json.dumps({'runs_per_map':10}))
        result=self.run_once()
        self.assertEqual(result.returncode,2,result.stdout+result.stderr)
        self.assertIn('--runs-per-map10',result.stderr.replace(' ',''))
        self.assertFalse(self.invocations())

    def test_busy_submission_lock_is_temporary(self):
        self.helper_mode.write_text(json.dumps({'mode': 'busy'}))
        result = self.run_once(check=True)
        self.assertEqual(len(self.invocations()), 1, result.stdout + result.stderr)
        self.assertFalse(self.state().get('blocked_models'))

    def test_prepared_uncertain_intent_halts_new_submissions(self):
        (self.logs/'submission_intent.json').write_text(json.dumps({
            'status':'prepared', 'model':0, 'cells':[0], 'jobid':None,
            'submitted_at':'2026-10-23T10:00:00+00:00',
        }))
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_prepared_intent_is_not_guessed_from_matching_active_cells(self):
        self.complete_all(except_cell=(6, 1))
        self.queue_file.write_text('9002|1|L6h-high|RUNNING\n')
        (self.logs/'submission_intent.json').write_text(json.dumps({
            'status':'prepared', 'model':6, 'cells':[1], 'jobid':None,
            'submitted_at':'2026-10-23T10:00:00+00:00',
        }))
        result = self.run_once()
        self.assertFalse(self.invocations(), result.stdout + result.stderr)
        self.assertEqual(self.state().get('phase'), 'NEEDS_ATTENTION')

    def test_uncertain_helper_result_is_not_retried(self):
        self.helper_mode.write_text(json.dumps({'mode': 'uncertain'}))
        result = self.run_once()
        self.assertEqual(len(self.invocations()), 1, result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)
        again = self.run_once()
        self.assertEqual(len(self.invocations()), 1, again.stdout + again.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
