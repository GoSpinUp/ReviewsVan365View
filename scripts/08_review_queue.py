"""The human in the loop. A person approves every public reply, and accepts every action.

  python 08_review_queue.py list                         # drafts waiting, grouped by first approver
  python 08_review_queue.py show BS-R021                 # one draft with the review, labels and checks
  python 08_review_queue.py approve BS-R021 --by "Chloé Tremblay"
  python 08_review_queue.py approve BS-R021 --by "Chloé Tremblay" --text "edited reply text..."
  python 08_review_queue.py reject BS-R038 --by "Elena Petrova" --reason "Security review first"
  python 08_review_queue.py post                         # 'posts' approved replies (simulated: moves them to replies/posted)
  python 08_review_queue.py actions                      # proposed actions from insight cards
  python 08_review_queue.py accept ACT-001 --by "Regional director, Western Canada"

In production this is a Teams approval card and a Dataverse app; posting goes through each platform's reply API.
Nothing here posts anywhere public.
"""
import argparse
import textwrap

from common import Lake, banner, now_iso, table
from safety import check_reply

p = argparse.ArgumentParser()
p.add_argument("command", choices=["list", "show", "approve", "reject", "post", "actions", "accept"])
p.add_argument("id", nargs="?")
p.add_argument("--by", default=None, help="the named person doing it")
p.add_argument("--text", default=None, help="edited reply text (approve)")
p.add_argument("--reason", default="")
args = p.parse_args()
lake = Lake()


def load(rid):
    for folder in ("pending", "approved"):
        if lake.exists("replies", f"{folder}/{rid}.json"):
            return folder, lake.get_json("replies", f"{folder}/{rid}.json")
    raise SystemExit(f"No draft for {rid}.")


if args.command == "list":
    drafts = lake.read_all("replies", "pending/")
    banner(f"Reply queue: {len(drafts)} drafts")
    rows = [[d["review_id"], d.get("store_name") or d.get("source"), d["severity"], d["review_language"], d["status"],
             " > ".join(d["approvers"]) or "-", ", ".join(d["policy_problems"])] for d in sorted(drafts, key=lambda d: d["review_id"])]
    print(table(rows, ["review", "store", "severity", "lang", "status", "approval chain", "policy problems"]))
    print(f"\nApproved, not yet posted: {len(lake.list('replies', 'approved/'))} | posted: {len(lake.list('replies', 'posted/'))}")

elif args.command == "show":
    _, d = load(args.id)
    banner(f"{d['review_id']} | {d.get('store_name') or d.get('source')} | {d['severity']} | {d['status']}")
    print("Review (personal data removed):\n" + textwrap.indent(textwrap.fill(d["review_text"], 100), "  "))
    print("\nDraft:\n" + textwrap.indent(d["draft"] or "(none)", "  "))
    print(f"\nApproval chain: {' > '.join(d['approvers']) or '-'}")
    for n in d.get("approver_notes", []):
        print(f"Note: {n}")
    print(f"Policy check: {', '.join(d['policy_problems']) or 'clean'}")

elif args.command in ("approve", "reject"):
    if not args.by:
        raise SystemExit("Say who you are: --by \"Name\". Every decision is recorded with a name.")
    folder, d = load(args.id)
    if args.command == "approve":
        if folder == "approved":
            raise SystemExit(f"{args.id} is already approved by {d.get('approved_by')}.")
        if d["status"] in ("held_incident", "held_by_drafter"):
            raise SystemExit(f"{args.id} is {d['status']}; it can't be approved from the queue.")
        if args.text:
            d["draft"], d["edited_by_human"] = args.text, True
        problems = check_reply(d["draft"])
        if problems:
            raise SystemExit(f"Still blocked by the policy check: {', '.join(problems)}. Edit with --text.")
        d.update(status="approved", approved_by=args.by, approved_at=now_iso())
    else:
        d.update(status="rejected", rejected_by=args.by, rejected_at=now_iso(), reason=args.reason)
    d["history"].append({"at": now_iso(), "status": d["status"], "by": args.by, "reason": args.reason})
    lake.put_json("replies", f"{'approved' if args.command == 'approve' else 'rejected'}/{args.id}.json", d)
    lake.delete("replies", f"{folder}/{args.id}.json")
    lake.audit(f"reply_{args.command}d", review_id=args.id, by=args.by, reason=args.reason, edited=bool(args.text))
    print(f"{args.id} {d['status']} by {args.by}.")

elif args.command == "post":
    approved = lake.list("replies", "approved/")
    for path in approved:
        d = lake.get_json("replies", path)
        d.update(status="posted (simulated)", posted_at=now_iso())
        d["history"].append({"at": now_iso(), "status": d["status"], "by": "posting job"})
        lake.put_json("replies", path.replace("approved/", "posted/"), d)
        lake.delete("replies", path)
        lake.audit("reply_posted_simulated", review_id=d["review_id"], approved_by=d.get("approved_by"))
        print(f"Posted (simulated) {d['review_id']} to {d['source']}, approved by {d.get('approved_by')}")
    print(f"{len(approved)} replies posted. Nothing was sent to any real platform.")

elif args.command == "actions":
    acts = lake.read_all("insights", "actions/")
    banner(f"{len(acts)} actions from insight cards")
    print(table([[a["action_id"], a["insight_id"], a["title"][:40], a["owner"], a["due_date"], a["status"]] for a in acts],
                ["action", "insight", "title", "owner", "due", "status"]))

elif args.command == "accept":
    if not args.by:
        raise SystemExit("Say who accepts it: --by \"Name or role\".")
    path = f"actions/{args.id}.json"
    if not lake.exists("insights", path):
        raise SystemExit(f"No action {args.id}.")
    a = lake.get_json("insights", path)
    a.update(status="accepted", accepted_by=args.by, accepted_at=now_iso())
    lake.put_json("insights", path, a)
    lake.audit("action_accepted", action_id=args.id, by=args.by, owner=a["owner"], due=a["due_date"])
    print(f"{args.id} accepted by {args.by}: {a['action']} | owner {a['owner']} | due {a['due_date']} | measure: {a['measure']}")
