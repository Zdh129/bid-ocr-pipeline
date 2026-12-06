from contextlib import contextmanager
@contextmanager
def independent_alternatives(actual_pages):
    import consistency_check as C
    original=C.check_pred;audits=[]
    def check(pred,alts_of=None,reread=None):
        def alternatives(page):
            values=alts_of(page) if alts_of else [];actual=str(page) in actual_pages;kept=list(values if actual else values[:2])
            audits.append({'page':str(page),'actual_independent_original':actual,'input_alternatives':len(values),'kept_alternatives':len(kept)})
            return kept
        return original(pred,alternatives,reread)
    C.check_pred=check
    try:yield audits
    finally:C.check_pred=original
