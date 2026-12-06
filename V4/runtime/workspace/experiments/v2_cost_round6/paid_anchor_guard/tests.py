from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ocr_suite.core import engine as E
from .guard import PaidAnchorGuard

ROOT=Path(__file__).resolve().parents[3]


class PaidAnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):E.prepare_modules(ROOT/'repo_fixed')
    def setup_fixture(self,root,pages=1,image=False):
        raster=root/'actual_P2.png';raster.write_bytes(b'explicit synthetic source bytes')
        word={'words':'≥1','location':{'left':10,'top':10,'width':20,'height':10},'chars':[{'char':'≥','location':{'left':10,'top':10,'width':10,'height':10}},{'char':'1','location':{'left':20,'top':10,'width':10,'height':10}}]}
        summary={'pages':[{'page':q,'width_px':100,'height_px':100,'width_pdf':100,'height_pdf':100,'image_ref':str(raster)} for q in range(1,pages+1)]}
        E.write_json(root/'p2/call_summary.json',summary)
        for q in range(1,pages+1):E.write_json(root/'p2/raw'/f'p{q:02d}_main_accurate.json',{'words_result':[word]})
        E.write_json(root/'B.json',{'blocks':[{'type':'image','id':'arbitrary-image','page':1,'bbox':[0,0,100,100]}] if image else []})
        pmap={str(q):f'fixture_{q}' for q in range(1,pages+1)}
        sg={'tag':'fixture','page_map':pmap,'p2_scheme_a':str(root/'p2'),'orig_scheme_a':'DO_NOT_READ_UNPAID_DERIVED_ORIGINAL','orig_b_doc':str(root/'B.json'),'original_view_source_role':'derived_P2'}
        main=[{'request_id':f'P2_{q}','kind':'scheme_a_main','endpoint':'accurate','file_id':'fixture','page':q,'input_sha256':'same-physical-image','canonical_sha256':E.sha(raster),'params':{},'scale_to_canonical':{'x':1,'y':1}} for q in range(1,pages+1)]
        b=[{'request_id':'paidB','kind':'docparser','endpoint':'docparser_standard','file_id':'fixture','input_sha256':'paid-B-fixture','params':{},'page_map':pmap}]
        class FixtureCache:
            def get_request(self,req,verify_input):
                assert verify_input
                return {'pages':[]} if req['endpoint']=='docparser_standard' else {'words_result':[copy.deepcopy(word)]}
        return sg,main,b,FixtureCache
    def construct(self,sg,main,b,cache):
        with patch('experiments.v2_cost_round6.paid_anchor_guard.guard.LedgerReceiptCache',lambda _:cache()):
            return PaidAnchorGuard(sg,p2_main_requests=main,B_requests=b,state_dir='synthetic_fixture')
    def test_derived_original_never_opened_and_not_another_vote(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp));guard=self.construct(sg,m,b,c)
            self.assertFalse(guard.provenance['derived_original_view_opened'])
            self.assertFalse(guard.provenance['derived_original_view_counts_as_second_vote'])
            self.assertEqual(len(guard.paid_keys),2)
    def test_equal_physical_P2_across_page_occurrences_deduplicates_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp),pages=2);guard=self.construct(sg,m,b,c)
            self.assertEqual(len(guard.anchors),2);self.assertEqual(len(guard.paid_keys),2)
    def test_staged_words_cannot_be_changed_while_claiming_paid_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sg,m,b,c=self.setup_fixture(root)
            E.write_json(root/'p2/raw/p01_main_accurate.json',{'words_result':[]})
            with self.assertRaises(ValueError):self.construct(sg,m,b,c)
    def test_every_source_page_needs_actual_paid_B_closure(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp))
            with self.assertRaises(ValueError):self.construct(sg,m,[],c)
    def test_original_coverage_is_not_supported_as_another_paid_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp));guard=self.construct(sg,m,b,c)
            with self.assertRaises(ValueError):guard.decide({'request_id':'x','kind':'coverage_retry','page':1},{'scheme_a':'orig_scheme_a'}, {})
    def test_same_position_math_conflict_falls_back_without_rewriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp));guard=self.construct(sg,m,b,c)
            word={'words':'≌1','location':{'left':10,'top':10,'width':20,'height':10},'chars':[{'char':'≌','location':{'left':10,'top':10,'width':10,'height':10}},{'char':'1','location':{'left':20,'top':10,'width':10,'height':10}}]}
            result=guard.decide({'request_id':'coverage','kind':'coverage_retry','page':1},{'scheme_a':'p2_scheme_a','metas':[{'src':[0,0,100,100],'dst':[0,0,100,100]}],'scale':1},{'words_result':[word]})
            self.assertTrue(result['fallback_whole_same_input_request']);self.assertFalse(result['text_rewritten'])
    def test_full_page_B_image_is_not_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            sg,m,b,c=self.setup_fixture(Path(tmp),image=True);guard=self.construct(sg,m,b,c)
            result=guard.decide({'request_id':'coverage','kind':'coverage_retry','page':1},{'scheme_a':'p2_scheme_a','metas':[{'src':[0,0,100,100],'dst':[0,0,100,100]}],'scale':1},{'words_result':[]})
            self.assertTrue(result['fallback_whole_same_input_request']);self.assertTrue(result['image_intersections'][0]['full_page_background_not_ignored'])


if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PaidAnchorTests))
    E.write_json(ROOT/'test_run/v2_cost_round6/paid_anchor_guard/unit_tests.json',{'status':'passed' if r.wasSuccessful() else 'failed','tests':r.testsRun,'new_API_calls':0})
    if not r.wasSuccessful():raise SystemExit(1)
