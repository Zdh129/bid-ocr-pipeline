"""Conservative QR foreground-containment boundary tests, no OCR or network."""
from __future__ import annotations
import unittest
import numpy as np
from .plan import decision


class QRContainmentTests(unittest.TestCase):
    def setUp(self):
        self.image=np.full((100,100),255,dtype=np.uint8)
        self.qr=[{'polygon_xy':[[20.,20.],[70.,20.],[70.,70.],[20.,70.]],'bbox_xyxy_pixel_centres':[20.,20.,70.,70.]}]
    def test_every_real_crop_ink_inside_QR_is_candidate(self):
        self.image[25:30,25:30]=0
        self.assertTrue(decision(self.image,[25,25,30,30],self.qr)['no_body_consumer_candidate'])
    def test_extra_real_ink_in_actual_six_pixel_padding_forces_retain(self):
        self.image[25:30,25:30]=0;self.image[25,19]=0
        self.assertFalse(decision(self.image,[25,25,30,30],self.qr)['no_body_consumer_candidate'])
    def test_QR_axis_bbox_overlap_is_insufficient(self):
        diamond=[{'polygon_xy':[[10.,50.],[50.,10.],[90.,50.],[50.,90.]],'bbox_xyxy_pixel_centres':[10.,10.,90.,90.]}]
        self.image[20,20]=0
        self.assertFalse(decision(self.image,[20,20,24,24],diamond)['no_body_consumer_candidate'])
    def test_missing_detected_QR_retains_visible_text(self):
        self.image[25:30,25:30]=0
        self.assertFalse(decision(self.image,[25,25,30,30],[])['no_body_consumer_candidate'])
    def test_no_foreground_never_means_QR(self):
        self.assertFalse(decision(self.image,[25,25,30,30],self.qr)['no_body_consumer_candidate'])
    def test_invalid_source_geometry_rejected(self):
        with self.assertRaises(ValueError):decision(self.image,[-1,25,30,30],self.qr)


if __name__=='__main__':unittest.main(verbosity=2)
