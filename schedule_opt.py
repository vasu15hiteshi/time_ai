#!/usr/bin/env python3

"""
Clinic Scheduling Optimizer (CP-SAT, OR-Tools)

This solver builds daily schedules for clinics using constraint programming.
It assigns appointment requests to doctors, rooms, and time slots, balancing hard rules (doctor skills, equipment limits, breaks)
with soft preferences (patient preferred doctor/times, family clustering, fairness, and utilization).

Key features:
- Discrete 15-minute slots from 08:00 to 21:00 (52 slots per day).
- Models doctors, rooms, equipment, and flexible patient requests (with time windows, preferred doctors, and more).
- Balances hard constraints (no double-booking, required skills/equipment, breaks) with soft preferences (preferred doctor/times, family members together, fairness, and workload smoothing).
- Supports dynamic re-optimization (e.g., adding emergencies and re-solving with minimal disruption).
- Outputs a CSV schedule and summary JSON metrics.

The output is a feasible (if possible) schedule maximizing overall preference satisfaction and fairness, while reporting unscheduled requests and resource utilization.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
import math
import json
import random 
from datetime import datetime, timedelta

# Import ortools lazily to allow file import even if not installed
try:
    from ortools.sat.python import cp_model
except Exception as e:
    cp_model = None  # we'll check at runtime


# Time utils 

DAY_START = 8 * 60  # minutes from 00:00 (08:00)
DAY_END = 21 * 60   # 21:00
SLOT = 15           # minutes
NUM_SLOTS = (DAY_END - DAY_START) // SLOT  # 52

def time_to_slot(t_str: str) -> int:
    """'HH:MM' -> slot index"""
    hh, mm = map(int, t_str.split(":"))
    minutes = hh * 60 + mm
    return (minutes - DAY_START) // SLOT

def slot_to_time(slot: int) -> str:
    minutes = DAY_START + slot * SLOT
    hh = minutes // 60
    mm = minutes % 60
    return f"{hh:02d}:{mm:02d}"


# Data Models

@dataclass
class Doctor:
    id: str
    specialty: str
    start: str  # "HH:MM"
    end: str    # "HH:MM"
    break_start: Optional[str] = None
    break_end: Optional[str] = None
    max_daily_minutes: Optional[int] = None
    rooms_can_use: Optional[List[str]] = None


@dataclass
class PatientRequest:
    id: str
    duration_min: int
    priority: int  # 1 (highest) .. 5 (lowest)
    specialty_needed: Optional[str] = None
    preferred_doctor_ids: Optional[List[str]] = None
    earliest: Optional[str] = None
    latest: Optional[str] = None
    family_group: Optional[str] = None  # same string => want clustering
    cluster_back_to_back: bool = False
    must_be_same_doctor_as: Optional[str] = None  # patient id
    equipment_needed: Optional[str] = None
    preferred_slots: Optional[List[str]] = None  # list of "HH:MM" strings that are acceptable starts


@dataclass
class Equipment:
    id: str
    quantity: int = 1


@dataclass
class Room:
    id: str
    equipment: List[str] = field(default_factory=list)


@dataclass
class Emergency:
    id: str
    at_time: str  # desired arrival time "HH:MM"
    duration_min: int
    specialty_needed: Optional[str] = None
    preferred_doctor_ids: Optional[List[str]] = None


@dataclass
class Instance:
    doctors: List[Doctor]
    rooms: List[Room]
    equipment: List[Equipment]
    requests: List[PatientRequest]
    reserve_percent: float = 0.10  # % slots kept free as emergency buffer
    rush_hours: List[Tuple[str, str]] = field(default_factory=lambda: [("09:00","11:00"),("14:00","16:00")])


# Generator for demo data 

def make_demo_instance(n_req: int = 60, seed: int = 7) -> Instance:
    random.seed(seed)
    doctors = [
        Doctor("D1","Cardiology","08:00","16:00","12:30","13:00",max_daily_minutes=8*60, rooms_can_use=["R1","R2"]),
        Doctor("D2","Orthopedics","10:00","21:00","15:00","15:30", rooms_can_use=["R1","R3"]),
        Doctor("D3","Pediatrics","09:00","17:00","13:00","13:30", rooms_can_use=["R2","R3"]),
        Doctor("D4","General","08:00","14:00","11:15","11:45", rooms_can_use=["R2"]),
        Doctor("D5","General","13:00","21:00","17:00","17:30", rooms_can_use=["R1","R3"]),
    ]
    rooms = [Room("R1",["ECG"]), Room("R2",[]), Room("R3",["XRay"])]
    equipment = [Equipment("ECG",1), Equipment("XRay",1)]

    specs = ["Cardiology","Orthopedics","Pediatrics","General"]
    requests: List[PatientRequest] = []
    for i in range(n_req):
        pid = f"P{i+1}"
        dur = random.choice([15,15,15,30,30,45])  # skew shorter
        prio = random.choice([1,2,2,3,3,4,5])
        need_spec = random.choice([None, None, random.choice(specs)])
        pref_doc = None
        if random.random()<0.25:
            pref_doc = [random.choice([d.id for d in doctors])]
        earliest = random.choice([None, "08:00","09:00","10:00","13:00","15:00","16:00"])
        latest   = random.choice([None, "11:00","12:00","18:00","19:00","20:00"])
        family = None
        cluster = False
        if random.random()<0.15:
            family = f"F{random.randint(1,10)}"
            cluster = random.random()<0.7
        same_doc_as = None
        if random.random()<0.1 and requests:
            same_doc_as = random.choice(requests).id
        equip_need = random.choice([None,None,None,"ECG","XRay"])
        pref_slots = None
        if random.random()<0.2:
            bases = ["09:00","10:00","14:00","15:00","16:00"]
            pref_slots = [random.choice(bases)]
        requests.append(PatientRequest(
            id=pid, duration_min=dur, priority=prio, specialty_needed=need_spec,
            preferred_doctor_ids=pref_doc, earliest=earliest, latest=latest,
            family_group=family, cluster_back_to_back=cluster,
            must_be_same_doctor_as=same_doc_as, equipment_needed=equip_need,
            preferred_slots=pref_slots
        ))

    return Instance(doctors, rooms, equipment, requests)


def generate_instance(n=60, scenario="normal"):
    patients = [f"P{i+1}" for i in range(n)]
    requests = []
    for i in range(n):
        pid = patients[i]
        # Example: customize fields as needed for your AppointmentRequest
        req = PatientRequest(
            id=pid,
            duration_min=15,  # or customize per scenario
            priority=3,
            specialty_needed=None,
            preferred_doctor_ids=None,
            earliest=None,
            latest=None,
            family_group=None,
            cluster_back_to_back=False,
            must_be_same_doctor_as=None,
            equipment_needed=None,
            preferred_slots=None
        )
        requests.append(req)

    # Use the same doctors, rooms, equipment as demo_instance for now
    doctors = [
        Doctor("D1","Cardiology","08:00","16:00","12:30","13:00",max_daily_minutes=8*60, rooms_can_use=["R1","R2"]),
        Doctor("D2","Orthopedics","10:00","21:00","15:00","15:30", rooms_can_use=["R1","R3"]),
        Doctor("D3","Pediatrics","09:00","17:00","13:00","13:30", rooms_can_use=["R2","R3"]),
        Doctor("D4","General","08:00","14:00","11:15","11:45", rooms_can_use=["R2"]),
        Doctor("D5","General","13:00","21:00","17:00","17:30", rooms_can_use=["R1","R3"]),
    ]
    rooms = [Room("R1",["ECG"]), Room("R2",[]), Room("R3",["XRay"])]
    equipment = [Equipment("ECG",1), Equipment("XRay",1)]

    return Instance(doctors=doctors, rooms=rooms, equipment=equipment, requests=requests)


# Core Optimizer 

@dataclass
class SolveConfig:
    time_limit_s: int = 20
    fairness_weight: int = 1
    # Controls how much we penalize unfairness (e.g., leaving high-priority patients unscheduled)
    pref_weight: int = 5
    # Controls how much we value matching patient preferences (doctor, time, family clustering)
    util_weight: int = 3
    # Controls how much we reward filling slots (utilization)
    lateness_weight: int = 2
    # Penalizes scheduling away from preferred/midpoint time (lateness/earliness)
    rush_smoothing_weight: int = 3
    # Penalizes too many appointments in rush-hour slots (spreads load)
    emergency_move_penalty: int = 8  # penalty for moving an existing appt during reopt
    # Rewards keeping previous appointments unchanged if re-optimizing (e.g. after emergency)
    enable_lateness: bool = True
    enable_hard_rush_cap: bool = True
    enable_edge_penalty: bool = True
    enable_family_boost: bool = True


def solve_schedule(inst: Instance,
                  emergencies: Optional[List[Emergency]]=None,
                  previous_schedule: Optional[Dict]=None,
                  cfg: SolveConfig = SolveConfig()) -> Tuple[List[Dict], Dict]:
    if cp_model is None:
        raise RuntimeError("OR-Tools not installed. `pip install ortools` and rerun.")

    model = cp_model.CpModel()

    # Derived
    doctor_idx = {d.id:i for i,d in enumerate(inst.doctors)}
    room_idx = {r.id:i for i,r in enumerate(inst.rooms)}
    equip_quota = {e.id: e.quantity for e in inst.equipment}

    # Find which slots each doctor can actually work (excluding breaks)
    def doctor_available_slots(d: Doctor) -> List[int]:
        s = time_to_slot(d.start)
        e = time_to_slot(d.end) - 1  # last starting slot (inclusive) for 15-min start? We'll handle duration via intervals
        slots = set(range(NUM_SLOTS))
        # Only keep slots that start+15min is within doctor's working window
        valid = []
        for t in range(NUM_SLOTS):
            st_min = DAY_START + t*SLOT
            if st_min < (int(d.start[:2])*60+int(d.start[3:])): 
                continue
            if st_min >= (int(d.end[:2])*60+int(d.end[3:])):
                continue
            valid.append(t)
        # Remove slots that overlap with the doctor's break
        if d.break_start and d.break_end:
            bs = int(d.break_start[:2])*60+int(d.break_start[3:])
            be = int(d.break_end[:2])*60+int(d.break_end[3:])
            # any slot whose interval intersects break is removed
            valid2 = []
            for t in valid:
                st = DAY_START + t*SLOT
                en = st + SLOT
                if not (en<=bs or st>=be):
                    # intersects, drop
                    continue
                valid2.append(t)
            valid = valid2
        return sorted(valid)

    doctor_valid_slots = {d.id:set(doctor_available_slots(d)) for d in inst.doctors}

    # Rush hour: track which slots are in a rush window
    rush_masks = []
    for (a,b) in inst.rush_hours:
        sa, sb = time_to_slot(a), time_to_slot(b)
        rush_masks.append(set(range(sa, sb)))

    # Variables
    # For each request r and doctor d and room k and start slot t, create an optional interval if compatible
    reqs = inst.requests
    intervals = {}  # (r,d,k,t) -> interval var
    x = {}          # presence bools
    start_vars = {} # r -> explicit start var (we'll link to selected interval)
    doc_usage = {d.id: [] for d in inst.doctors}
    room_usage = {r.id: [] for r in inst.rooms}
    equip_usage: Dict[str, List] = {e.id: [] for e in inst.equipment}

    # Figure out which slots a request can start in, given its time window
    def allowed_starts_for_request(r: PatientRequest) -> List[int]:
        duration_slots = math.ceil(r.duration_min / SLOT)  # Example: 30 min → 2 slots
        earliest_slot = 0 if not r.earliest else time_to_slot(r.earliest)
        latest_slot = NUM_SLOTS- duration_slots
        if r.latest:
            latest_slot = min(latest_slot, time_to_slot(r.latest) - duration_slots + 1)
        starts = []
        for t in range(earliest_slot, latest_slot+1):
            starts.append(t)
        if r.preferred_slots:
            # restrict to preferred starts intersection if provided
            prefs = set(time_to_slot(s) for s in r.preferred_slots)
            starts = [t for t in starts if t in prefs]
        return starts


    # Build variables for every possible (request, doctor, room, start time) combination
    intervals = {}
    x = {}
    start_for_req = {}
    duration_slots_per_req = {r.id: math.ceil(r.duration_min/SLOT) for r in reqs}

    for r in reqs:
        options = []
        for d in inst.doctors:
            if r.specialty_needed and r.specialty_needed != d.specialty:
                continue
            if r.preferred_doctor_ids and (d.id not in r.preferred_doctor_ids):
                continue
            dur = duration_slots_per_req[r.id]
            starts = allowed_starts_for_request(r)
            # Only allow starts if the doctor is available for the whole duration (no break in the middle)
            starts = [t for t in starts if all(t+i in doctor_valid_slots[d.id] for i in range(dur))]
            if not starts:
                continue
            for room in inst.rooms:
                if d.rooms_can_use and room.id not in d.rooms_can_use:
                    continue
                if r.equipment_needed and r.equipment_needed not in room.equipment:
                    continue
                for t in starts:
                    pres = model.NewBoolVar(f"x_{r.id}_{d.id}_{room.id}_{t}")
                    end_t = t + dur
                    # Example: 30 min appt at 09:00 → interval from slot 4 to 6 (if slot 4 is 09:00)
                    iv = model.NewOptionalIntervalVar(t, dur, end_t, pres, f"iv_{r.id}_{d.id}_{room.id}_{t}")
                    intervals[(r.id,d.id,room.id,t)] = iv
                    x[(r.id,d.id,room.id,t)] = pres
                    options.append((d.id, room.id, t))
        if not options:
            # allow unscheduled with penalty: create a dummy option
            uns = model.NewBoolVar(f"uns_{r.id}")
            x[(r.id,"NONE","NONE",-1)] = uns
        # Must pick exactly one option: scheduled somewhere, or unscheduled
        model.Add(sum(x[(r.id,did,rid,t)] for (did,rid,t) in options) + (x.get((r.id,"NONE","NONE",-1),0)) == 1)

    # Don't double-book doctors or rooms: every doctor/room can only do one thing at a time
    for d in inst.doctors:
        ivs = []
        for key, iv in intervals.items():
            rid, did, roomid, t = key[0], key[1], key[2], key[3]
            if did == d.id:
                ivs.append(iv)
        model.AddNoOverlap(ivs)

    for room in inst.rooms:
        ivs = []
        for key, iv in intervals.items():
            rid, did, roomid, t = key[0], key[1], key[2], key[3]
            if roomid == room.id:
                ivs.append(iv)
        model.AddNoOverlap(ivs)


    # Make sure we don't double-book equipment (like ECG or XRay)
    # For each slot, total number of overlapping appointments using equipment must not exceed quantity
    needs_eq = {r.id: r.equipment_needed for r in reqs}
    room_has = {room.id: set(room.equipment) for room in inst.rooms}
    for eq, qty in equip_quota.items():
        for t in range(NUM_SLOTS):
            active = []
            for (rid,did,roomid,st), iv in intervals.items():
                rdur = duration_slots_per_req[rid]
                # active if st <= t < st+rdur
                if needs_eq[rid] == eq and (eq in room_has.get(roomid,set())):
                    # presence already inside optional interval
                    # cp-sat can't easily query "active at t", so approximate with
                    # sum of presences whose window covers t
                    if st <= t < st+rdur:
                        active.append(x[(rid,did,roomid,st)])
            if active:
                model.Add(sum(active) <= qty)

    # Hard limit: keep some capacity free during rush hours for emergencies
    if cfg.enable_hard_rush_cap:
        for t in range(NUM_SLOTS):
            if any(t in mask for mask in rush_masks):
                # maximum number of doctors available at t
                max_doc_avail = 0
                for d in inst.doctors:
                    if all(t+i in doctor_valid_slots[d.id] for i in [0]):
                        max_doc_avail += 1
                cap = math.floor((1 - inst.reserve_percent) * max_doc_avail)
                active = []
                for (rid,did,roomid,st), var in x.items():
                    if did in ("NONE",): 
                        continue
                    dur = duration_slots_per_req[rid]
                    if st <= t < st + dur:
                        active.append(var)
                if active:
                    model.Add(sum(active) <= cap)

    # If a patient must see the same doctor as another (e.g. siblings), enforce it
    pid_to_req = {r.id:r for r in reqs}
    for r in reqs:
        if r.must_be_same_doctor_as:
            other = r.must_be_same_doctor_as
            # enforce chosen doctor equality via pairwise implications
            # For each pair of assignments of r and other, prevent mismatch
            for (rid1, did1, room1, t1), var1 in list(x.items()):
                if rid1 != r.id or did1 in ("NONE",):
                    continue
                for (rid2, did2, room2, t2), var2 in list(x.items()):
                    if rid2 != other or did2 in ("NONE",):
                        continue
                    if did1 != did2:
                        # both chosen => forbidden
                        model.AddBoolOr([var1.Not(), var2.Not()])

    # Family clustering: encourage (softly) family members to be scheduled back-to-back
    # (This is a preference, not a hard rule, because forcing it strictly can make the model infeasible.)
    cluster_pairs = []
    family_groups = {}
    for r in reqs:
        if r.family_group:
            family_groups.setdefault(r.family_group, []).append(r)
    # For each family group, build penalties for gaps between consecutive appointments (not hard constraints!)
    gap_penalties = []
    for gid, members in family_groups.items():
        if len(members) < 2:
            continue
        # For tractability, just pick consecutive by id order
        members_sorted = sorted(members, key=lambda m:m.id)
        for i in range(len(members_sorted)-1):
            a, b = members_sorted[i], members_sorted[i+1]
            # penalize if starts not equal to end of previous (approximation)
            # Create auxiliary Boolean "back_to_back_ab" true if a immediately precedes b (same room/doctor not required)
            back2back_vars = []
            for (rid1, did1, room1, t1), v1 in x.items():
                if rid1 != a.id or did1 == "NONE":
                    continue
                t1_end = t1 + duration_slots_per_req[a.id]
                for (rid2, did2, room2, t2), v2 in x.items():
                    if rid2 != b.id or did2 == "NONE":
                        continue
                    # allow either same doctor or any; prefer same-doctor tight clustering if requested
                    cond = model.NewBoolVar(f"b2b_{a.id}_{b.id}_{did1}_{t1}_{did2}_{t2}")
                    # cond -> (v1 and v2 and t2 == t1_end)
                    model.Add(v1 == 1).OnlyEnforceIf(cond)
                    model.Add(v2 == 1).OnlyEnforceIf(cond)
                    model.Add(t2 == t1_end).OnlyEnforceIf(cond)
                    back2back_vars.append(cond)
            if back2back_vars:
                # If any back-to-back true, reward; else penalize
                any_b2b = model.NewBoolVar(f"anyb2b_{a.id}_{b.id}")
                model.AddMaxEquality(any_b2b, back2back_vars)
                gap_penalties.append((any_b2b, a, b))

    # Rush hour smoothing / emergency reservation:
    # Limit total occupancy in rush hour to (1 - reserve_percent) capacity per doctor.
    reserve = inst.reserve_percent

    # Objective components
    terms = []

    # 1) Preference satisfaction: reward matching preferred doctor/time
    for r in reqs:
        for (rid,did,roomid,t), var in x.items():
            if rid != r.id or did in ("NONE",):
                continue
            reward = 0
            if r.preferred_doctor_ids and did in r.preferred_doctor_ids:
                reward += 3
            if r.preferred_slots and t in [time_to_slot(s) for s in r.preferred_slots]:
                reward += 2
            if reward:
                terms.append((cfg.pref_weight * reward, var))

    # Lateness penalty: penalize deviation from midpoint of allowed window
    if cfg.enable_lateness:
        for r in reqs:
            allowed = allowed_starts_for_request(r)
            if allowed:
                mid = sum(allowed)//len(allowed)
                for (rid,did,roomid,t), var in x.items():
                    if rid != r.id or did in ("NONE",):
                        continue
                    penalty = abs(t - mid)
                    if penalty > 0:
                        terms.append((-cfg.lateness_weight * penalty, var))

    # 2) Utilization: reward scheduled (vs unscheduled)
    for r in reqs:
        scheduled_vars = [var for (rid,did,roomid,t), var in x.items() if rid==r.id and did not in ("NONE",)]
        if scheduled_vars:
            y = scheduled_vars
            terms.append((cfg.util_weight, sum(y)))

    # 3) Fairness: penalize leaving high-priority patients unscheduled
    for r in reqs:
        uns = x.get((r.id,"NONE","NONE",-1))
        if uns is not None:
            base = -1  # small penalty for any unscheduled
            if r.priority <= 2:
                base += -2  # extra penalty for high-priority
            terms.append((cfg.fairness_weight * base, uns))

    # 4) Family back-to-back reward (soft preference)
    if cfg.enable_family_boost:
        for (b2b, a, b) in gap_penalties:
            weight = cfg.pref_weight * (4 if a.cluster_back_to_back or b.cluster_back_to_back else 2)
            terms.append((weight, b2b))

    # 5) Rush-hour smoothing: penalize too many appointments starting in rush windows
    for (rid,did,roomid,t), var in x.items():
        if did in ("NONE",):
            continue
        for mask in rush_masks:
            if t in mask:
                # small negative for starting in rush to spread load unless preferred
                terms.append((-cfg.rush_smoothing_weight, var))

    # Edge start penalties: avoid starting right before a doctor's break or shift end
    if cfg.enable_edge_penalty:
        for r in reqs:
            dur = duration_slots_per_req[r.id]
            for (rid,did,roomid,t), var in x.items():
                if rid != r.id or did in ("NONE",):
                    continue
                d = next(dd for dd in inst.doctors if dd.id == did)
                end_mins = DAY_START + (t + dur) * SLOT
                shift_end = int(d.end[:2])*60 + int(d.end[3:])
                if d.break_start and d.break_end:
                    bs = int(d.break_start[:2])*60+int(d.break_start[3:])
                    be = int(d.break_end[:2])*60+int(d.break_end[3:])
                    if end_mins > bs and (end_mins - bs) <= 15:
                        terms.append((-1, var))
                if (shift_end - end_mins) < 15:
                    terms.append((-1, var))

    # 6) Previous schedule stability (for re-optimization): reward if keeping previous assignments
    if previous_schedule:
        # previous_schedule: dict patient_id -> (doctor_id, room_id, start_slot)
        for r in reqs:
            prev = previous_schedule.get(r.id)
            if prev:
                pdid, proom, pt = prev
                # add bonus if we keep same assignment; otherwise neutral (no explicit penalty for change)
                keep = x.get((r.id,pdid,proom,pt))
                if keep is not None:
                    terms.append((cfg.emergency_move_penalty, keep))

    # Build the linear objective: maximize sum(weights * vars)
    lin = None
    for w, v in terms:
        if isinstance(v, int):
            continue
        if lin is None:
            lin = w * v
        else:
            lin = lin + w * v
    if lin is None:
        lin = 0
    model.Maximize(lin)

    # Solve
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cfg.time_limit_s
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)

    # Extract solution
    schedule = []
    for (rid,did,roomid,t), var in x.items():
        if did in ("NONE",):  # skip unscheduled from listing
            continue
        if solver.Value(var)==1:
            dur = duration_slots_per_req[rid]
            schedule.append({
                "patient_id": rid,
                "doctor_id": did,
                "room_id": roomid,
                "start_slot": t,
                "start_time": slot_to_time(t),
                "end_time": slot_to_time(t+dur),
                "duration_min": dur * SLOT
            })

    unscheduled = [rid for rid in [r.id for r in reqs]
                   if not any(s["patient_id"]==rid for s in schedule)]
    # Metrics
    util_doctor_minutes = {d.id:0 for d in inst.doctors}
    for s in schedule:
        util_doctor_minutes[s["doctor_id"]] += s["duration_min"]
    total_minutes = sum(util_doctor_minutes.values())
    capacity_minutes = 0
    for d in inst.doctors:
        # working minutes minus breaks
        start_m = int(d.start[:2])*60+int(d.start[3:])
        end_m   = int(d.end[:2])*60+int(d.end[3:])
        work = end_m - start_m
        if d.break_start and d.break_end:
            bs = int(d.break_start[:2])*60+int(d.break_start[3:])
            be = int(d.break_end[:2])*60+int(d.break_end[3:])
            work -= (be-bs)
        capacity_minutes += work

    metrics = {
        "status": int(status),
        "status_str": str(solver.StatusName(status)),
        "scheduled_count": len(schedule),
        "unscheduled_count": len(unscheduled),
        "doctor_utilization_pct": round(100*total_minutes/max(1,capacity_minutes),1),
    }

    return schedule, metrics


def write_schedule_csv(path: str, schedule: List[Dict]):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["patient_id","doctor_id","room_id","start_time","end_time","duration_min"])
        w.writeheader()
        for row in sorted(schedule, key=lambda r:(r["doctor_id"], r["start_time"])):
            w.writerow({k:row[k] for k in w.fieldnames})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["normal","rush","emergency","vip"], default="normal")
    ap.add_argument("--n", type=int, default=60, help="number of appointment requests")
    ap.add_argument("--out_csv", default="schedule.csv")
    ap.add_argument("--out_json", default="metrics.json")
    ap.add_argument("--time_limit", type=int, default=20)
    args = ap.parse_args()

    inst = make_demo_instance(n_req=args.n)
    cfg = SolveConfig(time_limit_s=args.time_limit)

    previous = None
    emergencies = None

    if args.scenario == "normal":
        schedule, metrics = solve_schedule(inst, emergencies, previous, cfg)

    elif args.scenario == "rush":
        # Simulate a rush hour: force many requests to prefer 10:00
        for r in inst.requests[:20]:
            r.preferred_slots = ["10:00"]
        schedule, metrics = solve_schedule(inst, None, None, cfg)

    elif args.scenario == "emergency":
        # First solve baseline, then insert emergency at 14:00 and re-solve, trying to minimize disruption
        schedule, metrics = solve_schedule(inst, None, None, cfg)
        prev = {}
        for s in schedule:
            prev[s["patient_id"]] = (s["doctor_id"], s["room_id"], time_to_slot(s["start_time"]))
        # Add emergency request (cardio, 30 min at 14:00 preferred)
        emerg = Emergency("E1","14:00",30,"Cardiology",preferred_doctor_ids=["D1"])
        # Treat it as a high-priority patient request
        inst.requests.append(PatientRequest(
            id="EMERGENCY_E1",
            duration_min=emerg.duration_min,
            priority=1,
            specialty_needed=emerg.specialty_needed,
            preferred_doctor_ids=emerg.preferred_doctor_ids,
            earliest=emerg.at_time,
            latest=emerg.at_time
        ))
        schedule, metrics = solve_schedule(inst, None, prev, cfg)

    elif args.scenario == "vip":
        # Give special treatment: Mayor's wife wants Dr. Johnson (assume D2) at 15:00
        vip = inst.requests[0]
        vip.id = "VIP_MAYOR_WIFE"
        vip.duration_min = 30
        vip.priority = 1
        vip.preferred_doctor_ids = ["D2"]
        vip.earliest = "15:00"
        vip.latest   = "15:00"
        schedule, metrics = solve_schedule(inst, None, None, cfg)

    else:
        raise ValueError("unknown scenario")

    write_schedule_csv(args.out_csv, schedule)
    with open(args.out_json,"w") as f:
        json.dump(metrics, f, indent=2)

    print(f"Wrote {args.out_csv} and {args.out_json}")
    print(json.dumps(metrics, indent=2))
    # Print a narrative summary for quick feedback
    print(f"✅ Schedule built with {metrics['scheduled_count']} appointments, {metrics['unscheduled_count']} unscheduled, utilization {metrics['doctor_utilization_pct']}%")


if __name__ == "__main__":
    main()
