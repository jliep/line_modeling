import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

MODULE=Path(__file__).resolve().parents[1]/'audit_trajectories.py'
spec=importlib.util.spec_from_file_location('trajectory_audit',MODULE)
audit=importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
HISTORIC=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation/data/simulations/L1h_ghost/no_line_1_run0/raw/trajectories/trajectory_no_line_1_run1.log')

def state(positions,reverse=False):
    xs=', '.join(f'(:agent{k},) => {x}' for k,(x,y) in positions.items())
    ys=', '.join(f'(:agent{k},) => {y}' for k,(x,y) in positions.items())
    axes=[f':xloc => Dict{{Any, Any}}({xs})',f':yloc => Dict{{Any, Any}}({ys})']
    if reverse: axes.reverse()
    return 'GenericState(Set(), Set{Term}(), Dict{Symbol, Any}('+', '.join(axes)+'))'

def fixture(rounds,filled=None,final=None):
    order=list(rounds[0])
    lines=[f'# map=toy.pddl run=1 seed=11 temp=0.0001 level=0 depth=1 order={order} zap_on_fill=false trajectory_level=summary','# t=0',state({k:entry[0] for k,entry in rounds[0].items()})]
    for t,actions in enumerate(rounds,1):
        for idx,k in enumerate(order,1):
            (x,y),action=actions[k]
            lines.append(f'[decision] t={t} idx={idx} k={k} pos=({x},{y}) chose={action} tag=HEUR')
        if filled and t in filled:
            lines.append(f'[filled] t={t} agents={filled[t]} (ghosts remain)')
    if final is not None:
        kind,positions=final
        lines.extend([f'# t={len(rounds)} ({kind})',state(positions)])
    return '\n'.join(lines)+'\n'

