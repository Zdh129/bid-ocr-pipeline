"""No-network tests of bounded POST and extracted stop/drain control flow.

Never invokes prepare()/collect(), a real Ledger, key discovery or live HTTP.
Actual source worker/loop AST is executed only with fake dependencies/temp OUT.
"""
from __future__ import annotations
import ast,contextlib,copy,hashlib,importlib.util,io,json,socket,sys,tempfile,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
SOURCE=ROOT/'experiments/v2_cost_round7/collect_layout_stamp.py'
BASE=ROOT/'test_run/collect_baidu.py'
REPORT=ROOT/'test_run/v2_cost_round7/acceptance/layout_stamp_collector_no_network_selfchecks.json'
reads=[];network=[]
def audit(event,args):
 if event.startswith('socket.'):
  network.append(event);raise RuntimeError('No-network test forbids sockets/DNS')
 if event=='open'and args and isinstance(args[0],str):
  p=Path(args[0]);s=str(p.absolute());mode=args[1];reads.append({'path':s,'mode':mode})
  if 'ledger.json'in s or any(x in s for x in ['/Desktop/','/.aws/','/.env','secret','credential']):raise RuntimeError('Test forbids actual credentials/ledger reads or writes')
sys.addaudithook(audit)
source=SOURCE.read_text();code_sha=hashlib.sha256(source.encode()).hexdigest();base_sha=hashlib.sha256(BASE.read_bytes()).hexdigest()
spec=importlib.util.spec_from_file_location('bounded_layout_stamp_actual_module_for_fake_tests',SOURCE);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class FakeTokens:
 def __init__(self):self.calls=0
 def get(self):self.calls+=1;return 'FAKE_ONLY_NOT_A_REAL_TOKEN'
class FakeLimiter:
 def __init__(self,stop=None,trip=False):self.calls=[];self.stop=stop;self.trip=trip
 def wait(self,endpoint):
  self.calls.append(endpoint)
  if self.trip:self.stop.set()
class FakeResponse:
 def raise_for_status(self):pass
 def json(self):return {'fake':True,'status':'success'}
class FakeSession:
 def __init__(self,throw=False):self.posts=0;self.throw=throw
 def post(self,*args,**kwargs):
  self.posts+=1
  if self.throw:raise OSError('synthetic unconfirmed failure FAKE_ONLY_NOT_A_REAL_TOKEN')
  return FakeResponse()
def fake_client(stop=False,trip=False,throw=False):
 c=module.BoundedCollector.__new__(module.BoundedCollector);c.stop=threading.Event()
 if stop:c.stop.set()
 c.tokens=FakeTokens();c.limiter=FakeLimiter(c.stop,trip);session=FakeSession(throw);calls={'session_factory':0}
 def session_factory():calls['session_factory']+=1;return session
 c.session=session_factory;c.http_timeout=.01
 return c,session,calls
post_checks=[]
for name,stopped,trip,suffix,expected in [('stop_blocks_submit',True,False,'/task',False),('stop_blocks_nonquery_trailing_slash',True,False,'/task/query/',False),('stop_allows_already_submitted_query',True,False,'/task/query',True),('not_stopped_allows_submit',False,False,'/task',True),('stop_arrives_during_limiter_blocks_submit',False,True,'/task',False)]:
 c,session,calls=fake_client(stopped,trip);error=None;result=None
 try:result=c.post('docparser_standard',suffix,{'fake':'body'})
 except module.CollectionError as exc:error=str(exc)
 assert session.posts==int(expected)
 assert (result is not None)==expected and (error is not None)==(not expected)
 post_checks.append({'case':name,'fake_session_POSTs':session.posts,'CollectionError_raised':error is not None,'fake_token_get_calls':c.tokens.calls,'fake_limiter_calls':len(c.limiter.calls),'fake_session_factory_calls':calls['session_factory'],'status':'pass'})
