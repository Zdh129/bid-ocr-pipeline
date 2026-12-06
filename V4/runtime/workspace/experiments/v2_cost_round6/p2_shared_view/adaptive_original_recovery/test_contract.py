import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from .run import select,GatedReceipts,independent_alternatives
from ocr_suite.core import engine as E


class RiskGateContract(unittest.TestCase):
    def page(self,text):return {'sections':[{'text':text}]}
    def test_counter_retains_duplicates_and_ignores_order(self):
        self.assertTrue(select(self.page('甲甲A'),self.page('甲A'),'critical_or_tax',lambda p:False)['selected'])
        self.assertFalse(select(self.page('甲乙'),self.page('乙甲'),'critical_or_tax',lambda p:False)['selected'])
    def test_ascii_and_tax_are_preregistered_independent_predicates(self):
        self.assertFalse(select(self.page('A'),self.page(''),'critical_or_tax',lambda p:False)['selected'])
        self.assertTrue(select(self.page('A'),self.page(''),'all_alnum_or_tax',lambda p:False)['selected'])
        self.assertTrue(select(self.page('同文'),self.page('同文'),'critical_or_tax',lambda p:True)['selected'])
    def test_receipt_is_never_opened_without_gate_or_after_gate_change(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'gate.json';f.write_text('{}');r=GatedReceipts(d,f,[])
            with patch('ocr_suite.core.u_gate.identity',return_value=('not_allowed',{})),patch.object(r.cache,'get_request') as read:
                with self.assertRaises(ValueError):r.get({})
                read.assert_not_called()
            f.write_text('{"changed":true}')
            with self.assertRaises(ValueError):r.get({})
    def test_only_independent_actual_original_retains_third_alternative(self):
        E.prepare_modules(Path(__file__).resolve().parents[4]/'repo_fixed')
        import consistency_check as C
        seen=[]
        def actual(pred,alts_of,reread):
            seen.extend([alts_of('1'),alts_of('2')]);return pred,{}
        with patch.object(C,'check_pred',actual),independent_alternatives({'2'}):C.check_pred({},lambda p:['P2','C','original'])
        self.assertEqual(seen,[['P2','C'],['P2','C','original']])


if __name__=='__main__':unittest.main()
