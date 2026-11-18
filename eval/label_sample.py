"""Label claims in a terminal (the Evaluation page does the same in the browser).

Reads eval/results/claims_to_label.csv, asks supported (y) / not supported (n) / skip (enter) for each
unlabelled claim, saves after each answer, then recomputes eval/results/summary.md.
"""
import csv
from pathlib import Path

from horizonscan.evaluation import recompute_summary

PATH = Path(__file__).parent / "results" / "claims_to_label.csv"


def main() -> None:
    rows = list(csv.DictReader(open(PATH, newline="", encoding="utf-8")))
    for row in rows:
        if row.get("label"):
            continue
        print(f"\n[{row['config']} · {row['topic']}] {row['claim']}\n--- cited chunk ---\n{row['cited_text'][:1200]}")
        answer = input("Supported by the cited chunk? [y/n/enter=skip/q=quit] ").strip().lower()
        if answer == "q":
            break
        if answer in ("y", "n"):
            row["label"] = "supported" if answer == "y" else "not_supported"
            with open(PATH, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
    print(recompute_summary())


if __name__ == "__main__":
    main()
