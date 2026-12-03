"""C2 Understand and C3 Respond: run a batch over everything new in the landing zone.

For every item: redact personal data, screen with Prompt Shields, label with the Labeler agent, apply the
allergen and illness word list. Critical items open a case and alert a named human, and are never drafted.
Everything else gets a draft from the Reply drafter agent, checked against the policy, waiting for a human.

  python 03_run_batch.py                     # all new items
  python 03_run_batch.py --ids BS-R021       # just one
  python 03_run_batch.py --reprocess         # label everything again (for example after a new agent version)
  python 03_run_batch.py --no-drafts         # label only
"""
import argparse

from common import Lake, banner
from pipeline import run_batch

p = argparse.ArgumentParser()
p.add_argument("--ids", default="", help="comma-separated review IDs")
p.add_argument("--reprocess", action="store_true")
p.add_argument("--no-drafts", action="store_true")
p.add_argument("--labeler", default=None, help="name or name:version (default LABELER_AGENT, latest)")
p.add_argument("--drafter", default=None, help="name or name:version (default DRAFTER_AGENT, latest)")
args = p.parse_args()

banner("C2 Understand + C3 Respond: batch run")
ids = {x.strip() for x in args.ids.split(",") if x.strip()} or None
summary = run_batch(Lake(), ids=ids, reprocess=args.reprocess, draft=not args.no_drafts,
                    labeler_ref=args.labeler, drafter_ref=args.drafter)
if summary.get("items"):
    print("\nNext: python 04_detect_themes.py   (then 08_review_queue.py list to see the drafts)")
