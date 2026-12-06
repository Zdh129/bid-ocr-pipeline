"""Offline tests: real source ingestion, mocked HTTP, real ledger/materialization."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from PIL import Image
from . import live_transport as L
from .materials import ingest, sha


class FakeCollector(L.PortableCollector):
    calls = 0
    fail = False

    def post(self, endpoint, suffix, body):
        type(self).calls += 1
        if type(self).fail:
            raise L.C.CollectionError('Synthetic ambiguous POST')
        return {'words_result': [{'words': 'PUBLIC SYNTHETIC ONLY',
                 'location': {'left': 1, 'top': 2, 'width': 3, 'height': 4}}]}


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.image = self.root / 'synthetic.png'
        Image.new('RGB', (100, 100), 'white').save(self.image)
        FakeCollector.calls, FakeCollector.fail = 0, False

    def plan(self, count=1):
        rows = []
        for index in range(count):
            rows.append({'request_id': 'synthetic_' + str(index), 'kind': 'image', 'endpoint': 'general',
                'image_path': str(self.image), 'input_sha256': sha(self.image), 'params': {},
                'scale_to_canonical': {'x': 2.0, 'y': 2.0},
                'api_raw_output': str(self.root / ('raw_' + str(index) + '.json')),
                'canonical_raw_output': str(self.root / ('mapped_' + str(index) + '.json'))})
        target = self.root / 'plan.json'
        target.write_text(json.dumps({'requests': rows}))
        return target

    def test_upload_gate_before_auth_or_reservation(self):
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(self.plan(), self.root / 'state', '.10', False, _collector_factory=FakeCollector)
        self.assertEqual(FakeCollector.calls, 0)
        self.assertFalse((self.root / 'state/ledger.json').exists())

    def test_dedup_cache_and_raw_mapping(self):
        p, state = self.plan(2), self.root / 'state'
        first = L.collect_plan(p, state, '.10', True, _collector_factory=FakeCollector)
        self.assertEqual(FakeCollector.calls, 1)
        self.assertEqual(first['unique_requests'], 1)
        self.assertEqual(first['budget']['committed_cny'], .01)
        raw = json.loads((self.root / 'raw_0.json').read_text())
        mapped = json.loads((self.root / 'mapped_1.json').read_text())
        self.assertEqual(raw['words_result'][0]['location']['width'], 3)
        self.assertEqual(mapped['words_result'][0]['location']['width'], 6)
        again = L.collect_plan(p, state, '.10', False)
        self.assertEqual(again['records'][0]['status'], 'cache_hit')
        self.assertEqual(again['budget'], first['budget'])

    def test_no_unknown_retry(self):
        p, state = self.plan(), self.root / 'state'
        FakeCollector.fail = True
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, state, '.10', True, _collector_factory=FakeCollector)
        record = next(iter(json.loads((state / 'ledger.json').read_text())['requests'].values()))
        self.assertEqual(record['reserved_fen'], 1)
        self.assertEqual(record['status'], 'unknown')
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, state, '.10', True, _collector_factory=FakeCollector)
        self.assertEqual(FakeCollector.calls, 1)

    def test_budget_cannot_reset(self):
        p, state = self.plan(), self.root / 'state'
        L.collect_plan(p, state, '.10', True, _collector_factory=FakeCollector)
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, state, '1.00', True, _collector_factory=FakeCollector)
        self.assertEqual(FakeCollector.calls, 1)

    def test_changed_input_rejected(self):
        p = self.plan()
        self.image.write_bytes(b'changed')
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, self.root / 'state', '.10', True, _collector_factory=FakeCollector)
        self.assertEqual(FakeCollector.calls, 0)

    def test_synthetic_cache_never_becomes_live(self):
        from .mock_transport import collect_plan_fixture
        p, state = self.plan(), self.root / 'synthetic_state'
        result = collect_plan_fixture(p, state, '.10', {'default_image': {'words_result': []}})
        self.assertEqual(result['actual_supplier_API_calls'], 0)
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, state, '.10', False)
        (state / 'simulation.json').unlink()
        with self.assertRaises(L.C.CollectionError):
            L.collect_plan(p, state, '.10', False)

    def test_real_pdf_ingestion_page_identity(self):
        import pymupdf as fitz
        source = self.root / 'PUBLIC_SYNTHETIC.pdf'
        with fitz.open() as pdf:
            for index in range(2):
                page = pdf.new_page(width=220, height=140)
                page.insert_text((12, 24), 'PUBLIC SYNTHETIC PAGE ' + str(index + 1), fontsize=10)
                page.draw_rect(fitz.Rect(20, 45, 200, 120), color=(1, 0, 0), width=1)
            pdf.save(source)
        before = sha(source)
        manifest = ingest(source, self.root / 'materials')
        pages = json.loads(manifest.read_text())
        self.assertEqual(len(pages), 2)
        self.assertEqual([p['page_number'] for p in pages], [1, 2])
        self.assertEqual([p['original_page_number'] for p in pages], [1, 2])
        self.assertEqual(pages[0]['page_number_basis'], 'original_pdf_page')
        self.assertEqual(before, sha(source))
        self.assertTrue(all(sha(p['raster_path']) == p['raster_sha256'] for p in pages))

    def test_zip_input_member_identity(self):
        archive = self.root / 'synthetic.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.write(self.image, 'public/example.png')
        manifest = ingest(archive, self.root / 'unpacked_materials')
        page = json.loads(manifest.read_text())[0]
        self.assertEqual(page['source_archive_member'], 'public/example.png')
        self.assertEqual(page['source_archive_sha256'], sha(archive))
        self.assertTrue(Path(page['source_path']).is_file())

    def test_zip_traversal_rejected(self):
        archive = self.root / 'bad.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('../escape.png', b'disallowed')
        with self.assertRaises(ValueError):
            ingest(archive, self.root / 'bad_materials')
        self.assertFalse((self.root / 'escape.png').exists())


if __name__ == '__main__':
    unittest.main()
