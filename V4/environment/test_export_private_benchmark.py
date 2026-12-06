"""Synthetic data-only tests; no tender files, models, credentials or network."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import export_private_benchmark as E


def main():
    base=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='exporter_selftest_') as td:
        temp=Path(td).resolve();root=temp/'study';root.mkdir();run=temp/'complete';run.mkdir()
        for name in E.SEEDS:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('' if p.suffix=='.jsonl' else '{}')
        original=b'%PDF fixture bytes only';digest=__import__('hashlib').sha256(original).hexdigest()
        saved=root/E.PORTABLE/(digest+'.pdf');saved.parent.mkdir(parents=True);saved.write_bytes(original)
        image=root/'test_materials/raster.png';image.write_bytes(b'fixture-not-an-OCR-image')
        E.write(root/'test_run/v2_cost_round7/source_input_manifest.json',{'pages':[{'source_path':str(temp/'gone/source.pdf'),
            'source_sha256':digest,'image_path':str(image),'image_sha256':E.sha(image)}]})
        receipt=root/'test_run/collection/responses/test.json';E.write(receipt,{'response':{'words_result':[]}})
        physical=root/'test_run/v2_cost_round7/acceptance/physical_requests.json'
        def physical_record():E.write(physical,{'test':{'input_path':str(image),'input_sha256':E.sha(image),
            'receipt_path':str(receipt),'receipt_file_sha256':E.sha(receipt)}})
        physical_record()
        secret=root/'.env';secret.write_text('DUMMY_ONLY_NOT_A_REAL_SECRET')
        E.write(root/'test_run/collection/ledger.json',{'requests':{},'unrelated_old_credential_path':str(secret)})
        E.write(root/'test_run/pipeline_contract.json',{'secret_file':str(secret),'html':'<table>not/a/path</table>'})
        E.write(run/'reproduction_report.json',{'status':'historical_benchmark_fresh_local_cached_API_reproduction_complete','synthetic_fixture_only':True})
        plan=E.Planner(root,run).plan();assert plan['export_eligible'] and not plan['missing_required']
        assert len(plan['replay_source_map']['external_paths'])==1
        assert all(not row['path'].endswith(('.env','.py','.onnx')) for row in plan['files'])
        dest=temp/'private';E.export(plan,dest);assert E.verify(dest)['files']==len(plan['files'])
        assert not (dest/'.env').exists()
        assert (dest/'test_run/collection/ledger.json').read_bytes()==(root/'test_run/collection/ledger.json').read_bytes()
        assert E.sha(dest/E.PORTABLE/(digest+'.pdf'))==digest
        receipt.write_text('{"changed":true}');bad=E.Planner(root,run).plan();assert not bad['export_eligible']
        assert any(r.get('reason')=='expected source SHA differs' for r in bad['missing_required'])
        baseline=['missing external source recovered by exact SHA','physical input/receipt SHA bound','seed bytes preserved',
            'credential pointer not copied','HTML not a filesystem path','runtime code/models/venv excluded','private copy SHA verified',
            'ledger bytes exact','changed receipt blocks export']
        E.write(base/'validation/private_exporter_fixture.json',{'schema':'private-exporter-selftest:1.1',
            'created_UTC':datetime.now(timezone.utc).isoformat(),'status':'pass_data_only_export_fixture_and_guards',
            'tests':baseline,'contains_real_tender_data':False,'new_paid_API_calls':0,'exporter_sha256':E.sha(Path(E.__file__)),
            'selftest_sha256':E.sha(Path(__file__))})
        physical_record()
        marker=temp/'NEVER_EXECUTED';producer=root/'test_materials/reconvert_word.py'
        producer.write_text('from pathlib import Path\nPath('+repr(str(marker))+').write_text("executed")\nraise RuntimeError("never run")\n')
        fonts=root/'test_materials/fonts.conf';fonts.write_text('synthetic font metadata')
        packages=root/'test_run/runtime_packages.txt';packages.write_text('synthetic package metadata')
        refs=[{'path':str(p),'sha256':E.sha(p)} for p in [producer,fonts,packages]]
        E.write(run/'D/local_export/original/handoff/pages/SYNTHETIC.json',{'handoff':{'source_page':{'conversion_environment_refs':refs}}})
        # Generated portable aliases are output-relative, not study-root inputs.
        E.write(run/'D/portable_bundle/original/handoff/pages/SYNTHETIC.json',{'handoff':{'source_page':{
            'conversion_environment_refs':[{'path':'artifacts/'+r['sha256']+Path(r['path']).suffix,'sha256':r['sha256']} for r in refs]}}})
        extra=root/'test_materials/not_a_producer.py';extra.write_text('raise RuntimeError("not approved")')
        E.write(root/'test_run/pipeline_contract.json',{'unapproved_python':str(extra)})
        plan=E.Planner(root,run).plan();assert plan['export_eligible'] and plan['opaque_producer_source_evidence_count']==1
        names={r['path'] for r in plan['files']};assert {'test_materials/reconvert_word.py','test_materials/fonts.conf','test_run/runtime_packages.txt'}<=names
        assert 'test_materials/not_a_producer.py' not in names and not any(n.startswith('artifacts/') for n in names)
        row=next(r for r in plan['files'] if r['path']=='test_materials/reconvert_word.py')
        assert row['classification']=='provenance_only_never_execute' and row['runtime_executable'] is False
        dest=temp/'private_with_producer';E.export(plan,dest);assert E.verify(dest)['files']==len(plan['files'])
        copied=dest/'test_materials/reconvert_word.py';assert E.sha(copied)==E.sha(producer) and not copied.stat().st_mode&0o111
        assert not marker.exists()
        producer.write_text('changed producer');bad=E.Planner(root,run).plan();assert not bad['export_eligible']
        checks=['conversion metadata explicitly SHA authorizes producer','producer keeps computed logical path',
            'opaque provenance role and runtime_executable false','all conversion environment refs retained',
            'relative generated bundle aliases excluded','copied producer bytes exact and nonexecutable mode',
            'raise/write producer never executed','other Python source excluded','changed producer SHA blocks export']
        E.write(base/'validation/private_producer_evidence_fixture.json',{'schema':'private-opaque-producer-selftest:1.1',
            'created_UTC':datetime.now(timezone.utc).isoformat(),'status':'pass_producer_evidence_is_hash_bound_nonexecuted_private_data',
            'checks':checks,'contains_real_tender_data':False,'new_paid_API_calls':0,'exporter_sha256':E.sha(Path(E.__file__)),
            'selftest_sha256':E.sha(Path(__file__))})
        print({'baseline_tests':len(baseline),'producer_tests':len(checks),'paid_API_calls':0})


if __name__=='__main__':main()
