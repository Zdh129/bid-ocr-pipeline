"""Pure numeric geometry helpers vendored from the frozen R5 guard; no file IO."""
import re
import unicodedata

UNIT_WORDS = ("mmHg","mmol/L","mg/L","mL","ml","kg","mg","μg","ug","mm","cm","km","kHz","MHz","Hz",
              "MPa","kPa","Pa","mV","mA","kW","ppm","bar","dB","mol","min","℃","°C","℉","Ω",
              "台","套","只","个","倍","年","月","日","小时","分钟","秒","度","米","千克","克","升","毫升",
              "m","L","l","g","s","h","V","A","W","N","%","‰")
NUMBER = re.compile(r"[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?")
MODEL = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9._/\-]*[A-Za-z])(?=[A-Za-z0-9._/\-]*\d)[A-Za-z][A-Za-z0-9._/\-]*")
OPERATOR = re.compile(r">=|<=|==|[≥≤≧≦<>=≌≈≠±∓×÷]")
UNITS = re.compile("|".join(re.escape(t) for t in sorted(UNIT_WORDS,key=len,reverse=True)))


def norm(text):
    return "".join(unicodedata.normalize("NFKC",text or "").split())


def semantic(text):
    return norm(text).replace(">=","≥").replace("≧","≥").replace("<=","≤").replace("≦","≤").replace("==","=")


def protected_spans(text):
    # Keep lexical whitespace boundaries while scanning, then map offsets to
    # the whitespace-free character stream used by real character boxes.
    text=unicodedata.normalize("NFKC",text or "");out=[];models=list(MODEL.finditer(text))
    def span(m):return (len(norm(text[:m.start()])),len(norm(text[:m.end()])))
    out += [{"kind":"model","value":semantic(m.group()),"span":span(m)} for m in models]
    out += [{"kind":"operator","value":semantic(m.group()),"span":span(m)} for m in OPERATOR.finditer(text)]
    for m in NUMBER.finditer(text):
        if any(a.start()<=m.start() and m.end()<=a.end() for a in models):continue
        out.append({"kind":"number","value":semantic(m.group()),"span":span(m)})
        offset=m.end()
        while offset<len(text) and text[offset].isspace():offset+=1
        unit=UNITS.match(text,offset)
        if unit:out.append({"kind":"unit","value":semantic(unit.group()),"span":span(unit)})
    return sorted(out,key=lambda r:r["span"])


def box(location,sx=1,sy=1):
    x,y,w,h=(location.get(k,0) for k in ("left","top","width","height"))
    return [x*sx,y*sy,(x+w)*sx,(y+h)*sy]


def union(boxes):
    return [min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]


def tokens_for_word(word,sx=1,sy=1,provider="candidate"):
    original=word.get("words",word.get("text",""));text=norm(original);spans=protected_spans(original)
    if not spans:return []
    chars=[];joined=""
    for ch in word.get("chars") or []:
        t=norm(ch.get("char"));loc=ch.get("location")
        if not loc:continue
        joined+=t;chars.extend([box(loc,sx,sy)]*len(t))
    exact=joined==text and len(chars)==len(text)
    bounds=box(word["location"],sx,sy)
    # A non-character B/word rectangle with several same-kind tokens cannot
    # locate those values independently. Do not invent character positions.
    counts={kind:sum(t["kind"]==kind for t in spans) for kind in {t["kind"] for t in spans}}
    return [{**t,"bbox_pt":union(chars[t["span"][0]:t["span"][1]]) if exact else bounds,
             "provider":provider,"source_text":text,"precise_character_geometry":exact,
             "geometry_resolvable":exact or counts[t["kind"]]==1} for t in spans]


def contained(inner,outer,pad=1):
    return outer[0]-pad<=inner[0] and outer[1]-pad<=inner[1] and inner[2]<=outer[2]+pad and inner[3]<=outer[3]+pad


def near(a,b,pad=2):
    ah,bh=max(.01,a[3]-a[1]),max(.01,b[3]-b[1])
    return min(a[3],b[3])-max(a[1],b[1])>=.3*min(ah,bh) and a[0]-pad<=b[2] and b[0]<=a[2]+pad


def compare(references,candidates,rois):
    rows=[];seen=set()
    for ref in references:
        if not ref["geometry_resolvable"] or not any(contained(ref["bbox_pt"],roi) for roi in rois):continue
        identity=(ref["kind"],ref["value"],tuple(ref["bbox_pt"]),ref["provider"])
        if identity in seen:continue
        seen.add(identity)
        matches=[c for c in candidates if c["kind"]==ref["kind"] and near(ref["bbox_pt"],c["bbox_pt"])]
        values=sorted({c["value"] for c in matches})
        if ref["value"] not in values:
            rows.append({"reason":"protected_token_changed_or_absent","reference":ref,"candidate_values":values,
                         "candidate_tokens":matches})
    return rows

