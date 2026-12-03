"""
Pluviago batch numbering — pure functions, no database access.

Implements section 6 of the Batch Numbering ERP Integration Spec and the
client's Batch Stop-Code Rules.

    Stage number : SG04-18-P25[15→20L]-250328-RB(SG04-64-F10[8→9L]-250311-RB)
    Batch number : stage number + "-" + stop code, once the outcome is decided
    Bank lot     : BK04-20-P25-251028
"""
import datetime

FLASK_VESSELS = ("F0.1", "F0.25", "F0.5", "F1", "F2", "F5", "F10")

# Stages whose vessel code is implied. "Flask" is absent: its size is chosen.
STAGE_VESSEL = {
    "Plate": "PL",
    "10 ml": "F0.01",
    "50 ml": "F0.05",
    "25L PBR": "P25",
    "275L PBR": "P275",
    "925L PBR": "P925",
    "6600L PBR": "P6600",
}

SOURCES_WITH_PARENT_REF = ("RB", "DC", "BK")
FINAL_STAGE = "6600L PBR"


def format_volume(value):
    """Render litres without trailing zeros: 1.0 → "1", 21.75 → "21.75"."""
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text or "0"


def format_date(value):
    """YYMMDD from a date or an ISO "YYYY-MM-DD" string."""
    if isinstance(value, str):
        value = datetime.date.fromisoformat(value[:10])
    return value.strftime("%y%m%d")


def spore_lot_digits(sg_code):
    """"SG04" → "04"."""
    return sg_code[2:]


def parent_base(parent_stage_number):
    """A parent's own identity: everything before its first "(" (one level only)."""
    return (parent_stage_number or "").split("(")[0]


def make_stage_number(sg_code, run, vessel, start_volume, end_volume, date,
                      source, parent_ref="", suffix=""):
    """
    parent_ref is already the text to nest: a parent_base() or a bank lot code.
    It is ignored for FR. A missing end volume is written as "?".
    Plates have no volume bracket.
    """
    number = f"{sg_code}-{int(run):02d}-{vessel}"
    if vessel != "PL":
        start = "?" if start_volume is None else format_volume(start_volume)
        end = format_volume(end_volume) if end_volume else "?"
        number += f"[{start}→{end}L]"
    number += f"-{format_date(date)}-{source}"
    if source in SOURCES_WITH_PARENT_REF and parent_ref:
        number += f"({parent_ref})"
    if suffix:
        number += f"-{suffix}"
    return number


def stop_code(stage_decision, contamination_status, current_stage):
    """
    The batch outcome letter, or "" while undecided.

    Only a confirmed "Contaminated" status is a failure: "Suspect" and
    "Under Investigation" do not change the letter.
    """
    if not stage_decision or stage_decision == "Pending":
        return ""
    if contamination_status == "Contaminated" or stage_decision == "Dispose":
        return "T"
    if stage_decision == "Scale Up":
        return "C"
    if stage_decision == "Harvest":
        return "C" if current_stage == FINAL_STAGE else "H"
    if stage_decision == "Bank":
        return "B"
    return ""


def make_batch_number(stage_number, stop):
    return f"{stage_number}-{stop}" if stop else stage_number


def make_bank_lot_code(sg_code, run, vessel, date):
    return f"BK{spore_lot_digits(sg_code)}-{int(run):02d}-{vessel}-{format_date(date)}"
