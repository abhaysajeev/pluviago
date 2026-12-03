import frappe
from frappe.model.document import Document

from pluviago.pluviago_biotech.utils.batch_numbering import (
    FLASK_VESSELS,
    STAGE_VESSEL,
    make_batch_number,
    make_stage_number,
    parent_base,
    stop_code,
)

STAGE_SEQUENCE = ["Flask", "25L PBR", "275L PBR", "925L PBR", "6600L PBR", "Harvested", "Disposed"]
# Revival steps happen before the cascade, so they share the Flask generation.
REVIVAL_STAGES = ("Plate", "10 ml", "50 ml")
FIRST_GENERATION_STAGES = REVIVAL_STAGES + ("Flask",)
CLOSED_STATUSES = ("Harvested", "Disposed", "Banked")
STAGE_TO_GEN = {"Plate": 1, "10 ml": 1, "50 ml": 1, "Flask": 1, "25L PBR": 2, "275L PBR": 3, "925L PBR": 4, "6600L PBR": 5}
STAGE_VOLUMES = {
    "Flask": 1,
    "25L PBR": 25,
    "275L PBR": 275,
    "925L PBR": 925,
    "6600L PBR": 6600
}
RETURN_ELIGIBLE_STAGES = ("275L PBR", "6600L PBR")


