"""Freeze a B/local-geometry cheap-A pilot before looking at cheap responses."""
from __future__ import annotations
from collections import Counter
import json
from pathlib import Path
from . import router as R

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/v2_cost_round4/selective_a"


def run():
    rows, inputs = [], {}
    for cohort in ("original", "external", "holdout"):
        cpath = ROOT / f"test_run/consolidation_20261125/runs/{cohort}/worker_config.json"
        config = R.load(cpath);contract = R.load(config["contract"]);requests = R.load(config["request_plan"])["requests"]
        mains = {(r["file_id"], r["page"], "p2_scheme_a" if "_p2_scheme_a_" in r["request_id"] else "orig_scheme_a"): r for r in requests if r["kind"] == "scheme_a_main"}
        for s in contract["segments"]:
            doc = R.load(s["orig_b_doc"]);inputs[s["orig_b_doc"]] = R.sha(s["orig_b_doc"])
            for which in ("orig_scheme_a", "p2_scheme_a"):
                path = Path(s[which]) / "call_summary.json";summary = R.load(path);inputs[str(path)] = R.sha(path)
                for p in summary["pages"]:
                    request = mains[(s["tag"], p["page"], which)]
                    metadata = R.metadata_only_page(p)
                    for mode in R.THRESHOLDS:
                        before = R.prefilter(doc, metadata, mode)
                        rows.append({"cohort": cohort, "page_id": s["page_map"][str(p["page"])], "channel": which, "mode": mode,
                                     "original_request_id": request["request_id"], "baseline_endpoint": request["endpoint"],
                                     "eligible_for_new_general": request["endpoint"] == "accurate" and before["eligible_for_cheap_attempt"],
                                     "local_geometry_and_B_prefilter": before,
                                     "canonical_image": p["image_ref"], "canonical_image_sha256": R.sha(p["image_ref"]),
                                     "canonical_width": p["width_px"], "canonical_height": p["height_px"]})
    summary = {}
    for which in ("orig_scheme_a", "p2_scheme_a"):
        for mode in R.THRESHOLDS:
            selected = [r for r in rows if r["channel"] == which and r["mode"] == mode and r["eligible_for_new_general"]]
            summary[which+":"+mode] = {"candidate_general_attempts": len(selected), "request_ids": [r["original_request_id"] for r in selected],
                                       "page_ids": [r["page_id"] for r in selected], "general_research_list_price_CNY": len(selected)*.01,
                                       "maximum_route_saving_if_all_accept_CNY": len(selected)*.03,
                                       "production_extra_cost_if_all_fallback_CNY": len(selected)*.01,
                                       "break_even_accept_fraction": .25}
    result = {"status": "frozen_before_cheap_response_or_reference_read", "version": R.VERSION,
              "implementation_sha256": R.sha(Path(R.__file__)), "thresholds": R.THRESHOLDS,
              "routing_reads_expensive_A_main": False, "routing_reads_cheap_responses_so_far": False, "routing_reads_reference": False,
              "selected_data": rows, "input_SHA": inputs, "summary": summary,
              "cost_formula_fen": "baseline=4*n_attempt; new=n_attempt+4*(n_attempt-n_accepted); net_saving=4*n_accepted-n_attempt; then account actual new coverage/U/reread/vertical tasks",
              "scope": "Original-channel variant preserves P2 pre-U input. P2 variant requires real downstream task replanning; old U subset and reread bundles must not be assumed unchanged."}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "protocol_before_cheap_results.json"
    if path.exists():
        raise ValueError("Protocol already frozen; do not rewrite")
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"protocol_sha256": R.sha(path), "summary": summary}, ensure_ascii=False))


if __name__ == "__main__": run()
