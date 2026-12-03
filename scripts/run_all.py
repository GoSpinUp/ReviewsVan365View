"""Rehearsal: run the whole Bookstar flow end to end, the way the night unfolds.

  python run_all.py                 # land (minus BS-R033), label, detect, publish, score; then BS-R033 arrives
  python run_all.py --skip-agents   # reuse the agent versions you already have

Use it before recording the backup videos. On stage, run the numbered scripts one at a time instead.
"""
import argparse
import subprocess
import sys

p = argparse.ArgumentParser()
p.add_argument("--skip-agents", action="store_true")
args = p.parse_args()

steps = [["00_check_setup.py"], ["01_land_reviews.py", "--exclude", "BS-R033", "--reset-stores"]]
if not args.skip_agents:
    steps.append(["02_create_agents.py"])
steps += [["03_run_batch.py"], ["04_detect_themes.py"], ["05_publish_insights.py"], ["06_score_batch.py"],
          ["01_land_reviews.py", "--only", "BS-R033"], ["03_run_batch.py"], ["06_score_batch.py"],
          ["05_publish_insights.py", "--dashboard-only"]]
for step in steps:
    print(f"\n$ python {' '.join(step)}", flush=True)
    code = subprocess.call([sys.executable, *step])
    if code and step[0] != "00_check_setup.py":
        sys.exit(f"Stopped: {step[0]} exited with {code}")
