"""C1 Collect: land Bookstar reviews from the sample workbook as if nine connectors had delivered them.

The workbook's grey key_ columns (the answer key) are removed before anything lands. They are used only for scoring.

  python 01_land_reviews.py                      # all 40 Bookstar reviews
  python 01_land_reviews.py --exclude BS-R033    # before Round 2: keep the allergen review for Round 4
  python 01_land_reviews.py --only BS-R033       # Round 4 live: the allergen review arrives
  python 01_land_reviews.py --reset-stores       # reset the store master to data/stores.csv (drops Crumb and Co)
"""
import argparse
from collections import Counter

from common import DATA_DIR, Lake, banner, now, read_csv, read_workbook_rows, table
from pipeline import land_items

p = argparse.ArgumentParser()
p.add_argument("--only", default="", help="comma-separated review IDs to land")
p.add_argument("--exclude", default="", help="comma-separated review IDs to hold back")
p.add_argument("--reset-stores", action="store_true")
args = p.parse_args()

lake = Lake()
made = lake.ensure_containers()
if made:
    print(f"Created containers: {', '.join(made)}")
if args.reset_stores or not lake.exists("curated", "stores/store_master.json"):
    lake.put_json("curated", "stores/store_master.json", read_csv(DATA_DIR / "stores.csv"))
    print("Store master written to curated/stores/store_master.json (13 Bookstar stores, synthetic).")

only = {x.strip() for x in args.only.split(",") if x.strip()}
exclude = {x.strip() for x in args.exclude.split(",") if x.strip()}
items = []
for r in read_workbook_rows("Bookstar_Reviews"):
    if (only and r["review_id"] not in only) or r["review_id"] in exclude:
        continue
    items.append({
        "review_id": r["review_id"], "brand": "Bookstar Coffee", "date": str(r["date"])[:10], "source": r["source"],
        "store_id": r["store_id"] or "", "rating": r["rating"], "language": r["language"], "author": r["author"],
        "loyalty_member_id": r["loyalty_member_id"] or "", "review_text": r["review_text"],
        "simulated_from": "05_Sample_Reviews.xlsx (key_ columns removed)",
    })

banner(f"C1 Collect: landing {len(items)} reviews into {lake.where()}")
paths = land_items(lake, items, now().strftime("land-%Y%m%d-%H%M%S"))
counts = Counter(i["source"] for i in items)
print(table([[s, n] for s, n in counts.most_common()], ["source (simulated connector)", "items"]))
print(f"\nLanded {len(paths)} items, for example landing/{paths[0] if paths else '-'}")
print("Next: python 03_run_batch.py")
