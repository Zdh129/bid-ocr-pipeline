"""One entry point for the consolidated, offline recognition workflow."""
from __future__ import annotations
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Recognize prepared receipts, export and build evidence")
    run.add_argument("--config", required=True)
    run.add_argument("--output")
    run.add_argument("--resume", action="store_true", help="Reuse only hash-verified successful recognition stages")
    validate = sub.add_parser("validate", help="Read and verify all portable handoff pages")
    validate.add_argument("--index", required=True)
    prepare = sub.add_parser("prepare-u", help="Prepare ascending U tasks, without submitting them")
    for name in ("source-root", "contract", "request-plan", "state-dir", "out"):
        prepare.add_argument("--" + name, required=True)
    query = sub.add_parser("query", help="Query an explicitly source-bound existing evidence store")
    query.add_argument("--store", required=True);query.add_argument("--tasks", required=True)
    native_plan = sub.add_parser("native-plan", help="Plan optional whole-file native routing without cloud calls")
    native_plan.add_argument("--manifest", required=True)
    native_plan.add_argument("--profile", choices=["conservative", "source_adjudicated_review"], default="conservative")
    native_plan.add_argument("--out", required=True)
    native_export = sub.add_parser("native-export", help="Export an explicit source-only native plan as a separate handoff")
    native_export.add_argument("--plan", required=True)
    native_export.add_argument("--out", required=True)
    native_export.add_argument("--poppler-renderer", help="Explicit pdftoppm executable for matching an Office source raster")
    args = parser.parse_args()
    if args.command == "run":
        from .core import engine as E
        policy=E.read_json(args.config).get('recognition_policy','v2_legacy_1_1')
        if policy=='v2_optimized_1_2':
            from .optimized.bundle import run
        elif policy=='v2_legacy_1_1':
            from .bundle import run
        else:
            raise ValueError('Unknown recognition policy: '+str(policy))
        run(args.config, args.output, args.resume)
    elif args.command == "validate":
        from .core import engine as E
        if 'physical_request_manifest' in E.read_json(args.index):
            from .optimized.exporters.corpus import iter_pages
            records=list(iter_pages(args.index))
            result={'valid':True,'pages':len(records),'source_files':len({r['source_sha256'] for r in records}),'physical_manifest_verified':True,'network_calls':0}
        else:
            from .bundle import validate
            result=validate(args.index)
        print(json.dumps(result, ensure_ascii=False))
    elif args.command == "prepare-u":
        from .core.prepare_u import prepare
        prepare(args.source_root, args.contract, args.request_plan, args.state_dir, args.out)
    elif args.command == "query":
        from .evidence.api import query_tasks, load
        tasks = load(args.tasks)
        print(json.dumps(query_tasks(args.store, tasks["tasks"] if isinstance(tasks, dict) else tasks), ensure_ascii=False, indent=2))
    elif args.command == "native-plan":
        from pathlib import Path
        from .native import plan_native_files
        from .core import engine as E
        target = Path(args.out)
        if target.exists():
            raise ValueError("Use a fresh native plan output")
        plan = plan_native_files(args.manifest, profile=args.profile)
        E.write_json(target, plan)
        print(json.dumps({key: plan[key] for key in ("profile", "native_file_ids", "native_page_ids", "manual_review_file_ids")}, ensure_ascii=False))
    elif args.command == "native-export":
        from .native import plan_native_files, export_native_handoff
        from .core import engine as E
        plan = E.read_json(args.plan)
        current = plan_native_files(plan["manifest"]["path"], profile=plan["profile"])
        if current != plan:
            raise ValueError("Native plan/source identity changed; prepare a new plan")
        expected = {r["page_id"]: {"source_sha256": r["source_file"]["sha256"], "native_pdf_sha256": r["native_pdf_sha256"]}
                    for r in plan["pages"] if r["page_id"] in plan["native_page_ids"]}
        result = export_native_handoff([plan["manifest"]["path"]], plan["native_page_ids"], args.out,
                                       expected_source_records=expected, poppler_renderer=args.poppler_renderer)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
