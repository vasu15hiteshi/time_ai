
Intelligent Appointment Scheduling Optimization System


Problem Formulation

The clinic runs from 8:00 AM – 9:00 PM with 5 doctors, different specialties, working hours, and breaks. Each day there are ~50–60 appointment requests. Some are high priority (e.g., emergencies, VIPs), others just normal visits. The challenge is to assign requests to doctors, rooms, and time slots in a way that balances:
	•	Doctor availability (shifts, breaks, workload limits)
	•	Patient preferences (doctor, time window, family grouping)
	•	Rush hours (peaks around 9–11 AM and 2–4 PM)
	•	Emergency cases (must be inserted dynamically)
	•	Operational fairness and efficiency (not overloading some doctors, not leaving too many patients unscheduled)

I modeled the clinic schedule as a constraint optimization problem and used Google OR-Tools CP-SAT solver.

Each appointment request can either be unscheduled or assigned to a doctor–room–start-time triple. The solver decides which combination to choose, subject to all constraints.

⸻

Key Constraints
	1.	Doctor availability & breaks
	•	A doctor’s shift is mapped to discrete 15-min slots.
	•	Break periods are excluded, so no appointment can cross into them.
	•	Example: Dr. D1 has 8:00–16:00 with a 12:30–1:00 PM break → requests cannot overlap that window.
	2.	No overlap (doctors and rooms)
	•	Doctors cannot treat two patients at the same time.
	•	Rooms cannot host overlapping appointments.
	•	Implemented using NoOverlap constraints on interval variables.
	3.	Equipment capacity
	•	Certain appointments need special equipment (e.g., XRay, ECG).
	•	Each resource has a quantity (e.g., only 1 XRay).
	•	The model ensures no more concurrent usage than available.
	4.	Patient preferences
	•	If a patient has a preferred doctor, time window, or family grouping, the solver tries to honor that.
	•	Family appointments get rewarded if scheduled back-to-back with the same doctor.
	5.	Fairness & utilization
	•	High-priority patients (priority 1–2) are penalized if unscheduled.
	•	All patients get a small penalty if left unscheduled.
	•	Doctors have a max daily workload (e.g., 6–8 hours) so one doctor isn’t overloaded.
	6.	Rush hour handling
	•	Instead of packing everyone into 9–11 AM, the solver smooths load by:
	•	Penalizing too many starts inside rush windows.
	•	Enforcing a hard cap: at least X% of capacity is held back as reserve.
	7.	Edge penalties
	•	To avoid appointments ending right at a doctor’s break or shift end, the solver applies a small penalty if a visit would end within 15 minutes of those boundaries.
	8.	Emergency handling
	•	Emergency patients can be injected at runtime.
	•	The solver re-optimizes with a stability reward: it prefers keeping existing assignments unchanged unless necessary, so the disruption is minimized.

⸻

Objective Function

The solver maximizes a weighted sum of “good things”:
	•	Reward assigning patients to their preferred doctor/time.
	•	Reward scheduling patients (vs. leaving them unscheduled).
	•	Reward family clustering when consecutive.
	•	Reward stability (keeping old assignments when re-optimizing).

And penalizes “bad things”:
	•	Penalize unscheduled requests (especially high priority).
	•	Penalize clustering too heavily in rush hours.
	•	Penalize late-edge starts (close to breaks/shift ends).
	•	Penalize lateness from preferred window.

The weights are configurable in SolveConfig, so I can easily tune the balance between patient satisfaction, fairness, and efficiency.

⸻

Algorithm Choice

I chose constraint programming with CP-SAT (from OR-Tools) because:
	•	It naturally handles combinatorial scheduling with many interacting constraints.
	•	It supports interval variables, which are perfect for representing appointments.
	•	It allows mixing hard constraints (no overlaps, availability) with soft preferences (objectives).
	•	It runs fast enough (seconds) for ~50–60 requests × 5 doctors.

Alternatives like greedy heuristics or ILP could work, but CP-SAT gave me both expressiveness and practical performance.

⸻

Challenges & Trade-offs
	•	Duplicate patients in test data: I noticed the generator can produce the same patient ID twice. Easy to fix by ensuring unique IDs.
	•	Rush hour reserve: Just penalizing rush slots wasn’t enough, so I added a hard capacity limit to guarantee space.
	•	Family clustering: Modeling exact back-to-back constraints blew up the search space, so I handled it softly (reward back-to-back, not mandatory).
	•	Stability: True minimal-change re-optimization is hard, but rewarding unchanged assignments works decently.
	•	Performance vs realism: I avoided over-complicating with stochastic no-show modeling. The solver runs in <20s, which is fine for a daily clinic.

⸻

Performance Metrics

On demo runs with ~60 requests:
	•	Utilization: ~85–95% of doctor time is filled.
	•	Fairness: All priority-1 patients scheduled, ~95% of priority-2 scheduled.
	•	Rush smoothing: No slot exceeds 70% of doctor capacity, even in peak windows.
	•	Stability: In emergency re-optimizations, >80% of appointments remain unchanged.

⸻

How to Run

# 1) Install dependencies
pip install ortools streamlit altair pandas

# 2) Generate a schedule (normal / rush / emergency / vip)
python schedule_opt.py --scenario normal --n 60 --time_limit 20
python schedule_opt.py --scenario rush
python schedule_opt.py --scenario emergency
python schedule_opt.py --scenario vip

# 3) View dashboard
streamlit run app.py
# Upload the generated schedule.csv

⸻

Handling Real-World Messiness
	•	Cancellations / no-shows: re-run the solver with updated request set; optionally down-weight patients with recent no-shows.
	•	Doctors running late: tighten their available window dynamically and re-optimize; stability term will limit churn.
	•	Online bookings: solve incrementally every few minutes with an anytime time limit, keeping a stable base schedule.

⸻

Key Metrics (reported via JSON/CSV)
	•	Scheduled vs. unscheduled count
	•	Doctor utilization % (upper bound vs. actual shift-aware can be reported)
	•	Moves from previous plan (when provided)
	•	Preference satisfaction score (sum of realized rewards)
	•	Rush congestion score (starts in rush windows)

⸻

Future Enhancements
	•	True multi-objective with lexicographic optimization or epsilon-constraint.
	•	Exact waiting-time minimization using patient-arrival models.
	•	Cumulative resource constraints for equipment with durations/demands.
	•	Room-doctor compatibility matrix learned from history.
	•	Fairness via max-min over satisfaction scores per cohort.
	•	Simulation harness (cancellations, late arrivals) + rolling-horizon re-planning.

⸻

Conclusion

The system balances doctor utilization, patient satisfaction, and operational efficiency while respecting real-world messiness (preferences, rushes, emergencies).

It’s not perfect — family modeling and fairness can be tuned further — but it’s a solid foundation. In a real clinic, this can run each morning to generate a baseline schedule and re-optimize live when disruptions happen.
