"""Ask any Bookstar agent a question from the terminal (the same as typing it in the Foundry playground).

  python 11_ask.py --agent bookstar-insights-prairie-brew "How are my stores doing this autumn?"
  python 11_ask.py --agent bookstar-insights-prairie-brew "How is the Toronto King & Spadina store doing?"
  python 11_ask.py --agent bookstar-insights-hq "What should Dana worry about this week?"
  python 11_ask.py --agent bookstar-insights-hq --file ../evals/insights-questions.txt
"""
import argparse

from common import ask_agent

p = argparse.ArgumentParser()
p.add_argument("question", nargs="?")
p.add_argument("--agent", required=True, help="name or name:version")
p.add_argument("--file", help="one question per line")
args = p.parse_args()

questions = [q.strip() for q in open(args.file, encoding="utf-8") if q.strip()] if args.file else [args.question]
if not questions or questions == [None]:
    p.error("give a question or --file")
for q in questions:
    r = ask_agent(args.agent, q)
    print(f"\n>>> {q}\n{r['text']}\n[{args.agent} | {r['seconds']}s | {r['tokens']} tokens | {r['response_id']}]")