class ProductionBatch(Document):
    def _validate_links(self):
        # An amended root batch is copied with mother_batch pointing at the
        # cancelled original. Frappe rejects that link before any hook runs, so
        # clear it here; before_validate recomputes it.
        if self.amended_from and self.mother_batch == self.amended_from:
            self.mother_batch = None
        super()._validate_links()

    def before_validate(self):
        self._set_vessel_code()
        if self.current_stage and self.current_stage in STAGE_VOLUMES:
            if self.current_stage == "Flask":
                # Flask capacity is editable — physical flasks vary in size.
                # Only default it when empty; never override an operator's value.
                if not self.reactor_volume:
                    self.reactor_volume = (
                        float(self.vessel_code[1:]) if self.vessel_code in FLASK_VESSELS
                        else STAGE_VOLUMES["Flask"]
                    )
            else:
                # PBR stages are standardized equipment — always enforced.
                self.reactor_volume = STAGE_VOLUMES[self.current_stage]
        if not self.lineage_status:
            self.lineage_status = "Active"
        self._set_mother_batch()
        self._set_volume_rollups()
        self._set_start_volume()

    def _set_volume_rollups(self):
        """Medium total is computed from the Volume Additions log, not hand-entered,
        so there is a single source of truth for stepwise medium top-ups. Inoculum is
        a one-time transfer from the parent batch, entered directly — not part of this log."""
        self.medium_volume_used = sum(r.volume_added or 0 for r in self.volume_additions)

    def _set_mother_batch(self):
        """Compute the ultimate lineage root in O(1) per save by inheriting
        the parent's already-computed mother_batch instead of walking the chain."""
        if not self.parent_batch:
            self.mother_batch = self.name
        else:
            parent_mother = frappe.db.get_value(
                "Production Batch", self.parent_batch, "mother_batch"
            )
            self.mother_batch = parent_mother or self.parent_batch

    # ── Batch numbering ──────────────────────────────────────────────────────

    def _set_vessel_code(self):
        if self.current_stage in STAGE_VESSEL:
            self.vessel_code = STAGE_VESSEL[self.current_stage]
        elif self.current_stage == "Flask" and self.vessel_code not in FLASK_VESSELS:
            self.vessel_code = None

    def _set_start_volume(self):
        """Default to inoculum plus the medium added on the inoculation day."""
        if self.start_volume or self.vessel_code == "PL":
            return
        same_day = sum(
            r.volume_added or 0 for r in self.volume_additions
            if str(r.addition_date) == str(self.inoculation_date)
        )
        self.start_volume = round((self.inoculum_volume_in or 0) + same_day, 6)

    def _validate_source(self):
        if not self.source:
            frappe.throw("Select a <b>Source</b> (FR / RB / DC / BK).")
        if self.current_stage == "Flask" and not self.vessel_code:
            frappe.throw("Select the flask size in <b>Vessel Code</b>.")
        if self.source == "FR" and self.parent_batch and not self.same_run_as_parent:
            frappe.throw("Source <b>FR</b> (fresh spore) cannot have a Parent Batch.")
        if self.source == "RB" and not self.parent_batch:
            frappe.throw("Source <b>RB</b> requires a Parent Batch.")
        if self.source != "BK":
            self.bank_lot = None
        elif not self.bank_lot:
            frappe.throw("Source <b>BK</b> requires a Bank Lot.")
        elif frappe.db.get_value("Bank Lot", self.bank_lot, "strain") != self.strain:
            frappe.throw("The Bank Lot belongs to a different strain.")

        self.step_suffix = (self.step_suffix or "").strip()
        if "(" in self.step_suffix or ")" in self.step_suffix:
            frappe.throw("Step / Lot Suffix cannot contain brackets.")
        if self.same_run_as_parent:
            if not self.parent_batch:
                frappe.throw("<b>Same Run as Parent</b> requires a Parent Batch.")
            if not self.step_suffix:
                frappe.throw("A revival step or sub-lot needs a <b>Step / Lot Suffix</b>.")
            if frappe.db.get_value("Production Batch", self.parent_batch, "strain") != self.strain:
                frappe.throw("A batch can only share a run with a parent of the same strain.")

    def _set_run_number(self):
        """
        Allocated once, on first save. Reallocated only if a draft changes what
        the run depends on. A value sent by the client is never trusted.
        """
        before = self.get_doc_before_save()
        if before:
            self.run_number = before.run_number
            unchanged = (
                self.strain == before.strain
                and self.same_run_as_parent == before.same_run_as_parent
                and (not self.same_run_as_parent or self.parent_batch == before.parent_batch)
            )
            if self.run_number and unchanged:
                return
        elif self.amended_from and self.run_number:
            return

        if self.same_run_as_parent:
            self.run_number = frappe.db.get_value("Production Batch", self.parent_batch, "run_number")
            if not self.run_number:
                frappe.throw(f"Parent batch <b>{self.parent_batch}</b> has no Run Number.")
            return

        # Row lock held until commit, so two users cannot take the same run
        last = frappe.db.get_value(
            "Pluviago Strain", self.strain, "last_run_number", for_update=True
        )
        self.run_number = (last or 0) + 1
        # Bumps the strain's modified time, so a stale strain form cannot undo this
        frappe.db.set_value("Pluviago Strain", self.strain, "last_run_number", self.run_number)

    def _parent_ref(self):
        if self.same_run_as_parent:
            return ""
        if self.source == "BK":
            return self.bank_lot
        if self.source not in ("RB", "DC") or not self.parent_batch:
            return ""
        number = frappe.db.get_value("Production Batch", self.parent_batch, "stage_number")
        if not number:
            frappe.throw(f"Parent batch <b>{self.parent_batch}</b> has no batch number yet.")
        return parent_base(number)

    def _set_batch_number(self):
        if not self.vessel_code:  # "Harvested" / "Disposed" stages keep their number
            return
        sg_code = frappe.db.get_value("Pluviago Strain", self.strain, "sg_code")
        if not sg_code:
            frappe.throw(
                f"Strain <b>{self.strain}</b> has no <b>SG Code</b>. "
                "Set it (e.g. SG04) on the Pluviago Strain record."
            )
        start_volume = self.start_volume or (0 if self.current_stage in REVIVAL_STAGES else None)
        self.stage_number = make_stage_number(
            sg_code, self.run_number, self.vessel_code, start_volume,
            self.transfer_volume or None, self.inoculation_date, self.source,
            self._parent_ref(), self.step_suffix,
        )
        duplicate = frappe.db.get_value(
            "Production Batch",
            {"stage_number": self.stage_number, "docstatus": ["!=", 2], "name": ["!=", self.name]},
        )
        if duplicate:
            frappe.throw(
                f"Batch number <b>{self.stage_number}</b> is already used by {duplicate}. "
                "Use a different Step / Lot Suffix."
            )
        self.stop_code = ""
        self.batch_number = self.stage_number

    def validate(self):
        # ── Self-parent guard ──────────────────────────────────────────────────
        if self.parent_batch and self.parent_batch == self.name:
            frappe.throw("A batch cannot be its own parent")

        self._validate_source()

        # ── Stage sequence enforcement ─────────────────────────────────────────
        if self.parent_batch:
            parent_stage = frappe.db.get_value(
                "Production Batch", self.parent_batch, "current_stage"
            )
            if (
                parent_stage in STAGE_SEQUENCE
                and self.current_stage in STAGE_SEQUENCE
                and self.current_stage != "Flask"
            ):
                expected_idx = STAGE_SEQUENCE.index(parent_stage) + 1
                actual_idx = STAGE_SEQUENCE.index(self.current_stage)
                if expected_idx < len(STAGE_SEQUENCE) and actual_idx != expected_idx:
                    expected_stage = STAGE_SEQUENCE[expected_idx]
                    frappe.throw(
                        f"Stage sequence violation: from <b>{parent_stage}</b> "
                        f"the only valid next stage is <b>{expected_stage}</b>. "
                        f"Cannot set stage to <b>{self.current_stage}</b>."
                    )

        # ── Stage decision → status sync ──────────────────────────────────────
        if self.stage_decision == "Dispose":
            self.status = "Disposed"
        elif self.stage_decision == "Harvest":
            self.status = "Harvested"
        elif self.stage_decision == "Scale Up":
            self.status = "Scaled Up"
        elif self.stage_decision == "Bank":
            self.status = "Banked"

        # ── Generation number enforcement ──────────────────────────────────────
        if not self.parent_batch:
            expected_gen = STAGE_TO_GEN.get(self.current_stage)
            if expected_gen and self.generation_number != expected_gen:
                frappe.throw(
                    f"Root batch at <b>{self.current_stage}</b> must have "
                    f"Generation Number = <b>{expected_gen}</b>."
                )
        else:
            if self.current_stage in REVIVAL_STAGES:
                if self.generation_number != 1:
                    frappe.throw("Revival stages must have Generation Number = <b>1</b>.")
            elif self.current_stage == "Flask":
                # Return-to-Cultivation: each new Flask always resets to Gen 1
                if self.generation_number != 1:
                    frappe.throw(
                        "Return-to-Cultivation Flask batch must have Generation Number = <b>1</b>. "
                        "Each new Flask starts a fresh cultivation cycle (Roy's requirement)."
                    )
            else:
                parent_gen = frappe.db.get_value(
                    "Production Batch", self.parent_batch, "generation_number"
                ) or 0
                if self.generation_number != parent_gen + 1:
                    frappe.throw(
                        f"Generation Number must be parent generation + 1 "
                        f"(parent is Gen {parent_gen}, expected Gen {parent_gen + 1}, "
                        f"got Gen {self.generation_number})."
                    )

        # ── Auto-set actual_completion on terminal decisions ───────────────────
        if self.stage_decision in ("Harvest", "Dispose", "Bank") and not self.actual_completion:
            self.actual_completion = frappe.utils.today()

        # ── Contamination gate — contaminated batch cannot be scaled up ────────
        if self.contamination_status == "Contaminated" and self.stage_decision == "Scale Up":
            frappe.throw(
                "Cannot scale up a <b>Contaminated</b> batch. "
                "Change Stage Decision to <b>Harvest</b> or <b>Dispose</b>."
            )

        if self.contamination_status == "Contaminated" and self.stage_decision == "Bank":
            frappe.throw("Cannot bank a <b>Contaminated</b> batch.")

        # ── Contamination gate — no new volume additions on a contaminated batch ──
        if self.contamination_status == "Contaminated" and not self.is_new():
            before = self.get_doc_before_save()
            old_count = len(before.volume_additions) if before else 0
            if len(self.volume_additions) > old_count:
                frappe.throw(
                    "Cannot add volume to a <b>Contaminated</b> batch."
                )

        # ── Role gate: only Supervisor / Manager can approve Scale Up ──────────
        if self.stage_decision == "Scale Up":
            _SCALE_UP_ROLES = {
                "Production Manager", "Production Supervisor",
                "QA Head", "Pluviago Admin", "System Manager"
            }
            if not (set(frappe.get_roles(frappe.session.user)) & _SCALE_UP_ROLES):
                frappe.throw(
                    "Only a <b>Production Supervisor</b> or <b>Production Manager</b> "
                    "can set Stage Decision to <b>Scale Up</b>."
                )

        # ── QC gate — must have at least one reading before Scale Up ──────────
        if self.stage_decision == "Scale Up":
            if not self.qc_readings:
                frappe.throw(
                    "Cannot scale up: no QC readings recorded for this stage. "
                    "Add at least one QC reading with Overall Result = Pass before scaling up."
                )

        if self.stage_decision == "Scale Up" and self.qc_readings:
            contaminated_readings = [r for r in self.qc_readings if r.contamination_detected]
            if contaminated_readings:
                frappe.throw(
                    f"Cannot scale up: {len(contaminated_readings)} QC reading(s) have "
                    f"<b>Contamination Detected</b> flagged."
                )
            failed_readings = [r for r in self.qc_readings if r.overall_result == "Fail"]
            if failed_readings:
                frappe.throw(
                    f"Cannot scale up: {len(failed_readings)} QC reading(s) have "
                    f"<b>Overall Result = Fail</b>. Resolve before scaling up."
                )

        # ── Reactor capacity check ─────────────────────────────────────────────
        if self.reactor_volume:
            total_vol = (self.inoculum_volume_in or 0) + (self.medium_volume_used or 0)
            if total_vol > self.reactor_volume:
                frappe.throw(
                    f"Total volume entering reactor "
                    f"({self.inoculum_volume_in or 0:.2f} L inoculum + "
                    f"{self.medium_volume_used or 0:.2f} L medium = "
                    f"<b>{total_vol:.2f} L</b>) exceeds reactor capacity "
                    f"(<b>{self.reactor_volume:g} L</b>)."
                )

        # ── Number last, once everything it depends on is validated ───────────
        self._set_run_number()
        self._set_batch_number()

    def before_submit(self):
        if self.stage_decision == "Pending":
            frappe.throw(
                "Cannot submit: <b>Stage Decision</b> is still Pending. "
                "Set it to Scale Up, Harvest, Dispose or Bank before submitting."
            )
        if self.vessel_code != "PL" and self.stage_decision != "Dispose":
            if self.current_stage not in REVIVAL_STAGES and not self.start_volume:
                frappe.throw("Cannot submit: enter the <b>Start Volume</b>.")
            if not self.transfer_volume:
                frappe.throw(
                    "Cannot submit: enter the <b>Transfer Volume</b>. "
                    "The batch number cannot change after submission."
                )

        # The outcome letter is set once, here
        self.stop_code = stop_code(self.stage_decision, self.contamination_status, self.current_stage)
        self.batch_number = make_batch_number(self.stage_number, self.stop_code)

    def on_submit(self):
        if self.stage_decision == "Bank":
            self._make_bank_lot(
                volume=self.transfer_volume, bank_date=self.decision_date,
                whole_batch=1, ignore_permissions=True,
            )

        # Deduct medium volume — each Volume Addition row from its own Final Medium Batch
        if self.volume_additions:
            from pluviago.pluviago_biotech.utils.stock_utils import deduct_medium_volume
            deduct_medium_volume(self)

        # Deduct inoculum from parent batch culture pool
        if self.parent_batch and self.inoculum_volume_in:
            _deduct_inoculum_from_parent(self)

    def on_cancel(self):
        self.db_set("status", "Active")
        self._remove_whole_batch_bank_lot()

        # Restore medium volume — each Volume Addition row back to its own Final Medium Batch
        if self.volume_additions:
            from pluviago.pluviago_biotech.utils.stock_utils import reverse_medium_volume
            reverse_medium_volume(self)

        # Restore inoculum to parent batch
        if self.parent_batch and self.inoculum_volume_in:
            _restore_inoculum_to_parent(self)

        # Restore parent status to Active if no other submitted children
        _restore_parent_status(self)

    # ── Banking ──────────────────────────────────────────────────────────────

    def _make_bank_lot(self, volume, bank_date=None, storage_location=None,
                       whole_batch=0, ignore_permissions=False):
        lot = frappe.get_doc({
            "doctype": "Bank Lot",
            "strain": self.strain,
            "source_batch": self.name,
            "run_number": self.run_number,
            "vessel_code": self.vessel_code,
            "bank_date": bank_date or frappe.utils.today(),
            "volume": volume,
            "storage_location": storage_location,
            "whole_batch": whole_batch,
        })
        lot.insert(ignore_permissions=ignore_permissions)
        return lot.name

    def _remove_whole_batch_bank_lot(self):
        for name in frappe.get_all(
            "Bank Lot", {"source_batch": self.name, "whole_batch": 1}, pluck="name"
        ):
            if frappe.db.exists("Production Batch", {"bank_lot": name, "docstatus": ["!=", 2]}):
                frappe.throw(f"Cannot cancel: Bank Lot <b>{name}</b> is already used by another batch.")
            frappe.delete_doc("Bank Lot", name, ignore_permissions=True)

    @frappe.whitelist()
    def take_bank_lot(self, volume, bank_date=None, storage_location=None):
        """
        Preserve part of a culture. The batch carries on and its number and
        outcome letter are unaffected. Requires permission to create a Bank Lot.
        """
        from frappe.utils import flt

        if self.docstatus == 2 or self.status in CLOSED_STATUSES:
            frappe.throw("Cannot take a bank lot from a closed batch.")
        if flt(volume) <= 0:
            frappe.throw("Banked volume must be greater than 0.")
        return self._make_bank_lot(flt(volume), bank_date, storage_location)

    def get_lineage(self):
        """Return full ancestor chain for this batch."""
        lineage = []
        current = self.parent_batch
        while current:
            lineage.append(current)
            current = frappe.db.get_value("Production Batch", current, "parent_batch")
        return lineage

    @frappe.whitelist()
    def record_phase_transition(self, new_phase, transition_date, transitioned_by, notes=""):
        """Record the Green Phase → Red Phase transition for a submitted 6600L PBR batch."""
        if self.current_stage != "6600L PBR":
            frappe.throw("Phase transition is only valid for 6600L PBR batches.")
        if self.docstatus != 1:
            frappe.throw("Phase transition can only be recorded on a Submitted batch.")
        if self.phase == new_phase:
            frappe.throw(f"Batch is already in <b>{new_phase}</b>.")
        if new_phase not in ("Green Phase", "Red Phase"):
            frappe.throw("Phase must be Green Phase or Red Phase.")
        if self.phase == "Red Phase" and new_phase == "Green Phase":
            frappe.throw("Cannot revert from Red Phase to Green Phase.")

        old_phase = self.phase or "N/A"
        self.db_set("phase", new_phase)
        self.db_set("phase_transition_date", transition_date)
        self.db_set("phase_transitioned_by", transitioned_by)
        if notes:
            self.db_set("phase_transition_notes", notes)

        frappe.msgprint(
            f"Phase transition recorded: <b>{old_phase}</b> → <b>{new_phase}</b>.",
            indicator="green"
        )

    @frappe.whitelist()
    def mark_returned(self):
        if self.lineage_status == "Archived":
            frappe.throw("Cannot mark an Archived batch as Returned.")
        self.db_set("lineage_status", "Returned")
        frappe.msgprint(f"Lineage Status set to Returned for {self.name}.")

    @frappe.whitelist()
    def archive_batch(self):
        self.db_set("lineage_status", "Archived")
        frappe.msgprint(f"{self.name} has been Archived.")

    @frappe.whitelist()
    def create_return_batch(self, withdrawal_volume, dilution_medium_batch,
                            dilution_volume, return_date, returned_by, reason,
                            vessel_code=None):
        """
        Return-to-Cultivation workflow.

        Withdraws a volume of culture from a live 275L or 6600L reactor,
        dilutes it with fresh medium, and back-propagates it to a new Flask batch.

        Per Roy's requirement: the new Flask always starts at Generation Number 1.
        This is a Material Transfer — the source batch is NOT closed.
        """
        from frappe.utils import flt

        if self.docstatus != 1:
            frappe.throw("Return-to-Cultivation can only be triggered from a Submitted batch.")

        if self.current_stage not in RETURN_ELIGIBLE_STAGES:
            frappe.throw(
                f"Return-to-Cultivation is only allowed from "
                f"{' or '.join(RETURN_ELIGIBLE_STAGES)} stages. "
                f"This batch is at <b>{self.current_stage}</b>."
            )

        if self.status in CLOSED_STATUSES:
            frappe.throw(
                f"Batch <b>{self.name}</b> is already <b>{self.status}</b>. "
                "Cannot return a closed batch."
            )

        try:
            withdrawal_volume = float(withdrawal_volume)
        except (TypeError, ValueError):
            frappe.throw("Withdrawal volume must be a number.")

        if withdrawal_volume <= 0:
            frappe.throw("Withdrawal volume must be greater than 0.")

        available = self.culture_volume_available or 0
        already_out = self.inoculum_volume_out or 0
        remaining_culture = available - already_out
        if available > 0 and withdrawal_volume > remaining_culture:
            frappe.throw(
                f"Batch <b>{self.name}</b> has only <b>{remaining_culture:.3f} L</b> "
                f"culture remaining (available: {available:.3f} L, already withdrawn: "
                f"{already_out:.3f} L). Requested withdrawal: "
                f"<b>{withdrawal_volume:.3f} L</b>."
            )

        # New Flask always resets to Generation 1 (Roy's requirement)
        child = frappe.new_doc("Production Batch")
        child.strain = self.strain
        child.parent_batch = self.name
        child.current_stage = "Flask"
        child.vessel_code = vessel_code
        child.source = "RB"
        child.start_volume = round(withdrawal_volume + flt(dilution_volume), 6)
        child.generation_number = 1
        child.lineage_status = "Active"
        child.inoculation_date = return_date
        child.final_medium_batch = dilution_medium_batch or None
        child.inoculum_volume_in = withdrawal_volume
        if dilution_volume:
            child.append("volume_additions", {
                "addition_date": return_date,
                "volume_added": flt(dilution_volume),
                "medium_batch": dilution_medium_batch or None,
                "remarks": "Initial dilution medium",
            })
        child.remarks = (
            f"Return-to-Cultivation from {self.name}. "
            f"Reason: {reason or 'N/A'}"
        )
        child.insert(ignore_permissions=True)

        event = frappe.new_doc("Cultivation Return Event")
        event.source_batch = self.name
        event.child_batch = child.name
        event.withdrawal_volume = withdrawal_volume
        event.dilution_medium_batch = dilution_medium_batch or None
        event.dilution_volume = flt(dilution_volume) if dilution_volume else None
        event.return_date = return_date
        event.returned_by = returned_by or frappe.session.user
        event.reason = reason
        event.status = "Completed"
        event.source_stage = self.current_stage
        event.source_phase = self.phase or "N/A"
        event.total_volume_to_flask = round(
            withdrawal_volume + (flt(dilution_volume) if dilution_volume else 0), 6
        )
        event.insert(ignore_permissions=True)

        self.db_set("lineage_status", "Returned")

        frappe.msgprint(
            f"Return-to-Cultivation complete. New Flask batch "
            f"<b><a href='/app/production-batch/{child.name}'>{child.name}</a></b> created "
            f"at Generation 1. Event logged: <b>{event.name}</b>.",
            title="Return Successful",
            indicator="green"
        )
        return child.name

    def get_children(self):
        """Return direct child batch names (one level down)."""
        return frappe.get_all(
            "Production Batch",
            filters={"parent_batch": self.name},
            pluck="name"
        )

    def get_full_tree(self, depth=0, max_depth=10):
        """Return the full descendant tree as a nested list of dicts."""
        if depth >= max_depth:
            return []
        children = self.get_children()
        tree = []
        for child_name in children:
            child = frappe.get_doc("Production Batch", child_name)
            tree.append({
                "name": child.name,
                "current_stage": child.current_stage,
                "status": child.status,
                "lineage_status": child.lineage_status,
                "children": child.get_full_tree(depth + 1, max_depth)
            })
        return tree

    @frappe.whitelist()
    def create_split_batches(self, n, next_stage, inoculation_date,
                             medium_batch=None, inoculum_volume_per_child=None,
                             vessel_code=None, same_run=0):
        """
        Creates N sibling child batches at the specified next stage,
        all sharing this batch as parent. Inoculum is deducted from this
        batch's culture pool when each child is submitted.
        """
        from frappe.utils import cint, flt

        VALID_STAGES = ["Flask", "25L PBR", "275L PBR", "925L PBR", "6600L PBR"]

        if self.docstatus != 1:
            frappe.throw("Split Batch can only be triggered from a Submitted batch.")

        n = cint(n)
        if n < 2:
            frappe.throw("You must create at least 2 child batches for a split.")
        if n > 10:
            frappe.throw("Maximum 10 child batches per split.")

        if next_stage not in VALID_STAGES:
            frappe.throw(f"Invalid next stage: {next_stage}.")

        if self.current_stage in STAGE_SEQUENCE:
            current_idx = STAGE_SEQUENCE.index(self.current_stage)
            if next_stage in STAGE_SEQUENCE:
                next_idx = STAGE_SEQUENCE.index(next_stage)
                flask_lots = cint(same_run) and next_stage == self.current_stage == "Flask"
                if next_idx != current_idx + 1 and not flask_lots:
                    expected = STAGE_SEQUENCE[current_idx + 1] if current_idx + 1 < len(STAGE_SEQUENCE) else "none"
                    frappe.throw(
                        f"Stage sequence violation: from <b>{self.current_stage}</b>, "
                        f"the only valid next stage is <b>{expected}</b>. "
                        f"Cannot jump to <b>{next_stage}</b>."
                    )

        if self.status in CLOSED_STATUSES:
            frappe.throw(
                f"Batch <b>{self.name}</b> is already <b>{self.status}</b>. "
                "Cannot split a closed batch."
            )

        inoculum_per_child = flt(inoculum_volume_per_child) if inoculum_volume_per_child else None
        if inoculum_per_child:
            available = self.culture_volume_available or 0
            already_out = self.inoculum_volume_out or 0
            remaining_culture = available - already_out
            total_requested = inoculum_per_child * n
            if available > 0 and total_requested > remaining_culture:
                frappe.throw(
                    f"Total inoculum requested ({total_requested:.3f} L = "
                    f"{inoculum_per_child:.3f} L × {n}) exceeds remaining culture "
                    f"(<b>{remaining_culture:.3f} L</b>) in this batch."
                )

        # Sub-lots are numbered 1, 2, 3; sub-lots of lot "1" are 1a, 1b, 1c
        parent_suffix = self.step_suffix or ""

        created = []
        for i in range(n):
            child = frappe.new_doc("Production Batch")
            child.strain = self.strain
            child.parent_batch = self.name
            child.current_stage = next_stage
            child.vessel_code = vessel_code
            child.source = "RB"
            if cint(same_run):
                child.same_run_as_parent = 1
                child.step_suffix = (
                    parent_suffix + "abcdefghij"[i] if parent_suffix[-1:].isdigit()
                    else f"{parent_suffix}{i + 1}"
                )
            child.generation_number = (
                1 if next_stage in FIRST_GENERATION_STAGES
                else (self.generation_number or 1) + 1
            )
            child.lineage_status = "Active"
            child.inoculation_date = inoculation_date
            child.final_medium_batch = medium_batch or None
            if inoculum_per_child:
                child.inoculum_volume_in = inoculum_per_child
            child.remarks = f"Split {i + 1}/{n} from {self.name}"
            child.insert(ignore_permissions=True)
            created.append(child.name)

        frappe.msgprint(
            f"Created {n} child batches at <b>{next_stage}</b>: "
            + ", ".join(f"<b>{c}</b>" for c in created),
            title="Split Complete",
            indicator="green"
        )
        return created


