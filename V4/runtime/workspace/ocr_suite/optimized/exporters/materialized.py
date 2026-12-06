"""Verify real parent receipts, exact tiles, actual canonical words and mappings."""
from __future__ import annotations
from collections import defaultdict
import copy
from pathlib import Path
import numpy as np
from PIL import Image

from . import common as S
from .tile_mapping import split_payload,verify_white_moats
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response


class ActualSources:
    def __init__(self,config,logical_requests,sources):
        self.config=config;self.sources=sources;self.logical={r['request_id']:r for r in logical_requests}
        self.cache=LedgerReceiptCache(config['state_dir']);self.requests=dict(self.logical);self.splits={};self.proofs={}
        for key in ('coverage_plan','vertical_plan'):
            if config.get(key):self.requests.update({r['request_id']:r for r in G.load_request_plan(config[key])})
        self.schedule=set(S.read(Path(config['out'])/'request_schedule.json')['request_ids'])

    def receipt(self,request):
        key=G.identity(request)[0];path=Path(self.config['state_dir'])/'responses'/(key+'.json')
        if request['request_id'] not in self.schedule:raise ValueError('A consumed actual observation is absent from the paid physical schedule')
        payload=self.cache.get_request(request,verify_input=True)
        return payload,S.ref(path)

    def canonical(self,row):
        rid=row['logical_request_id'];logical=self.logical[rid]
        if row['logical_prepared_request']!=logical or row['logical_request_key_sha256']!=G.identity(logical)[0] or row['logical_source_metadata']!=self.sources[rid]:
            raise ValueError('Materialized logical source identity or crop mapping changed')
        S.checked_ref(row['logical_source_plan'])
        actual=self.requests.get(row['actual_request_id'])
        if actual is None or G.identity(actual)[0]!=row['actual_request_key_sha256'] or G.identity(actual)[0]!=G.identity(row['actual_request'])[0]:
            raise ValueError('Materialized parent request is not a prepared physical request')
        expected_receipt=Path(self.config['state_dir']).resolve()/'responses'/(G.identity(actual)[0]+'.json')
        if S.checked_ref(row['actual_receipt'])!=expected_receipt:raise ValueError('Actual receipt file belongs to another physical parent')
        for item in row['all_decisions']:S.checked_ref(item)
        if row['guard_decision'] not in row['all_decisions']:raise ValueError('Actual source lacks its guard decision')
        attempts=row['attempted_paid_request_ids'];keys=row['attempted_paid_request_keys']
        if any(rid not in self.requests or rid not in self.schedule for rid in attempts) or {G.identity(self.requests[rid])[0] for rid in attempts}!=set(keys):
            raise ValueError('Attempted probes/fallbacks are not all real paid physical identities')
        payload,receipt=self.receipt(actual)
        parent=row.get('packed_parent_mapping');mapping_proof=None
        if parent:
            mapping_path=S.checked_ref(parent['mapping_file']);mapping=S.read(mapping_path)
            placements=[p for p in mapping['placements'] if p['packed_request_id']==parent['request_id']]
            selected=[p for p in placements if p['source_key']==parent['placement_source_key']]
            if len(selected)!=1 or parent['request_id']!=actual['request_id']:raise ValueError('Packed parent/tile mapping is ambiguous')
            placement=selected[0]
            if any(placement[k]!=parent[k] for k in ('source_to_mosaic','source_box','mosaic_box')):raise ValueError('Declared source-to-parent transform changed')
            aliases=[a for a in placement['source']['aliases'] if a['cohort']==self.config['cohort'] and a['request']['request_id']==rid]
            if len(aliases)!=1 or G.identity(aliases[0]['request'])[0]!=G.identity(logical)[0]:raise ValueError('Logical child is not an actual source tile alias')
            transform=placement['source_to_mosaic'];x0,y0,x1,y1=placement['mosaic_box']
            if transform!={'scale_x':1,'scale_y':1,'translate_x':x0,'translate_y':y0,'rotation':0}:raise ValueError('Unsupported non-lossless tile transformation')
            source=placement['source']
            if S.sha(source['image_path'])!=source['input_sha256'] or source['input_sha256']!=logical['input_sha256']:raise ValueError('Logical tile source bytes changed')
            with Image.open(actual['image_path']) as image,Image.open(source['image_path']) as child:
                if image.crop((x0,y0,x1,y1)).convert('RGB').size!=child.convert('RGB').size or not np.array_equal(np.asarray(image.crop((x0,y0,x1,y1)).convert('RGB')),np.asarray(child.convert('RGB'))):
                    raise ValueError('Actual submitted parent tile pixels differ from the child source input')
            cachekey=(G.identity(actual)[0],S.sha(mapping_path))
            if cachekey not in self.splits:
                verify_white_moats(actual,placements)
                if payload.get('direction') not in (None,-1,0):raise ValueError('Nonzero parent orientation cannot map losslessly to mixed tiles')
                self.splits[cachekey]=split_payload(payload,placements,detect_direction=actual['params'].get('detect_direction','false'))
            canonical=_canonical_response(self.splits[cachekey][placement['source_key']],logical)
            mapping_proof={'actual_parent_request_id':actual['request_id'],'actual_parent_key':G.identity(actual)[0],
                'actual_parent_receipt':receipt,'mapping_file':parent['mapping_file'],'source_tile_key':placement['source_key'],
                'source_to_parent':transform,'source_box':placement['source_box'],'parent_box':placement['mosaic_box'],
                'child_submitted_to_canonical':logical['scale_to_canonical'],'logical_identity_is_paid_parent':False}
            split_source=S.read(S.checked_ref(parent['split_canonical_source']))
            if split_source.get('words_result')!=canonical.get('words_result'):raise ValueError('Declared split source text/boxes/probabilities differ from parent receipt')
        else:
            if G.identity(actual)[0]!=G.identity(logical)[0]:raise ValueError('Unmapped logical child pretends to be another actual request')
            canonical=_canonical_response(payload,logical)
        chosen=S.read(S.checked_ref(row['chosen_canonical_materialization']))
        if chosen.get('words_result')!=canonical.get('words_result'):raise ValueError('Materialized word/char geometry/probability differs from the real source receipt')
        proof={'logical_request_id':rid,'kind':logical['kind'],'logical_child_key_for_mapping_only':G.identity(logical)[0],
            'actual_request_id':actual['request_id'],'actual_request_key_sha256':G.identity(actual)[0],'actual_receipt':receipt,
            'actual_input':S.ref(actual['image_path']),'endpoint':actual['endpoint'],'params':actual['params'],
            'chosen_canonical':row['chosen_canonical_materialization'],'logical_source_plan':row['logical_source_plan'],
            'logical_source_mapping':copy.deepcopy(self.sources[rid]),'parent_tile_mapping':mapping_proof,
            'guard_decision':row['guard_decision'],'all_decisions':row['all_decisions'],'attempted_paid_request_ids':attempts,
            'attempted_paid_request_keys':keys,'API_probabilities_and_geometry_preserved':True,'new_API_calls':0}
        self.proofs[rid]=proof;return canonical,proof

    def segment(self,segment,work):
        import opt2_scheme_a_call as A
        path=Path(self.config['_materialized_export_root'])/Path(work).name/'materialized_observations.json';metadata=S.read(path)
        S.checked_ref(metadata['actual_execution_report']);S.checked_ref(metadata['physical_request_schedule'])
        rows={r['logical_request_id']:r for r in metadata['observations']}
        if len(rows)!=len(metadata['observations']):raise ValueError('Duplicated actual logical materialization')
        canonical={rid:self.canonical(row)[0] for rid,row in rows.items()}
        # Verify R/V aggregations from only the genuinely chosen canonical words.
        reread=[];vertical=defaultdict(list)
        for rid,payload in canonical.items():
            request=self.logical[rid];source=self.sources[rid]
            if request['kind']=='reread':
                mapped=A.map_back(payload.get('words_result') or [],source['metas'],source['scale'])
                for unit,meta in zip(source['units'],source['metas']):
                    x0,y0,x1,y1=meta['src'];mine=[w for w in mapped if x0-2<=w['location']['left']+w['location']['width']/2<=x1+2 and y0-2<=w['location']['top']+w['location']['height']/2<=y1+2]
                    mine.sort(key=lambda w:(w['location']['top'],w['location']['left']));probs=[(w.get('probability') or {}).get('average') for w in mine if (w.get('probability') or {}).get('average') is not None]
                    reread.append({**unit,'r_text':''.join(w['words'] for w in mine),'pr':sum(probs)/len(probs) if probs else None,'n_words':len(mine)})
            elif request['kind']=='vertical':vertical[source['strip_id']].append((source,payload))
        actual_r=S.read(segment['reread_results'])['units']
        if reread!=actual_r:raise ValueError('Reread aggregation text/probability changed from actual chosen parent receipts')
        expected_vertical=[]
        def value(payload):
            words=sorted(payload.get('words_result') or [],key=lambda w:(w['location']['top']//30,w['location']['left']));probs=[(w.get('probability') or {}).get('average',0.) for w in words]
            return {'text':''.join(w['words'] for w in words),'prob':round(sum(probs)/len(probs),4) if probs else 0.}
        for items in vertical.values():
            reads={source['variant']:value(payload) for source,payload in items}
            best=max(({'variant':key,**v} for key,v in reads.items() if v['text'].strip()),key=lambda v:v['prob'],default=None)
            expected_vertical.append({**items[0][0]['unit'],'reads':reads,'best':best})
        if expected_vertical!=S.read(segment['vertical_results'])['units']:raise ValueError('Vertical aggregation/winner changed from actual chosen parent receipts')
        omitted=metadata['not_requested_source_graphic_observations']
        for row in omitted:
            if row.get('observation_status')!='not_requested_source_graphic_no_body_consumer':raise ValueError('Unknown non-requested source observation status')
            S.checked_ref(row['source_proof'])
            row['export_semantics']={'logical_status':'not_consumed_source_graphic','individual_request_submitted':False,
                'QR_pixels_may_exist_in_billed_shared_parent':True,
                'note':'No independent single target or logical consumer lookup; whole shared V parents may still be submitted and billed with this surplus tile.'}
        return canonical,{rid:self.proofs[rid] for rid in rows},S.ref(path),omitted
