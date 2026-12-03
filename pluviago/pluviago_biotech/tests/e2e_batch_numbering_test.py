"""
Backend test — batch numbering, run allocation, stop codes and banking.
Creates and commits data: run only on a throwaway test site.

    bench --site <test site> execute pluviago.pluviago_biotech.tests.e2e_batch_numbering_test.run
"""
import frappe

from pluviago.pluviago_biotech.tests.e2e_cultivation_test import _free_sg_code

DATE = "2026-08-10"
_results = []


def check(label, got, expected):
    _results.append(got == expected)
    print(f"  {'✓' if got == expected else '✗ FAIL'}  {label}: {got!r}")
    if got != expected:
        print(f"           expected {expected!r}")


def blocked(label, fn, keyword):
    frappe.db.savepoint("expect_throw")
    try:
        fn()
        _results.append(False)
        print(f"  ✗ FAIL  {label}: no error raised")
    except Exception as e:
        check(label, keyword in str(e), True)
        if keyword not in str(e):
            print(f"           error was: {e}")
    frappe.db.rollback(save_point="expect_throw")
    frappe.clear_messages()


def strain(last_run):
    sg = _free_sg_code()
    doc = frappe.get_doc({
        "doctype": "Pluviago Strain", "strain_id": f"NUM-{sg}-{frappe.generate_hash(length=6)}",
        "strain_name": f"Numbering test {sg}", "sg_code": sg, "last_run_number": last_run,
    }).insert()
    return doc.name, sg


def batch(strain_name, stage, source, **kw):
    values = {
        "doctype": "Production Batch", "strain": strain_name, "current_stage": stage,
        "source": source, "inoculation_date": DATE,
        "generation_number": {"25L PBR": 2, "275L PBR": 3, "925L PBR": 4, "6600L PBR": 5}.get(stage, 1),
    }
    values.update(kw)
    return frappe.get_doc(values).insert()


def finish(doc, decision, **kw):
    doc.reload()
    doc.update({"stage_decision": decision, **kw})
    if decision == "Scale Up" and not doc.qc_readings:
        doc.append("qc_readings", {"qc_type": "Process QC", "qc_date": DATE, "overall_result": "Pass"})
    doc.submit()
    doc.reload()
    return doc


