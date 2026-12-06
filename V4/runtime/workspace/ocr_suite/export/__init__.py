"""Source-bound export, table lineage and portable handoff readers."""
from .handoff import export_handoff, extend_handoff, iter_round3_pages

# Stable public spelling; legacy reader spelling remains for format compatibility.
iter_pages = iter_round3_pages
__all__ = ["export_handoff", "extend_handoff", "iter_pages", "iter_round3_pages"]
