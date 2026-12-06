from __future__ import annotations
import math
import unittest
from . import adapter as strict
from . import moat_v2 as M


class MoatGeometry(unittest.TestCase):
    def placements(self):
        return [{"source_key":"a","mosaic_box":[32,32,132,132]},
                {"source_key":"b","mosaic_box":[196,32,296,132]}]
    def word(self,x=31,y=45,w=30,h=10):
        return {"words":"abc","location":{"left":x,"top":y,"width":w,"height":h},
                "chars":[{"char":"a","location":{"left":x,"top":y,"width":10,"height":h}}],
                "vertexes_location":[{"x":x,"y":y},{"x":x+w,"y":y+h}]}
    def payload(self,word):return {"words_result":[word],"direction":0}
    def split(self,word):return M.split_payload(self.payload(word),self.placements(),detect_direction="true")
    def test_realistic_one_pixel_box_padding_is_owned_without_clipping(self):
        result=self.split(self.word())
        self.assertEqual(result['a']['words_result'][0]['location']['left'],-1)
        self.assertEqual(result['a']['words_result'][0]['chars'][0]['location']['left'],-1)
        self.assertEqual(result['a']['words_result'][0]['words'],'abc')
    def test_old_strict_negative_is_preserved(self):
        with self.assertRaises(strict.MappingAmbiguity):strict.split_payload(self.payload(self.word()),self.placements(),detect_direction="true")
    def test_entire_word_spanning_regions_is_blocked(self):
        with self.assertRaises(M.MappingAmbiguity):self.split(self.word(100,45,120))
    def test_char_beyond_halo_blocks_whole_word(self):
        word=self.word(50);word['chars'][0]['location']['left']=165
        with self.assertRaises(M.MappingAmbiguity):self.split(word)
    def test_polygon_beyond_halo_blocks_whole_word(self):
        word=self.word(50);word['vertexes_location'][0]['x']=165
        with self.assertRaises(M.MappingAmbiguity):self.split(word)
    def test_nonzero_global_orientation_is_blocked(self):
        payload=self.payload(self.word(50));payload['direction']=1
        with self.assertRaises(M.MappingAmbiguity):M.split_payload(payload,self.placements(),detect_direction="true")
    def test_overlapping_isolation_regions_are_blocked(self):
        p=self.placements();p[1]['mosaic_box']=[160,32,260,132]
        with self.assertRaises(M.MappingAmbiguity):M.split_payload(self.payload(self.word(50)),p,detect_direction="true")
    def test_nan_in_char_is_blocked(self):
        word=self.word(50);word['chars'][0]['location']['left']=math.nan
        with self.assertRaises(M.MappingAmbiguity):self.split(word)
    def test_unknown_box_or_negative_dimensions_are_blocked(self):
        for word in ({'words':'a'},self.word(50,45,-1)):
            with self.assertRaises(M.MappingAmbiguity):self.split(word)
    def test_second_tile_translation_keeps_actual_probability(self):
        word=self.word(205);word['probability']={'average':.89,'min':.50}
        result=self.split(word)['b']['words_result'][0]
        self.assertEqual(result['location']['left'],9)
        self.assertEqual(result['probability'],word['probability'])


if __name__=='__main__':unittest.main()
