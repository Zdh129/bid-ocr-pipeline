"""Explicit pixel-to-point output basis; no claim about intrinsic image DPI.

The original PNG F13 declares no physical DPI. All active geometry is pixel
based and unchanged. This new immutable variant declares a formal 200-dpi
coordinate basis only, consistent with the suite coordinate contract.
"""
from pathlib import Path
from datetime import datetime,timezone
import copy
from paid_B_geometry import BASE,read,sha,write

def main():
    declaration={'declared_utc':datetime.now(timezone.utc).isoformat(),'coordinate_basis_dpi':200,
                 'meaning':'Formal px-to-pt conversion basis only; not physical/intrinsic PNG DPI.',
                 'intrinsic_image_dpi':'unknown','source_pixels_resampled':False,'any_bbox_or_affine_changed':False,
                 'basis':'Existing suite formal coordinate convention, confirmed by independent geometry acceptance; original F13 PNG manifest raster_dpi remains null.'}
    dep=BASE/'raw_B_geometry_v2/coordinate_basis_declaration.json';write(dep,declaration)
    for base in [BASE,BASE/'tiles_2048_overlap128_v1']:
        folder=base/'paid_B_geometry_v2_raw_frame';cp=folder/'candidate.jsonl';rows=[];changes=[]
        for line in cp.read_text().splitlines():
            row=__import__('json').loads(line)
            hp=Path(row['handoff_page_ref']['path']);ho=read(hp)
            image=ho['handoff']['canonical_image']
            if image.get('coordinate_basis_dpi') is None:
                changed=copy.deepcopy(ho);changed['handoff']['canonical_image']['coordinate_basis_dpi']=200
                changed['handoff']['canonical_image']['coordinate_basis_declaration_ref']={'path':str(dep),'sha256':sha(dep)}
                np=folder/'coordinate_basis_declared/handoff_pages'/hp.name;write(np,changed)
                row['handoff_page_ref']={'path':str(np),'sha256':sha(np)}
                row['coordinate_basis_declaration_ref']={'path':str(dep),'sha256':sha(dep)}
                changes.append({'page_id':row['page_id'],'prior_handoff_sha256':sha(hp),'new_handoff_sha256':sha(np)})
            rows.append(row)
        out=folder/'candidate_coordinate_basis_declared.jsonl'
        with out.open('x',encoding='utf8') as f:
            for row in rows:f.write(__import__('json').dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
        write(folder/'coordinate_basis_declared/freeze.json',{'input_candidate_sha256':sha(cp),'new_candidate_sha256':sha(out),
              'declaration_ref':{'path':str(dep),'sha256':sha(dep)},'changes':changes,'all_body_text_seals_tables_affines_unchanged':True,
              'seven_nonquarter_uncertain_frames_preserved':True,'new_API_calls':0,'code_sha256':sha(__file__)})
        assert len(changes)==1 and changes[0]['page_id']=='F13_P001'
        print(out)
if __name__=='__main__':main()
