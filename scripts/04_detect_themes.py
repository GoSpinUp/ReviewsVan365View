"""C2 across stores and C4 Act: find patterns with statistics, then let the Theme analyst agent explain them.

Nobody tells the pipeline about oat milk or the 17th Ave team. It groups negative and mixed reviews by theme and
region, compares each region with the others, and keeps the patterns that stand out. Praise is grouped by store.

  python 04_detect_themes.py
  python 04_detect_themes.py --notify-praise     # also send the praise cards to Teams or ntfy (Round 3 frontline)
"""
import argparse

from common import Lake, banner
from pipeline import detect_themes

p = argparse.ArgumentParser()
p.add_argument("--top", type=int, default=4, help="most complaint patterns to explain")
p.add_argument("--notify-praise", action="store_true")
args = p.parse_args()

banner("C2 + C4: theme detection across stores")
detect_themes(Lake(), top=args.top, notify_praise=args.notify_praise)
print("\nNext: python 05_publish_insights.py")
