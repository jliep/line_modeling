import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('apply_focus', Path(__file__).with_name('apply_focus.py'))
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class CancellationPlanTest(unittest.TestCase):
    def setUp(self):
        self.conditions = [dict(id='L0'), dict(id='R1_b7'), dict(id='H1_b1_queue')]
        self.batch = dict(status='accepted', jobid='123', bundle_id=M.SOURCE_ID,
                          name='owned', condition=1, cells=[100, 101, 102])
        self.decode = lambda cell: (cell // 100, 0, cell % 100)

    def row(self, index, state='PENDING', job='123', name='owned'):
        return dict(job=job, index=index, state=state, name=name)

    def plan(self, queue, targets=None):
        return M.plan_pending(queue, [self.batch], self.conditions, self.decode,
                              set(targets or ['L0', 'H1_b1_queue']), 20)

    def test_only_unwanted_pending_tasks_are_canceled(self):
        p = self.plan([self.row(0), self.row(1, 'RUNNING'),
                       self.row(2, 'COMPLETING'), self.row(0, job='999', name='pilot')])
        self.assertEqual([r['task'] for r in p['cancel_pending']], ['123_0'])
        self.assertEqual(len(p['leave_running']), 2)
        self.assertEqual(len(p['keep_pending']), 0)

    def test_selected_condition_is_preserved(self):
        p = self.plan([self.row(0)], ['R1_b7'])
        self.assertEqual(p['cancel_pending'], [])
        self.assertEqual(p['keep_pending'][0]['task'], '123_0')

    def test_higher_runs_outside_target_are_canceled(self):
        self.batch['cells'] = [120]
        p = self.plan([self.row(0)], ['R1_b7'])
        self.assertEqual(p['cancel_pending'][0]['cell'], 120)

    def test_mismatched_job_name_fails_closed(self):
        with self.assertRaises(ValueError):
            self.plan([self.row(0, name='unrecognized')])

    def test_parent_array_or_unknown_index_never_cancels(self):
        for index in [None, 100, -1]:
            with self.assertRaises(ValueError):
                self.plan([self.row(index)])

    def test_wrong_source_or_condition_fails_closed(self):
        self.batch['bundle_id'] = 'other'
        with self.assertRaises(ValueError):
            self.plan([self.row(0)])
        self.batch['bundle_id'] = M.SOURCE_ID
        self.batch['condition'] = 0
        with self.assertRaises(ValueError):
            self.plan([self.row(0)])

    def test_rejected_submission_is_not_owned(self):
        self.batch['status'] = 'rejected'
        self.assertEqual(self.plan([self.row(0)])['cancel_pending'], [])


if __name__ == '__main__':
    unittest.main()
