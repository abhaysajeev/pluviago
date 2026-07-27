"""
Backfill mother_batch (ultimate lineage root) on existing Production Batch
records created before the field existed. New records compute this
themselves in before_validate() — this patch only fixes historical data.
"""

import frappe


def resolve_root(name, parent_map, seen=None):
    """Walk parent_batch links up to the root, guarding against cycles."""
    if seen is None:
        seen = set()
    if name in seen:
        frappe.log_error(
            title="Mother Batch backfill: cycle detected",
            message=f"Cycle detected in parent_batch chain starting at {name}",
        )
        return name
    seen.add(name)

    parent = parent_map.get(name)
    if not parent:
        return name
    return resolve_root(parent, parent_map, seen)


def execute():
    records = frappe.db.sql(
        """
        SELECT name, parent_batch, mother_batch
        FROM `tabProduction Batch`
        """,
        as_dict=True,
    )

    if not records:
        print("  No Production Batch records found — nothing to do.")
        return

    parent_map = {r.name: r.parent_batch for r in records if r.parent_batch}

    updated = 0
    for r in records:
        root = resolve_root(r.name, parent_map)
        if root != r.mother_batch:
            frappe.db.set_value(
                "Production Batch", r.name, "mother_batch", root,
                update_modified=False,
            )
            updated += 1

    frappe.db.commit()
    print(f"  Backfilled mother_batch on {updated} of {len(records)} Production Batch record(s).")
