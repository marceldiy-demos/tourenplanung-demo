#!/usr/bin/env python3
# solver-agent/validate.py – Standalone-Validierung einer Lösung gegen ein Problem.
# Dünner CLI-Wrapper um common/validate.py (die eigentlichen Prüfungen 1–4).
#
#   python solver-agent/validate.py --matrix fixtures/mini_matrix.json --solution output/tours.json --mode full
import argparse
import json
import sys

from common import model, validate as validate_mod


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validiert eine Lösung (Prüfungen 1–4)")
    ap.add_argument("--matrix", default="fixtures/mini_matrix.json")
    ap.add_argument("--solution", required=True)
    ap.add_argument("--mode", choices=["base", "full"], default="full",
                    help="ohne Wirkung: Split & Sync sind seit dem Runden-Umbau abgeschaltet")
    args = ap.parse_args(argv)

    with open(args.matrix, "r", encoding="utf-8") as fh:
        m = json.load(fh)
    with open(args.solution, "r", encoding="utf-8") as fh:
        solution = json.load(fh)

    # Split/Sync abgeschaltet – muss zum Solverlauf passen (vrp_solver.build_problem),
    # sonst validiert man gegen ein anderes Modell, als gerechnet wurde.
    problem = model.load_from_matrix(m, enable_split=False, enable_sync=False)
    res = validate_mod.validate_solution(problem, solution)
    print(res.summary())
    return 0 if res.ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
