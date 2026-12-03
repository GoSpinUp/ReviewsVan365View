"""C4 Act and C5 Measure: publish a knowledge pack per scope, refresh the Store insights agents, build the dashboard.

Each scope in config/scopes.json gets its own agent whose file search knowledge holds only that scope's stores,
so the Prairie Brew franchisee's agent cannot answer about Toronto: the data is simply not there.

  python 05_publish_insights.py                 # packs, agents and dashboard
  python 05_publish_insights.py --only hq       # one scope
  python 05_publish_insights.py --dashboard-only
"""
import argparse
import webbrowser

from common import Lake, banner
from dashboard import build_dashboard
from publish import publish_insights

p = argparse.ArgumentParser()
p.add_argument("--only", default="", help="comma-separated scope IDs")
p.add_argument("--dashboard-only", action="store_true")
p.add_argument("--open", action="store_true", help="open the dashboard in a browser")
args = p.parse_args()

lake = Lake()
if not args.dashboard_only:
    banner("C4: knowledge packs and Store insights agents, one per scope")
    publish_insights(lake, only={x for x in args.only.split(",") if x} or None)
    print("\nTry them in the Foundry playground (Build > Agents), or: python 11_ask.py --agent bookstar-insights-prairie-brew "
          "\"How are my stores doing?\"")
banner("C5: dashboard")
path = build_dashboard(lake)
print(f"Dashboard: {path} (also reports/dashboard.html in the lake)")
if args.open:
    webbrowser.open(f"file://{path}")
