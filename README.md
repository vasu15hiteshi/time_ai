Clinic Scheduler – Getting Started

# What’s in the Box
- `schedule_opt.py` – This is the CP-SAT optimizer using OR-Tools, which does the heavy lifting for scheduling.
- `app.py` – A friendly Streamlit dashboard that lets you visualize your schedule with a Gantt-like chart.
- `TECH_WRITEUP.md` – A concise 2–3 page technical write-up explaining how everything works.

# How to Get Set Up
First, you’ll need to install the necessary packages. Just run this command in your terminal:

```bash
pip install ortools streamlit altair pandas
```

# Try Out These Scenarios
Want to see the scheduler in action? Here are some example commands to try different scenarios:

```bash
# For a typical day with 60 appointments and a 20-second time limit
python schedule_opt.py --scenario normal --n 60 --time_limit 20

# Rush hour scenario where 20 patients prefer 10:00 AM
python schedule_opt.py --scenario rush

# Emergency disruption at 2 PM in Cardiology, prefers Doctor 1
python schedule_opt.py --scenario emergency

# VIP case: the mayor’s wife wants Doctor 2 at 3 PM
python schedule_opt.py --scenario vip
```

Each time you run one of these, it will generate a `schedule.csv` file with the schedule and a `metrics.json` file with performance details.

# Visualize Your Schedule
To get a better look at your schedule and how resources are being used, launch the dashboard with this command:

```bash
streamlit run app.py
```

Then, upload the `schedule.csv` file you just created and explore the utilization stats and timeline.

---

Once you’ve followed these steps, you’ll have a clear, visual schedule and useful metrics to help you understand how the clinic’s appointments are organized. Enjoy exploring!
