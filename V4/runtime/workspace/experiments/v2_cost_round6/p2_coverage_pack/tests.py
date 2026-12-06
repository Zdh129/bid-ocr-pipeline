from __future__ import annotations
from pathlib import Path
import unittest

from ocr_suite.core import engine as E
from .materialize import split_P2_payload,MappingAmbiguity


class P2MappingTests(unittest.TestCase):
    def placements(self):
        return [{'source_key':'a','mosaic_box':[32,32,132,132]}, {'source_key':'b','mosaic_box':[196,32,296,132]}]
    def word(self,x=31,width=30):
        return {'words':'≥1','location':{'left':x,'top':45,'width':width,'height':10},
                'chars':[{'char':'≥','location':{'left':x,'top':45,'width':10,'height':10}}, {'char':'1','location':{'left':x+10,'top':45,'width':20,'height':10}}],
                'probability':{'average':.9876}}
    def test_unique_white_moat_preserves_negative_local_geometry_and_actual_probability(self):
        result=split_P2_payload({'words_result':[self.word()]},self.placements())
        word=result['a']['words_result'][0]
        self.assertEqual(word['location']['left'],-1);self.assertEqual(word['probability']['average'],.9876)
    def test_spanning_tile_word_fails_closed(self):
        with self.assertRaises(MappingAmbiguity):split_P2_payload({'words_result':[self.word(x=100,width=140)]},self.placements())
    def test_nonzero_global_rotation_is_not_trusted_even_when_requested_false(self):
        with self.assertRaises(MappingAmbiguity):split_P2_payload({'words_result':[self.word()],'direction':1},self.placements())
    def test_unrecognized_empty_success_is_retained_as_actual_empty_not_fabricated_source_words(self):
        result=split_P2_payload({'words_result':[],'direction':0},self.placements())
        self.assertEqual(result['a']['words_result'],[]);self.assertEqual(result['b']['words_result'],[])


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(P2MappingTests))
    E.write_json(Path(__file__).resolve().parents[3]/'test_run/v2_cost_round6/p2_coverage_pack/unit_tests.json',{'status':'passed' if result.wasSuccessful() else 'failed','tests':result.testsRun,'new_API_calls':0})
    if not result.wasSuccessful():raise SystemExit(1)
