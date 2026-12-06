import unittest
from .sequential_gate import geometry

class SequentialGeometry(unittest.TestCase):
    def raw(self,direction,h,w):return {'direction':direction,'words_result':[{'words':'甲乙ABC123','location':{'height':h,'width':w}}]}
    def test_quarterturn_vertical_with_real_missing_has_gap(self):self.assertTrue(geometry(self.raw(1,300,20),2)['quarter_turn_dominant_vertical_source_gap'])
    def test_rotation_alone_not_enough(self):self.assertFalse(geometry(self.raw(1,20,300),2)['quarter_turn_dominant_vertical_source_gap'])
    def test_vertical_alone_not_enough(self):self.assertFalse(geometry(self.raw(0,300,20),2)['quarter_turn_dominant_vertical_source_gap'])
    def test_no_actual_cv_gap_no_coverage(self):self.assertFalse(geometry(self.raw(3,300,20),0)['quarter_turn_dominant_vertical_source_gap'])
    def test_missing_direction_not_inferred(self):self.assertFalse(geometry(self.raw(None,300,20),2)['quarter_turn_dominant_vertical_source_gap'])

if __name__=='__main__':unittest.main()
