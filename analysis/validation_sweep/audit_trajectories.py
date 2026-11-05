#!/usr/bin/env python3
"""Audit actual movements in ghost-mode summary trajectories; never infer private forecasts.

A move is observable from the next round's shared snapshot or a saved final state.
Rejected moves are attributed to occupied targets only when sequential priority
resolution proves that target occupied. All other rejected moves retain an
unspecified cause. Missing terminal positions are censored, never called failures.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

DELTAS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
DECISION = re.compile(r"\[decision\] t=(\d+) idx=(\d+) k=(\d+) pos=\((-?\d+),(-?\d+)\) chose=([a-z][a-z0-9_-]*)\(agent(\d+)(?:, ([a-zA-Z][a-zA-Z0-9_]*))?\) tag=([A-Za-z0-9_]+)(?: best=\S+ gap=\S+)?$")
FILLED = re.compile(r"\[filled\] t=(\d+) agents=\[([\d, ]+)\] \(ghosts remain\)$")
STATE_MARKER = re.compile(r"# t=(\d+)(?: \((final|stuck)\))?$")
FILENAME = re.compile(r"trajectory_(.+)_run(\d+)\.log$")
FIELDS = ("decisions", "movement_attempts", "observed_movement_attempts", "successful_moves", "occupied_rejections", "other_rejections", "unobserved_terminal_moves", "wait_actions", "task_actions")
TASK_ACTIONS = {"collect1", "collect2", "collect3", "fill", "complete"}
PHASES = ("pre_deposit", "ghost")

class AuditError(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise AuditError(message)

def parse_positions(text, order):
    """Parse Julia GenericState axis dictionaries without executing Julia text."""
    parts = re.split(r":(xloc|yloc)\s*=>", text)
    axes = {}
    for i in range(1, len(parts), 2):
        axis = parts[i]
        require(axis not in axes, f"duplicate state axis {axis}")
        pairs = re.findall(r"\(:agent(\d+),\)\s*=>\s*(-?\d+)", parts[i+1])
        coords = {}
        for actor, val in pairs:
            actor = int(actor)
            require(actor not in coords, f"duplicate {axis} agent {actor}")
            coords[actor] = int(val)
        require(set(coords) == set(order), f"{axis} agent set differs from declared order")
        axes[axis] = coords
    require(set(axes) == {"xloc", "yloc"}, "state lacks xloc or yloc dictionary")
    positions = {k: (axes["xloc"][k], axes["yloc"][k]) for k in order}
    require(len(set(positions.values())) == len(order), "overlapping agents in state")
    return positions

def parse_header(line):
    require(line.startswith("# map="), "missing trajectory header")
    pairs = re.findall(r"(\w+)=(\[[^\]]*\]|\S+)", line[2:])
    header = {}
    for key, value in pairs:
        require(key not in header, f"duplicate header field {key}")
        header[key] = value
    required = {"map", "run", "seed", "temp", "level", "depth", "order", "zap_on_fill", "trajectory_level"}
    require(required <= header.keys(), f"missing header fields {sorted(required-header.keys())}")
    require(header["zap_on_fill"].lower() == "false", "only ghost-mode (zap_on_fill=false) logs supported")
    require(header["trajectory_level"] in {"summary", "full"}, "unsupported trajectory level")
    require(re.fullmatch(r"\[\d+(?:, *\d+)*\]", header["order"]) is not None, "malformed play order")
    order = [int(s) for s in re.findall(r"\d+", header["order"])]
    require(len(order) == len(set(order)) and all(1 <= k <= 8 for k in order), "duplicate or invalid agents in play order")
    for key in ("run", "seed", "level", "depth"):
        require(re.fullmatch(r"\d+", header[key]) is not None, f"invalid header {key}")
        header[key] = int(header[key])
    require(header["run"] >= 1, "run must be one-based")
    try:
        temperature = float(header["temp"])
    except ValueError:
        raise AuditError("invalid header temperature")
    require(temperature >= 0 and temperature < float("inf"), "invalid header temperature")
    header["order"] = order
    return header

def parse_log(path):
    path = Path(path)
    raw = path.read_bytes()
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as error:
        raise AuditError(f"{path}: invalid UTF-8") from error
    require(bool(lines), f"{path}: empty log")
    header = parse_header(lines[0])
    match = FILENAME.fullmatch(path.name)
    require(match is not None, "invalid trajectory filename")
    map_name, run_name = match.groups()
    require((header["map"][:-5] if header["map"].endswith(".pddl") else header["map"]) == map_name, "filename/header map mismatch")
    require(header["run"] == int(run_name), "filename/header run mismatch")
    order = header["order"]
    rounds = {}
    filled = {}
    states = {}
    terminal = None
    pending_state = None
    last_t = 0
    for line_no, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        if line.startswith("# map="):
            raise AuditError("duplicate trajectory header")
        if line.startswith("# t="):
            marker = STATE_MARKER.fullmatch(line)
            require(marker is not None, f"line {line_no}: malformed state marker")
            require(pending_state is None, f"line {line_no}: state marker without state dump")
            t, kind = marker.groups()
            t = int(t)
            require(terminal is None, "state marker after terminal state")
            require(t == last_t, f"line {line_no}: state marker is not current round")
            require(t == 0 or len(rounds[t]) == len(order), "state dump precedes complete round")
            require(t not in states, f"line {line_no}: duplicate state time {t}")
            if kind:
                require(terminal is None, "duplicate terminal marker")
                terminal = (t, kind)
            pending_state = t
            continue
        if line.startswith("GenericState("):
            require(pending_state is not None, f"line {line_no}: unmarked state dump")
            states[pending_state] = parse_positions(line, order)
            pending_state = None
            continue
        require(pending_state is None, f"line {line_no}: expected state dump")
        if line.startswith("[decision]"):
            require(terminal is None, "decisions after terminal marker")
            match = DECISION.fullmatch(line)
            require(match is not None, f"line {line_no}: malformed decision")
            t, idx, actor, x, y, action, action_actor, target, tag = match.groups()
            t, idx, actor, x, y, action_actor = map(int, (t, idx, actor, x, y, action_actor))
            require(actor == action_actor, f"line {line_no}: action actor mismatch")
            require(actor in order and idx == order.index(actor)+1, f"line {line_no}: wrong actor priority index")
            require(action in DELTAS or action == "wait" or action in TASK_ACTIONS, f"line {line_no}: unknown action {action}")
            require((action in TASK_ACTIONS) == (target is not None), f"line {line_no}: invalid action arguments")
            if t != last_t:
                require(t == last_t+1, f"line {line_no}: nonconsecutive round")
                if last_t:
                    require(len(rounds[last_t]) == len(order), f"round {last_t}: missing decisions")
                rounds[t] = []
                last_t = t
            require(idx == len(rounds[t])+1, f"line {line_no}: duplicate or unordered decision")
            rounds[t].append({"t": t, "idx": idx, "actor": actor, "pos": (x,y), "action": action, "target": target, "tag": tag})
            continue
        if line.startswith("[filled]"):
            require(terminal is None, "filled event after terminal state")
            match = FILLED.fullmatch(line)
            require(match is not None, f"line {line_no}: malformed filled event")
            t, actors = match.groups()
            t = int(t)
            require(t == last_t and len(rounds[t]) == len(order), "filled event precedes complete round")
            actors = [int(s) for s in actors.split(",")]
            require(len(actors) == len(set(actors)), "duplicate actors in filled event")
            for k in actors:
                require(k in order and k not in filled, "duplicate or invalid filled agent")
                require(rounds[t][order.index(k)]["action"] == "fill", "filled event without corresponding fill action")
                filled[k] = t
            continue
        if line.startswith("[zap]"):
            raise AuditError("agent removal event in ghost-mode audit")
        if line.startswith("[candidates]"):
            continue
        if line.startswith("#"):
            continue
        raise AuditError(f"line {line_no}: unrecognized line")
    require(pending_state is None, "missing final state dump")
    require(bool(rounds), "no decisions")
    require(all(len(ds) == len(order) for ds in rounds.values()), "incomplete round")
    require(0 in states, "missing initial state dump")
    if terminal:
        require(terminal[0] == last_t, "terminal marker does not match last round")
        if terminal[1] == "final":
            require(set(filled) == set(order), "final completion marker but agents unfilled")
    for t, ds in rounds.items():
        positions = {d["actor"]:d["pos"] for d in ds}
        require(len(set(positions.values())) == len(order), f"round {t}: overlapping snapshot positions")
        if t-1 in states:
            require(positions == states[t-1], f"round {t}: preceding state dump/snapshot mismatch")
    return {"path":str(path.resolve()), "sha256":hashlib.sha256(raw).hexdigest(), "header":header, "map":map_name, "rounds":rounds, "filled":filled, "states":states, "terminal":terminal}

def phase_at(actor, t, filled):
    return "ghost" if actor in filled and t > filled[actor] else "pre_deposit"

def audit_log(log, model):
    header, rounds, filled = log["header"], log["rounds"], log["filled"]
    order = header["order"]
    counts = {(k,phase): Counter() for k in order for phase in PHASES}
    events = []
    censored = []
    for t, decisions in rounds.items():
        start = {d["actor"]: d["pos"] for d in decisions}
        after = {d["actor"]:d["pos"] for d in rounds[t+1]} if t+1 in rounds else log["states"].get(t)
        current = dict(start)
        for d in decisions:
            k, action, before = d["actor"], d["action"], d["pos"]
            phase = phase_at(k,t,filled)
            c = counts[k,phase]
            c["decisions"] += 1
            if action not in DELTAS:
                c["wait_actions" if action == "wait" else "task_actions"] += 1
                if after is not None:
                    require(after[k] == before, f"{log['path']}: t={t} agent={k}: nonmovement action changes position")
                continue
            c["movement_attempts"] += 1
            dx,dy = DELTAS[action]
            target = (before[0]+dx,before[1]+dy)
            row = {"model":model,"map":log["map"],"run":header["run"],"seed":header["seed"],"t":t,"idx":d["idx"],"agent":k,"phase":phase,"action":action,"from_x":before[0],"from_y":before[1],"target_x":target[0],"target_y":target[1],"blocked_by":"","observed_x":"","observed_y":""}
            if after is None:
                c["unobserved_terminal_moves"] += 1
                row["outcome"]="unobserved_terminal"
                censored.append(row)
                continue
            c["observed_movement_attempts"] += 1
            observed = after[k]
            row["observed_x"],row["observed_y"] = observed
            blockers = [other for other,pos in current.items() if other != k and pos == target]
            require(observed in (before,target), f"{log['path']}: t={t} agent={k}: movement outcome is neither target nor origin")
            if observed == target:
                require(not blockers, f"{log['path']}: t={t} agent={k}: successful move into occupied target")
                c["successful_moves"] += 1
            else:
                outcome = "occupied_rejection" if blockers else "other_rejection"
                c["occupied_rejections" if blockers else "other_rejections"] += 1
                row["outcome"] = outcome
                row["blocked_by"] = ",".join(map(str,blockers))
                events.append(row)
            current[k]=observed
        if after is not None:
            require(current == after, f"{log['path']}: t={t}: reconstructed final positions differ")
    rows=[]
    for (k,phase),c in counts.items():
        rows.append({"model":model,"map":log["map"],"run":header["run"],"seed":header["seed"],"agent":k,"phase":phase,"deposit_round":filled.get(k,""),**{field:c[field] for field in FIELDS}})
    return rows, events, censored

def aggregate(rows, keys):
    grouped=defaultdict(Counter)
    for row in rows:
        key=tuple(row[k] for k in keys)
        grouped[key].update({field:row[field] for field in FIELDS})
    return [{**dict(zip(keys,key)),**{f:c[f] for f in FIELDS}} for key,c in sorted(grouped.items())]

def write_csv(path, rows, fields):
    with path.open("w",newline="",encoding="utf-8") as handle:
        writer=csv.DictWriter(handle,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def run(root, out, runs, model):
    root,out=Path(root),Path(out)
    require(root.is_dir(),f"log root is not a directory: {root}")
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())),f"output must be a new or empty directory: {out}")
    require(bool(model.strip()),"model label is empty")
    paths=sorted(p for p in root.rglob("trajectory_*_run*.log") if (m:=FILENAME.fullmatch(p.name)) and int(m.group(2)) in runs)
    require(bool(paths),"no selected trajectory logs found")
    logs=[]
    identities=set()
    for path in paths:
        try:
            log=parse_log(path)
        except (AuditError,OSError) as error:
            raise AuditError(f"{path}: {error}") from error
        identity=(log["map"],log["header"]["run"])
        require(identity not in identities,f"duplicate map/run identity {identity}")
        identities.add(identity)
        logs.append(log)
    signatures={tuple((str(k),str(v)) for k,v in sorted(log["header"].items()) if k not in {"map","run","seed"}) for log in logs}
    require(len(signatures)==1,"selected logs mix model/settings identities")
    agent_rows=[]; events=[]; censored=[]
    for log in logs:
        rows,blocked,unknown=audit_log(log,model)
        agent_rows.extend(rows);events.extend(blocked);censored.extend(unknown)
    run_rows=aggregate(agent_rows,["model","map","run","seed","phase"])
    map_rows=aggregate(agent_rows,["model","map","phase"])
    by_phase=aggregate(agent_rows,["phase"])
    overall=Counter()
    for row in agent_rows:
        overall.update({f:row[f] for f in FIELDS})
    summary={"model":model,"log_root":str(root.resolve()),"selected_runs":sorted(runs),"auditor_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"settings":{k:v for k,v in logs[0]["header"].items() if k not in {"map","run","seed"}},"logs":len(logs),"maps":len({log['map'] for log in logs}),"agents_with_recorded_deposit":sum(len(log['filled']) for log in logs),"agents_without_recorded_deposit":sum(len(log['header']['order'])-len(log['filled']) for log in logs),"runs_without_all_recorded_deposits":sum(len(log['filled'])!=len(log['header']['order']) for log in logs),"runs_without_terminal_state":sum(max(log['rounds']) not in log['states'] for log in logs),"counts":{f:overall[f] for f in FIELDS},"by_phase":by_phase,"interpretation":{"occupied_rejections":"Rejected movement with another agent occupying target at actual priority resolution.","other_rejections":"Observed no-effect movement with unoccupied target; cause not established from summary logs.","wait_actions":"Chosen waits, never counted as rejected movements.","unobserved_terminal_moves":"Terminal movement without subsequent snapshot/final position; excluded from rejection-rate denominator.","private_predictions":"Not recorded or inferred by this audit.","deposit_phase":"Acting agent is ghost only in rounds after its recorded deposit round."}}
    denom=overall["observed_movement_attempts"]
    summary["occupied_rejection_rate"]=overall["occupied_rejections"]/denom if denom else None
    summary["all_rejection_rate"]=(overall["occupied_rejections"]+overall["other_rejections"])/denom if denom else None
    out.mkdir(parents=True,exist_ok=True)
    write_csv(out/"agent_counts.csv",agent_rows,["model","map","run","seed","agent","phase","deposit_round",*FIELDS])
    write_csv(out/"map_run_counts.csv",run_rows,["model","map","run","seed","phase",*FIELDS])
    write_csv(out/"map_counts.csv",map_rows,["model","map","phase",*FIELDS])
    event_fields=["model","map","run","seed","t","idx","agent","phase","action","from_x","from_y","target_x","target_y","blocked_by","observed_x","observed_y","outcome"]
    write_csv(out/"blocked_events.csv",events,event_fields)
    write_csv(out/"unobserved_moves.csv",censored,event_fields)
    (out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    manifest=[{"path":log["path"],"sha256":log["sha256"],"map":log["map"],"header":log["header"],"rounds":len(log["rounds"]),"deposit_rounds":log["filled"],"terminal":log["terminal"]} for log in logs]
    (out/"inputs.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps({"model":model,"logs":len(logs),"maps":summary['maps'],"out":str(out.resolve()),"counts":summary['counts'],"occupied_rejection_rate":summary['occupied_rejection_rate']},indent=2))
    return summary

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--runs",default="1,2,3,4,5",help="one-based run numbers")
    parser.add_argument("--model",required=True)
    args=parser.parse_args(argv)
    try:
        runs={int(s) for s in args.runs.split(",")}
        require(bool(runs) and all(r>=1 for r in runs),"runs must be positive one-based integers")
        run(args.root,args.out,runs,args.model)
    except (AuditError,OSError,ValueError) as error:
        parser.exit(2,f"Audit stopped: {error}\n")
if __name__=="__main__":
    main()
