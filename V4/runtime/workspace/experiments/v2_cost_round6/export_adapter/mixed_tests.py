"""Meaningful pre-read, source-integrity and alias negatives for mixed export."""
from __future__ import annotations
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import mixed as M
from ocr_suite.core.request_cache import LedgerReceiptCache,json_hash,request_identity


class MixedGateTests(unittest.TestCase):
    def setUp(self):
        self.segment={'tag':'fixture','page_map':{'1':'fixture_P001','2':'fixture_P002','3':'fixture_P003'}}
        self.requests=[{'request_id':f'fixture_orig_scheme_a_p{q:04}','kind':'scheme_a_main','endpoint':'accurate','file_id':'fixture','page':q,'input_sha256':hashlib.sha256(str(q).encode()).hexdigest(),'params':{}} for q in (1,2,3)]
        cov={'request_id':'fixture_orig_scheme_a_p01_retry','kind':'coverage_retry','endpoint':'accurate','segment':'fixture','page':1,'input_sha256':'e'*64,'params':{}}
        self.requests.append(cov);self.sources={cov['request_id']:{'scheme_a':'orig_scheme_a'}}
        self.steps={'S6_竖排融合':{'1':{'sections':[{'text':'姓名张三2025'}]},'2':{'sections':[{'text':'完整'}]},'3':{'sections':[{'text':'税收完税证明'}]}}}
        self.pages={'fixture_P001':{'sections':[{'text':'姓名2025'}]},'fixture_P002':{'sections':[{'text':'完整'}]},'fixture_P003':{'sections':[{'text':'税收完税证明'}]}}
        common={'gate_kind':'all_alnum_or_tax','selection_reads_original_observation':False,'selection_reads_old_final_or_reference':False}
        decisions={'1':{**common,'selected':True,'deleted_character_counts':{'张':1,'三':1},'actual_S6_tax_form_consumer':False},
                   '2':{**common,'selected':False,'deleted_character_counts':{},'actual_S6_tax_form_consumer':False},
                   '3':{**common,'selected':True,'deleted_character_counts':{},'actual_S6_tax_form_consumer':True}}
        planned=[self.requests[0],self.requests[3],self.requests[2]]
        self.doc={'page_map':self.segment['page_map'],'recovery_mode':'main_plus_coverage','decisions':decisions,
                  'planned_original_requests':[{'request_id':r['request_id'],'key':M.G.identity(r)[0]} for r in planned]}
    def verify(self):
        return M.verify_gate_data(self.doc,self.segment,self.steps,self.pages,'all_alnum_or_tax','main_plus_coverage',self.requests,self.sources,lambda p:'税收完税证明' in ''.join(s['text'] for s in p['sections']))
    def test_real_loss_and_tax_select_while_unchanged_page_does_not(self):
        decisions,allowed=self.verify();self.assertEqual(set(allowed),{'1','3'});self.assertFalse(decisions['2']['selected'])
    def test_pretend_recovery_rejected_before_receipt_access(self):
        self.doc['decisions']['2']['selected']=True
        with patch.object(M.S,'checked_ref',side_effect=AssertionError('Original source read before predicate')) as opened:
            with self.assertRaisesRegex(ValueError,'predicate'):self.verify()
            opened.assert_not_called()
    def test_missing_phase_decision_rejected(self):
        self.doc['decisions'].pop('1')
        with self.assertRaisesRegex(ValueError,'predicate'):self.verify()
    def test_extra_original_request_not_admitted(self):
        self.doc['planned_original_requests'].append({'request_id':self.requests[1]['request_id'],'key':M.G.identity(self.requests[1])[0]})
        with self.assertRaisesRegex(ValueError,'request plan'):self.verify()
    def test_predicate_denies_hidden_reference_read_flag(self):
        self.doc['decisions']['1']['selection_reads_old_final_or_reference']=True
        with self.assertRaisesRegex(ValueError,'predicate'):self.verify()


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        M.S.OUT.mkdir(parents=True,exist_ok=True);self.temp=tempfile.TemporaryDirectory(dir=M.S.OUT,prefix='mixed_fixture_');self.root=Path(self.temp.name)
        image=self.root/'image.png';image.write_bytes(b'exact submitted fixture bytes')
        self.request={'request_id':'fixture_orig_scheme_a_p0001','kind':'scheme_a_main','endpoint':'accurate','image_path':str(image),'canonical_image_path':str(image),
            'input_sha256':M.S.sha(image),'canonical_sha256':M.S.sha(image),'scale_to_canonical':{'x':1,'y':1},'params':{'probability':'true'}}
        key,identity=request_identity(self.request);self.key=key;self.receipt=self.root/'responses'/(key+'.json');self.receipt.parent.mkdir()
        payload={'words_result':[{'words':'周浪','location':{'left':1,'top':2,'width':3,'height':4},'probability':{'average':.73},'chars':[{'char':'周','probability':.65}]}]}
        M.S.write(self.receipt,{'identity':identity,'payload':payload,'payload_sha256':json_hash(payload)})
        M.S.write(self.root/'ledger.json',{'requests':{key:{**identity,'status':'success','response_sha256':json_hash(payload)}}})
        self.descriptor={'request_id':self.request['request_id'],'request_key_sha256':key,'endpoint':'accurate','receipt_file':M.S.ref(self.receipt),
            'input_file':M.S.ref(image),'canonical_input_file':M.S.ref(image),'scale_to_canonical':{'x':1,'y':1},'params':{'probability':'true'}}
        self.cache=LedgerReceiptCache(self.root)
    def tearDown(self):self.temp.cleanup()
    def verify(self,descriptor=None):return M.verify_descriptor(self.descriptor if descriptor is None else descriptor,self.request,self.root,self.cache)
    def test_real_probabilities_preserved(self):
        actual=self.verify();self.assertEqual(actual['words_result'][0]['probability']['average'],.73);self.assertEqual(actual['words_result'][0]['chars'][0]['probability'],.65)
    def test_missing_descriptor_rejected_before_original_source_open(self):
        with patch.object(M.S,'checked_ref',side_effect=AssertionError('Source read')) as opened:
            with self.assertRaisesRegex(ValueError,'descriptor missing'):self.verify({})
            opened.assert_not_called()
    def test_wrong_request_identity_rejected_before_original_source_open(self):
        changed=copy.deepcopy(self.descriptor);changed['request_id']='pretend_original'
        with patch.object(M.S,'checked_ref',side_effect=AssertionError('Source read')) as opened:
            with self.assertRaisesRegex(ValueError,'prepared receipt identity'):self.verify(changed)
            opened.assert_not_called()
    def test_changed_receipt_SHA_rejected(self):
        changed=M.S.read(self.receipt);changed['payload']['words_result'][0]['probability']['average']=.99;M.S.write(self.receipt,changed)
        with self.assertRaisesRegex(ValueError,'SHA mismatch'):self.verify()
    def test_changed_input_SHA_rejected(self):
        Path(self.request['image_path']).write_bytes(b'different input')
        with self.assertRaisesRegex(ValueError,'SHA mismatch'):self.verify()


