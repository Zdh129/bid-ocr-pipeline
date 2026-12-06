"""Source-integrity negatives for the self-contained packed export runtime."""
from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest
from PIL import Image,ImageDraw

from .promotion_draft.exporters import common as S
from .promotion_draft.exporters.materialized import ActualSources
from .promotion_draft.exporters.tile_mapping import MappingAmbiguity,split_payload,verify_white_moats
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import json_hash,request_identity


class PackedSourceTests(unittest.TestCase):
    def setUp(self):
        root=Path('test_run/v2_cost_round6/export_adapter');root.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=root,prefix='promotion_fixture_');self.root=Path(self.tmp.name).resolve()
        child=self.root/'child.png';image=Image.new('RGB',(50,50),'white');ImageDraw.Draw(image).rectangle([8,8,17,17],fill='black');image.save(child)
        canvas=Image.new('RGB',(228,114),'white');canvas.paste(image,(32,32));canvas.paste(image,(146,32));parent=self.root/'parent.png';canvas.save(parent)
        def request(rid,path,kind):return {'request_id':rid,'endpoint':'accurate','kind':kind,'params':{'detect_direction':'false'},'image_path':str(path),'input_sha256':S.sha(path),'canonical_image_path':str(path),'canonical_sha256':S.sha(path),'scale_to_canonical':{'x':1,'y':1}}
        self.child=request('child',child,'coverage_retry');self.parent=request('parent',parent,'fixture_pack')
        self.source={'kind':'coverage_retry','scheme_a':'p2_scheme_a','metas':[],'scale':1}
        self.placements=[]
        for key,x in [('one',32),('two',146)]:
            self.placements.append({'packed_request_id':'parent','source_key':key,'source_box':[0,0,50,50],'mosaic_box':[x,32,x+50,82],
                'source_to_mosaic':{'scale_x':1,'scale_y':1,'translate_x':x,'translate_y':32,'rotation':0},
                'source':{'image_path':str(child),'input_sha256':S.sha(child),'aliases':[{'cohort':'fixture','request':self.child}]}})
        # Only one source tile owns this logical child; second alias is another ID.
        self.placements[1]['source']['aliases']=[{'cohort':'fixture','request':{**self.child,'request_id':'other'}}]
        mapping=self.root/'mapping.json';S.write(mapping,{'placements':self.placements});plan=self.root/'plan.json';S.write(plan,{'requests':[self.parent]})
        sourceplan=self.root/'sources.json';S.write(sourceplan,{'requests':[self.source]});guard=self.root/'guard.json';S.write(guard,{'frozen_decision':True})
        self.payload={'direction':0,'words_result':[{'words':'A','location':{'left':40,'top':40,'width':10,'height':10},'probability':{'average':.8},'chars':[{'char':'A','location':{'left':41,'top':41,'width':5,'height':6},'probability':.61}]}]}
        key,identity=request_identity(self.parent);receipt=self.root/'responses'/(key+'.json');S.write(receipt,{'identity':identity,'payload':self.payload,'payload_sha256':json_hash(self.payload)})
        S.write(self.root/'ledger.json',{'requests':{key:{**identity,'status':'success','response_sha256':json_hash(self.payload)}}});S.write(self.root/'request_schedule.json',{'request_ids':['parent']})
        canonical=self.root/'canonical.json';words=[{'words':'A','location':{'left':8,'top':8,'width':10,'height':10},'probability':{'average':.8},'chars':[{'char':'A','location':{'left':9,'top':9,'width':5,'height':6},'probability':.61}]}];S.write(canonical,{'words_result':words})
        self.row={'logical_request_id':'child','logical_prepared_request':self.child,'logical_request_key_sha256':G.identity(self.child)[0],
            'logical_source_metadata':self.source,'logical_source_plan':S.ref(sourceplan),'actual_request_id':'parent','actual_request_key_sha256':key,'actual_request':self.parent,'actual_receipt':S.ref(receipt),
            'all_decisions':[S.ref(guard)],'guard_decision':S.ref(guard),'attempted_paid_request_ids':['parent'],'attempted_paid_request_keys':[key],
            'chosen_canonical_materialization':S.ref(canonical),'packed_parent_mapping':{'request_id':'parent','request_key_sha256':key,'receipt':S.ref(receipt),'mapping_file':S.ref(mapping),
                'placement_source_key':'one','source_to_mosaic':self.placements[0]['source_to_mosaic'],'source_box':[0,0,50,50],'mosaic_box':[32,32,82,82],'split_canonical_source':S.ref(canonical)}}
        cfg={'cohort':'fixture','out':str(self.root),'state_dir':str(self.root),'coverage_plan':str(plan)}
        self.sources=ActualSources(cfg,[self.child],{'child':self.source})
    def tearDown(self):self.tmp.cleanup()
    def test_real_parent_tile_coordinate_and_probability_replay(self):
        canonical,proof=self.sources.canonical(self.row)
        self.assertEqual(canonical['words_result'][0]['location']['left'],8);self.assertEqual(canonical['words_result'][0]['chars'][0]['probability'],.61)
        self.assertEqual(proof['actual_request_id'],'parent');self.assertFalse(proof['parent_tile_mapping']['logical_identity_is_paid_parent'])
    def test_changed_materialized_probability_rejected_even_with_new_file_SHA(self):
        path=Path(self.row['chosen_canonical_materialization']['path']);value=S.read(path);value['words_result'][0]['probability']['average']=.99;S.write(path,value)
        self.row['chosen_canonical_materialization']=S.ref(path);self.row['packed_parent_mapping']['split_canonical_source']=S.ref(path)
        with self.assertRaisesRegex(ValueError,'probabilities differ|probability differs'):self.sources.canonical(self.row)
    def test_old_logical_child_cannot_claim_the_paid_parent(self):
        self.row.update(actual_request_id='child',actual_request=self.child,actual_request_key_sha256=G.identity(self.child)[0])
        with self.assertRaises(ValueError):self.sources.canonical(self.row)
        self.assertEqual(self.sources.cache.stats['hits'],0)
    def test_word_crossing_tiles_rejected_without_character_splitting(self):
        payload=copy.deepcopy(self.payload);payload['words_result'][0]['location'].update(left=105,width=20)
        with self.assertRaises(MappingAmbiguity):split_payload(payload,self.placements,detect_direction='false')
    def test_real_ink_in_declared_white_moat_rejected(self):
        path=Path(self.parent['image_path']);image=Image.open(path);ImageDraw.Draw(image).point((2,2),fill='black');image.save(path)
        with self.assertRaisesRegex(MappingAmbiguity,'source ink'):verify_white_moats(self.parent,self.placements)


if __name__=='__main__':unittest.main(verbosity=2)