c,session,calls=fake_client(throw=True)
try:c.post('docparser_standard','/task',{'fake':'body'});raise AssertionError('Expected sanitized error')
except module.CollectionError as exc:
 message=str(exc);assert message=='HTTP result unconfirmed:OSError'and 'FAKE_ONLY_NOT_A_REAL_TOKEN'not in message
post_checks.append({'case':'fake_HTTP_throw_is_sanitized_and_not_retried','fake_session_POSTs':session.posts,'error_type':'CollectionError','safe_error_message':message,'status':'pass'});assert session.posts==1
# Extract the actual nested worker without executing the collect function.
tree=ast.parse(source);collect=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name=='collect');worker_node=next(n for n in collect.body if isinstance(n,ast.With)).body
# Worker and pool live inside the outer collector-lock with block.
worker=next(n for n in worker_node if isinstance(n,ast.FunctionDef)and n.name=='one')
start=next(i for i,n in enumerate(worker_node)if isinstance(n,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='pool'for t in n.targets))
loop_nodes=worker_node[start:]
worker_code=compile(ast.fix_missing_locations(ast.Module(body=[copy.deepcopy(worker)],type_ignores=[])),str(SOURCE)+'::fake_worker_AST','exec')
loop_code=compile(ast.fix_missing_locations(ast.Module(body=copy.deepcopy(loop_nodes),type_ignores=[])),str(SOURCE)+'::fake_loop_AST','exec')
class SyntheticWorkerError(RuntimeError):pass
class SyntheticFutureError(RuntimeError):pass
class FakeLedger:
 def __init__(self):self.data={'requests':{'old_fake_success':{'status':'success','immutable_marker':'synthetic'}}}
 def get(self,key):return None
 def totals(self):return {'committed_cny':0,'reserved_cny':0,'maximum_liability_cny':0,'cap_cny':0,'fake_only':True}
class FakeWorkerClient:
 def __init__(self):self.stop=threading.Event();self.process_calls=0
 def process(self,request):self.process_calls+=1;raise SyntheticWorkerError('synthetic worker throw')
client=FakeWorkerClient();ledger=FakeLedger();env={'client':client,'ledger':ledger,'request_identity':lambda r:(r['request_id'],{'fake':True})};exec(worker_code,env);result=env['one']({'request_id':'fake_worker_throws'})
assert result['status']=='unexpected_worker_error'and result['error_type']=='SyntheticWorkerError'and client.stop.is_set()and client.process_calls==1
worker_check={'case':'actual_nested_one_catches_throw_and_sets_stop','result_status':result['status'],'error_type':result['error_type'],'stop_set':True,'fake_process_calls':1,'status':'pass'}
class FakeFuture:
 def __init__(self,state,value=None,error=None):self.state=state;self.value=value;self.error=error;self.result_calls=0
 def running(self):return self.state=='running'
 def cancelled(self):return self.state=='cancelled'
 def cancel(self):
  if self.state=='pending':self.state='cancelled';return True
  return False
 def result(self):
  self.result_calls+=1
  if self.error:raise self.error
  return copy.deepcopy(self.value)
class FakePool:
 def __init__(self,futures):self.futures=futures;self.submit_calls=0;self.shutdown_calls=[]
 def submit(self,worker,request):f=self.futures[self.submit_calls];self.submit_calls+=1;return f
 def shutdown(self,wait,cancel_futures):
  self.shutdown_calls.append({'wait':wait,'cancel_futures':cancel_futures})
  for f in self.futures:
   if f.state=='running':f.state='finished'
   elif cancel_futures:f.cancel()
