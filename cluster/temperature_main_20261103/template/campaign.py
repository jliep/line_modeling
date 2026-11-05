"""Immutable temperature experiment: canonical maps/seeds and explicit task catalogue."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DESIGN=json.loads((ROOT/'design.json').read_text())
MAPS=DESIGN['canonical_maps']
CONDITIONS=DESIGN['conditions']
PROFILE=DESIGN['profile']
TEMPERATURE=DESIGN['temperature']
RUNS=20
PHASES=tuple(DESIGN['phases'])
FINAL_PHASE=PHASES[-1]
TARGET_RUNS=DESIGN['target_runs_per_map']
SELECTION={'nearest':'nearest_predecessors_manhattan_v1','queue':'immediate_predecessors_order_v1'}
TASKS=DESIGN.get('tasks',[])
EXPECTED=len(CONDITIONS)*len(MAPS)*RUNS if PROFILE=='main-t02' else len(TASKS)

def seed(map_index,run_index):
    return 1234+10000*(map_index+1)+run_index+1

def cell(ci,mi,ri):
    if not (0<=ci<len(CONDITIONS) and 0<=mi<len(MAPS) and 0<=ri<RUNS):
        raise ValueError('Invalid condition/map/run')
    if PROFILE=='main-t02':return ci*len(MAPS)*RUNS+ri*len(MAPS)+mi
    for index,task in enumerate(TASKS):
        if (task['condition'],task['map_index'],task['run_index'])==(ci,mi,ri):return index
    raise ValueError('Map/seed is outside the selected diagnostic cases')

def decode(identifier):
    if not 0<=identifier<EXPECTED:raise ValueError('Invalid temperature experiment cell')
    if PROFILE=='main-t02':
        ci,rest=divmod(identifier,len(MAPS)*RUNS)
        ri,mi=divmod(rest,len(MAPS))
        return ci,mi,ri
    task=TASKS[identifier]
    return task['condition'],task['map_index'],task['run_index']

def phase_cells(ci,phase):
    if phase not in PHASES:raise ValueError('Invalid seed phase')
    if PROFILE=='main-t02':return [cell(ci,mi,ri) for ri in range(phase) for mi in range(len(MAPS))]
    return [index for index,task in enumerate(TASKS) if task['condition']==ci]

def pilot_cells(ci):
    if PROFILE=='main-t02':return [cell(ci,MAPS.index(m),0) for m in ['no_line_2','yes_line_8']]
    return phase_cells(ci,1)[:2]

def output_path(identifier,base=None):
    ci,mi,ri=decode(identifier)
    base=ROOT/'data/simulations' if base is None else Path(base)
    return base/CONDITIONS[ci]['id']/(MAPS[mi]+'_run'+str(ri))/'raw'/(MAPS[mi]+'.csv')
