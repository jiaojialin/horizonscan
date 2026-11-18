"""Run the evaluation without the web app: python eval/run_eval.py [--replay]."""
import sys

from horizonscan.cli import main

if __name__ == "__main__":
    sys.exit(main(["eval", "--faults", *sys.argv[1:]]))
