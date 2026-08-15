"""One-off repair helper for issue #205 (2026-08-15): the 6 Engagement Log
rows (35, 37, 42, 48, 56, 57) whose inbound capture + draft fields landed one
physical column LEFT of where the current header says they belong.

PURE ONLY. This module does no I/O and touches no live sheet -- it exists so
the correction logic is unit-tested before a human/session runs it against
the real rows. Executing the repair against the live Engagement Log is a
manual, reviewed action (breaker-triage discipline), not something this
module does on its own.

CONFIRMED MECHANISM (see sheets.verify_engagement_schema_fresh and its
docstring): each affected row's write was planned from a Schema snapshotted
BEFORE a column got inserted into the live header, and the header had
already moved by the time the row was read back -- so every value in the
6-column inbound block (Author_Reply_ID..Reply_Draft) sits exactly one
physical column left of its true home. The value that SHOULD be in
Author_Reply_ID landed one column further left still -- in whatever column
now sits immediately before Author_Reply_ID on the live sheet (Derek's
inserted column, or whatever was already there) -- which is outside the
6-column window this file's own docstring and issue #205's report both use.
"""
from __future__ import annotations

# Order matters: this IS the shift direction. Position i's CORRECT value is
# whatever sits at position i-1 today (position -1 being `spillover`, the
# value in the column immediately to the left of Author_Reply_ID).
INBOUND_SHIFTED_COLUMNS = [
    "Author_Reply_ID",
    "Author_Reply_Text",
    "Author_Reply_Date",
    "Author_Network_Distance",
    "Strategy_Note",
    "Reply_Draft",
]


def repair_shifted_inbound_row(observed: dict, spillover: str = "") -> dict:
    """PURE. `observed` carries the CURRENT (shifted) value of each of the 6
    INBOUND_SHIFTED_COLUMNS, keyed by name -- exactly what a live read of an
    affected row returns today. `spillover` is whatever text currently sits
    ONE PHYSICAL COLUMN TO THE LEFT of Author_Reply_ID on the live sheet: the
    stray column the TRUE Author_Reply_ID value actually landed in (per the
    confirmed mechanism, the write started one column too far left, so the
    id was never lost -- it is simply outside the reported 6-column window).

    Returns the CORRECTED value for each of the 6 named columns, a pure
    shift-right-by-one:
      Author_Reply_ID          <- spillover
      Author_Reply_Text        <- observed["Author_Reply_ID"]
      Author_Reply_Date        <- observed["Author_Reply_Text"]
      Author_Network_Distance  <- observed["Author_Reply_Date"]
      Strategy_Note            <- observed["Author_Network_Distance"]
      Reply_Draft               <- observed["Strategy_Note"]

    `observed["Reply_Draft"]` -- the column one PAST the end of the shifted
    write -- is DISCARDED, not shifted anywhere: issue #205 confirmed every
    affected row's Reply_Draft cell reads blank today (nothing ever wrote
    past the span's end), so there is nothing there to preserve. If some
    future affected row's Reply_Draft is NOT blank, that is new information
    this function does not model and the caller should not use it blindly --
    it means this row does not match the confirmed #205 shape.

    Every input is coerced to a stripped str, missing/None -> "" -- same
    defensiveness as detection.capture_fields and
    inbound_generation._parse_reply_result, so a partially-populated fixture
    or a live row with a genuinely blank cell degrades to "" rather than
    raising. `spillover` defaults to "": if the caller cannot recover the
    stray column's content (already overwritten, or never read), the
    repaired Author_Reply_ID comes back blank rather than guessing -- an
    HONEST partial repair. The other 5 fields are always fully recoverable
    from `observed` alone; the numeric reply id is the one field that lives
    outside the reported 6-column window and needs the extra read."""
    def _s(v) -> str:
        return str(v).strip() if isinstance(v, str) else (str(v) if v not in (None, "") else "")

    values = [_s(observed.get(c, "")) for c in INBOUND_SHIFTED_COLUMNS]
    shifted = [_s(spillover)] + values[:-1]
    return dict(zip(INBOUND_SHIFTED_COLUMNS, shifted))
