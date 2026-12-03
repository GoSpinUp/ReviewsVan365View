"""Reset the demo lake for a fresh run (deletes the demo's own blobs; agents are kept).

  python 12_reset.py --yes                    # empty every bookstar-* container
  python 12_reset.py --prefix SURGE --yes     # remove only the surge drill items, cases, drafts and incidents
  python 12_reset.py --prefix CRB --yes       # remove only Crumb and Co items (then 01_land_reviews.py --reset-stores)
Without --yes it lists what it would delete.
"""
import argparse

from common import CONTAINER_KEYS, Lake

p = argparse.ArgumentParser()
p.add_argument("--yes", action="store_true")
p.add_argument("--prefix", default="", help="only blobs whose file name contains this text (for example SURGE)")
p.add_argument("--keep-audit", action="store_true", help="never delete the audit trail")
args = p.parse_args()

lake = Lake()
doomed = []
for key in CONTAINER_KEYS:
    if key == "audit" and (args.keep_audit or args.prefix):
        continue
    for path in lake.list(key):
        name = path.split("/")[-1]
        if args.prefix and args.prefix not in name and not (args.prefix == "SURGE" and name.startswith("INC-")):
            continue
        doomed.append((key, path))
print(f"{len(doomed)} blobs in {lake.where()}" + (f" matching '{args.prefix}'" if args.prefix else ""))
if not args.yes:
    for k, path in doomed[:30]:
        print(f"  would delete {lake.name(k)}/{path}")
    print("Add --yes to delete them.")
else:
    for k, path in doomed:
        lake.delete(k, path)
    print("Deleted. Agents in Foundry are unchanged.")
