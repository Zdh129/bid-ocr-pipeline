from __future__ import annotations
import copy
import unittest
from ocr_suite.core import engine as E
from . import confidence_bound_v3 as V


class ProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        E.prepare_modules(Path(__file__).resolve().parents[3]/"repo_fixed")
        from baidu_ocr.postprocess import reread
        cls.R = reread
        assert E.sha(reread.__file__) == V.PROTOCOL["frozen_reread_module_sha256"]
    def block(self, text, identifier="b1"):
        return {"id":identifier,"page":1,"type":"paragraph","bbox":[0,0,100,100],"text":text}
    def unit(self, text, pa=.99, identifier="u1"):
        return {"id":identifier,"page":1,"a_text":text,"pa":pa,"center_pt":[50,50],"box_px":[10,10,200,30]}
    def proof(self, u, blocks, strips=None):
        return V.decide_unit(u,{"F1_possible_block_ids":[b["id"] for b in blocks],"S6_possible_strip_boxes":strips or []},
                             {b["id"]:b for b in blocks},norm=self.R.norm,best_window=self.R.best_window)
    def assert_no_change_for_future_outcomes(self, blocks, units):
        for result in ("", "unrelated", "abcde", "xyz", units[0]["a_text"]):
            for pr in (None,0,.5,.949,.95,.999,1):
                doc={"blocks":copy.deepcopy(blocks)};before=copy.deepcopy(doc)
                values=[{**u,"r_text":result,"pr":pr} for u in units]
                self.R.apply(doc,values,[]);self.assertEqual(doc,before)
    def test_below_similarity_noop_independent_of_pa(self):
        blocks=[self.block("abcde")];u=self.unit("XYZXY",pa=.1)
        self.assertTrue(self.proof(u,blocks)["safe_to_skip_under_contract"])
        self.assert_no_change_for_future_outcomes(blocks,[u])
    def test_first_of_overlapping_targets_is_the_actual_consumer(self):
        blocks=[self.block("abcde"),self.block("wrong", "b2")];u=self.unit("abcde")
        p=self.proof(u,blocks)
        self.assertEqual(p["F1_target_block_id"],"b1");self.assertTrue(p["safe_to_skip_under_contract"])
        self.assert_no_change_for_future_outcomes(blocks,[u])
    def test_later_exact_target_cannot_hide_first_target_R_a_adoption(self):
        blocks=[self.block("abXde"),self.block("abcde","b2")];u=self.unit("abcde")
        self.assertFalse(self.proof(u,blocks)["safe_to_skip_under_contract"])
        doc={"blocks":copy.deepcopy(blocks)};self.assertEqual(self.R.apply(doc,[{**u,"r_text":"abcde","pr":.99}],[]),1)
    def test_pa_below_951_not_proven_even_with_same_text(self):
        blocks=[self.block("abcde")];u=self.unit("abcde",.95)
        self.assertFalse(self.proof(u,blocks)["safe_to_skip_under_contract"])
        doc={"blocks":copy.deepcopy(blocks)};self.assertEqual(self.R.apply(doc,[{**u,"r_text":"abXde","pr":1}],[]),1)
    def test_S6_always_blocks_elimination(self):
        self.assertFalse(self.proof(self.unit("XYZXY",.1),[self.block("abcde")],[[0,0,10,100]])["safe_to_skip_under_contract"])
    def test_no_F1_target_true_noop(self):
        u=self.unit("XYZXY",.1)
        self.assertTrue(self.proof(u,[])["safe_to_skip_under_contract"])
        self.assert_no_change_for_future_outcomes([], [u])
    def test_whole_page_induction_when_every_unit_noop(self):
        blocks=[self.block("abcde")];units=[self.unit("XYZXY",.1,"u1"),self.unit("abcde",.99,"u2")]
        self.assertTrue(all(self.proof(u,blocks)["safe_to_skip_under_contract"] for u in units))
        self.assert_no_change_for_future_outcomes(blocks,units)
    def test_prior_mutation_can_invalidate_later_low_ratio_so_retain_whole_page(self):
        blocks=[self.block("abcde")];a=self.unit("abcde",.5,"u1");b=self.unit("abXYY",.1,"u2")
        self.assertFalse(self.proof(a,blocks)["safe_to_skip_under_contract"])
        self.assertTrue(self.proof(b,blocks)["safe_to_skip_under_contract"])
        doc={"blocks":copy.deepcopy(blocks)}
        n=self.R.apply(doc,[{**a,"r_text":"abXde","pr":.99},{**b,"r_text":"abXYY","pr":.99}],[])
        self.assertEqual(n,2)


if __name__=="__main__":unittest.main()
