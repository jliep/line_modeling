"""Six selected maps × four canonical seeds × model/temperature conditions."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DESIGN=json.loads((ROOT/'design.json').read_text())
CASES=DESIGN['cases'];MAPS=[c['id'] for c in CASES]
CONDITIONS=DESIGN['conditions'];RUNS=1;PHASES=(1,)
EXPECTED=len(CASES)*len(CONDITIONS)

def cell(ci,case_index,run_index=0):
    if not (0<=ci<len(CONDITIONS) and 0<=case_index<len(CASES) and run_index==0):raise ValueError('Bad temperature-pilot cell')
    return ci*len(CASES)+case_index

def decode(identifier):
    if not 0<=identifier<EXPECTED:raise ValueError('Bad temperature-pilot cell')
    ci,case_index=divmod(identifier,len(CASES));return ci,case_index,0

def pilot_cells(ci):
    return [cell(ci,MAPS.index(name)) for name in ('no_line_1_run1','yes_line_F_run4')]

def phase_cells(ci,phase):
    if phase!=1:raise ValueError('This selected-map pilot has one phase')
    return [cell(ci,j) for j in range(len(CASES))]

def output_path(identifier,base=None):
    ci,j,_=decode(identifier);condition,case=CONDITIONS[ci],CASES[j]
    if condition['reuse']:
        root=ROOT/'references' if base is None else Path(base)/'references'
        return root/condition['id']/(case['id']+'.csv')
    root=ROOT/'data/simulations' if base is None else Path(base)/'data/simulations'
    return root/condition['id']/(case['map']+'_run'+str(case['run']-1))/'raw'/(case['map']+'.csv')
