import frappe
from frappe.model.document import Document

from pluviago.pluviago_biotech.utils.batch_numbering import make_bank_lot_code


class BankLot(Document):
    def autoname(self):
        if not self.bank_code:
            self.bank_code = self._generate_code()
        self.bank_code = self.bank_code.strip()
        # "(" and ")" delimit the parent reference inside a batch number
        if "(" in self.bank_code or ")" in self.bank_code:
            frappe.throw("Bank Lot Code cannot contain brackets.")
        if frappe.db.exists("Bank Lot", self.bank_code):
            frappe.throw(
                f"Bank Lot <b>{self.bank_code}</b> already exists. "
                "Open it to update the volume, or type a different code."
            )
        self.name = self.bank_code

    def _generate_code(self):
        sg_code = frappe.db.get_value("Pluviago Strain", self.strain, "sg_code")
        if not (sg_code and self.run_number and self.vessel_code and self.bank_date):
            frappe.throw(
                "To generate a Bank Lot Code, set the Strain (with an SG Code), Run Number, "
                "Vessel Code and Bank Date, or type the code of an existing lot."
            )
        return make_bank_lot_code(sg_code, self.run_number, self.vessel_code, self.bank_date)