# ──────────────────────────────────────────────────────────────────────────────
# Culture volume helpers
# ──────────────────────────────────────────────────────────────────────────────

def _deduct_inoculum_from_parent(doc):
    """Deduct inoculum_volume_in from the parent batch's culture pool on submit."""
    parent = frappe.db.get_value(
        "Production Batch", doc.parent_batch,
        ["name", "culture_volume_available", "inoculum_volume_out",
         "current_stage", "status"],
        as_dict=True,
    )
    if not parent:
        frappe.throw(f"Parent batch <b>{doc.parent_batch}</b> not found.")

    available = parent.culture_volume_available or 0
    already_out = parent.inoculum_volume_out or 0
    remaining = available - already_out

    if available > 0 and doc.inoculum_volume_in > remaining:
        frappe.throw(
            f"Parent batch <b>{doc.parent_batch}</b> ({parent.current_stage}) "
            f"has only <b>{remaining:.3f} L</b> culture remaining "
            f"(available: {available:.3f} L, already out: {already_out:.3f} L). "
            f"Requested inoculum: <b>{doc.inoculum_volume_in:.3f} L</b>."
        )

    new_out = round(already_out + doc.inoculum_volume_in, 6)
    frappe.db.set_value("Production Batch", doc.parent_batch, "inoculum_volume_out", new_out)


def _restore_inoculum_to_parent(doc):
    """Restore inoculum_volume_in to parent's culture pool on cancel."""
    current_out = frappe.db.get_value(
        "Production Batch", doc.parent_batch, "inoculum_volume_out"
    ) or 0
    new_out = max(0.0, round(current_out - doc.inoculum_volume_in, 6))
    frappe.db.set_value("Production Batch", doc.parent_batch, "inoculum_volume_out", new_out)


def _restore_parent_status(doc):
    """
    When a child batch is cancelled, restore parent to Active
    if no other submitted children remain from that parent.
    """
    if not doc.parent_batch:
        return
    parent_status = frappe.db.get_value("Production Batch", doc.parent_batch, "status")
    if parent_status != "Scaled Up":
        return
    other_submitted_children = frappe.db.count(
        "Production Batch",
        {"parent_batch": doc.parent_batch, "docstatus": 1, "name": ["!=", doc.name]}
    )
    if not other_submitted_children:
        frappe.db.set_value("Production Batch", doc.parent_batch, "status", "Active")
