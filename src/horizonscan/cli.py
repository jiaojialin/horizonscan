"""Entry point the start files call. Also runs a profile, the evaluation and replay without a browser."""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser

from .config import get_config, load_env


def main(argv: list[str] | None = None) -> int:
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for noisy in ("httpx", "chromadb", "LiteLLM", "urllib3", "docling", "werkzeug"):  # werkzeug: a line per request
        logging.getLogger(noisy).setLevel(logging.WARNING)
    from .net import prefer_ipv4_if_needed

    prefer_ipv4_if_needed()  # after logging is set up, so its note shows; a broken IPv6 route costs ~1 min per connection
    parser = argparse.ArgumentParser(prog="horizonscan")
    sub = parser.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("web", help="start the web app (and the scheduler)")
    w.add_argument("--open", action="store_true", help="open the browser")
    w.add_argument("--no-scheduler", action="store_true")

    r = sub.add_parser("run", help="run one topic now (what the web app's Run now does)")
    r.add_argument("--profile", required=True)
    r.add_argument("--run-id")
    r.add_argument("--mode", default="full", choices=["full", "rag_single", "prompt_only"])
    r.add_argument("--resume-from", metavar="RUN_ID",
                   help="resume this failed run: reuse the sources it already searched, search only the rest")

    p = sub.add_parser("plan", help="make a search plan for a topic")
    p.add_argument("--profile", required=True)
    p.add_argument("--approve", action="store_true")

    sub.add_parser("check-feeds", help="check that each default feed returns a valid feed")

    e = sub.add_parser("eval", help="run the evaluation in plan section 7")
    e.add_argument("--replay", action="store_true", help="rerun the recorded evaluation (no keys, no network)")
    e.add_argument("--snapshot", action="store_true", help="only build the frozen snapshot")
    e.add_argument("--topics", help="comma-separated topic ids from eval/topics.yaml")
    e.add_argument("--configs", default="A,B,C")
    e.add_argument("--faults", action="store_true", help="also run the fault tests")
    e.add_argument("--prelabel", action="store_true",
                   help="only ask the AI judge (Gemini) to suggest labels for unlabelled claims")
    e.add_argument("--redo", action="store_true", help="with --prelabel: also redo claims the judge already did")

    args = parser.parse_args(argv)

    if args.cmd == "web":
        from .web.app import create_app

        app = create_app(start_scheduler=not args.no_scheduler)
        host, port = get_config().web["host"], int(get_config().web["port"])
        if args.open:
            threading.Timer(1.5, lambda: webbrowser.open(f"http://{host}:{port}/")).start()
        print(f"HorizonScan is running at http://{host}:{port}/ . Leave this window open; the scheduler runs here.")
        app.run(host=host, port=port, debug=False)
        return 0

    if args.cmd == "run":
        from .pipeline import run_profile
        from .runner import profile_lock

        with profile_lock(args.profile):
            run = run_profile(args.profile, mode=args.mode, run_id=args.run_id, resume_from=args.resume_from)
        print(f"{run.run_id}: {run.status} ({run.llm_calls} LLM calls)")
        return 0 if run.status != "failed" else 1

    if args.cmd == "plan":
        from .profiles import load_profile
        from .retrieval.search_plan import decide, make_plan

        plan = make_plan(load_profile(args.profile))
        print(plan.model_dump_json(indent=2))
        if args.approve:
            decide(plan.plan_id, True)
            print("approved")
        return 0

    if args.cmd == "check-feeds":
        from .ingestion.sources import check_feeds

        bad = 0
        for url, status in check_feeds().items():
            print(f"{'OK ' if status == 'ok' else 'BAD'} {url}  {'' if status == 'ok' else status}")
            bad += status != "ok"
        return 1 if bad else 0

    if args.cmd == "eval" and args.prelabel:
        from .eval_judge import prelabel_claims

        counts = prelabel_claims(redo=args.redo)
        return 0 if counts["done"] or not counts["todo"] else 1

    if args.cmd == "eval":
        from .evaluation import run_evaluation

        run_evaluation(replay=args.replay, snapshot_only=args.snapshot,
                       topics=args.topics.split(",") if args.topics else None,
                       configs=args.configs.split(","), faults=args.faults)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
