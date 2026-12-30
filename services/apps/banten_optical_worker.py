"""Run approved Banten optical intake, joint QA and private publication."""

import argparse

from services.lcluc.banten_optical_intake import main as intake
from services.lcluc.banten_optical_publish import main as publish


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", type=int, nargs="+", default=list(range(2020, 2026)))
    parser.add_argument("--qa-head-plan")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--raw-years", type=int, nargs="*", default=[])
    parser.add_argument("--train-weak-candidates", action="store_true")
    args = parser.parse_args()
    if not set(args.raw_years) <= set(args.years) or (args.raw_years and not args.register):
        parser.error("--raw-years requires --register and a subset of intake years")
    arguments = ["--years", *map(str, args.years)]
    intake([*arguments, *([] if args.qa_head_plan is None else ["--qa-head-plan", args.qa_head_plan])])
    publish([*arguments, *(["--register"] if args.register else []),
             *(["--raw-years", *map(str, args.raw_years)] if args.raw_years else []),
             *(["--train-weak-candidates"] if args.train_weak_candidates else [])])


if __name__ == "__main__":
    main()