loop_checks=[]
with tempfile.TemporaryDirectory(prefix='r7_layout_stamp_fake_only_',dir='/private/tmp')as tmp:
 for name,future_throw,write_throw in [('future_throw_stop_and_drain',True,False),('returned_worker_error_stop_and_drain',False,False),('loop_write_throw_preserves_inflight_drain',False,True)]:
  directory=Path(tmp)/name;directory.mkdir();fakeledger=FakeLedger();fakeclient=FakeWorkerClient()
  first={'request_id':'fake0','status':'success'if write_throw else'unexpected_worker_error'}
  fs=[FakeFuture('finished',first,SyntheticFutureError('synthetic future throw')if future_throw else None),FakeFuture('running',{'request_id':'fake1_already_submitted','status':'success'}),FakeFuture('pending',{'request_id':'fake2_never_submitted','status':'success'})];pool=FakePool(fs);writes=[]
  def atomic(path,value):
   assert Path(path).is_relative_to(directory)
   if write_throw and Path(path).name=='collection.json':raise OSError('synthetic report-write failure')
   Path(path).write_text(json.dumps(value));writes.append(Path(path).name)
  def executor(max_workers):assert max_workers==2;return pool
  environment={'client':fakeclient,'ledger':fakeledger,'requests':[{'request_id':f'fake{i}'}for i in range(3)],'old_records':copy.deepcopy(fakeledger.data['requests']),'before':fakeledger.totals(),'results':[],'OUT':directory,'one':lambda request:None,'ThreadPoolExecutor':executor,'as_completed':lambda futures:iter([futures[0]]),'atomic_json':atomic,'json':json}
  error=None
  with contextlib.redirect_stdout(io.StringIO()):
   try:exec(loop_code,environment)
   except RuntimeError as exc:error=str(exc)
  assert error=='Stopped without resubmission';completion=json.loads((directory/'completion.json').read_text());assert fakeclient.stop.is_set()and fs[2].cancelled()and pool.shutdown_calls==[{'wait':True,'cancel_futures':True}]
  assert any(r.get('request_id')=='fake1_already_submitted'and r['status']=='success'for r in completion['results'])and len(completion['results'])==2 and completion['old_ledger_records_unchanged']
  if future_throw:assert any(r['status']=='unexpected_future_error'for r in completion['results'])
  if write_throw:assert completion['loop_error_type']=='OSError'
  loop_checks.append({'case':name,'stop_set':True,'pending_future_cancelled':True,'already_submitted_inflight_result_drained':True,'recorded_results':len(completion['results']),'result_statuses':[r['status']for r in completion['results']],'loop_error_type':completion['loop_error_type'],'shutdown_calls':pool.shutdown_calls,'fake_output_files':writes,'old_fake_record_unchanged':True,'fake_workers_only':True,'status':'pass'})
assert hashlib.sha256(SOURCE.read_bytes()).hexdigest()==code_sha and hashlib.sha256(BASE.read_bytes()).hexdigest()==base_sha and not network
report={'status':'pass_no_network_bounded_POST_worker_future_stop_and_drain_selfchecks','collector_path':str(SOURCE),'collector_code_SHA256':code_sha,'base_collector_code_SHA256':base_sha,'harness_SHA256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'BoundedCollector_constructed_with___new___only':True,'real_Collector_constructor_calls':0,'real_collect_function_calls':0,'real_prepare_function_calls':0,'real_Ledger_instances':0,'real_credentials_read':False,'real_ledger_read_or_written':False,'network_attempts':network,'real_HTTP_POSTs':0,'POST_gate_checks':post_checks,'actual_nested_worker_AST_check':worker_check,'actual_pool_loop_AST_checks':loop_checks,'test_scope':'Actual source POST method and AST-extracted worker/loop with fake token/limiter/session/futures/workers, fake ledger and temporary OUT only. No paid collection invoked. POST gate checks occur after token.get/limiter.wait as in current code; their stub-call counts are explicit.','current_source_unchanged_after_tests':True}
REPORT.parent.mkdir(parents=True,exist_ok=True)
with REPORT.open('x',encoding='utf8')as f:json.dump(report,f,ensure_ascii=False,indent=2)
print(json.dumps({'status':report['status'],'collector_code_SHA256':code_sha,'POST_gate_cases':len(post_checks),'worker_throw_cases':1,'future_loop_drain_cases':len(loop_checks),'real_HTTP_POSTs':0,'network_attempts':0,'report':str(REPORT)}))
