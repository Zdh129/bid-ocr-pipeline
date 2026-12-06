"""Offline negative tests for source-honest shared-P2 observation export."""
from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest

from . import shared as S


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        S.OUT.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='synthetic_',dir=S.OUT)
        self.root=Path(self.temp.name)
        self.original=self.root/'derived_original_consumer'
        self.p2=self.root/'actual_p2'
        for folder in (self.original,self.p2):
            (folder/'raw').mkdir(parents=True)
            (folder/'image.png').write_bytes(b'fixture bytes, not a real source image')
        self.words=[{'words':'A≥0.5','location':{'left':11,'top':13,'width':19,'height':7},
            'probability':{'average':0.81,'min':0.72,'variance':0.0001},
            'chars':[{'char':'≥','location':{'left':15,'top':13,'width':4,'height':7},'probability':0.72}],
            'vertexes_location':[{'x':11,'y':13},{'x':30,'y':20}]}]
        S.write(self.p2/'raw/p01_main_accurate.json',{'words_result':self.words})
        self.declaration={'provider':'Baidu_accurate_P2','source_view':'p2_scheme_a',
            'actual_main_request_id':'fixture_p2_scheme_a_p0001','actual_main_request_key_sha256':'0'*64,
            'actual_P2_raw_file':S.ref(self.p2/'raw/p01_main_accurate.json'),
            'actual_P2_retry_mapped_file':None,'actual_coverage_identity':None,
            'P2_canonical_to_original_canonical':{'scale_x':2,'scale_y':3,'translation_x':0,'translation_y':0,'via':'common_PDF_pt'},
            'independent_observation_count':1,'original_image_ref_role':'source_geometry_only_not_OCR_input'}
        p2page={'page':1,'width_pdf':100,'height_pdf':200,'width_px':100,'height_px':200,
                'route':{'api':'accurate'},'image_ref':str(self.p2/'image.png')}
        originalpage={**p2page,'width_px':200,'height_px':600,'image_ref':str(self.original/'image.png'),
                      'shared_observation':self.declaration}
        self.summary={'observation_policy':S.POLICY,'independent_observation_count':1,
                      'original_A_API_requests':0,'original_coverage_API_requests':0,'pages':[originalpage]}
        S.write(self.original/'call_summary.json',self.summary)
        S.write(self.p2/'call_summary.json',{'pages':[p2page]})
        S.write(self.original/'raw/p01_main_accurate.json',{'words_result':S.transformed(self.words,2,3),
            '_observation_policy':S.POLICY,'_shared_P2_observation':self.declaration})

    def tearDown(self):self.temp.cleanup()
    def validate(self):return S.validate_page(self.original,self.p2,1)
    def save_summary(self):S.write(self.original/'call_summary.json',self.summary)

    def test_honest_one_observation(self):
        value=self.validate()
        self.assertEqual(value['independent_whole_page_observations'],1)
        self.assertEqual(S.read(value['derived_original_main']['path'])['words_result'][0]['chars'][0]['probability'],0.72)

    def test_source_sha_change_rejected(self):
        S.write(self.p2/'raw/p01_main_accurate.json',{'words_result':self.words+[],'mutated':True})
        with self.assertRaisesRegex(ValueError,'SHA mismatch'):self.validate()

    def test_missing_actual_P2_rejected(self):
        (self.p2/'raw/p01_main_accurate.json').unlink()
        with self.assertRaises((ValueError,FileNotFoundError)):self.validate()

    def test_fake_independence_rejected(self):
        self.summary['pages'][0]['shared_observation']['independent_observation_count']=2
        self.save_summary()
        with self.assertRaisesRegex(ValueError,'declaration'):self.validate()

    def test_fake_original_API_rejected(self):
        self.summary['original_A_API_requests']=1;self.save_summary()
        with self.assertRaisesRegex(ValueError,'original API requests'):self.validate()

    def test_wrong_transform_rejected(self):
        self.summary['pages'][0]['shared_observation']['P2_canonical_to_original_canonical']['scale_x']=1
        self.save_summary()
        with self.assertRaisesRegex(ValueError,'transform differs'):self.validate()

    def test_text_probability_and_char_geometry_changes_rejected(self):
        path=self.original/'raw/p01_main_accurate.json';original=S.read(path)
        for mutation in ('text','probability','char_geometry'):
            with self.subTest(mutation=mutation):
                raw=copy.deepcopy(original)
                if mutation=='text':raw['words_result'][0]['words']='A≤0.5'
                if mutation=='probability':raw['words_result'][0]['probability']['average']=0.99
                if mutation=='char_geometry':raw['words_result'][0]['chars'][0]['location']['left']+=1
                S.write(path,raw)
                with self.assertRaisesRegex(ValueError,'differ from the real P2'):self.validate()

    def test_undeclared_coverage_rejected(self):
        S.write(self.original/'raw/p01_retry_mapped.json',self.words)
        with self.assertRaisesRegex(ValueError,'without a declared actual source'):self.validate()

    def test_validated_coverage_maps_and_exports_real_endpoint(self):
        actual_retry=self.p2/'raw/p01_retry_mapped.json';S.write(actual_retry,self.words)
        S.write(self.original/'raw/p01_retry_mapped.json',S.transformed(self.words,2,3))
        self.declaration['actual_P2_retry_mapped_file']=S.ref(actual_retry)
        self.declaration['actual_coverage_identity']={'request_id':'coverage_fixture','request_key_sha256':'1'*64}
        self.save_summary()
        derived=S.read(self.original/'raw/p01_main_accurate.json');derived['_shared_P2_observation']=copy.deepcopy(self.declaration)
        S.write(self.original/'raw/p01_main_accurate.json',derived)
        row=self.validate();row['actual_coverage_request']={'endpoint':'accurate'}
        stable=S.base._observations
        with S.actual_observations_only({self.original.resolve()},{self.p2.resolve()},{'fixture':row}):
            self.assertEqual(S.base._observations(S.base._Inputs(),self.original,1,'original'),[])
            observations=S.base._observations(S.base._Inputs(),self.p2,1,'P2_processed')
            self.assertEqual([x['endpoint'] for x in observations],['accurate','accurate'])
            self.assertTrue(all(x['variant']=='P2_processed' for x in observations))
        self.assertIs(S.base._observations,stable)

    def test_patch_restored_after_error_and_unvalidated_folder_rejected(self):
        stable=S.base._observations
        with self.assertRaisesRegex(ValueError,'Unvalidated original'):
            with S.actual_observations_only({self.original.resolve()},{self.p2.resolve()}):
                S.base._observations(S.base._Inputs(),self.root/'unknown',1,'original')
        self.assertIs(S.base._observations,stable)


if __name__=='__main__':unittest.main(verbosity=2)
