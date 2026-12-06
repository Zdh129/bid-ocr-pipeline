#!/usr/bin/env python3
"""Offline V1/V2.1 adapter. Never calls OCR and never opens reference text.

Run one version per process so same-named frozen modules cannot collide.
All input paths in pipeline_contract.json are relative to that JSON, unless absolute.
The contract is deliberately strict: missing supplemental reads are not empty reads.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent
PARAMS = {"language_type": "CHN_ENG", "detect_direction": "true",
          "probability": "true", "vertexes_location": "true",
          "recognize_granularity": "small", "paragraph": "false"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def install_offline_guard():
    """The runner has no live mode; fail even if a dependency attempts a request."""
    def denied(*args, **kwargs):
        raise RuntimeError("离线适配器禁止网络调用；请由独立缓存采集器生成原始响应")
    socket.create_connection = denied
    socket.socket.connect = denied
    for key in list(os.environ):
        if "BAIDU" in key.upper() and key not in {"OCR_BAIDU_ROOT"}:
            os.environ.pop(key, None)
    sys.dont_write_bytecode = True


def contract(path):
    path = Path(path).resolve()
    c = read_json(path)
    c["_path"] = str(path)
    for sg in c["segments"]:
        sg["page_map"] = {str(k): v for k, v in sg["page_map"].items()}
        for key in ("orig_scheme_a", "p2_scheme_a", "orig_b_doc", "p2_u_raw",
                    "reread_results", "vertical_results", "pdf", "render_dir"):
            if key in sg:
                p = Path(sg[key])
                sg[key] = str(p if p.is_absolute() else (path.parent / p).resolve())
        if sg.get("fusion_reread_results"):
            p = Path(sg["fusion_reread_results"])
            sg["fusion_reread_results"] = str(p if p.is_absolute() else (path.parent / p).resolve())
    return c


def prepare_modules(version, repo=None):
    selected = Path(repo).resolve() if repo else (
        WORKSPACE / "repo" if version == "V1" else WORKSPACE / "repo_fixed/V2/路线代码")
    paths = [selected, selected / "src", selected / "scripts",
             selected / "rules/baseline_c", selected / "rules/round3",
             selected / "rules/round5", selected / "rules/round5_method6",
             selected / "rules/v2", selected / "rules/v3"]
    sys.path[:0] = [str(p) for p in paths if p.is_dir()]
    # Original V1 loads vertical_margin.py through an absolute spec path.
    # Only that existing dependency's location is remapped; its source is unchanged.
    old_spec = importlib.util.spec_from_file_location
    vm = selected / "rules/baseline_c/基线C_方案E/src/baidu_ocr/postprocess/vertical_margin.py"
    def mapped_spec(name, location, *args, **kwargs):
        s = str(location)
        if s.startswith("/workspace/pdf-test/") and s.endswith("/vertical_margin.py"):
            location = vm
        return old_spec(name, location, *args, **kwargs)
    importlib.util.spec_from_file_location = mapped_spec
    if version == "V2.1":
        os.environ["REPO_ROOT"] = str(WORKSPACE / "repo_fixed")
        os.environ["V2_ROOT"] = str(WORKSPACE / "repo_fixed/V2")
        os.environ["OCR_VERTICAL_MARGIN"] = str(vm)
    return selected


def validate_segment(sg, require_supplemental=True):
    problems = []
    for key in ("orig_scheme_a", "p2_scheme_a", "orig_b_doc", "p2_u_raw", "pdf", "render_dir"):
        if key not in sg or not Path(sg[key]).exists():
            problems.append(f"{sg['tag']}: 缺 {key}: {sg.get(key)}")
    expected = set(sg["page_map"])
    for which in ("orig_scheme_a", "p2_scheme_a"):
        folder = Path(sg.get(which, "__missing__"))
        f = folder / "call_summary.json"
        if not f.is_file():
            problems.append(f"{sg['tag']}: 缺 {f}")
            continue
        pages = read_json(f)["pages"]
        actual = {str(p["page"]) for p in pages}
        if actual != expected:
            problems.append(f"{sg['tag']}/{which}: 页集合不一致 {actual ^ expected}")
        for pg in pages:
            raw = folder / "raw" / f"p{pg['page']:02d}_main_{pg['route']['api']}.json"
            if not raw.is_file():
                problems.append(f"{sg['tag']}: 缺 {raw}")
            elif read_json(raw).get("error_code"):
                problems.append(f"{sg['tag']}: 缓存为API错误 {raw}")
            if not Path(pg["image_ref"]).is_file():
                problems.append(f"{sg['tag']}: image_ref不存在 {pg['image_ref']}")
    if require_supplemental:
        if not sg.get("supplemental_complete"):
            problems.append(f"{sg['tag']}: supplemental_complete未确认；不得用空结果跳过补读")
        for key in ("reread_results", "vertical_results"):
            if key not in sg or not Path(sg[key]).is_file():
                problems.append(f"{sg['tag']}: 缺 {key}")
        if sg.get("fusion_reread_results"):
            fused = Path(sg["fusion_reread_results"])
            if not fused.is_file():
                problems.append(f"{sg['tag']}: 缺fusion_reread_results")
            elif read_json(fused).get("_source_sha256") != sha(sg["reread_results"]):
                problems.append(f"{sg['tag']}: S6兼容输入与原补读结果SHA不符")
    return problems


def make_scheme_e(sg, selected, work):
    """Same Ctx.run and variant as config_方案E.yaml; explicit cached inputs."""
    import yaml
    import f1r2 as F
    from baidu_ocr.postprocess import star_fill, star_filter, seal_fill_guard
    from baidu_ocr.postprocess.aux import load_aux
    from baidu_ocr.postprocess.pipeline import merged_cfg
    from variants_blind import base_C
    ctx = F.Ctx.__new__(F.Ctx)
    ctx.name = sg["tag"]
    ctx.doc = read_json(sg["orig_b_doc"])
    ctx.aux = load_aux(work, ctx.doc, a_dir=Path(sg["p2_scheme_a"]), u_raw_path=Path(sg["p2_u_raw"]))
    ctx.reread = read_json(sg["reread_results"])["units"]
    ctx.seal = []  # scheme E explicitly disables seal_leak.
    ctx.vert = read_json(sg["vertical_results"])["units"]
    ctx.seal_boxes = seal_fill_guard.seal_boxes(ctx.doc, sg["orig_scheme_a"] + "/call_summary.json")
    ctx.marks = star_fill.load_marks(Path(sg["p2_scheme_a"]))
    ctx.marks_f = star_filter.load_marks(Path(sg["p2_scheme_a"]))
    ctx.pp = merged_cfg(yaml.safe_load((selected / "config.yaml").read_text())["postprocess"])
    ctx.caches = []
    variant = yaml.safe_load((selected / "config_方案E.yaml").read_text())["方案E"]["variant"]
    e, counts, log = ctx.run(variant, llm=None)
    c = base_C(e)
    write_json(work / "scheme_e.json", e)
    write_json(work / "baseline_c.json", c)
    return c, {"variant": variant, "counts": counts, "log": log}


def run_stack(c, sg, selected, work, scheme_a):
    import frozen_stack3 as S
    lines = work / "lines"
    (lines / "renders300").mkdir(parents=True, exist_ok=True)
    (lines / "lines_cache").mkdir(parents=True, exist_ok=True)
    steps, log = S.run_stack(c, scheme_a, sg["pdf"], sg["tag"], lines,
                             sg["orig_b_doc"], sg["render_dir"], sg.get("fusion_reread_results", sg["reread_results"]))
    write_json(work / "round3_steps.json", steps)
    return steps["S6_竖排融合"], log


def run_v2(c, sg, selected, work):
    """Orchestration from route5.main/base/layers, calling their unmodified functions."""
    from baidu_ocr.hybrid.inputs import a_chars_for_page
    import layout_prior as LP
    import consistency_check as CC
    from layout import phys_lines
    pred, log = run_stack(c, sg, selected, work, sg["p2_scheme_a"])
    so = {pg["page"]: pg for pg in read_json(Path(sg["orig_scheme_a"]) / "call_summary.json")["pages"]}
    sp = {pg["page"]: pg for pg in read_json(Path(sg["p2_scheme_a"]) / "call_summary.json")["pages"]}
    ach = {int(p): a_chars_for_page(Path(sg["orig_scheme_a"]), so[int(p)]) for p in pred}
    pred, log["方法4"] = LP.apply_pred(pred, achars_by_page=ach)
    def at(d, s, p):
        return "\n".join("".join(k["ch"] for k in row)
                         for row in phys_lines(a_chars_for_page(Path(d), s[int(p)])))
    pred, log["方法2"] = CC.check_pred(pred, lambda p: [at(sg["p2_scheme_a"], sp, p),
                  "\n".join(x["text"] for x in c[p]["sections"]), at(sg["orig_scheme_a"], so, p)])
    import tablerow as TR
    pred, log["方法6"] = TR.apply(pred, {"name": sg["tag"], "C": str(work / "baseline_c.json"),
          "sa": sg["p2_scheme_a"], "pdf": sg["pdf"], "lines": str(work / "lines")}, {"gx": 0.4, "gy": 1.6})
    # Import only the repaired entry's pure functions: its guarded main is not run.
    entry = WORKSPACE / "repo_fixed/V2/复跑_第三版.py"
    extra = [WORKSPACE / "repo_fixed/scripts", WORKSPACE / "repo_fixed/V2/工程/output/博凯_清零/工具",
             WORKSPACE / "repo_fixed/V2/工程/output/盲测_版面约束/版面分析优化计划/试算/第5轮/综合测试_2776d4b"]
    sys.path[:0] = [str(p) for p in extra]
    spec = importlib.util.spec_from_file_location("v21_offline_entry", entry)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sg_old = {"vert": Path(sg["vertical_results"]), "doc": Path(sg["orig_b_doc"]), "sa_o": Path(sg["orig_scheme_a"])}
    # Input-boundary compatibility only: a successful OCR response can contain
    # zero words. Original noise_page([]) crashes at max(), although every BCDE
    # flag is derived from units and therefore no flag is possible for [].
    # Keep other layers and all nonempty-unit rule behavior exactly unchanged.
    original_noise_page = m.V3L.noise_page
    def empty_units_noop(pg, units, cfg):
        if units == []:
            return pg, {"删除字数": 0, "输入边界兼容": "成功OCR为空字框；BCDE无可触发标记，保留原页"}
        return original_noise_page(pg, units, cfg)
    m.V3L.noise_page = empty_units_noop
    try:
        pred, log["layers"] = m.layers(pred, sg_old, m.CFG)
    finally:
        m.V3L.noise_page = original_noise_page
    return pred, log


def plan_supplemental(c, out):
    """Emit exact crop requests. No calls and no invented empty read results."""
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr, text_segments
    from baidu_ocr.postprocess import reread as R, vertical_margin as V
    reqs = []
    out = Path(out)
    for sg in c["segments"]:
        for which in ("orig_scheme_a", "p2_scheme_a"):
            folder = Path(sg[which])
            summary_obj = read_json(folder / "call_summary.json")
            for pg in summary_obj["pages"]:
                img = load_bgr(pg["image_ref"])
                segs, txt = text_segments(img, seal_boxes=pg["route"]["seal_boxes"])
                words = read_json(folder / "raw" / f"p{pg['page']:02d}_main_{pg['route']['api']}.json").get("words_result") or []
                cov = A.coverage([s for s in segs if not s["in_seal"]], txt, words, img.shape)
                missing = [s for s in cov if not s["covered"]]
                pg["main_ok"] = True
                pg["n_words_main"] = len(words)
                pg["coverage"] = {"expected_line_boxes": len(cov), "covered_first_pass": sum(x["covered"] for x in cov),
                    "missing_first_pass": len(missing), "retry": None, "still_missing": missing,
                    "seal_region_boxes_excluded": sum(s["in_seal"] for s in segs)}
                if not missing:
                    continue
                canvas, metas, scale = A.build_composite(img, [s["bbox"] for s in missing])
                if canvas.shape[0] > 8000:
                    f = 8000 / canvas.shape[0]
                    canvas = cv2.resize(canvas, None, fx=f, fy=f)
                    for m in metas:
                        m["dst"] = [v * f for v in m["dst"]]
                    scale *= f
                rid = f"{sg['tag']}_{which}_p{pg['page']:02d}_retry"
                image = out / "crops" / (rid + ".png")
                image.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(image), canvas)
                reqs.append({"request_id": rid, "segment": sg["tag"], "page": pg["page"], "kind": "coverage_retry",
                       "scheme_a": which, "image_path": str(image.resolve()), "image_sha256": sha(image), "endpoint": "accurate",
                       "params": PARAMS, "metas": metas, "scale": scale, "missing": missing})
            summary_obj["cache_stage"] = "main_response_cached"
            summary_obj["coverage_stage"] = "selected_retry_pending" if any(p["coverage"]["still_missing"] for p in summary_obj["pages"]) else "complete_without_retry"
            write_json(folder / "call_summary.json", summary_obj)
        doc = read_json(sg["orig_b_doc"])
        units = R.select_units(Path(sg["p2_scheme_a"]), doc)
        for p in sorted({u["page"] for u in units}):
            us = [u for u in units if u["page"] == p]
            image0 = Path(sg["p2_scheme_a"]) / "renders" / f"page-{p:04d}.png"
            canvas, metas, scale = A.build_composite(cv2.imread(str(image0)), [u["box_px"] for u in us])
            rid = f"{sg['tag']}_p{p:02d}_reread"
            image = out / "crops" / (rid + ".png")
            image.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(image), canvas)
            reqs.append({"request_id": rid, "segment": sg["tag"], "page": p, "kind": "reread",
                   "image_path": str(image.resolve()), "image_sha256": sha(image), "endpoint": "accurate", "params": PARAMS,
                   "metas": metas, "scale": scale, "units": us})
        for ui, u in enumerate(V.detect(doc, Path(sg["render_dir"]))):
            p = u["page"]
            image0 = Path(sg["render_dir"]) / f"page-{p:04d}.png"
            gray = cv2.imread(str(image0), cv2.IMREAD_GRAYSCALE)
            for variant, im in V.variants(gray, u["box_px"]).items():
                im = cv2.resize(im, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                canvas = np.full((im.shape[0] + 80, im.shape[1] + 80), 255, np.uint8)
                canvas[40:40 + im.shape[0], 40:40 + im.shape[1]] = im
                rid = f"{sg['tag']}_p{p:02d}_vertical{ui}_{variant}"
                image = out / "crops" / (rid + ".png")
                image.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(image), canvas)
                reqs.append({"request_id": rid, "segment": sg["tag"], "page": p, "kind": "vertical",
                   "strip_id": f"{sg['tag']}_{ui}", "variant": variant, "unit": u,
                   "image_path": str(image.resolve()), "image_sha256": sha(image), "endpoint": "accurate",
                   "params": {**PARAMS, "detect_direction": "false"}})
    write_json(out / "supplemental_plan.json", {"schema": 1, "contract_sha256": sha(c["_path"]), "requests": reqs,
       "notes": ["按原版选择/裁剪；本脚本不发请求", "reread原版未限拼图长边，超接口上限应明确报告，不静默改变原算法"]})
    return len(reqs)


def build_cached_docs(c):
    """Use the original builder for normalized B docs; do not substitute plain OCR."""
    import shutil
    import blind20_build as BB
    for sg in c["segments"]:
        folder = Path(sg["orig_b_doc"]).parent
        raw = folder / "orig_b_raw.parse_result.json"
        parsed = read_json(raw)
        expected = {int(k) - 1 for k in sg["page_map"]}
        if {int(pg["page_num"]) for pg in parsed["pages"]} != expected:
            raise RuntimeError(f"{sg['tag']}: B parse_result页号不完整，须先按request plan合并分批响应")
        staged = folder / "orig_b_staged"
        (staged / "raw").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(raw, staged / "raw/blind20-scan.parse_result.json")
        write_json(staged / "blind20-scan.raw.json", {"source": str(raw), "source_sha256": sha(raw), "offline_assembled": True})
        final = folder / "orig_b_built"
        BB.build_scheme_b(staged, final, "standard", read_json(Path(sg["orig_scheme_a"]) / "call_summary.json"))
        shutil.copyfile(final / "blind20-scan.json", sg["orig_b_doc"])
        print(sg["tag"], "normalized B doc built", flush=True)


def ingest_supplemental(c, plan_path, responses_path):
    import cv2
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr, text_segments
    from baidu_ocr.postprocess import reread as R, vertical_margin as V
    plan = read_json(plan_path)
    responses = read_json(responses_path)
    if "responses" in responses:
        responses = responses["responses"]
    segments = {s["tag"]: s for s in c["segments"]}
    rereads, vertical = {k: [] for k in segments}, {k: {} for k in segments}
    for req in plan["requests"]:
        value = responses[req["request_id"]]
        response = read_json(value) if isinstance(value, str) else value
        if response.get("error_code"):
            raise RuntimeError(f"补读响应为错误: {req['request_id']}")
        words = response.get("words_result") or []
        sg = segments[req["segment"]]
        if req["kind"] in ("coverage_retry", "reread"):
            mapped = A.map_back(words, req["metas"], req["scale"])
            if req["kind"] == "coverage_retry":
                sa = Path(sg[req["scheme_a"]])
                write_json(sa / "raw" / f"p{req['page']:02d}_retry_mapped.json", mapped)
                summary = read_json(sa / "call_summary.json")
                pg = next(p for p in summary["pages"] if p["page"] == req["page"])
                img = load_bgr(pg["image_ref"])
                segs, txt = text_segments(img, seal_boxes=pg["route"]["seal_boxes"])
                main = read_json(sa / "raw" / f"p{req['page']:02d}_main_{pg['route']['api']}.json").get("words_result") or []
                need = [s for s in segs if not s["in_seal"]]
                before = A.coverage(need, txt, main, img.shape)
                after = A.coverage(need, txt, main + mapped, img.shape)
                pg["coverage"] = {"expected_line_boxes": len(need), "covered_first_pass": sum(x["covered"] for x in before),
                    "missing_first_pass": sum(not x["covered"] for x in before),
                    "retry": {"n_missing_before": len(req["missing"]), "retry_api": "accurate", "n_retry_words": len(mapped),
                              "n_missing_after": sum(not x["covered"] for x in after), "composite": req["image_path"]},
                    "still_missing": [x for x in after if not x["covered"]], "seal_region_boxes_excluded": sum(s["in_seal"] for s in segs)}
                write_json(sa / "call_summary.json", summary)
            else:
                for u, m in zip(req["units"], req["metas"]):
                    x0, y0, x1, y1 = m["src"]
                    mine = [w for w in mapped if x0 - 2 <= w["location"]["left"] + w["location"]["width"] / 2 <= x1 + 2
                         and y0 - 2 <= w["location"]["top"] + w["location"]["height"] / 2 <= y1 + 2]
                    mine.sort(key=lambda w: (w["location"]["top"], w["location"]["left"]))
                    prs = [(w.get("probability") or {}).get("average") for w in mine if (w.get("probability") or {}).get("average") is not None]
                    rereads[sg["tag"]].append({**u, "r_text": "".join(w["words"] for w in mine),
                              "pr": sum(prs) / len(prs) if prs else None, "n_words": len(mine)})
        else:
            words.sort(key=lambda w: (w["location"]["top"] // 30, w["location"]["left"]))
            prs = [w.get("probability", {}).get("average", 0.0) for w in words]
            group = vertical[sg["tag"]].setdefault(req["strip_id"], {**req["unit"], "reads": {}})
            group["reads"][req["variant"]] = {"text": "".join(w["words"] for w in words), "prob": round(sum(prs) / len(prs), 4) if prs else 0.0}
    for key, sg in segments.items():
        vs = list(vertical[key].values())
        for u in vs:
            u["best"] = max(({"variant": k, **v} for k, v in u["reads"].items() if v["text"].strip()), key=lambda r: r["prob"], default=None)
        write_json(sg["reread_results"], {"thresholds": {"AVG_T": R.AVG_T, "MIN_T": R.MIN_T, "SIM_T": R.SIM_T}, "units": rereads[key]})
        write_json(sg["vertical_results"], {"GAP": V.GAP, "PROB_T": V.PROB_T, "units": vs})
    # Completion is set by the caller only after checking all requested response hashes.


def run(c, version, selected, out):
    errors = [e for sg in c["segments"] for e in validate_segment(sg)]
    if errors:
        raise RuntimeError("输入不完整，未生成预测：\n" + "\n".join(errors))
    pages, logs = {}, {}
    started = time.monotonic()
    for sg in c["segments"]:
        work = Path(out).parent / (version + "_intermediate") / sg["tag"]
        work.mkdir(parents=True, exist_ok=True)
        cc, base_log = make_scheme_e(sg, selected, work)
        if version == "V1":
            pred, log = run_stack(cc, sg, selected, work, sg["orig_scheme_a"])
        else:
            pred, log = run_v2(cc, sg, selected, work)
        if set(pred) != set(sg["page_map"]):
            raise RuntimeError(f"{sg['tag']}: 预测页集合不一致")
        for p, page in pred.items():
            pid = sg["page_map"][p]
            if pid in pages:
                raise RuntimeError(f"重复 page_id: {pid}")
            pages[pid] = {**page, "text": "\n".join(s.get("text") or "" for s in page["sections"])}
        logs[sg["tag"]] = {"base": base_log, "postprocess": log}
        write_json(work / "prediction.json", pred)
        print(f"{version}: {sg['tag']} {len(pred)}页完成", flush=True)
    loaded = {}
    for module in list(sys.modules.values()):
        f = getattr(module, "__file__", None)
        if f and Path(f).suffix == ".py" and Path(f).is_file():
            try:
                Path(f).resolve().relative_to(WORKSPACE / "repo")
            except ValueError:
                try:
                    Path(f).resolve().relative_to(WORKSPACE / "repo_fixed")
                except ValueError:
                    continue
            loaded[str(Path(f).resolve())] = sha(f)
    write_json(out, {"version": version, "contract_sha256": sha(c["_path"]), "reference_read": False,
                    "network_calls": 0, "elapsed_sec": round(time.monotonic() - started, 3), "pages": pages,
                    "loaded_source_sha256": loaded, "adapter_sha256": sha(__file__),
                    "input_boundary_compatibility": ["S6专用输入排除原规则不采用的空r_text，不编造pr",
                        "V2 noise_page空units为无标记no-op，原包对此边界会异常；其他规则与阈值不变"]})
    write_json(Path(out).with_suffix(".log.json"), logs)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--contract", required=True)
    ap.add_argument("--version", choices=["V1", "V2.1"], default="V1")
    ap.add_argument("--repo", help="Override selected code root (V2.1 uses V2/路线代码)")
    ap.add_argument("--stage", choices=["validate", "build-docs", "plan-supplemental", "ingest-supplemental", "run"], default="run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan")
    ap.add_argument("--responses")
    args = ap.parse_args()
    install_offline_guard()
    c = contract(args.contract)
    selected = prepare_modules(args.version, args.repo)
    if args.stage == "validate":
        errors = [e for sg in c["segments"] for e in validate_segment(sg)]
        write_json(args.out, {"valid": not errors, "errors": errors})
        return 1 if errors else 0
    if args.stage == "build-docs":
        build_cached_docs(c)
    elif args.stage == "plan-supplemental":
        errors = [e for sg in c["segments"] for e in validate_segment(sg, False)]
        if errors:
            raise RuntimeError("\n".join(errors))
        print("supplemental requests:", plan_supplemental(c, args.out))
    elif args.stage == "ingest-supplemental":
        if not args.plan or not args.responses:
            ap.error("ingest requires --plan and --responses")
        ingest_supplemental(c, args.plan, args.responses)
    else:
        run(c, args.version, selected, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