def run():
    frappe.set_user("Administrator")
    _results.clear()
    s, sg = strain(80)

    print("\nRecord ID and run allocation")
    flask = batch(s, "Flask", "FR", vessel_code="F10", start_volume=8)
    check("record ID keeps the PB series", flask.name.startswith("PB-"), True)
    check("first run follows the strain's last", flask.run_number, 81)
    check("draft number, open end", flask.batch_number, f"{sg}-81-F10[8→?L]-260810-FR")
    check("flask capacity from vessel", flask.reactor_volume, 10.0)
    other = batch(s, "Flask", "FR", vessel_code="F1", start_volume=1)
    check("second batch takes the next run", other.run_number, 82)
    other.run_number = 5
    other.save()
    check("client cannot overwrite the run", other.run_number, 82)
    check("strain counter", frappe.db.get_value("Pluviago Strain", s, "last_run_number"), 82)

    def lower_counter():
        doc = frappe.get_doc("Pluviago Strain", s)
        doc.last_run_number = 1
        doc.save()
    blocked("counter cannot drop below a used run", lower_counter, "cannot be below")

    print("\nFreeze on submit")
    blocked("transfer volume required", lambda: finish(
        frappe.get_doc("Production Batch", flask.name), "Scale Up"), "Transfer Volume")
    flask = finish(flask, "Scale Up", transfer_volume=9)
    check("stage number has no letter", flask.stage_number, f"{sg}-81-F10[8→9L]-260810-FR")
    check("scale up adds C", flask.batch_number, f"{sg}-81-F10[8→9L]-260810-FR-C")

    pbr = batch(s, "25L PBR", "RB", parent_batch=flask.name, start_volume=15)
    check("RB child nests parent without its letter", pbr.batch_number,
          f"{sg}-83-P25[15→?L]-260810-RB({sg}-81-F10[8→9L]-260810-FR)")
    pbr = finish(pbr, "Harvest", transfer_volume=20)
    check("harvest before 6600 L is H", pbr.stop_code, "H")

    print("\nStop codes")
    dead = finish(other, "Dispose")
    check("dispose is T and keeps the open end", dead.batch_number, f"{sg}-82-F1[1→?L]-260810-FR-T")
    suspect = batch(s, "Flask", "FR", vessel_code="F1", start_volume=1)
    suspect = finish(suspect, "Scale Up", transfer_volume=1, contamination_status="Suspect")
    check("Suspect does not give T", suspect.stop_code, "C")

    print("\nRevival: one run, several steps")
    p1 = batch(s, "Plate", "FR", step_suffix="P1")
    run_no = p1.run_number
    p2 = batch(s, "Plate", "DC", parent_batch=p1.name, same_run_as_parent=1, step_suffix="P2")
    m10 = batch(s, "10 ml", "DC", parent_batch=p2.name, same_run_as_parent=1,
                step_suffix="M10", transfer_volume=0.01)
    check("plate has no volume", p1.batch_number, f"{sg}-{run_no}-PL-260810-FR-P1")
    check("same run, no parent ref", p2.batch_number, f"{sg}-{run_no}-PL-260810-DC-P2")
    check("10 ml starts at zero", m10.batch_number, f"{sg}-{run_no}-F0.01[0→0.01L]-260810-DC-M10")
    blocked("duplicate number rejected", lambda: batch(
        s, "Plate", "DC", parent_batch=p1.name, same_run_as_parent=1, step_suffix="P2"), "already used")

    print("\nSource rules")
    blocked("RB needs a parent", lambda: batch(s, "Flask", "RB", vessel_code="F1"), "requires a Parent")
    blocked("BK needs a bank lot", lambda: batch(s, "Flask", "BK", vessel_code="F1"), "requires a Bank Lot")
    blocked("flask size required", lambda: batch(s, "Flask", "FR"), "flask size")

    print("\nBanking")
    live = batch(s, "25L PBR", "FR", start_volume=15)
    part = live.take_bank_lot(volume=0.5, bank_date="2026-08-20")
    check("partial bank lot code", part, f"BK{sg[2:]}-{live.run_number:02d}-P25-260820")
    live = finish(live, "Scale Up", transfer_volume=20)
    check("partial bank keeps C", live.stop_code, "C")
    whole = batch(s, "Flask", "FR", vessel_code="F2", start_volume=2)
    whole = finish(whole, "Bank", transfer_volume=2, decision_date="2026-08-21")
    check("whole batch bank is B", whole.stop_code, "B")
    check("status", whole.status, "Banked")
    lot = f"BK{sg[2:]}-{whole.run_number:02d}-F2-260821"
    check("bank lot created", frappe.db.exists("Bank Lot", lot), lot)
    revived = batch(s, "Flask", "BK", vessel_code="F0.1", start_volume=0.1, bank_lot=lot)
    check("BK number references the lot", revived.batch_number,
          f"{sg}-{revived.run_number}-F0.1[0.1→?L]-260810-BK({lot})")
    blocked("cancel blocked while the lot is in use", lambda: whole.cancel(), "already used")

    print("\nSplit and return")
    lots = live.create_split_batches(n=2, next_stage="275L PBR", inoculation_date=DATE, same_run=1)
    docs = [frappe.get_doc("Production Batch", n) for n in lots]
    check("parallel lots share the parent's run", [d.run_number for d in docs], [live.run_number] * 2)
    check("lot suffixes", [d.step_suffix for d in docs], ["1", "2"])
    separate = live.create_split_batches(n=2, next_stage="275L PBR", inoculation_date=DATE)
    check("separate children take new runs", len({
        frappe.db.get_value("Production Batch", n, "run_number") for n in separate}), 2)

    print("\nContamination resolved by monitoring")
    watched = batch(s, "Flask", "FR", vessel_code="F1", start_volume=1)
    incident = frappe.get_doc({
        "doctype": "Contamination Incident", "production_batch": watched.name,
        "incident_date": DATE,
    })
    incident.insert(ignore_mandatory=True)
    incident.update({"decision": "Continue with Monitoring", "status": "Resolved",
                     "root_cause_category": "Unknown"})
    incident.flags.ignore_mandatory = True
    incident.submit()
    check("batch is Clean again", frappe.db.get_value(
        "Production Batch", watched.name, "contamination_status"), "Clean")

    frappe.db.commit()
    print(f"\nRESULT: {sum(_results)}/{len(_results)} passed")
    if not all(_results):
        frappe.throw("Batch numbering test failed")
