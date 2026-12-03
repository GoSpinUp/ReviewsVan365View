"""Create new versions of the Labeler, Reply drafter and Theme analyst agents in your Foundry project.

  python 02_create_agents.py                                  # all three
  python 02_create_agents.py --only labeler                   # one
  python 02_create_agents.py --only labeler --labeler-instructions ../agents/variants/labeler-short.md --labeler-name bookstar-labeler-ci
  python 02_create_agents.py --rebuild-knowledge              # re-index the voice guides and policy

The Store insights agents (one per scope) are created by 05_publish_insights.py, because their knowledge is the
insight pack for their scope. Prints name:version for each agent; the last line is the Labeler's reference.
"""
import argparse
from pathlib import Path

from common import banner
from foundry_setup import create_core_agents, model_for

p = argparse.ArgumentParser()
p.add_argument("--only", default="", help="labeler,drafter,analyst")
p.add_argument("--labeler-instructions", default=None)
p.add_argument("--labeler-name", default=None)
p.add_argument("--rebuild-knowledge", action="store_true")
args = p.parse_args()

only = {x.strip() for x in args.only.split(",") if x.strip()} or None
banner("Creating Foundry agent versions")
for role in ("labeler", "drafter", "analyst"):
    if not only or role in only:
        print(f"  {role:8} model {model_for(role)}")
refs = create_core_agents(only=only, labeler_instructions=Path(args.labeler_instructions) if args.labeler_instructions else None,
                          labeler_name=args.labeler_name, rebuild_knowledge=args.rebuild_knowledge)
print("\nOpen Build > Agents in the Foundry portal to see them in the playground.")
for role, ref in refs.items():
    print(f"{role}: {ref}")
if "labeler" in refs:
    print(refs["labeler"])
