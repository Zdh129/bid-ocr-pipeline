from __future__ import annotations
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .run import deny_original_raw,transform,one_P2_alternative
from ocr_suite.core import engine as E


class SharedViewContracts(unittest.TestCase):
    def test_all_standard_text_read_paths_block_original_before_read(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'raw/main.json';path.parent.mkdir();path.write_text('must not read')
            with deny_original_raw([path.parent]) as denied:
                for read in [lambda:path.read_text(),lambda:open(path).read(),lambda:io.open(path).read()]:
                    with self.assertRaises(RuntimeError):read()
            self.assertEqual(len(denied),3)
    def test_allowed_P2_read_still_works(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);p2=root/'p2.json';p2.write_text('actual P2')
            with deny_original_raw([root/'orig/raw']) as denied:self.assertEqual(p2.read_text(),'actual P2')
            self.assertEqual(denied,[])
    def test_transform_maps_every_geometry_but_never_probability_or_text(self):
        value={'words':'A1','location':{'left':3,'top':5,'width':7,'height':9},'probability':{'average':.91,'min':.72},
               'chars':[{'char':'A','location':{'left':3,'top':5,'width':2,'height':9}}],
               'vertexes_location':[{'x':3,'y':5}],'finegrained_vertexes_location':[{'x':3,'y':5}]}
        result=transform(value,2,.5)
        self.assertEqual(result['location'],{'left':6,'top':2,'width':14,'height':4})
        self.assertEqual(result['chars'][0]['location']['left'],6)
        self.assertEqual(result['vertexes_location'],[{'x':6,'y':2}])
        self.assertEqual(result['finegrained_vertexes_location'],[{'x':6,'y':2}])
        self.assertEqual(result['probability'],value['probability']);self.assertEqual(result['words'],value['words'])
        self.assertEqual(value['location']['left'],3)
    def test_identity_transform_is_exact_for_integer_API_boxes(self):
        v={'location':{'left':11,'top':17,'width':31,'height':49},'chars':[{'char':'x','location':{'left':11,'top':17,'width':31,'height':49}}]}
        self.assertEqual(transform(v,1,1),v)
    def test_shared_third_alternative_is_not_independent_evidence(self):
        E.prepare_modules(Path(__file__).resolve().parents[3]/'repo_fixed')
        import consistency_check as C
        observed=[]
        def actual(pred,alts_of=None,reread=None):observed.extend(alts_of('1'));return pred,{}
        with patch.object(C,'check_pred',actual):
            with one_P2_alternative() as audit:
                C.check_pred({'1':{}},lambda page:['P2 actual','fused C','same P2 derived view'])
        self.assertEqual(observed,['P2 actual','fused C'])
        self.assertTrue(audit[0]['shared_P2_not_second_independent_vote'])


if __name__=='__main__':unittest.main()