class TrajectoryAuditTests(unittest.TestCase):
    def parse(self,text):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'trajectory_toy_run1.log';p.write_text(text)
            return audit.parse_log(p)
    def counts(self,text):
        rows,events,unknown=audit.audit_log(self.parse(text),'test')
        counts={f:sum(row[f] for row in rows) for f in audit.FIELDS}
        return rows,events,unknown,counts
    def test_vacant_following_is_successful(self):
        rounds=[{1:((2,1),'right(agent1)'),2:((1,1),'right(agent2)')},{1:((3,1),'wait(agent1)'),2:((2,1),'wait(agent2)')}]
        _,events,unknown,c=self.counts(fixture(rounds))
        self.assertEqual(c['successful_moves'],2);self.assertEqual(events,[]);self.assertEqual(unknown,[])
    def test_converging_collision_uses_resolved_priority(self):
        rounds=[{1:((1,1),'right(agent1)'),2:((3,1),'left(agent2)')},{1:((2,1),'wait(agent1)'),2:((3,1),'wait(agent2)')}]
        _,events,_,c=self.counts(fixture(rounds))
        self.assertEqual(c['successful_moves'],1);self.assertEqual(c['occupied_rejections'],1)
        self.assertEqual(events[0]['agent'],2);self.assertEqual(events[0]['blocked_by'],'1')
    def test_ghost_moves_are_split_after_deposit(self):
        rounds=[{1:((1,1),'fill(agent1, tank1)'),2:((3,1),'wait(agent2)')},{1:((1,1),'right(agent1)'),2:((3,1),'wait(agent2)')},{1:((2,1),'wait(agent1)'),2:((3,1),'wait(agent2)')}]
        rows,_,_,c=self.counts(fixture(rounds,{1:[1]}))
        ghost=next(r for r in rows if r['agent']==1 and r['phase']=='ghost')
        pre=next(r for r in rows if r['agent']==1 and r['phase']=='pre_deposit')
        self.assertEqual(ghost['successful_moves'],1);self.assertEqual(pre['task_actions'],1)
        self.assertEqual(c['wait_actions'],4)
    def test_terminal_missing_positions_are_censored(self):
        _,events,unknown,c=self.counts(fixture([{1:((1,1),'right(agent1)')}]))
        self.assertEqual(c['movement_attempts'],1);self.assertEqual(c['observed_movement_attempts'],0)
        self.assertEqual(c['unobserved_terminal_moves'],1);self.assertEqual(events,[]);self.assertEqual(len(unknown),1)
    def test_other_rejection_preserves_unknown_cause(self):
        rounds=[{1:((1,1),'right(agent1)')},{1:((1,1),'wait(agent1)')}]
        _,events,_,c=self.counts(fixture(rounds))
        self.assertEqual(c['other_rejections'],1);self.assertEqual(c['occupied_rejections'],0)
        self.assertEqual(events[0]['blocked_by'],'')
    def test_final_generic_state_observes_terminal_move(self):
        _,events,unknown,c=self.counts(fixture([{1:((1,1),'right(agent1)')}],final=('stuck',{1:(2,1)})))
        self.assertEqual(c['successful_moves'],1);self.assertEqual(c['unobserved_terminal_moves'],0)
        self.assertEqual(events,[]);self.assertEqual(unknown,[])
    def test_final_completion_with_last_round_fill(self):
        text=fixture([{1:((1,1),'fill(agent1, tank1)')}],{1:[1]},('final',{1:(1,1)}))
        log=self.parse(text);self.assertEqual(log['filled'],{1:1});self.assertEqual(log['terminal'],(1,'final'))
    def test_axis_order_and_negative_coordinates(self):
        self.assertEqual(audit.parse_positions(state({1:(-2,5),2:(3,6)},True),[1,2]),{1:(-2,5),2:(3,6)})
    def test_duplicate_decision_rejected(self):
        text=fixture([{1:((1,1),'wait(agent1)')}]);text+=text.splitlines()[-1]+'\n'
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_priority_order_rejected(self):
        text=fixture([{1:((1,1),'wait(agent1)'),2:((3,1),'wait(agent2)')}]).replace('idx=2 k=2','idx=1 k=2')
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_zap_mode_rejected(self):
        text=fixture([{1:((1,1),'wait(agent1)')}]).replace('zap_on_fill=false','zap_on_fill=true')
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_malformed_decision_rejected(self):
        text=fixture([{1:((1,1),'right(agent1)')}]).replace('pos=(1,1)','pos=garbage')
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_impossible_observed_move_rejected(self):
        text=fixture([{1:((1,1),'right(agent1)')},{1:((1,3),'wait(agent1)')}])
        with self.assertRaises(audit.AuditError):self.counts(text)
    def test_success_into_occupied_target_rejected(self):
        text=fixture([{1:((1,1),'right(agent1)'),2:((2,1),'right(agent2)')},{1:((2,1),'wait(agent1)'),2:((3,1),'wait(agent2)')}])
        with self.assertRaises(audit.AuditError):self.counts(text)
    def test_duplicate_identity_fails_without_output(self):
        text=fixture([{1:((1,1),'wait(agent1)')}])
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'input';root.mkdir();(root/'a').mkdir();(root/'b').mkdir()
            for folder in ('a','b'):(root/folder/'trajectory_toy_run1.log').write_text(text)
            out=Path(directory)/'output'
            with self.assertRaises(audit.AuditError):audit.run(root,out,{1},'test')
            self.assertFalse(out.exists())
    def test_state_dump_cannot_precede_current_round(self):
        text=fixture([{1:((1,1),'wait(agent1)')}]).replace('# t=0','# t=2')
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_incomplete_decision_round_rejected(self):
        text=fixture([{1:((1,1),'wait(agent1)'),2:((3,1),'wait(agent2)')}])
        text='\n'.join(text.splitlines()[:-1])+'\n'
        with self.assertRaises(audit.AuditError):self.parse(text)
    def test_cli_output_and_hash_manifest(self):
        text=fixture([{1:((1,1),'wait(agent1)')}])
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'input';root.mkdir();(root/'trajectory_toy_run1.log').write_text(text)
            out=Path(directory)/'output';summary=audit.run(root,out,{1},'test')
            self.assertEqual(summary['logs'],1)
            inputs=json.loads((out/'inputs.json').read_text());self.assertEqual(len(inputs[0]['sha256']),64)
            self.assertTrue((out/'blocked_events.csv').is_file())
            with self.assertRaises(audit.AuditError):audit.run(root,out,{1},'test')
    @unittest.skipUnless(HISTORIC.is_file(),'historic fixture unavailable')
    def test_actual_historic_no_line_1_run1(self):
        log=audit.parse_log(HISTORIC)
        rows,events,unknown=audit.audit_log(log,'old_L1h')
        self.assertEqual(log['header']['seed'],11235)
        self.assertEqual(len(log['filled']),8)
        self.assertEqual(len(log['rounds']),30)
        self.assertEqual(sum(r['decisions'] for r in rows),240)
        self.assertEqual(unknown,[])
        self.assertTrue(all(e['outcome'] in {'occupied_rejection','other_rejection'} for e in events))
if __name__=='__main__':unittest.main()
