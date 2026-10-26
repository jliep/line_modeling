"""Immutable condition catalogue; run indices are zero based, CSV runs one based."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = 20
PHASES = (5, 10, 20)
SELECTION = {'nearest':'nearest_predecessors_manhattan_v1', 'queue':'immediate_predecessors_order_v1'}

def maps():
    s=(ROOT/'src/main.jl').read_text()
    part=re.search(r'const CANONICAL_MAP_FILES = \[(.*?)\n\]',s,re.S)
    if not part:raise ValueError('Canonical map list missing')
    names=[Path(x).stem for x in re.findall(r'"([^"\n]+\.pddl)"',part[1])]
    if len(names)!=28 or len(set(names))!=28:raise ValueError('Expected 28 canonical maps')
    return names

def conditions():
    rows=[]
    def add(key,level,depth,budget,selector,aliases,priority):
        rows.append(dict(id=key,level=level,depth=depth,budget=budget,selector=selector,
                         aliases=aliases,priority=priority))
    add('L0',0,0,0,'nearest',
        ['H%d_b0_%s'%(n,s) for n in range(1,8) for s in SELECTION],0)
    for n in range(1,8):
        add('H%d_b7'%n,n-1,1,7,'nearest',['H%d_b7_queue'%n],1 if n==1 else 10+n)
        for b in range(1,7):
            for s in SELECTION:
                add('H%d_b%d_%s'%(n,b,s),n-1,1,b,s,[],2 if n==1 else 20+n)
    add('R_b0',0,2,0,'nearest',
        ['R%d_b0_%s'%(n,s) for n in (1,2) for s in SELECTION],40)
    for n in (1,2):
        add('R%d_b7'%n,n-1,2,7,'nearest',['R%d_b7_queue'%n],30+n)
        for b in range(1,7):
            for s in SELECTION:
                add('R%d_b%d_%s'%(n,b,s),n-1,2,b,s,[],40+n)
    assert len(rows)==119
    assert len({r['id'] for r in rows})==119
    return rows

MAPS=maps()
CONDITIONS=conditions()
EXPECTED=len(CONDITIONS)*len(MAPS)*RUNS

def cell(condition,map_index,run_index):
    if not (0<=condition<len(CONDITIONS) and 0<=map_index<28 and 0<=run_index<RUNS):
        raise ValueError('Invalid condition/map/run')
    return condition*28*RUNS+run_index*28+map_index

def decode(identifier):
    if not 0<=identifier<EXPECTED:raise ValueError('Invalid campaign cell')
    ci,rest=divmod(identifier,28*RUNS)
    ri,mi=divmod(rest,28)
    return ci,mi,ri

def seed(map_index,run_index):return 1234+10000*(map_index+1)+run_index+1

def pilot_cells(ci):return [cell(ci,MAPS.index(m),0) for m in ('no_line_2','yes_line_8')]

def phase_cells(ci,phase):
    return [cell(ci,m,r) for r in range(phase) for m in range(28)]

def output_path(identifier,base=None):
    ci,mi,ri=decode(identifier)
    base=ROOT/'data/simulations' if base is None else Path(base)
    return base/CONDITIONS[ci]['id']/(MAPS[mi]+'_run'+str(ri))/'raw'/(MAPS[mi]+'.csv')
