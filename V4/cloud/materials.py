"""Fresh source ingestion; original sources remain immutable and hash-bound."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import stat
import zipfile

PDF = {'.pdf'}
IMAGES = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp'}
OFFICE = {'.doc', '.docx', '.odt', '.rtf', '.xls', '.xlsx', '.ppt', '.pptx'}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def ingest(input_path, out_dir, dpi=200, *, soffice=None):
    """Return a V2-compatible page manifest for a file or source directory.

    Source pages are complete physical pages, not benchmark-selected page IDs.
    Office numbers explicitly refer to the retained local PDF conversion.
    New rendering is not a claim to reproduce an older renderer pixel-for-pixel.
    """
    import pymupdf as fitz
    from PIL import Image
    source, out = Path(input_path).expanduser().resolve(), Path(out_dir).resolve()
    if not source.exists():
        raise FileNotFoundError('Input source does not exist')
    if out.exists():
        raise ValueError('Ingestion requires a fresh output directory')
    if source.is_file() and source.suffix.lower() == '.zip':
        out.parent.mkdir(parents=True, exist_ok=True)
        archive_hash = sha(source)
        with tempfile.TemporaryDirectory(prefix='zip_ingest_', dir=str(out.parent)) as staging:
            extracted = Path(staging)
            with zipfile.ZipFile(source) as archive:
                infos = archive.infolist()
                if len(infos) > 10000 or sum(i.file_size for i in infos) > 2 * 1024**3:
                    raise ValueError('ZIP exceeds10000 entries or2GiB decompressed limit')
                seen = set()
                for info in infos:
                    name = info.filename.replace('\\', '/')
                    relative = Path(name)
                    if relative.is_absolute() or '..' in relative.parts or stat.S_ISLNK(info.external_attr >> 16):
                        raise ValueError('ZIP traversal/symlink member rejected')
                    target = (extracted / relative).resolve()
                    if not target.is_relative_to(extracted.resolve()) or str(target) in seen:
                        raise ValueError('ZIP escaping or duplicate member rejected')
                    seen.add(str(target))
                    if '__MACOSX' in relative.parts or relative.name.startswith('.'):
                        continue
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info) as stream, target.open('wb') as f:
                            shutil.copyfileobj(stream, f)
            manifest = ingest(extracted, out, dpi, soffice=soffice)
            pages = json.loads(manifest.read_text(encoding='utf-8'))
            for p in pages:
                member = Path(p['source_original_input_path']).relative_to(extracted).as_posix()
                p.update(source_original_input_path=None, source_archive_path=str(source),
                         source_archive_sha256=archive_hash, source_archive_member=member)
            write(manifest, pages)
            details = json.loads((out / 'ingestion.json').read_text(encoding='utf-8'))
            details.update(manifest_sha256=sha(manifest), source_archive_path=str(source), source_archive_sha256=archive_hash)
            write(out / 'ingestion.json', details)
        if sha(source) != archive_hash:
            raise ValueError('Source ZIP changed during ingestion')
        return manifest
    if source.is_dir() and out.is_relative_to(source):
        raise ValueError('Output cannot be inside the input source directory')
    supported = PDF | IMAGES | OFFICE
    if source.is_file():
        paths = [source]
        if source.suffix.lower() not in supported:
            raise ValueError('Unsupported input type')
    else:
        paths = sorted((p.resolve() for p in source.rglob('*') if p.is_file() and p.suffix.lower() in supported), key=str)
    if not paths:
        raise ValueError('No supported source files')
    if not isinstance(dpi, int) or not 72 <= dpi <= 600:
        raise ValueError('DPI must be an integer in72..600')
    out.mkdir(parents=True)
    pages, inventory = [], []
    for number, original in enumerate(paths, 1):
        file_id = 'F' + str(number).zfill(3)
        source_hash = sha(original)
        suffix = original.suffix.lower()
        folder = out / 'source' / file_id
        folder.mkdir(parents=True)
        retained = folder / ('original' + suffix)
        shutil.copy2(original, retained)
        if sha(retained) != source_hash:
            raise ValueError('Source copy differs')
        pdf_path, kind = None, 'pdf'
        if suffix in OFFICE:
            kind = 'office'
            exe = soffice or os.environ.get('OCR_SOFFICE') or shutil.which('soffice')
            if not exe:
                mac = Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')
                exe = str(mac) if mac.is_file() else None
            if not exe:
                raise RuntimeError('Office input requires LibreOffice; set OCR_SOFFICE to its executable')
            with tempfile.TemporaryDirectory(prefix='office_profile_', dir=str(out)) as profile:
                subprocess.run([exe, '-env:UserInstallation=' + Path(profile).as_uri(), '--headless', '--convert-to', 'pdf', '--outdir', str(folder), str(retained)],
                               check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
            pdf_path = folder / 'original.pdf'
            if not pdf_path.is_file():
                raise ValueError('Office conversion produced no retained PDF')
        elif suffix in PDF:
            pdf_path = retained
        else:
            kind = 'image'
        frames = []
        if pdf_path is not None:
            with fitz.open(pdf_path) as document:
                if document.needs_pass:
                    raise ValueError('Encrypted PDFs require a locally decrypted input')
                for index, page in enumerate(document):
                    raster = out / 'renders' / file_id / ('page-' + str(index + 1).zfill(4) + '.png')
                    raster.parent.mkdir(parents=True, exist_ok=True)
                    pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=fitz.csRGB)
                    pix.save(raster)
                    frames.append((index + 1, raster, pix.width, pix.height, len(''.join(page.get_text().split())), len(page.get_images(full=True))))
        else:
            with Image.open(retained) as source_image:
                for index in range(getattr(source_image, 'n_frames', 1)):
                    source_image.seek(index)
                    im = source_image.convert('RGB')
                    raster = out / 'renders' / file_id / ('page-' + str(index + 1).zfill(4) + '.png')
                    raster.parent.mkdir(parents=True, exist_ok=True)
                    im.save(raster)
                    frames.append((index + 1, raster, im.width, im.height, 0, 1))
        for page_number, raster, width, height, native_chars, image_count in frames:
            pages.append({'page_id': file_id + '_P' + str(page_number).zfill(3), 'file_id': file_id,
                'source_path': str(retained), 'source_original_input_path': str(original), 'source_sha256': source_hash,
                'source_type': kind, 'pdf_path': str(pdf_path) if pdf_path else None,
                'pdf_sha256': sha(pdf_path) if pdf_path else None, 'page_number': page_number,
                'original_page_number': page_number,
                'page_number_basis': 'local_office_render_page' if kind == 'office' else ('original_pdf_page' if kind == 'pdf' else 'original_image_frame'),
                'native_text_nonspace_chars': native_chars, 'image_count': image_count,
                'raster_path': str(raster), 'raster_dpi': dpi, 'width_px': width, 'height_px': height,
                'raster_sha256': sha(raster), 'render_status': 'success', 'render_source_sha256': sha(pdf_path) if pdf_path else source_hash,
                'ground_truth_status': 'not_provided'})
        inventory.append({'file_id': file_id, 'source_path': str(retained), 'source_sha256': source_hash,
                          'source_type': kind, 'pdf_path': str(pdf_path) if pdf_path else None, 'page_count': len(frames)})
        if sha(original) != source_hash:
            raise ValueError('Original source changed during ingestion')
    manifest = out / 'page_manifest.json'
    write(manifest, pages)
    write(out / 'inventory.json', inventory)
    write(out / 'ingestion.json', {'sources': len(inventory), 'pages': len(pages), 'dpi': dpi,
        'manifest_sha256': sha(manifest), 'render_engine': 'PyMuPDF', 'historical_pixel_equivalence_claimed': False,
        'source_files_mutated': False, 'API_calls': 0})
    return manifest
