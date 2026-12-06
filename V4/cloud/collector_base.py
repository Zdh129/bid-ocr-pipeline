#!/usr/bin/env python3
"""Resumable, budget-capped Baidu cache collector. Dry-run unless --live.

No API retry after an ambiguous submission: its reservation stays charged against
the cap. Known document task IDs are resumed by polling, never by resubmitting.
Run only one collector against a state directory; a process lock enforces this.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
from decimal import Decimal
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlencode, urlparse

BASE = Path(__file__).resolve().parent
PRICES_FEN = {"general": 1, "accurate": 4, "docparser_standard": 5, "docparser_unlimited": 2}
API_ROOT = "https://aip.baidubce.com"
IMAGE_PATHS = {"general": "/rest/2.0/ocr/v1/general", "accurate": "/rest/2.0/ocr/v1/accurate"}
DOC_PATHS = {"docparser_standard": "/rest/2.0/brain/online/v2/parser/task",
             "docparser_unlimited": "/rest/2.0/brain/online/v2/unlimited-ocr-parser/task"}


class CollectionError(RuntimeError):
    """Messages must contain identifiers/error codes only, never response text/URLs."""


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if tmp.exists():
            tmp.unlink()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def json_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def request_identity(req):
    params = {str(k): str(v) for k, v in (req.get("params") or {}).items()}
    # file_name is metadata, not a recognition option; PDF content and edition are keyed.
    identity = {"input_sha256": req["input_sha256"], "endpoint": req["endpoint"], "params": params}
    return json_hash(identity), identity


def charge_fen(req):
    units = int(req["page_count"]) if req["kind"] == "docparser" else 1
    return PRICES_FEN[req["endpoint"]] * units, units


class Ledger:
    def __init__(self, folder, cap_fen):
        self.folder = Path(folder)
        self.path = self.folder / "ledger.json"
        self.lock = threading.RLock()
        self.data = load(self.path) if self.path.exists() else {"schema": 1, "cap_fen": cap_fen, "requests": {}}
        if self.data["cap_fen"] != cap_fen:
            raise CollectionError("账本预算与命令行预算不一致；不要另建账本绕过累计上限")
        self.cap = cap_fen

    def save(self):
        atomic_json(self.path, self.data)

    def totals(self):
        with self.lock:
            records = self.data["requests"].values()
            committed = sum(r.get("committed_fen", 0) for r in records)
            reserved = sum(r.get("reserved_fen", 0) for r in self.data["requests"].values())
            return {"committed_cny": committed / 100, "reserved_cny": reserved / 100,
                    "maximum_liability_cny": (committed + reserved) / 100, "cap_cny": self.cap / 100}

    def get(self, key):
        with self.lock:
            return copy.deepcopy(self.data["requests"].get(key))

    def update(self, key, **values):
        with self.lock:
            self.data["requests"][key].update(values, updated_at=time.time())
            self.save()

    def alias(self, key, req):
        with self.lock:
            r = self.data["requests"].get(key)
            if r is not None and req["request_id"] not in r["request_ids"]:
                r["request_ids"].append(req["request_id"])
                self.save()

    def reserve(self, key, identity, req):
        with self.lock:
            existing = self.data["requests"].get(key)
            if existing:
                self.alias(key, req)
                return copy.deepcopy(existing), False
            amount, units = charge_fen(req)
            liability = sum(r.get("committed_fen", 0) + r.get("reserved_fen", 0) for r in self.data["requests"].values())
            if liability + amount > self.cap:
                raise CollectionError("费用硬上限拦截，未发新请求")
            record = {**identity, "key": key, "request_ids": [req["request_id"]], "units": units,
                      "cost_fen": amount, "reserved_fen": amount, "committed_fen": 0,
                      "status": "reserved", "created_at": time.time(), "updated_at": time.time()}
            self.data["requests"][key] = record
            self.save()
            return copy.deepcopy(record), True

    def commit(self, key, status="success", **values):
        with self.lock:
            r = self.data["requests"][key]
            r.update(status=status, committed_fen=r["cost_fen"], reserved_fen=0,
                     updated_at=time.time(), **values)
            self.save()


class Limiter:
    def __init__(self, interval=1.05):
        self.interval = max(1.05, interval)
        self.lock = threading.Lock()
        self.next = {}

    def wait(self, endpoint):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next.get(endpoint, now))
            self.next[endpoint] = slot + self.interval
        if slot > now:
            time.sleep(slot - now)


class TokenManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.value = None
        self.expires_at = 0

    def get(self):
        with self.lock:
            if self.value is None or time.monotonic() >= self.expires_at - 60:
                from .live_transport import EnvironmentTokens
                provider = EnvironmentTokens()
                self.value = provider.get()
                lifetime = provider.expires_at - time.monotonic()
                self.expires_at = time.monotonic() + lifetime
            return self.value


def safe_get_result_url(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    allowed = any(host == suffix or host.endswith("." + suffix) for suffix in ("bcebos.com", "baidubce.com", "baidu.com"))
    if parsed.scheme != "https" or not allowed or parsed.username or parsed.password:
        raise CollectionError("文档结果地址不在允许的百度HTTPS资源域，保留task_id等待复核")
    return url


def checked_plan(path):
    plan = load(path)
    requests = plan["requests"]
    seen_ids = set()
    for req in requests:
        rid = req["request_id"]
        if rid in seen_ids:
            raise CollectionError("计划含重复request_id")
        seen_ids.add(rid)
        ep = req["endpoint"]
        if ep not in PRICES_FEN or (req["kind"] == "docparser") != (ep in DOC_PATHS):
            raise CollectionError(f"计划接口或kind不支持: {rid}")
        input_path = req["pdf_path"] if req["kind"] == "docparser" else req["image_path"]
        if sha(input_path) != req["input_sha256"]:
            raise CollectionError(f"输入SHA变化: {rid}")
        if req["kind"] == "docparser":
            if Path(input_path).stat().st_size > 35 * 1024 * 1024:
                raise CollectionError(f"提交PDF超过预设35MiB: {rid}")
        else:
            from PIL import Image
            with Image.open(input_path) as im:
                longest = max(im.size)
            max_edge = 4096 if ep == "general" else 8192
            max_form = (8 if ep == "general" else 10) * 1024 * 1024
            body = {"image": base64.b64encode(Path(input_path).read_bytes()).decode("ascii"), **req.get("params", {})}
            if longest > max_edge or len(urlencode(body).encode()) > max_form:
                raise CollectionError(f"提交图超过尺寸或form字节限制: {rid}")
    return requests


class Collector:
    def __init__(self, ledger, poll_seconds=4, poll_timeout=1200, http_timeout=90):
        self.ledger = ledger
        self.folder = ledger.folder
        self.tokens = TokenManager()
        self.limiter = Limiter()
        self.poll_seconds = max(1.05, poll_seconds)
        self.poll_timeout = poll_timeout
        self.http_timeout = http_timeout
        self.local = threading.local()
        self.stop = threading.Event()
        self.print_lock = threading.Lock()

    def progress(self, rid, status):
        with self.print_lock:
            print(json.dumps({"request_id": rid, "status": status, **self.ledger.totals()}, ensure_ascii=False), flush=True)

    def session(self):
        if not hasattr(self.local, "session"):
            import requests
            self.local.session = requests.Session()
            # No transport-level automatic retry: a POST may already be billable.
            self.local.session.mount("https://", requests.adapters.HTTPAdapter(max_retries=0))
        return self.local.session

    def post(self, endpoint, suffix, body):
        # Authenticate before booking the API slot; token latency must not bunch up two sends.
        access_token = self.tokens.get()
        self.limiter.wait(endpoint)
        # Never expose RequestException text: its URL may contain access_token.
        try:
            response = self.session().post(API_ROOT + suffix, params={"access_token": access_token}, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=self.http_timeout)
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            raise CollectionError(f"HTTP调用未确认：{type(exc).__name__}" + (f" HTTP{code}" if code else "")) from None

    def receipt_path(self, key):
        return self.folder / "responses" / (key + ".json")

    def load_receipt(self, key, identity):
        path = self.receipt_path(key)
        if not path.is_file():
            return None
        rec = load(path)
        if rec.get("identity") != identity or rec.get("payload_sha256") != json_hash(rec.get("payload")):
            raise CollectionError("成功缓存身份或payload校验失败，禁止静默复用")
        return rec

    def save_receipt(self, key, identity, payload):
        rec = {"schema": 1, "identity": identity, "payload": payload, "payload_sha256": json_hash(payload), "completed_at": time.time()}
        atomic_json(self.receipt_path(key), rec)
        self.ledger.commit(key, response_sha256=rec["payload_sha256"])
        return rec

    def materialize(self, req, rec):
        payload = rec["payload"]
        if req["kind"] == "docparser":
            atomic_json(req["output_raw_part"], payload)
        else:
            if req.get("api_raw_output"):
                atomic_json(req["api_raw_output"], payload)
            if req.get("canonical_raw_output"):
                from .live_transport import mapped_response
                atomic_json(req["canonical_raw_output"], mapped_response(payload, req))

    def collect_image(self, key, identity, req):
        self.ledger.update(key, status="submitting")
        body = {"image": base64.b64encode(Path(req["image_path"]).read_bytes()).decode("ascii"), **req.get("params", {})}
        response = self.post(req["endpoint"], IMAGE_PATHS[req["endpoint"]], body)
        # Store all raw responses including rejected requests locally, never in console.
        atomic_json(self.folder / "attempts" / (key + ".response.json"), response)
        if response.get("error_code") or not isinstance(response.get("words_result"), list):
            self.ledger.update(key, status="failed", error_code=str(response.get("error_code", "missing_words_result")))
            raise CollectionError(f"图像接口返回错误码{response.get('error_code', 'missing_words_result')}；未重试")
        return self.save_receipt(key, identity, response)

    def collect_doc(self, key, identity, req, record, fresh):
        task_path = self.folder / "tasks" / (key + ".json")
        task = load(task_path) if task_path.exists() else {}
        task_id = record.get("task_id") or task.get("task_id")
        if not task_id:
            if not fresh:
                raise CollectionError("既有文档提交状态未知且无task_id，保留预算预留；禁止自动重新提交")
            self.ledger.update(key, status="submitting")
            body = {"file_name": Path(req["pdf_path"]).name,
                    "file_data": base64.b64encode(Path(req["pdf_path"]).read_bytes()).decode("ascii"), **req.get("params", {})}
            response = self.post(req["endpoint"], DOC_PATHS[req["endpoint"]], body)
            task_id = (response.get("result") or {}).get("task_id")
            # Persist task ID (and raw submit result) before any poll or further request.
            task = {"task_id": task_id, "identity": identity, "submit_response": response, "submitted_at": time.time()}
            atomic_json(task_path, task)
            if not task_id:
                self.ledger.update(key, status="failed", error_code=str(response.get("error_code", "missing_task_id")))
                raise CollectionError(f"文档提交无task_id，错误码{response.get('error_code', 'missing_task_id')}；未重试")
            self.ledger.update(key, status="submitted", task_id=task_id)
        elif task.get("identity") and task["identity"] != identity:
            raise CollectionError("task_id缓存身份校验失败")
        self.progress(req["request_id"], "polling_existing_task")
        deadline = time.monotonic() + self.poll_timeout
        while time.monotonic() < deadline:
            cached_query = task.get("success_query")
            if cached_query:
                result = cached_query.get("result") or {}
            else:
                time.sleep(self.poll_seconds)
                try:
                    query = self.post(req["endpoint"], DOC_PATHS[req["endpoint"]] + "/query", {"task_id": task_id})
                except CollectionError:
                    # A query is safe to repeat. Persist ID; this invocation stops rather than resubmits.
                    self.ledger.update(key, status="pending", task_id=task_id, last_query_error="network_or_http")
                    raise
                result = query.get("result") or {}
                status = result.get("status", "unknown")
                task["last_status"] = status
                task["last_poll_at"] = time.time()
                if status == "success":
                    task["success_query"] = query
                atomic_json(task_path, task)
            status = result.get("status", "unknown")
            if status == "success":
                # Job has completed and may be billed even if artifact download fails.
                self.ledger.commit(key, status="artifact_pending", task_id=task_id)
                url = result.get("parse_result_url")
                if not url:
                    raise CollectionError("文档成功但缺少parse_result_url，已保留task_id")
                try:
                    got = self.session().get(safe_get_result_url(url), timeout=self.http_timeout)
                    got.raise_for_status()
                    # BOS can label UTF-8 JSON as text/plain (requests then
                    # assumes Latin-1). The original pipeline explicitly
                    # decodes the artifact bytes as UTF-8; preserve that rule.
                    artifact_bytes = got.content
                    parsed = json.loads(artifact_bytes.decode('utf-8-sig'))
                    artifact_path = self.folder / 'document_result_bytes' / (key + '.json')
                    artifact_path.parent.mkdir(parents=True, exist_ok=True)
                    artifact_tmp = artifact_path.with_name(artifact_path.name + '.tmp')
                    artifact_tmp.write_bytes(artifact_bytes)
                    os.chmod(artifact_tmp, 0o600)
                    os.replace(artifact_tmp, artifact_path)
                    task['artifact_decode'] = {'encoding': 'utf-8-sig',
                        'byte_sha256': hashlib.sha256(artifact_bytes).hexdigest(),
                        'content_type': got.headers.get('Content-Type'),
                        'path': str(artifact_path)}
                    atomic_json(task_path, task)
                except CollectionError:
                    raise
                except Exception as exc:
                    # Signed URLs can expire. Resume will query same task for a fresh URL.
                    task.pop("success_query", None)
                    atomic_json(task_path, task)
                    raise CollectionError(f"文档结果下载未确认：{type(exc).__name__}；保留原任务") from None
                if not isinstance(parsed, dict) or not isinstance(parsed.get("pages"), list) or len(parsed["pages"]) != req["page_count"]:
                    raise CollectionError("文档parse_result缺页或格式不符，保留原任务等待复核")
                return self.save_receipt(key, identity, parsed)
            if status == "failed" or query.get("error_code"):
                self.ledger.update(key, status="failed", task_id=task_id,
                                   error_code=str(query.get("error_code", "task_failed")))
                raise CollectionError(f"文档任务失败，错误码{query.get('error_code', 'task_failed')}；未重新提交")
        self.ledger.update(key, status="pending", task_id=task_id)
        raise CollectionError("文档轮询超时；task_id已保存，重新运行只查询原任务")

    def process(self, req):
        key, identity = request_identity(req)
        if self.stop.is_set() or (self.folder / 'STOP').exists():
            self.stop.set()
            return {"request_id": req["request_id"], "status": "not_started"}
        try:
            receipt = self.load_receipt(key, identity)
            if receipt:
                # Existing successful cache is reused without reserving a second call.
                record = self.ledger.get(key)
                if record is None:
                    raise CollectionError("成功缓存缺少账本记录，需复核来源；禁止跳过预算核算")
                self.ledger.alias(key, req)
                self.ledger.commit(key, response_sha256=receipt["payload_sha256"])
                self.materialize(req, receipt)
                self.progress(req["request_id"], "cache_hit")
                return {"request_id": req["request_id"], "status": "cache_hit"}
            record, fresh = self.ledger.reserve(key, identity, req)
            if not fresh and req["kind"] != "docparser":
                raise CollectionError("既有图像调用非成功状态；保留预留，禁止自动重复付费调用")
            if not fresh and record["status"] == "failed":
                raise CollectionError("既有调用明确失败，需复核错误后再处理；未自动重试")
            if req["kind"] == "docparser":
                receipt = self.collect_doc(key, identity, req, record, fresh)
            else:
                receipt = self.collect_image(key, identity, req)
            self.materialize(req, receipt)
            self.progress(req["request_id"], "success")
            return {"request_id": req["request_id"], "status": "success"}
        except Exception as exc:
            # No traceback or exception text from libraries is emitted.
            rec = self.ledger.get(key)
            if rec and rec["status"] in {"reserved", "submitting"}:
                self.ledger.update(key, status="unknown", error_type=type(exc).__name__)
            self.stop.set()
            message = str(exc) if isinstance(exc, CollectionError) else type(exc).__name__
            self.progress(req["request_id"], "stopped")
            return {"request_id": req["request_id"], "status": "error", "error": message}


def merge_part_results(requests, strict=False):
    groups = {}
    for req in requests:
        if req["kind"] == "docparser":
            groups.setdefault(req["combined_output_raw"], []).append(req)
    merged = []
    for output, parts in groups.items():
        if any(not Path(req["output_raw_part"]).is_file() for req in parts):
            if strict:
                raise CollectionError("文档分批结果尚未全部缓存，不得拼出缺页结果")
            continue
        pages, original, metadata = {}, None, []
        for req in parts:
            part = load(req["output_raw_part"])
            if original is None:
                original = copy.deepcopy(part)
            pmap = req["response_page_map"]
            if len(part.get("pages", [])) != req["page_count"]:
                raise CollectionError("文档分批页数不符")
            for pg in part["pages"]:
                old = str(pg["page_num"])
                if old not in pmap:
                    raise CollectionError("文档分批返回页号不在响应映射中")
                q = int(pmap[old])
                if q in pages:
                    raise CollectionError("文档分批结果出现重复原页")
                page = copy.deepcopy(pg)
                page["page_num"] = q - 1
                pages[q] = page
            metadata.append({"request_id": req["request_id"], "part_sha256": sha(req["output_raw_part"]),
                             "response_page_map": pmap, "input_sha256": req["input_sha256"]})
        expected = {int(q) for req in parts for q in req["page_map"]}
        if set(pages) != expected:
            raise CollectionError("文档合并结果缺页")
        original["pages"] = [pages[q] for q in sorted(pages)]
        original["_assembled_parts"] = metadata
        atomic_json(output, original)
        merged.append(output)
    return merged


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", default=str(BASE / "request_plan.json"))
    ap.add_argument("--state-dir", default=str(BASE / "collection"))
    ap.add_argument("--budget-cny", default="50")
    ap.add_argument("--authorization", default=str(BASE / "run_authorization.json"))
    ap.add_argument("--live", action="store_true", help="Explicitly enable authorized paid OCR requests")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids", nargs="+", help="Select request IDs from the unchanged authorized plan")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--only-image", action="store_true")
    group.add_argument("--only-doc", action="store_true")
    ap.add_argument("--workers", type=int, choices=[1, 2], default=2)
    ap.add_argument("--poll-timeout", type=float, default=1200)
    ap.add_argument("--poll-seconds", type=float, default=4)
    ap.add_argument("--http-timeout", type=float, default=90)
    ap.add_argument("--merge-only", action="store_true")
    args = ap.parse_args(argv)
    cap = Decimal(args.budget_cny) * 100
    if cap != cap.to_integral_value() or cap <= 0 or cap > 5000:
        raise CollectionError("预算必须为正数且不得超过用户本轮授权50元")
    all_requests = checked_plan(args.plan)
    requests = [r for r in all_requests if not args.only_image or r["kind"] != "docparser"]
    requests = [r for r in requests if not args.only_doc or r["kind"] == "docparser"]
    if args.ids:
        selected_ids = set(args.ids)
        requests = [r for r in requests if r["request_id"] in selected_ids]
        if {r["request_id"] for r in requests} != selected_ids:
            raise CollectionError("--ids包含计划中不存在或被类型过滤的请求")
    if args.limit is not None:
        if args.limit < 1:
            ap.error("--limit must be positive")
        requests = requests[:args.limit]
    state = Path(args.state_dir)
    if args.merge_only:
        print(json.dumps({"merged_documents": len(merge_part_results(all_requests)), "network_calls": 0}))
        return 0
    unique = {}
    for req in requests:
        unique.setdefault(request_identity(req)[0], req)
    planned = sum(charge_fen(r)[0] for r in unique.values())
    if not args.live:
        print(json.dumps({"dry_run": True, "selected_requests": len(requests), "unique_requests": len(unique),
             "by_endpoint": dict(Counter(r["endpoint"] for r in unique.values())), "max_new_cost_cny_without_existing_cache": planned / 100,
             "hard_cap_cny": int(cap) / 100, "network_calls": 0}, ensure_ascii=False))
        return 0
    authorization = load(args.authorization)
    if authorization.get("authorized") is not True or authorization.get("hard_cap_cny", 0) * 100 < int(cap):
        raise CollectionError("缺少当前费用上限的明确授权记录")
    if authorization.get("plan_sha256") != sha(args.plan):
        raise CollectionError("执行计划SHA与授权记录不符，未发送请求")
    state.mkdir(parents=True, exist_ok=True)
    with (state / "collector.lock").open("w") as process_lock:
        try:
            fcntl.flock(process_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CollectionError("该账本已有采集进程运行，未启动第二个进程") from None
        ledger = Ledger(state, int(cap))
        collector = Collector(ledger, poll_seconds=args.poll_seconds, poll_timeout=args.poll_timeout, http_timeout=args.http_timeout)
        # Group duplicate identities into one future, then materialize all aliases.
        grouped = {}
        for req in requests:
            grouped.setdefault(request_identity(req)[0], []).append(req)
        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {executor.submit(collector.process, rs[0]): rs for rs in grouped.values()}
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                aliases = futures[future]
                result = future.result()
                results.append(result)
                if result["status"] in {"success", "cache_hit"}:
                    key, identity = request_identity(aliases[0])
                    receipt = collector.load_receipt(key, identity)
                    for req in aliases[1:]:
                        ledger.alias(key, req)
                        collector.materialize(req, receipt)
                        results.append({"request_id": req["request_id"], "status": "deduplicated"})
                elif result["status"] == "error":
                    for pending in futures:
                        if not pending.running():
                            pending.cancel()
        merged = merge_part_results(all_requests)
        summary = {"finished_at": time.time(), "results": results, "status_counts": dict(Counter(r["status"] for r in results)),
                   "merged_documents": len(merged), **ledger.totals()}
        atomic_json(state / "last_run.json", summary)
        print(json.dumps({"summary": summary["status_counts"], "merged_documents": len(merged), **ledger.totals()}, ensure_ascii=False), flush=True)
        errors = [r for r in results if r["status"] == "error"]
        for r in errors:
            print(json.dumps(r, ensure_ascii=False), flush=True)
        if errors:
            return 1
        return 2 if any(r['status'] == 'not_started' for r in results) else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CollectionError as exc:
        print(json.dumps({"stopped": True, "error": str(exc)}, ensure_ascii=False), flush=True)
        raise SystemExit(1) from None
    except Exception as exc:
        print(json.dumps({"stopped": True, "error_type": type(exc).__name__}, ensure_ascii=False), flush=True)
        raise SystemExit(1) from None
