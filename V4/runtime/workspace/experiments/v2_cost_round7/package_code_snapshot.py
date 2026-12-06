"""Deliver reviewable code/audit snapshots without environments or API keys."""
from __future__ import annotations
import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/ocr_cost_round7_20261130"
A = ROOT / "test_run/v2_cost_round7/acceptance"
TEXT_EXTENSIONS = {".py", ".swift", ".json", ".jsonl", ".toml", ".yaml", ".yml", ".txt", ".md", ".mjs", ".js", ".sh"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run():
    target = OUT / "第七轮_实验代码与验收快照.zip"
    if target.exists():
        raise FileExistsError(target)
    selected = {ROOT / "pyproject.toml"}
    # Collector and cache/runtime helpers are code, separate from private cached data.
    selected.update(p for p in (ROOT / "test_run").glob("*.py") if p.is_file())
    for directory in ["ocr_suite", "configs", "experiments", "repo_fixed"]:
        for p in (ROOT / directory).rglob("*"):
            if p.is_file() and p.suffix in TEXT_EXTENSIONS and not any(x.startswith(".") or x == "__pycache__" for x in p.relative_to(ROOT).parts):
                selected.add(p)
    index = json.loads((A / "final_acceptance_evidence_index_v1.json").read_text())
    selected.add(A / "final_acceptance_evidence_index_v1.json")
    for ref in index["evidence"].values():
        p = Path(ref["path"])
        assert sha(p) == ref["sha256"]
        selected.add(p)
    selected.update(p for p in A.glob("*.json") if p.is_file())
    data = json.loads((OUT / "综合对比数据.json").read_text())
    for row in data["routes"]:
        ref = row.get("quality_evidence")
        if ref:
            p = Path(ref["path"])
            assert sha(p) == ref["sha256"]
            selected.add(p)
        for ref in row.get("evidence", []):
            p = Path(ref["path"])
            assert sha(p) == ref["sha256"]
            selected.add(p)
    # Small handoff/measurement snapshots, not model weights or source-image copies.
    for rel in ["test_run/v2_cost_round7/acceptance/report_summary_v1.json",
                "test_run/v2_cost_round7/acceptance/report_summary_v2_21routes.json",
                "test_run/v2_cost_round7/layout_stamp_B_v1/plan.json",
                "test_run/v2_cost_round7/layout_stamp_B_v1/authorization.json",
                "test_run/v2_cost_round7/layout_stamp_B_v1/execution_status.json",
                "test_run/v2_cost_round7/mlx_layout_v1/full_layout_and_ROI_plan_report.json",
                "test_run/v2_cost_round7/mlx_layout_v1/full_v1/source_geometry_integrity_report.json",
                "test_run/v2_cost_round7/mlx_layout_v1/native82_materialized_v1/physical_requests_plan.json",
                "test_run/v2_cost_round7/mlx_layout_v1/native82_materialized_v1/blueprint.json",
                "test_run/v2_cost_round7/mlx_layout_v1/B_ownership_v1/protocol_before_actual_responses.json",
                "test_run/v2_cost_round7/rapid_hybrid/runtime_driver_e2e_v1/generic_runtime_complete.json",
                "test_run/v2_cost_round7/rapid_hybrid/rescue_driver_e2e_v2/fresh_rescue_driver_complete.json",
                "test_run/v2_cost_round7/rapid_hybrid/rescue_driver_e2e_v2/driver_protocol_before_preselection.json",
                "test_run/v2_cost_round7/rapid_hybrid/latest_handoff_20261130.json",
                "test_run/v2_cost_round7/mlx_glm/full_v3/summary.json",
                "test_run/v2_cost_round7/mlx_glm/final_report.json"]:
        p = ROOT / rel
        if p.is_file():
            selected.add(p)
    for p in OUT.iterdir():
        if p.is_file() and p.suffix in {".html", ".json", ".txt", ".py"} and p.name != "code_snapshot_verification.json":
            selected.add(p)
    manifest = [{"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size, "sha256": sha(p)} for p in sorted(selected)]
    before = {x["path"]: x["sha256"] for x in manifest}
    token = re.compile(rb"(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{24,}|Bearer [A-Za-z0-9_.-]{24,})")
    for p in selected:
        assert not token.search(p.read_bytes()), "Potential credential; review before delivery"
    note = """第七轮实验代码与验收快照

本归档供代码审阅、实验追溯与现有工作区复现，不是无外部依赖的全新安装包。
ocr_suite仍是未改动的正式1.2；experiments含历史实验及未获准入的失败方案。
当前通过现有回归门槛的候选是D门控+旋转碎片读序救援；具体入口如下。

既有工作区离线复现（Python3.12，需本地RapidOCR依赖、macOS Vision、既有源资料和真实请求缓存）：
    .venv/bin/python -B experiments/v2_cost_round7/rapid_hybrid/runtime_driver.py --out /绝对路径/新D目录
    .venv/bin/python -B experiments/v2_cost_round7/rapid_hybrid/rescue_driver.py --base-runtime /绝对路径/新D目录 --out /绝对路径/新救援目录
这些研究驱动器只读真实API缓存，不提交付费请求。参数与输入计划依赖原工作区；不得声称已泛化验证任意新资料。

只读接入已识别结果请用另一个167页便携包：它无需上述环境、材料目录或API密钥，提供标准库reader。
当前已有回归参考与生产代码不变；人工金标0页，全167真实准确率未知，20元/千页未达成。
此归档不包含虚拟环境、模型权重或密钥。每个文件SHA清单随包提供。
"""
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(selected):
            z.write(p, p.relative_to(ROOT).as_posix())
        z.writestr("快照说明.txt", note)
        z.writestr("snapshot_file_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    assert all(sha(ROOT / path) == value for path, value in before.items()), "Source changed while archiving"
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == len(manifest) + 2
    result = {"schema": "r7-code-audit-snapshot-archive:1.0", "created_UTC": datetime.now(timezone.utc).isoformat(),
              "archive": str(target), "archive_bytes": target.stat().st_size, "archive_sha256": sha(target),
              "source_files": len(manifest), "CRC_pass": True, "sources_unchanged_during_archive": True,
              "potential_token_pattern_hits": 0, "portable_fresh_OCR_installation": False,
              "review_snapshot_contains_rejected_experiments": True, "production_modified": False, "new_API_calls": 0}
    (OUT / "code_snapshot_verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    run()