class PhysicalAliasTests(unittest.TestCase):
    def test_same_receipt_cannot_claim_second_independent_main(self):
        record={'actual_P2_request_keys':['a'],'actual_original_request_keys':['a'],'distinct_text_observation_request_keys':['a'],'independent_from_actual_P2':False}
        proof=M.verify_independence(record,{'a'},{'a'},['a','a'])
        self.assertEqual(proof['distinct_whole_page_main_request_count'],1)
        record['independent_from_actual_P2']=True
        with self.assertRaisesRegex(ValueError,'falsely declared independent'):M.verify_independence(record,{'a'},{'a'},['a','a'])
    def test_unique_coverage_allows_extra_alternative_without_two_distinct_main_requests(self):
        record={'actual_P2_request_keys':['a','b'],'actual_original_request_keys':['a','c'],'distinct_text_observation_request_keys':['a','b','c'],'independent_from_actual_P2':True}
        proof=M.verify_independence(record,{'a','b'},{'a','c'},['a','a'])
        self.assertEqual(proof['distinct_whole_page_main_request_count'],1);self.assertEqual(proof['distinct_text_observation_request_count'],3)
    def test_page_policy_controls_original_observation_and_context_restores(self):
        folder=Path('/fixture/original');p2=Path('/fixture/P2');policies={(folder,1):M.ACTUAL,(folder,2):M.DERIVED,(p2,1):'actual_P2',(p2,2):'actual_P2'}
        def raw(inputs,path,q,variant):return [{'variant':variant,'source_role':'main'}]
        with patch.object(M.base,'_observations',side_effect=raw) as stable:
            with M.observations({},policies,{}):
                self.assertEqual(M.base._observations(None,folder,2,'original'),[])
                self.assertEqual(M.base._observations(None,folder,1,'original')[0]['variant'],'original')
                self.assertEqual(M.base._observations(None,p2,2,'P2_processed')[0]['variant'],'P2_processed')
                with self.assertRaisesRegex(ValueError,'Unvalidated'):M.base._observations(None,folder,3,'original')
            self.assertIs(M.base._observations,stable)


if __name__=='__main__':unittest.main(verbosity=2)
