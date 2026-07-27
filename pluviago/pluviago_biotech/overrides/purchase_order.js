frappe.ui.form.on("Purchase Order", {
	refresh(frm) {
		// Hide sections not used by Pluviago (pricing/currency/totals stay visible
		// so item rate/amount can be entered and the total is visible)
		const hidden_sections = [
			"accounting_dimensions_section",
			"taxes_section",        // Taxes and Charges section (template + table)
			"sec_tax_breakup",
			"discount_section",
			"section_break_48",    // Pricing Rules
			"payment_schedule_section",
			"terms_section_break",
		];
		hidden_sections.forEach((fn) => frm.set_df_property(fn, "hidden", 1));
	},
});
