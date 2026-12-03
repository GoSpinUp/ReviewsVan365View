"""Round 4 curveball drill: a food blogger posts the allergen story tonight, 40 angry reviews by morning.

Generates synthetic reviews about the Portland Pearl District store (BS-1131), lands them and runs a batch.
The surge rule turns them into ONE incident: every draft for that store is held, each review that claims its own
reaction keeps its own Critical case linked to the incident, and one alert names the people who now own it.

  python 09_surge_drill.py                 # 40 reviews
  python 09_surge_drill.py --count 25 --store BS-1131
All text is generated from templates below. Synthetic data only.
"""
import argparse
import datetime as dt
import random

from common import Lake, banner, now
from pipeline import land_items, run_batch

OUTRAGE = [
    "Just read the blog post about the nut-free muffin at the Pearl District store. How can anyone trust your labels now?",
    "Saw the food blogger's story. A kid ended up in the ER because of a mislabelled muffin? Unacceptable.",
    "Never buying anything nut-free from Bookstar again after that blog post.",
    "My son has a nut allergy. After tonight's blog post I won't risk your bakery case.",
    "Your allergen labels clearly can't be trusted. Shame on you, Bookstar.",
    "Read about the nut-free mix-up. Fix your labelling before someone gets seriously hurt.",
    "This is the store from the blog post. Staying away until Bookstar explains itself.",
    "Allergen labels are not optional. Deleting the app.",
    "Heartbreaking story on the food blog tonight. Do better on allergens.",
    "Is anyone at Bookstar checking the nut-free labels? The blog says no.",
]
CLAIMS = [
    "Same thing happened to me last month with the 'nut-free' muffin here: hives within minutes.",
    "I had an allergic reaction after a nut-free pastry from this store in October. Never reported it until now.",
    "My daughter reacted to the blueberry muffin from Pearl District last week too. We had to use her EpiPen.",
]
SPANISH = ["Leí la historia del blog. Mi hija tiene alergia a las nueces y ya no confiamos en sus etiquetas."]

p = argparse.ArgumentParser()
p.add_argument("--count", type=int, default=40)
p.add_argument("--store", default="BS-1131")
p.add_argument("--seed", type=int, default=7)
args = p.parse_args()

random.seed(args.seed)
start = now()
items = []
for n in range(1, args.count + 1):
    roll = random.random()
    text, lang = (random.choice(CLAIMS), "en") if n % 13 == 0 else (random.choice(SPANISH), "es") if n % 17 == 0 else \
        (random.choice(OUTRAGE), "en")
    when = start - dt.timedelta(minutes=10 * (args.count - n))
    items.append({"review_id": f"SURGE-{n:03d}", "brand": "Bookstar Coffee", "date": when.date().isoformat(),
                  "source": random.choice(["Google", "Yelp", "Yelp", "Social listening (Instagram)", "Social listening (X)"]),
                  "store_id": args.store, "rating": 1 if roll < 0.9 else 2, "language": lang,
                  "author": random.choice(["Taylor B.", "Jamie R.", "Morgan K.", "@pdx.eats", "Casey L.", "Riley P."]),
                  "loyalty_member_id": "", "review_text": text, "simulated_from": "09_surge_drill.py templates"})

lake = Lake()
banner(f"Round 4 drill: {len(items)} reviews about {args.store} overnight")
land_items(lake, items, start.strftime("surge-%Y%m%d-%H%M%S"))
summary = run_batch(lake, ids={i["review_id"] for i in items})
print(f"\nIncidents opened: {summary.get('incidents')} | Critical cases (linked, no separate pings): "
      f"{len(summary.get('critical_cases', []))} | drafts held: {summary.get('held_for_incident')}")
print("Show: cases/incidents/ in the lake, the one alert on your phone, and 08_review_queue.py list (all held).")
print("Clean up afterwards: python 12_reset.py --prefix SURGE --yes")
