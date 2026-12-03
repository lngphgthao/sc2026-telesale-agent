"""python -m vectoriis.modules.knowledge.gaps: review, publish and evaluate knowledge gaps."""
import argparse
import hashlib
import json
from pathlib import Path
import re


from .capture import ABSTAIN
from .evaluation import check_regression, compare_rounds, export_scenario, ledger_report, planner_cases, read_trace
from .store import ROOT, GapStore, atomic_json, atomic_text, now


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def main(argv=None):
    from vectoriis.settings import load_env_files
    load_env_files()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="Override gap storage; also isolates generated policy/test files")
    subs = parser.add_subparsers(dest="command", required=True)
    listing = subs.add_parser("list")
    listing.add_argument("--out", type=Path)
    status = subs.add_parser("report", help="Backlog by track, reviewer provenance and verification results")
    status.add_argument("--out", type=Path)
    planner = subs.add_parser("export-planner-cases",
                              help="Planner-track gaps (a lookup was skipped) as planner regression cases")
    planner.add_argument("--out", type=Path, required=True)
    export = subs.add_parser("export-files", help="Export applied cloud supplements and regression cases")
    export.add_argument("--out", type=Path, required=True)
    review = subs.add_parser("review")
    review.add_argument("id")
    review.add_argument("--decision", choices=["approve", "reject", "open"], required=True)
    review.add_argument("--reviewer", required=True,
                        help="Your own name. Recorded as a cli review; reports keep it apart from signed-in staff reviews")
    review.add_argument("--answer-file", type=Path)
    review.add_argument("--checks-file", type=Path)
    review.add_argument("--source", default="")
    review.add_argument("--reason", default="")
    review.add_argument("--sku")
    review.add_argument("--valid-from")
    review.add_argument("--valid-to")
    apply = subs.add_parser("apply")
    apply.add_argument("id")
    export = subs.add_parser("export-scenario")
    export.add_argument("id")
    export.add_argument("--out", type=Path, required=True, help="Separate directory, never the golden test set")
    feedback = subs.add_parser("feedback")
    feedback.add_argument("id")
    feedback.add_argument("--source", choices=["outcome", "evaluator"], required=True)
    feedback.add_argument("--evidence", type=Path, required=True, help="Actual feedback/evaluation artifact")
    verify = subs.add_parser("verify")
    verify.add_argument("id")
    verify.add_argument("--before", type=Path, nargs="+", required=True,
                        help="Traces with supplements off; one execution of the gap question each (repeat runs)")
    verify.add_argument("--after", type=Path, nargs="+", required=True,
                        help="Traces with supplements on; one execution each")
    verify.add_argument("--min-runs", type=int, default=3,
                        help="Runs required on each side before a pass can mark the gap verified")
    verify.add_argument("--out", type=Path, required=True)
    compare = subs.add_parser("compare-rounds")
    compare.add_argument("--scenarios", type=Path, required=True)
    compare.add_argument("--before", type=Path, required=True)
    compare.add_argument("--after", type=Path, required=True)
    compare.add_argument("--before-manifest", type=Path, required=True)
    compare.add_argument("--after-manifest", type=Path, required=True)
    compare.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    store = GapStore(args.directory)
    try:
        if args.command == "export-files":
            if not hasattr(store, "export"):
                raise ValueError("Local SQLite mode already writes its policy and regression files")
            store.export(args.out)
            print(args.out)
        elif args.command == "report":
            value = ledger_report(store.list())
            if args.out:
                atomic_json(args.out, value)
            print(json.dumps(value, ensure_ascii=False, indent=2))
        elif args.command == "export-planner-cases":
            cases = planner_cases(store.list())
            atomic_json(args.out, cases)
            print(f"{len(cases)} cases -> {args.out}")
        elif args.command == "list":
            value = store.list()
            if args.out:
                atomic_json(args.out, value)  # Export is a view, not an import/update endpoint.
            else:
                print(json.dumps(value, ensure_ascii=False, indent=2))
        elif args.command == "review":
            store.review(args.id, args.decision, args.reviewer,
                         answer=args.answer_file.read_text(encoding="utf-8-sig") if args.answer_file else "",
                         source=args.source, checks=read(args.checks_file) if args.checks_file else {},
                         reason=args.reason, sku=args.sku, valid_from=args.valid_from, valid_to=args.valid_to,
                         reviewer_kind="cli")
            if args.decision == "approve":
                store.apply(args.id)
            print(args.id, args.decision)
        elif args.command == "apply":
            store.apply(args.id)
            print(args.id, "applied")
        elif args.command == "export-scenario":
            gap = next((g for g in store.list() if g["id"] == args.id), None)
            if not gap:
                raise ValueError("Unknown gap")
            print(export_scenario({"gap_id": gap["id"], **gap}, args.out))
        elif args.command == "feedback":
            from vectoriis.eval.trace_export import mask
            value = mask(read(args.evidence))
            store.feedback(args.id, args.source, str(args.evidence.resolve()), value)
        elif args.command == "verify":
            case = store.regression_case(args.id)

            def single_execution(path):
                rows = [r for r in read_trace(path) if r.get("scenario_id") == args.id]
                if len(rows) != 1:
                    raise ValueError(f"{path}: supply exactly one execution of the gap question per trace")
                if rows[0].get("customer_text") != case["question"]:
                    raise ValueError(f"{path}: trace input differs from the masked gap question")
                return rows[0]

            before = [single_execution(path) for path in args.before]
            after = [single_execution(path) for path in args.after]
            patterns = case["checks"]["required_patterns"]
            before_runs = [{"abstained": bool(ABSTAIN.search(row.get("agent_text", ""))),
                            "met_answer_checks": all(re.search(p, row.get("agent_text", ""), re.I) for p in patterns)}
                           for row in before]
            after_runs = [check_regression(case, [row]) for row in after]
            # Every run must agree: one lucky run is not an improvement.
            discriminating = all(run["abstained"] and not run["met_answer_checks"] for run in before_runs)
            verdict = {
                "gap_id": args.id, "passed": discriminating and all(run["passed"] for run in after_runs),
                "runs_before": len(before), "runs_after": len(after),
                "before_abstained": all(run["abstained"] for run in before_runs),
                "before_already_met_answer_checks": any(run["met_answer_checks"] for run in before_runs),
                "discriminating": discriminating,
                "after_pass_count": sum(run["passed"] for run in after_runs),
                "failures": sorted({failure for run in after_runs for failure in run["failures"]}),
                "before_runs": before_runs,
                "before_trace_sha256": [hashlib.sha256(path.read_bytes()).hexdigest() for path in args.before],
                "after_trace_sha256": [hashlib.sha256(path.read_bytes()).hexdigest() for path in args.after],
                "grading": after_runs[0]["grading"] if after_runs else None,
            }
            if min(len(before), len(after)) < args.min_runs:
                verdict["passed"] = False
                verdict["qualification"] = (f"Fewer than {args.min_runs} runs per side: "
                                            "not evidence of a stable improvement")
            atomic_json(args.out, verdict)
            store.feedback(args.id, "evaluator", str(args.out.resolve()), verdict)
            if verdict["passed"]:
                with store.transaction() as c:
                    row = c.execute("SELECT status FROM gaps WHERE id=?", (args.id,)).fetchone()
                    if row["status"] not in {"applied", "verified"}:
                        raise ValueError("Only applied knowledge can be verified")
                    c.execute("UPDATE gaps SET status='verified',updated_at=? WHERE id=?", (now(), args.id))
                    store.audit(c, args.id, "regression", "verified", row["status"], verdict)
            print(json.dumps(verdict, ensure_ascii=False, indent=2))
            return 0 if verdict["passed"] else 1
        elif args.command == "compare-rounds":
            report = compare_rounds(args.scenarios, args.before, args.after,
                                    read(args.before_manifest), read(args.after_manifest))
            report["feedback_sources"] = [{"gap_id": g["id"], "feedback": g["feedback"]} for g in store.list()]
            atomic_json(args.out, report)
            def metrics(value):
                return (value["repeat_question_rate"]["value"], value["task_success_rate"]["value"],
                        value["hallucination_rate"]["price_promo_only"]["value"])
            lines = ["# Knowledge Gap Loop: vòng 0 / vòng 1", "",
                     "| Vòng | RQR | TSR | HR giá/KM |", "|---|---:|---:|---:|"]
            for label in ("before", "after"):
                lines.append("| " + label + " | " + " | ".join(map(str, metrics(report[label]))) + " |")
            lines.extend(["", f"Ca thay đổi: {len(report['changed_cases'])}; đạt → trượt: {len(report['regressions'])}.",
                          "Regression mới được chấm riêng. Xem JSON để kiểm tra từng ca và nguồn feedback.", report["qualification"]])
            atomic_text(args.out.with_suffix(".md"), "\n".join(lines))
        return 0
    except (ValueError, OSError, StopIteration) as error:
        parser.exit(2, f"Knowledge gap operation failed: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
