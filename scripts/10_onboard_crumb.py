"""Round 5 curveball: Bookstar acquires Crumb and Co, 180 bakery cafés with their own review tool.

No rebuild: an adapter maps their export to the same item shape, their stores join the store master with their
own brand, and the same pipeline labels them with the same taxonomy. Their reply voice comes from their own guide.

  python 10_onboard_crumb.py            # register stores and land the export
  python 10_onboard_crumb.py --run      # ... then label, detect themes and republish insights in one go
"""
import argparse

from common import DATA_DIR, Lake, banner, load_store_master, now, read_csv, table
from pipeline import detect_themes, land_items, run_batch

p = argparse.ArgumentParser()
p.add_argument("--run", action="store_true")
args = p.parse_args()

lake = Lake()
banner("Round 5: onboarding Crumb and Co")

# 1. stores join the store master with their brand; access groups follow from it
master = list(load_store_master(lake).values())
crumb_stores = read_csv(DATA_DIR / "crumb_and_co" / "stores.csv")
known = {s["store_id"] for s in master}
added = [s for s in crumb_stores if s["store_id"] not in known]
lake.put_json("curated", "stores/store_master.json", master + added)
print(f"Store master: {len(master)} stores + {len(added)} Crumb and Co stores (sample of 180).")

# 2. adapter: their export columns -> our item shape
by_name = {s["store_name"].replace("Crumb and Co ", "").strip().lower(): s for s in crumb_stores}
rows = read_csv(DATA_DIR / "crumb_and_co" / "review_export.csv")
items, unmatched = [], []
for r in rows:
    loc = r["LocationName"].split("(")[0].strip().lower()
    store = by_name.get(loc)
    if not store:
        unmatched.append(r["ReviewRef"])
        continue
    items.append({"review_id": r["ReviewRef"], "brand": "Crumb and Co", "date": r["PostedOn"],
                  "source": f"Crumb review tool ({r['Channel']})", "store_id": store["store_id"],
                  "rating": int(r["StarRating"]) if r["StarRating"] else None, "language": r["Lang"], "author": None,
                  "loyalty_member_id": "", "review_text": r["Comment"], "simulated_from": "data/crumb_and_co/review_export.csv"})
print(table([["ReviewRef", "review_id"], ["LocationName", "store_id (via the store master)"], ["StarRating", "rating"],
             ["Comment", "review_text"], ["Channel", "source"], ["PostedOn", "date"], ["Lang", "language"]],
            ["Crumb and Co export column", "Bookstar item field"]))
land_items(lake, items, now().strftime("crumb-%Y%m%d-%H%M%S"))
print(f"\nLanded {len(items)} Crumb and Co reviews" + (f"; unmatched locations: {unmatched}" if unmatched else ""))

if args.run:
    run_batch(lake, ids={i["review_id"] for i in items})
    detect_themes(lake)
    from dashboard import build_dashboard
    from publish import publish_insights
    publish_insights(lake, only={"hq", "western-canada"})
    print(f"Dashboard: {build_dashboard(lake)}")
else:
    print("Next: python 03_run_batch.py, 04_detect_themes.py, 05_publish_insights.py --only hq,western-canada")
