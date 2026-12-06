"""Second-batch development exploration after cheap confidence calibration.

This is not the original preregistered blind experiment. Thresholds were fixed
after observing cheap score distributions, before reading this candidate's
predictions or any reference text. Original router/protocol stay unchanged.
"""
from __future__ import annotations
import copy
from difflib import SequenceMatcher
import math
import re
from . import router as ORIGINAL

VERSION = "B_simple_general_development_relaxed_v2"
PRESETS = {
    "relaxed_99_97_85": {"text_similarity": .99, "mean_word_average": .97, "minimum_word_average": .85},
    "relaxed_98_95_80": {"text_similarity": .98, "mean_word_average": .95, "minimum_word_average": .80},
}
TOKEN_PATTERNS = {
    "date": r"(?:19|20)\d{2}(?:年\d{1,2}月(?:\d{1,2}日)?|[-/.]\d{1,2}[-/.]\d{1,2})",
    "number": r"[+−-]?\d[\d,]*(?:\.\d+)?(?:[%‰])?",
    "currency": r"(?:人民币|¥)[+−-]?\d[\d,]*(?:\.\d+)?(?:万元|元|圆)?|[+−-]?\d[\d,]*(?:\.\d+)?(?:万元|元|圆|角|分)",
    "chinese_amount": r"[零〇一二三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟两]+(?:元|圆|角|分|整)",
    "model_or_identifier": r"(?<![A-Za-z0-9])[A-Za-z]+(?:[-/._][A-Za-z0-9]+)*[-/._]?\d[A-Za-z0-9./_+−-]*",
}


def protected_tokens(text):
    value = ORIGINAL.norm(text)
    return {kind: re.findall(pattern, value) for kind, pattern in TOKEN_PATTERNS.items()}


def decide(prefilter_report, cheap, page, coverage_missing_count, mode="relaxed_99_97_85"):
    if mode not in PRESETS:
        raise ValueError("Unknown frozen second-batch preset")
    thresholds = PRESETS[mode]
    reasons = list(prefilter_report["rejection_reasons"])
    if cheap.get("error_code"): reasons.append("cheap_API_error")
    words = cheap.get("words_result") or []
    if len(words) < 3: reasons.append("fewer_than_three_cheap_words")
    probabilities, char_minima = [], []
    for word in words:
        l = word.get("location") or {}
        if not all(isinstance(l.get(k), (int, float)) and math.isfinite(l[k]) for k in ("left", "top", "width", "height")) or l.get("width", 0) <= 0 or l.get("height", 0) <= 0:
            reasons.append("cheap_word_location_missing_or_invalid")
        elif l["left"] < -2 or l["top"] < -2 or l["left"]+l["width"] > page["width_px"]+2 or l["top"]+l["height"] > page["height_px"]+2:
            reasons.append("cheap_word_outside_canonical_raster")
        prob = word.get("probability") or {}
        p, q = prob.get("average"), prob.get("min")
        if not isinstance(p, (float, int)) or not math.isfinite(p) or not 0 <= p <= 1:
            reasons.append("cheap_probability_average_missing_or_invalid")
        else: probabilities.append(p)
        # Missing character minimum is unknown, never silently promoted to1.
        if not isinstance(q, (float, int)) or not math.isfinite(q) or not 0 <= q <= 1:
            reasons.append("cheap_probability_min_missing_or_invalid")
        else: char_minima.append(q)
    source = prefilter_report["B_text_normalized"]
    text = "\n".join(w.get("words") or "" for w in words)
    observed = ORIGINAL.norm(text)
    similarity = SequenceMatcher(None, source, observed, autojunk=False).ratio()
    if similarity < thresholds["text_similarity"]:
        reasons.append("cheap_B_text_similarity_below_threshold")
    source_tokens, cheap_tokens = protected_tokens(source), protected_tokens(observed)
    mismatches = [kind for kind in TOKEN_PATTERNS if source_tokens[kind] != cheap_tokens[kind]]
    if mismatches: reasons.append("protected_value_tokens_differ")
    if probabilities:
        if min(probabilities) < thresholds["minimum_word_average"]:
            reasons.append("minimum_word_average_below_threshold")
        if sum(probabilities)/len(probabilities) < thresholds["mean_word_average"]:
            reasons.append("mean_word_average_below_threshold")
    if coverage_missing_count != 0:
        reasons.append("cheap_local_coverage_not_complete")
    return {"accept_general_without_high_A": not reasons, "fallback_reasons": sorted(set(reasons)),
            "mode": mode, "B_cheap_text_similarity": similarity,
            "cheap_word_count": len(words), "cheap_characters": len(observed),
            "mean_word_probability": sum(probabilities)/len(probabilities) if probabilities else None,
            "minimum_word_probability": min(probabilities) if probabilities else None,
            "minimum_reported_character_probability": min(char_minima) if char_minima else None,
            "protected_source_tokens": source_tokens, "protected_cheap_tokens": cheap_tokens,
            "protected_token_mismatch_kinds": mismatches, "cheap_coverage_missing_count": coverage_missing_count,
            "read_expensive_A_for_decision": False, "read_reference_for_decision": False,
            "scope": "Development exploration after cheap-confidence observations; independent quality replay still required"}


def frozen_router_namespace(mode):
    """Reuse immutable staging mechanics with this isolated decision namespace."""
    if mode not in PRESETS: raise ValueError("Unknown development preset")
    import types
    namespace = types.ModuleType("_isolated_second_batch_cheap_A_router")
    namespace.__file__ = __file__
    code = compile(open(ORIGINAL.__file__, encoding="utf-8").read(), ORIGINAL.__file__, "exec")
    exec(code, namespace.__dict__)
    base_prefilter = namespace.prefilter
    namespace.VERSION = VERSION
    namespace.decide = decide
    namespace.THRESHOLDS = {**namespace.THRESHOLDS, **copy.deepcopy(PRESETS)}
    namespace.prefilter = lambda doc, page, selected_mode=mode: base_prefilter(doc, page, "balanced")
    return namespace
