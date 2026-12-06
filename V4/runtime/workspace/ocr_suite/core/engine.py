#!/usr/bin/env python3
"""Parameterized adapter calling the unmodified frozen V2 functions.

Derived from the already audited offline adapter; no reference text is opened.
Use one segment per process because frozen modules contain process-global paths.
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

SOURCE_ROOT = None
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


def prepare_modules(source_root):
    global SOURCE_ROOT
    SOURCE_ROOT = Path(source_root).resolve()
    selected = SOURCE_ROOT / "V2/路线代码"
    if not selected.is_dir():
        raise FileNotFoundError(f"source_root must contain V2/路线代码: {SOURCE_ROOT}")
    paths = [selected, selected / "src", selected / "scripts",
             selected / "rules/baseline_c", selected / "rules/round3",
             selected / "rules/round5", selected / "rules/round5_method6",
             selected / "rules/v2", selected / "rules/v3"]
    sys.path[:0] = [str(p) for p in paths if p.is_dir()]
    old_spec = importlib.util.spec_from_file_location
    vm = selected / "rules/baseline_c/基线C_方案E/src/baidu_ocr/postprocess/vertical_margin.py"
    def mapped_spec(name, location, *args, **kwargs):
        s = str(location)
        if s.startswith("/workspace/pdf-test/") and s.endswith("/vertical_margin.py"):
            location = vm
        return old_spec(name, location, *args, **kwargs)
    importlib.util.spec_from_file_location = mapped_spec
    os.environ["REPO_ROOT"] = str(SOURCE_ROOT)
    os.environ["V2_ROOT"] = str(SOURCE_ROOT / "V2")
    os.environ["OCR_VERTICAL_MARGIN"] = str(vm)
    return selected


def validate_segment(sg, require_supplemental=True, require_u=True):
    problems = []
    for key in ("orig_scheme_a", "p2_scheme_a", "orig_b_doc", "pdf", "render_dir") + (("p2_u_raw",) if require_u else ()):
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
    # Observe the original structured document at the flattening boundary.
    # Keep table cells/boxes for downstream evidence without modifying V2.
    original_pred_pages = F.pred_pages
    def observed_pred_pages(doc):
        write_json(work / "postprocess_document.json", copy.deepcopy(doc))
        return original_pred_pages(doc)
    F.pred_pages = observed_pred_pages
    try:
        e, counts, log = ctx.run(variant, llm=None)
    finally:
        F.pred_pages = original_pred_pages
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
    entry = SOURCE_ROOT / "V2/复跑_第三版.py"
    extra = [SOURCE_ROOT / "scripts", SOURCE_ROOT / "V2/工程/output/博凯_清零/工具",
             SOURCE_ROOT / "V2/工程/output/盲测_版面约束/版面分析优化计划/试算/第5轮/综合测试_2776d4b"]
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


