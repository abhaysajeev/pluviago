# Pluviago Biotech ERP — Project Context & SRS Reference

> This file is the single source of truth for any developer or LLM working on this
> project. It captures the business, the full production process, all client
> requirements from the SRS and supporting documents, and the current
> implementation status. Read this before touching any code.

---

## Table of Contents

1. [Company Overview](#1-company-overview)
2. [Technology Stack](#2-technology-stack)
3. [End-to-End Production Flow](#3-end-to-end-production-flow)
4. [Module Requirements](#4-module-requirements)
5. [Custom DocTypes — Full Field Reference](#5-custom-doctypes--full-field-reference)
6. [Stock Solution Formulations](#6-stock-solution-formulations)
7. [Medium Preparation Recipes](#7-medium-preparation-recipes)
8. [QC Process Design](#8-qc-process-design)
9. [User Roles & Permissions](#9-user-roles--permissions)
10. [Reports Required](#10-reports-required)
11. [Integration Requirements](#11-integration-requirements)
12. [Business Rules & Constraints](#12-business-rules--constraints)
13. [Chemical Master Reference](#13-chemical-master-reference)
14. [Implementation Status](#14-implementation-status)
15. [Key Design Decisions](#15-key-design-decisions)
16. [Known Issues & Technical Notes](#16-known-issues--technical-notes)

---

## 1. Company Overview

**Company:** Pluviago Biotech Pvt. Ltd.  
**Sister Company (ERP owner):** Softland India Ltd (SIL) — two-company ERPNext setup  
**Site URL:** replica1.local  
**ERPNext Version:** v15  
**Custom App:** `pluviago` (GitHub: abhaysajeev/pluviago)

### What They Do

Pluviago Biotech cultivates the microalgae *Haematococcus pluvialis* to produce
**astaxanthin** — a high-value antioxidant. End products are astaxanthin oil and
tablets. The production process is biological/pharma in nature, not discrete
manufacturing.

### Production Characteristics

- All operations are **batch-wise** — every stage is traced to a specific batch number
- Production cycle is **fixed at one month** regardless of output volume
- Extraction is **outsourced** to a third-party partner
- The company is building toward **GMP compliance**
- Full chain-of-custody traceability is a core requirement: raw chemical → final product

---

## 2. Technology Stack

| Layer | Technology |
|-------|-----------|
| ERP Backend | Frappe Framework v15 + ERPNext v15 |
| Custom App | `pluviago` — Python/Frappe DocTypes |
| Database | MariaDB |
| Frontend | Frappe UI (standard forms) + custom JS |
| Accounting Integration | Zoho Books (planned) |
| Mobile App | Android (planned — separate scope) |
| Server | Ubuntu, bench deployment |

### Why Custom DocTypes Instead of ERPNext BOM/Work Order

ERPNext's manufacturing module (BOM + Work Order) was evaluated and rejected
because:
- It has no concept of biological lifecycle (QC Pending → Wasted states)
- It cannot model multi-stage bioreactor genealogy (Flask → 25L → 275L → 925L → 6600L)
- It has no pharma-grade audit trail for chemical consumption
- BOM assumes discrete manufacturing, not continuous biological growth

All production tracking uses custom Frappe DocTypes purpose-built for this workflow.

---

## 3. End-to-End Production Flow

> **Note:** this section reflects the *implemented* flow as of the last code
> audit (see Section 14). Doctype names below are the real, current names —
> earlier drafts of this document referred to "Green Medium Batch" / "Red
> Medium Batch" as separate doctypes; these were consolidated into a single
> **Medium Batch** doctype (`medium_type` = Green/Red) during implementation.

```
Stage 0:   Approved Vendor (+ Approved Vendor Item child table, 1 vendor : N items)
               ↓
           Purchase Order  — hard-blocked (frappe.throw) if a purchased-raw-material
               ↓              item's supplier is not on an active AVL row
           Purchase Receipt (ERPNext, + 4 custom pharma fields on PR Item)
               ↓
           "Create Raw Material Batches" button → Draft RMBs auto-generated
               ↓              (one per CHEM/raw-material line, pre-filled from PR)
           Chemical COA (optional, for logging vendor COA parameter-by-parameter)
               ↓              — ticks coa_verified on RMB when submitted
           Raw Material Batch — QC sets qc_status=Approved, coa_verified=1 (if Purchased)
               ↓              → Submit → stock becomes usable (remaining_qty = received_qty)
Stage 0A:  Stock Solution Batch (A1–A7, A5M)
               — ingredients drawn from Preparation Formula (scaled by target volume)
               — Mark Preparation Complete → deducts RMB stock → QC Pending
               — QC Passed → Submit → Released, available_volume set
               — QC Failed → Mark Wasted → stock loss logged, no reversal
               ↓
Stage 0B:  Medium Batch (medium_type = Green)   Medium Batch (medium_type = Red)
               — direct base-salt chemicals (RMB) + ssb_used (SSB draws, in mL)
               — QC Checkpoints 1&2 (Green) or 3&4 (Red): clarity, pH, sterility
               — Corrective Action child table + auto quality_flag
                 (Normal / Conditional Release / Rejected)
               — Mark Preparation Complete → deducts RMB + SSB stock → QC Pending
               — Submit → Released, deducts SSB mL, sets remaining_volume (litres)
               ↓                              ↓
Stage 0C:      Final Medium Batch — medium_sources child table (FMB Medium Source),
               ratio_pct auto-enforced 75:25 Green:Red, volume auto-calculated
               — QC Checkpoint 5: clarity, sterility, pH
               — Submit → deducts litres from each source Medium Batch
               ↓
Stage 1:   Production Batch — current_stage = Flask, generation_number = 1
               — qc_readings (Production Batch QC child, Process QC / Biological QC split)
               — stage_decision: Pending → Scale Up / Harvest / Dispose
               ↓  Scale Up requires: ≥1 QC reading, no Fail/contamination flagged,
                  role = Production Supervisor/Manager/QA Head/Admin/System Manager
Stage 2:   25 L PBR  (child batch, parent_batch → Flask, generation_number = 2)
               ↓  stage sequence + generation enforced in validate() — cannot skip/jump
Stage 3:   275 L PBR (generation_number = 3)
               ↓  contamination_status = Contaminated blocks Scale Up — forces Harvest/Dispose
                  (Return-to-Cultivation is also eligible from this stage — see below)
Stage 4:   925 L PBR (generation_number = 4)
               ↓
Stage 5:   6600 L PBR (generation_number = 5) — phase = Green Phase → Red Phase
               — record_phase_transition() whitelisted method (one-way, no reverting to Green)
               ↓  stage_decision = Harvest
Stage 6:   Harvest Batch — linked 1:1 to Production Batch (duplicate-guarded),
               harvested_volume capped at reactor_volume
               — on_submit: Production Batch.status = Harvested
               ↓
Stage 7:   Drying Batch — linked 1:1 to Harvest Batch, pre-fills wet_biomass_in from HB,
               yield_percentage auto-computed, QC = Assay
               — on_submit: writes actual_dry_weight/yield_percentage back to Harvest Batch
               ↓
Stage 8:   Harvest Batch.confirm_packing() — Approved → Packed
               (packing_date, packed_by, label_batch_no required)
               ↓
Stage 9:   Extraction Batch — dispatched to extraction_partner (Supplier)
               — theoretical_yield_kg = actual_dry_weight × 2.5% (hard-coded constant,
                 flagged for future config-doctype replacement)
               — yield_variance_flag: Normal (≤10%) / Warning (≤25%) / Critical (>25%)
               — mark_extract_received() → Processing
               ↓
Stage 10:  complete_extraction() → Completed (repacking_date + final_dispatch_date required)
```

### Return-to-Cultivation Loop (implemented)

`ProductionBatch.create_return_batch()` — whitelisted method, callable only from a
**submitted** batch at `275L PBR` or `6600L PBR` (`RETURN_ELIGIBLE_STAGES`). Withdraws
a culture volume (validated against `culture_volume_available - inoculum_volume_out`),
creates a brand-new Flask batch (`generation_number` forced to 1 regardless of source
generation — Roy's requirement), logs a **Cultivation Return Event** (read-only audit
record, cannot be created manually — `validate()` throws if `source_batch` is empty on
a new doc), and sets the source batch's `lineage_status = "Returned"`. This is modeled
as a Material Transfer, not Manufacturing, per the client's explicit requirement.

### Split Batch (implemented, not in original SRS draft)

`ProductionBatch.create_split_batches()` — whitelisted method that creates N (2–10)
sibling child batches at a specified next stage, all sharing the current batch as
`parent_batch`, optionally pre-allocating `inoculum_volume_per_child` and validating
total requested inoculum against the parent's remaining culture pool. Useful when one
reactor's culture is split across multiple next-stage reactors.

### Stage Details

| Stage | Vessel | Volume | Key Output |
|-------|--------|--------|-----------|
| Flask | Lab flask | ~250 mL | Seed culture, QC qualified |
| 25L PBR | Photobioreactor | 25 L | Scaled inoculum |
| 275L PBR | Photobioreactor | 275 L | Scaled culture |
| 925L PBR | Photobioreactor | 925 L | Scaled culture |
| 6600L PBR | Production reactor | 6600 L | Biomass (green then red phase) |
| Harvest | Centrifuge/filter | — | Wet biomass |
| Drying | Dryer | — | Dry biomass (kg) |
| Extraction | External partner | — | Astaxanthin oil/extract |

### Strain Generation Numbering

```
Flask     = Generation 1
25L PBR   = Generation 2
275L PBR  = Generation 3
925L PBR  = Generation 4
6600L PBR = Generation 5
```

Cannot skip generations. Linear progression enforced.

---

## 4. Module Requirements

### 4.1 Modules in Scope

| # | Module | Status |
|---|--------|--------|
| 1 | Initial Setup & Configuration | Done |
| 2 | HRMS & Workforce Management | Planned |
| 3 | Inventory Management | Partial (RMB done) |
| 4 | Procurement & Vendor Approval | Done |
| 5 | Purchase Invoice Pre-Approval & QC Verification | Done (manual COA flow) |
| 6 | Asset Management | Planned |
| 7 | Production Planning, Recipe Management & Outsource | In Progress |
| 8 | Sampling | Planned |
| 9 | Engineering Management | Planned |
| 10 | Finished Product & Packing | Planned |
| 11 | Sales Management | Planned |
| 12 | Accounting & Zoho Books Integration | Planned |
| 13 | Reporting & Dashboards | Partial |

### 4.2 Procurement & Vendor Approval Flow (Detailed)

```
Material Requirement Generated
    ↓
Approved Vendor Selected (check Approved Vendor List)
    ↓
Purchase Order Created (soft warning if vendor not in AVL)
    ↓
Material Delivered
    ↓
Material Receipt Note / Purchase Receipt (ERPNext)
    ↓
Vendor submits COA (physical/PDF)
    ↓
QA reviews COA manually against internal spec
    ↓
Decision:
    Approved → Chemical COA submitted → Raw Material Batch created
    Rejected → Return to vendor
```

**Key rule:** GRN (Purchase Receipt) is allowed immediately — COA review happens
in parallel via Chemical COA doctype. The COA Verified checkbox on RMB is the
gate before the material can be used in production.

---

## 5. Custom DocTypes — Full Field Reference

> Rewritten from the actual DocType JSON + controller `.py` files (all fields,
> naming series, and gate logic below were verified against code, not inferred).

### 5.1 Approved Vendor (AVL)

**Purpose:** Vendor qualification record. Redesigned from a 1-vendor:1-item model
into a **1-vendor : N-items** model via a child table, so one vendor record can
list every chemical it's approved to supply.

**Naming Series:** `AVL-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| supplier_name | Data | Yes | Display name |
| supplier_type | Select | Yes | Company / Individual / Partnership |
| supplier | Link:Supplier | No (read-only) | ERPNext supplier master |
| approved_items | Table:Approved Vendor Item | No | 1..N chemicals this vendor is approved for |
| approval_status | Select | No (read-only) | Approved |
| remarks | Text | No | |

**Child table: Approved Vendor Item** — `item_code` (Link:Item, required),
`material_name` (Data, read-only, `fetch_from: item_code.item_name`). This is a
**real DocType** (`approved_vendor_item.json`), not a Custom Field — it survives
`bench migrate` / `bench clear-cache` / fresh deployments (a prior custom-field
version did not).

**Validation logic (`overrides/purchase_order.py`):** on PO validate, item-group
detection (`item_utils.get_item_groups()`) identifies which PO line items are
`PURCHASED_RAW_MATERIAL_GROUPS`. For each, a single batched SQL JOIN against
`tabApproved Vendor Item` checks the chosen supplier is qualified. **Hard block**
(`frappe.throw`) if not — this was a soft `msgprint` warning in an earlier
iteration; the client confirmed hard-block is now correct (see Section 15).

---

### 5.2 Chemical COA

**Purpose:** Optional, detailed log of the QC Manager's manual review of a
vendor's Certificate of Analysis. Since the AVL/RMB simplification (Section 14),
this document is **no longer mandatory** — `coa_verified` on RMB can be ticked
directly without creating a Chemical COA. Use this doctype when operators want
parameter-by-parameter test records for audit purposes.

**Naming Series:** `COA-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| raw_material_batch | Link:Raw Material Batch | Yes | RMB this COA is for |
| status | Select | No (system-set) | Draft / Verified / Rejected |
| material_name | Data | Yes | |
| supplier | Link:Supplier | Yes | |
| item_code | Link:Item | No | |
| supplier_batch_no | Data | Yes | |
| grade | Data | No | |
| analysis_date | Date | Yes | |
| expiry_date / received_date / manufacture_date | Date | No | |
| coa_document_no | Data | No | |
| coa_attachment | Attach | No | |
| test_parameters | Table:COA Test Parameter | No | |
| overall_result | Select | Yes (to submit) | Pass / Fail |
| verified_by | Link:User | Yes (to submit) | |
| verification_date | Date | Yes (to submit) | |
| verification_remarks | Text | No | |

**Child table: COA Test Parameter** — `parameter_name` (Data, req), `specification`
(Data), `observed_value` (Data, req), `result` (Select Pass/Fail, req), `remarks`.

**Whitelisted function `get_spec_parameters(item_code)`** — queries `QC Parameter
Spec` filtered to `applicable_doctype = "Raw Material Batch"` + `item_code`,
builds a human-readable specification string (range, `>=`, `<=`, or exact text),
and returns pre-filled rows for the "Load Spec Template" button.

**`before_submit` gate:** `overall_result`, `verified_by`, `verification_date` all
required → sets `status = "Verified"` (or `"Rejected"` if result is Fail) → if
`raw_material_batch` is set, loads that RMB and sets `coa_verified = 1`,
`coa_verified_by = verified_by`, then saves it (`ignore_permissions=True`).

---

### 5.3 Raw Material Batch (RMB)

**Purpose:** Central pharma-grade inventory record for every chemical batch —
purchased *or* in-house (e.g. DI Water). Tracks identity, quantities, QC
decision, COA verification, storage, and PO/PR links.

**Naming Series:** `RMB-CHEM-.YYYY.-.####`

**Status values:** `Received / QC Pending / Approved / Rejected / In Use / Exhausted`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| batch_source | Select | Yes | **Purchased / In-house** — drives which submit checks apply |
| material_name | Data | Yes | |
| item_code | Link:Item | No | |
| supplier | Link:Supplier | No* | *Required at submit only if Purchased |
| supplier_batch_no | Data | No* | *Required at submit only if Purchased |
| coa_number | Data | No | |
| mfg_date / expiry_date | Date | No | expiry must be strictly after mfg |
| received_date | Date | No | |
| received_qty | Float | Yes | |
| received_qty_uom | Link:UOM | No | |
| consumed_qty / remaining_qty | Float | Read-only | Kept in sync in `before_save` while Draft |
| storage_condition | Select | No | Room Temperature / 2-8°C / -20°C / -80°C / Dry Place |
| warehouse | Link:Warehouse | No | Must be a leaf warehouse, not a group node |
| qc_status | Select | No | Pending / Approved / Rejected — **required Approved at submit, all sources** |
| qc_checked_by / qc_date / qc_remarks | — | No | |
| coa_attachment | Attach | No | |
| coa_verified | Check | No* | *Required at submit only if Purchased |
| coa_verified_by | Link:User | No | |
| purchase_order / purchase_receipt | Link | No | |
| status | Select | Read-only | Received / QC Pending / Approved / Rejected / In Use / Exhausted |

**`on_submit` gate (`raw_material_batch.py`):**
1. `qc_status` must be `Approved` — applies to **every** batch, Purchased or In-house.
2. If `batch_source == "Purchased"`: `supplier`, `supplier_batch_no`, `expiry_date`,
   and `coa_verified` are additionally required.
3. Sets `status = "Approved"`, `consumed_qty = 0`, `remaining_qty = received_qty`.

**`on_cancel`:** blocked with `frappe.throw` if `consumed_qty > 0`. Otherwise
resets `status = "Received"`, zeroes both qty fields.

**`recalculate_remaining_qty()`** — recomputes `consumed_qty`/`remaining_qty` by
summing Stock Consumption Log entries (Consumed + Written Off minus Reversed);
auto-sets `status = "Exhausted"` if the result hits zero. Exposed as whitelisted
`recalculate_stock(rmb_name)` for the client "Recalculate Stock" button.

**Whitelisted `bulk_submit_rmbs(names)`** — submits a list of Draft RMBs in one
call (used after "Create Raw Material Batches" on a PR), returns a per-batch
`{submitted: [...], failed: [{name, reason}]}` result so partial failures don't
silently drop.

---

### 5.4 Item Groups → Raw Material Classification (`item_utils.py`)

**Purpose:** the single source of truth for "is this item a trackable raw
material, and is it purchased or in-house" — replaces all earlier
`item_code.startswith("CHEM")` string-matching, which was fragile.

| Constant | Groups | Meaning |
|----------|--------|---------|
| `PURCHASED_RAW_MATERIAL_GROUPS` | Base Salts, Trace Elements, Nutrients, Vitamins | Needs AVL check on PO, COA/expiry gate on RMB submit |
| `IN_HOUSE_RAW_MATERIAL_GROUPS` | Lab Consumables | No vendor, no COA (e.g. DI Water) |
| `ALL_TRACKABLE_GROUPS` | union of the above | Anything that can become an RMB |

`get_item_groups(item_codes)` does one batched `SELECT ... WHERE name IN (...)`
regardless of item count — used by both the PO hard-block and PR→RMB creation.

---

### 5.5 QC Parameter Spec

**Purpose:** Master data defining acceptable parameter ranges. Feeds Chemical
COA's "Load Spec Template".

**Naming Series:** `QCS-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| parameter_name | Data | Yes | |
| applicable_doctype | Select | Yes | Raw Material Batch / Stock Solution Batch / Green Medium Batch / Red Medium Batch / Final Medium Batch / Production Batch / Harvest Batch |
| item_code | Link:Item | No | |
| parameter_type | Select | No | Appearance / Assay / Clarity / pH / Solubility / Heavy Metals / Moisture / OD / Cell Count / Dry Weight / PAR / Cell Size / Microscopy / Other |
| unit | Data | No | |
| min_value / max_value | Float | No | |
| expected_text | Data | No | For text-type params, e.g. "White crystalline powder" |
| is_critical | Check | No | |
| checkpoint_number | Int | No | Maps to the QC1–QC10 checkpoint numbering (Section 8) |
| remarks | Text | No | |

*(Note: the applicable_doctype option list still lists "Green Medium Batch" /
"Red Medium Batch" as legacy option values, even though the actual doctype is
now the unified `Medium Batch` with `medium_type` = Green/Red — cosmetic drift
in the Select options, harmless but worth tidying if this doctype is touched.)*

---

### 5.6 Stock Consumption Log (SCL)

**Purpose:** Immutable audit trail for every raw-material consumption event.
This is the **source of truth** for RMB `remaining_qty` — never trust the RMB
fields alone.

**Naming Series:** `SCL-.YYYY.-.####`

| Field | Type | Notes |
|-------|------|-------|
| log_date | Datetime | Read-only |
| action | Select | Consumed / Written Off (Loss) / Reversed |
| raw_material_batch | Link:Raw Material Batch | |
| material_name / uom / balance_after | — | Read-only, denormalized at write time |
| qty_change | Float | Signed — negative for Consumed, positive for Reversed |
| source_doctype | Select | Stock Solution Batch / Medium Batch / Final Medium Batch / Production Batch / Raw Material Batch |
| source_document | Dynamic Link | |
| preparation_stage | Data | e.g. solution_type or doctype short name |
| performed_by | Link:User | |
| remarks | Text | |

**Reconciliation SQL** (`recalculate_remaining_qty`):
```sql
SELECT
    SUM(CASE WHEN action IN ('Consumed','Written Off (Loss)')
        THEN ABS(qty_change) ELSE 0 END) AS total_consumed,
    SUM(CASE WHEN action = 'Reversed'
        THEN ABS(qty_change) ELSE 0 END) AS total_reversed
FROM `tabStock Consumption Log`
WHERE raw_material_batch = %s
```
`net_consumed = total_consumed - total_reversed`; `remaining = received_qty - net_consumed`.

All deduction/reversal writes to SCL go through **`pluviago_biotech/utils/stock_utils.py`**
— `deduct_raw_materials()`, `reverse_raw_materials()`, `log_waste()` — which
validates every row (UOM match, available stock) *before* writing anything
(fail-fast, no partial state on error).

---

### 5.7 Preparation Formula + Formula Item

**Purpose:** Master "recipe" doctype — replaces hard-coding SSB formulations
per-document. One `Preparation Formula` record holds a reference volume + a list
of ingredient rows; any target volume is scaled proportionally.

**Preparation Formula** — naming: `field:formula_name` (name = the formula_name
value itself, not a counter series).

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| formula_name | Data | Yes | Also the document name |
| applies_to | Select | Yes | Stock Solution Batch / Green Medium Batch / Red Medium Batch |
| solution_type | Data | No | e.g. "A1" — links formula to an SSB type |
| reference_volume / reference_volume_uom | Float / Link:UOM | Yes | The recipe's base volume, e.g. "per 1 L" |
| notes | Small Text | No | |
| items | Table:Formula Item | Yes | Ingredient rows |

**Formula Item** — `item_code` (Link:Item, req), `material_name` (read-only,
fetched), `quantity` (Float, req), `uom` (Link:UOM), `notes`.

**Whitelisted `get_formula_with_batches(formula_name, target_volume,
target_volume_uom)`** — normalizes both reference and target volumes to mL
(`_to_ml()`, guards against L/mL mismatch), computes `scale = target_ml /
reference_ml`, returns each ingredient's **scaled quantity** plus the list of
currently available, approved, non-exhausted Raw Material Batches for that
item_code (sorted by soonest expiry first) — this is what powers the "Load Full
Formula" dialog on Stock Solution Batch.

---

### 5.8 Stock Solution Batch (SSB)

**Purpose:** Concentrated stock solutions (A1–A7, A5M) prepared in bulk from raw
chemicals, then drawn from when preparing Medium Batches. **Fully implemented**,
including the physical-preparation state machine.

**Naming Series:** `SSB-{solution_type}-.YYYY.-.MM.-.####` (custom `autoname()`
embeds the solution type in the batch number, e.g. `SSB-A1-2026-04-0001`)

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| solution_type | Select | Yes | A1 / A2 / A3 / A4 / A5 / A6 / A7-I…A7-VI |
| batch_number | Data | Read-only | = `self.name` |
| preparation_date | Date | Yes | |
| prepared_by | Link:User | Yes | |
| sop_reference | Data | No | |
| target_volume / target_volume_uom | Float / Link:UOM | Yes/No | |
| shelf_life_days | Int | No | Drives auto-calculated `expiry_date` |
| expiry_date | Date | Read-only | = `preparation_date + shelf_life_days` |
| ingredients | Table:Stock Solution Ingredient | No | |
| sterilization_method | Select | No | Autoclaving / Filter Sterilization / None |
| sterilization_temp / duration / done / date | — | No | |
| qc_status | Select | No | Pending / Passed / Failed |
| ph_value | Float | No | |
| qc_checked_by / qc_date / qc_remarks | — | No | |
| **preparation_status** | Select | Read-only, system-driven | **Draft → QC Pending → Released** (or **Wasted**) |
| released_date / released_by | — | Read-only | Set on submit |
| available_volume | Float | Read-only | Litres — set on submit from `target_volume` (normalized) |
| volume_used | Float | Read-only | mL — decremented by Medium Batch consumption |
| status | Select | Read-only | Draft / Approved / Partially Used / Used / Rejected / Wasted |
| remarks | Text | No | |

**Child table: Stock Solution Ingredient** — `item_code` (req), `item_name`,
`raw_material_batch` (Link:RMB, **required** — traceability), `qty` (req),
`uom` (req), `remarks`.

**`validate()` — `_validate_raw_material_batches()`:** every ingredient row's
linked RMB must be: (1) submitted (`docstatus == 1`), (2) `qc_status ==
Approved`, (3) `coa_verified` true *unless* `batch_source == "In-house"`, and
(4) UOM-compatible (weight units `mg/g/kg` cannot be mixed with volume units
`mL/L` between the ingredient row and the RMB's stock UOM).

**State machine (three whitelisted methods, not a simple submit):**
1. **`mark_preparation_complete()`** — Draft only, requires ≥1 ingredient row.
   Calls `stock_utils.deduct_raw_materials(action="Consumed")` (deducts RMB
   stock, logs SCL) → `preparation_status = "QC Pending"`. **Irreversible** —
   after this, `on_cancel` is blocked.
2. **`mark_wasted(reason)`** — QC Pending only. Logs all ingredients as
   `Written Off (Loss)` (no stock reversal — chemicals were physically
   consumed) → `preparation_status = status = "Wasted"`.
3. **`on_submit`** (standard Frappe submit) — requires
   `preparation_status == "QC Pending"` and `qc_status == "Passed"`. Sets
   `preparation_status = "Released"`, `released_date/by`, computes
   `available_volume` in **litres** from `target_volume`/`target_volume_uom`
   (mL → ÷1000), `status = "Approved"`.

**`on_cancel`:** allowed only if `preparation_status == "Draft"` (i.e.
`mark_preparation_complete` was never called, so nothing was ever deducted).

---

### 5.9 Medium Batch (unified — replaces the earlier "Green/Red Medium Batch" design)

**Purpose:** A single doctype for both Green and Red medium preparation,
distinguished by `medium_type`. The original SRS-era design (Section 5.7/5.8 of
earlier drafts) proposed two separate doctypes; the implementation consolidated
them since ~90% of the logic (QC checkpoints, SSB draws, direct chemicals,
corrective actions, submit state machine) is identical and type-specific
formulation constants live in Python (`_GREEN_BASE_SALTS`, `_RED_BASE_SALTS`,
`_GREEN_SSB_ADDITIONS`, `_RED_SSB_ADDITIONS` in `medium_batch.py`) rather than
as separate schemas.

**Naming Series:** `autoname()` picks `MED-GRN-.YYYY.-.MM.-.####` or
`MED-RED-.YYYY.-.MM.-.####` based on `medium_type`.

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| medium_type | Select | Yes | Green / Red |
| batch_number | Data | Read-only | |
| preparation_date | Date | Yes | |
| prepared_by | Link:User | Yes | |
| shelf_life_days | Int | No | Drives auto expiry_date |
| storage_condition | Select | No | 2-8°C / Room Temperature |
| final_required_volume | Float | Yes | Target volume in **litres** |
| medium_volume_calculated | Float | Read-only | `before_save`: `final_required_volume × 0.75` (Green) or `× 0.25` (Red) — **this is per-medium-batch scaling, not the FMB 75:25 split; see 5.10** |
| remaining_volume / volume_consumed | Float | Read-only | Litres |
| direct_chemicals | Table:Medium Direct Ingredient | No | Base salts (RMB-linked) |
| ssb_used | Table:Medium SSB Usage | No | SSB draws, volumes in **mL** |
| sterilization_method / done / date | — | No | |
| top_up_done | Check | No | **Required before `mark_preparation_complete()` for Green** — confirms DI water top-up to final volume |
| qc_checkpoint_1_clarity (+date/by) | Select | No | Green only — pre-sterilization clarity |
| qc_checkpoint_2_clarity/ph/sterility (+date/by) | — | No | Green only — final release checks |
| qc_checkpoint_3_clarity (+date/by) | Select | No | Red only — pre-sterilization clarity |
| qc_checkpoint_4_clarity/ph/sterility (+date/by) | — | No | Red only — final release checks |
| overall_qc_status | Select | No | Pending / Passed / Failed |
| corrective_actions | Table:Medium Batch Corrective Action | No | See below |
| quality_flag | Select | Read-only, auto-set | Normal / Conditional Release / Rejected |
| preparation_status | Select | Read-only | Draft → QC Pending → Released (or Wasted) |
| status | Select | Read-only | Draft / Approved / Partially Used / Used / Rejected / Wasted |
| remarks | Text | No | |

**Child table: Medium Direct Ingredient** — `chemical_name` (req), `item_code`,
`raw_material_batch` (Link:RMB, **req**), `quantity` (req), `uom`,
`concentration`, `remarks`.

**Child table: Medium SSB Usage** — `solution_type` (Select, req, includes A5M),
`stock_solution_batch` (Link:SSB, req), `volume_used_ml` (req).

**Child table: Medium Batch Corrective Action** — `attempt_number` (Int,
read-only, auto-numbered), `action_date`/`action_by` (req), `corrective_action_taken`
(req), `re_qc_required` (Check), `re_qc_result` (Select Pass/Fail), `remarks`.
Shared between Medium Batch and Final Medium Batch.

**`validate()` gates:**
- `_validate_ssb_rows()`: SSB rows are type-checked against the correct set for
  the medium (`_GREEN_SSB_TYPES = {A1..A5}`, `_RED_SSB_TYPES = {A5M, A6,
  A7-I..VI}`); linked SSB must be `docstatus==1`, `preparation_status ==
  "Released"`, `qc_status == "Passed"`, and not expired.
- `_validate_direct_chemical_rows()`: linked RMB must be approved & submitted,
  and not expired.
- If `overall_qc_status == "Passed"`, the type-specific checkpoint fields
  (clarity/pH/sterility for QC1&2 or QC3&4) must all already be filled with
  passing values — you cannot mark Passed and skip a checkpoint.
- `apply_corrective_action_logic()` (in `stock_utils.py`, shared with FMB) —
  auto-numbers corrective action rows, derives `quality_flag` from the last
  row's `re_qc_result` (`Normal` if no CA rows; `Conditional Release` if last
  re-QC = Pass; `Rejected` + forces `overall_qc_status = "Failed"` if last
  re-QC = Fail), and blocks `overall_qc_status = "Passed"` while a logged
  corrective action's re-QC hasn't yet passed.

**State machine (mirrors SSB):**
1. **`mark_preparation_complete()`** — requires ≥1 direct chemical row, ≥1 SSB
   row, and (Green only) `top_up_done` ticked. Deducts RMB stock via
   `stock_utils.deduct_raw_materials()` → `preparation_status = "QC Pending"`.
2. **`mark_wasted(reason)`** — QC Pending only → logs waste, no reversal →
   `Wasted`.
3. **`on_submit`** — requires `preparation_status == "QC Pending"` and
   `overall_qc_status == "Passed"`. Sets `Released`/`Approved`,
   `remaining_volume = medium_volume_calculated`, `volume_consumed = 0`, then
   **`stock_utils.deduct_ssb_volume()`** deducts mL from every linked SSB
   (fail-fast: validates SSB not expired, `Released`, and enough `remaining_ml`
   before writing any row).
4. **`on_cancel`** — allowed only if still `Draft` (never physically prepared).

**Whitelisted `get_medium_formula(medium_type, target_volume)`** — returns
scaled base-salt quantities (with available RMBs per chemical) and scaled SSB
mL requirements (with available, non-expired, Released SSBs per solution type),
**plus a computed DI Water row** (`target_volume × 1000 − Σ SSB mL`) with its
own available RMBs — this is the full "Load Full Formula" dialog data source.

---

### 5.10 Final Medium Batch (FMB)

**Purpose:** Combines Green + Red Medium Batches in the immutable 75:25 ratio.

**Naming Series:** `FMB-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| preparation_date | Date | Yes | |
| prepared_by | Link:User | Yes | |
| final_required_volume | Float | Yes | Litres |
| actual_final_volume | Float | No | |
| remaining_volume / volume_consumed | Float | Read-only | Litres |
| medium_sources | Table:FMB Medium Source | Yes | Exactly the Green + Red sourcing rows |
| shelf_life_days / expiry_date | — | No | |
| storage_condition | Select | No | 2-8°C / Room Temperature |
| status | Select | Read-only | Draft / Approved / Partially Used / Used / Rejected |
| aseptic_mixing_done / date | — | No | |
| sop_reference | Data | No | |
| qc_checkpoint_5_clarity / sterility | Select | No | Pass/Fail(/By Process/Pending) |
| ph_value / turbidity | Float | No | |
| qc_status | Select | No | Pending / Passed / Failed |
| corrective_actions | Table:Medium Batch Corrective Action | No | Same child doctype as Medium Batch |
| quality_flag | Select | Read-only, auto-set | Same logic as Medium Batch |
| remarks | Text | No | |

**Child table: FMB Medium Source** — `medium_type` (Green/Red, req),
`medium_batch` (Link:Medium Batch, req), `ratio_pct` (Read-only), `volume_required`
(Read-only, computed).

**Business rule — 75:25 ratio auto-calculated, not user-editable** (enforced
via the `ratio_pct`/`volume_required` fields being read-only and populated by
server logic, not free entry).

**Stock movement:** on FMB submit, `stock_utils.deduct_medium_volume()` →
`_deduct_from_medium_sources()` deducts litres from each linked Medium Batch
(fail-fast: checks expiry + remaining volume before any write). On FMB cancel,
symmetric `reverse_medium_volume()` → `_reverse_medium_sources()` restores them.
The **same functions are reused** for Production Batch ↔ FMB consumption (see
5.11) — `doc.doctype` dispatches which reversal path runs.

---

### 5.11 Production Batch

**Purpose:** Tracks the biological cultivation lineage from Flask through
6600L PBR, including inter-batch parent/child relationships, stage-decision
gating, contamination handling, and the Return-to-Cultivation / Split Batch
workflows. **This is the most complex controller in the app** — see
`pluviago_biotech/doctype/production_batch/production_batch.py`.

**Naming Series:** `PB-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| batch_number | Data | Read-only | |
| strain | Link:Pluviago Strain | Yes | |
| generation_number | Int | Yes | 1 (Flask) – 5 (6600L); enforced (see below) |
| parent_batch | Link:Production Batch | No | Lineage pointer (immediate parent, one hop) |
| mother_batch | Link:Production Batch | Read-only | Ultimate lineage root — auto-computed in `before_validate()`, self-referencing on root batches, inherited unchanged through scale-up/split/return. Added for Roy's "Mother Culture Logic" requirement. |
| phase | Select | No | Green Phase / Red Phase / N/A — only meaningful at 6600L PBR |
| start_date / expected_completion / actual_completion | Date | No | actual_completion read-only, auto-set on terminal decision |
| sop_reference | Data | No | |
| current_stage | Select | Yes | Flask / 25L PBR / 275L PBR / 925L PBR / 6600L PBR / Harvested / Disposed |
| inoculation_date | Date | No | |
| reactor_volume | Float | Read-only | Auto-set from `STAGE_VOLUMES` map in `before_validate` |
| planned_volume | Float | No | |
| final_medium_batch | Link:Final Medium Batch | No | |
| medium_volume_used | Float | No | Litres consumed from the FMB |
| culture_volume_available | Float | No | This batch's own producible culture pool |
| inoculum_volume_in | Float | No | Drawn from parent's pool at inoculation |
| inoculum_volume_out | Float | Read-only | Cumulative amount withdrawn *from this batch* by children |
| qc_readings | Table:Production Batch QC | No | See below |
| stage_decision | Select | No | Pending / Scale Up / Harvest / Dispose |
| decision_date / decision_by / decision_remarks | — | No | |
| harvest_batch | Link:Harvest Batch | Read-only | Set by Harvest Batch on submit |
| contamination_status | Select | No | Clean / Contaminated / Suspect / Under Investigation |
| status | Select | No | Active / Harvested / Disposed / Scaled Up / Contaminated |
| lineage_status | Select | No | Active / Returned / Archived |
| phase_transition_date/by/notes | — | Read-only | Set by `record_phase_transition()` |
| remarks | Text | No | |

**Child table: Production Batch QC** — `qc_type` (Select, req: **Process QC /
Biological QC** — the client-mandated split), `culture_phase`, `qc_date` (req),
`qc_by`, `overall_result` (Pass/Fail/Pending), `contamination_detected` (Check),
`par_value`, `ph_value`, `od_value`, `automation_notes` (Process QC fields);
`cell_count`, `cell_size`, `dry_weight`, `assay_value`, `microscopy_result`
(Clean/Contaminated/Suspect) (Biological QC fields); `corrective_action`, `remarks`.

**Stage/generation constants:**
```python
STAGE_SEQUENCE = ["Flask","25L PBR","275L PBR","925L PBR","6600L PBR","Harvested","Disposed"]
STAGE_TO_GEN   = {"Flask":1, "25L PBR":2, "275L PBR":3, "925L PBR":4, "6600L PBR":5}
STAGE_VOLUMES  = {"Flask":1, "25L PBR":25, "275L PBR":275, "925L PBR":925, "6600L PBR":6600}
RETURN_ELIGIBLE_STAGES = ("275L PBR", "6600L PBR")
```

**`before_validate()`:** sets `reactor_volume` from `STAGE_VOLUMES`, defaults
`lineage_status = "Active"`, and computes `mother_batch` via `_set_mother_batch()`
(self-referencing on root batches, otherwise inherits the parent's already-computed
`mother_batch` in O(1) — no recursive walk) — all before the `validate()` gates below run.

**`validate()` gates (in order):**
1. Self-parent guard — `parent_batch != self.name`.
2. **Stage sequence enforcement** — if `parent_batch` set and both parent/current
   stages are in `STAGE_SEQUENCE` and current isn't Flask, current stage index
   must be exactly `parent_stage_index + 1` (no skipping, no jumping back).
3. `stage_decision` → `status` sync (Dispose→Disposed, Harvest→Harvested,
   Scale Up→Scaled Up).
4. **Generation number enforcement:**
   - Root batch (no parent): `generation_number` must equal `STAGE_TO_GEN[current_stage]`.
   - Child at Flask (Return-to-Cultivation): must be exactly `1`, always — even
     though the parent may be at generation 3 or 5.
   - Child at any other stage: must be exactly `parent.generation_number + 1`.
5. Auto-sets `actual_completion = today()` on Harvest/Dispose if not already set.
6. **Contamination gate** — `contamination_status == "Contaminated"` blocks
   `stage_decision = "Scale Up"`.
7. **Role gate** — Scale Up requires the user to hold one of `Production
   Manager, Production Supervisor, QA Head, Pluviago Admin, System Manager`.
8. **QC gate for Scale Up** — requires ≥1 `qc_readings` row; blocks if any row
   has `contamination_detected` ticked or `overall_result == "Fail"`.
9. **Reactor capacity check** — `inoculum_volume_in + medium_volume_used` must
   not exceed `reactor_volume`.

**`before_submit`:** blocks if `stage_decision == "Pending"`.

**`on_submit`:** deducts `medium_volume_used` from the linked FMB
(`stock_utils.deduct_medium_volume`); deducts `inoculum_volume_in` from the
**parent's** culture pool (`_deduct_inoculum_from_parent` — validates against
`parent.culture_volume_available - parent.inoculum_volume_out` before writing).

**`on_cancel`:** reverses both of the above symmetrically, and
`_restore_parent_status()` flips the parent back to `Active` if this was its
only submitted child.

**Whitelisted methods:**
- `record_phase_transition(new_phase, transition_date, transitioned_by, notes)`
  — 6600L PBR only, submitted docs only, Green→Red one-way (cannot revert).
- `mark_returned()` / `archive_batch()` — set `lineage_status`.
- `create_return_batch(withdrawal_volume, dilution_medium_batch,
  dilution_volume, return_date, returned_by, reason)` — the Return-to-Cultivation
  workflow (see Section 3). Validates stage eligibility, batch not already
  closed, withdrawal ≤ remaining culture; creates a new Flask child at
  Generation 1, inserts a **Cultivation Return Event** record, sets this
  batch's `lineage_status = "Returned"`. The new Flask's `mother_batch` is
  inherited unchanged from the source batch (origin survives the return),
  while `generation_number` resets to 1 — the two fields track different things.
- `create_split_batches(n, next_stage, inoculation_date, medium_batch,
  inoculum_volume_per_child)` — creates 2–10 sibling children at the same next
  stage, validating stage sequence and (if given) that total pre-allocated
  inoculum doesn't exceed remaining culture.
- `get_lineage()` — walks `parent_batch` pointers up to the root.
- `get_children()` / `get_full_tree(max_depth=10)` — walks down for genealogy
  reporting.

---

### 5.12 Pluviago Strain

**Purpose:** Master data for algae strains, including cryopreservation and
lineage-of-strain tracking (distinct from Production Batch lineage).

**Naming Series:** `STR-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| strain_id / strain_name | Data | Yes | |
| strain_type | Select | No | Microalgae / Cyanobacteria / Other |
| species | Data | No | e.g. Haematococcus pluvialis |
| status | Select | No | Active / In Use / Retired / Quarantined |
| source | Data | No | |
| acquisition_date | Date | No | |
| parent_strain | Link:Pluviago Strain | No | For strain-level lineage (separate from batch lineage) |
| generation_count | Int | Read-only | |
| culture_conditions / notes | Text | No | |
| storage_condition | Select | No | 4°C / Room Temperature / Liquid Nitrogen / Cryopreserved / Other |
| storage_location | Data | No | |
| cryopreservation_date | Date | No | |
| revival_sop | Data | No | |
| last_verification_date | Date | No | |
| verified_by | Link:User | No | |

---

### 5.13 Harvest Batch

**Naming Series:** `HB-.YYYY.-.####` · **1:1 with Production Batch** (duplicate
Harvest Batch for the same PB is blocked at `validate()`).

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| production_batch | Link:Production Batch | Yes | |
| harvest_date | Date | Yes | |
| harvested_by | Link:User | No | |
| harvested_volume | Float | No | Capped at linked PB's `reactor_volume` |
| wet_biomass_kg | Float | No | |
| drying_batch | Link:Drying Batch | Read-only | Set by Drying Batch on submit |
| qc_status | Select | No | Pending / Passed / Failed — **required Passed at submit** |
| assay_type | Select | No | HPLC / Spectrophotometry / Gravimetric / Other |
| assay_results / extract_purity | — | No | |
| actual_dry_weight / yield_percentage | Float | Read-only | Written back from Drying Batch |
| packing_date / packed_by / batch_size_packed / no_of_units / label_batch_no | — | No | Used by `confirm_packing()` |
| warehouse / item_code / erpnext_batch | — | No | |
| status | Select | Read-only | Draft / Approved / Packed / Dispatched / Rejected |

**`validate()`:** linked Production Batch must be in a harvestable state
(`Harvested/Active/Contaminated/Scaled Up`); if PB is `Active`/`Scaled Up` its
`stage_decision` must already be `Harvest`. Harvested volume cannot exceed PB
reactor capacity. Duplicate-HB guard as above.

**`before_submit`:** `qc_status == "Passed"` required.

**`on_submit`:** `status = "Approved"`; writes back to Production Batch:
`status = "Harvested"`, `harvest_batch = self.name`, `actual_completion = today()`.

**`on_cancel`:** reverses the above (`status = "Draft"`; PB → `Active`,
`harvest_batch = None`).

**Whitelisted `confirm_packing()`** — `Approved → Packed`, requires
`packing_date`, `packed_by`, `label_batch_no` all set (label verification gate).

---

### 5.14 Drying Batch

**Naming Series:** `DB-.YYYY.-.####` · **1:1 with Harvest Batch**.

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| harvest_batch | Link:Harvest Batch | Yes | Must be submitted + status Approved/Packed |
| drying_date | Date | Yes | |
| operator | Link:User | No | |
| sop_reference | Data | No | |
| wet_biomass_in | Float | No | Pre-filled from HB's `wet_biomass_kg` if empty |
| drying_method | Select | Yes | Spray Drying / Freeze Drying / Oven Drying |
| drying_temperature / drying_start / drying_end | — | No | |
| target_dry_weight | Float | No | |
| actual_dry_weight | Float | Yes | |
| yield_percentage | Float | Read-only | Auto = `actual_dry_weight / wet_biomass_in × 100` |
| moisture_content | Float | No | |
| qc_status | Select | No | Pending / Passed / Failed — **required Passed before submit** |
| status | Select | Read-only | Draft / Approved / Rejected |

**`validate()`:** HB must be submitted & Approved/Packed; pre-fills
`wet_biomass_in`; duplicate-DB guard (one submitted Drying Batch per HB).

**`on_submit`:** `status = "Approved"`; writes `actual_dry_weight`,
`yield_percentage`, `drying_batch = self.name` back onto the Harvest Batch.

**`on_cancel`:** reverses (`status = "Draft"`; clears the HB fields it wrote).

---

### 5.15 Extraction Batch

**Naming Series:** `EB-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| harvest_batch | Link:Harvest Batch | Yes | Must be Approved/Packed |
| dispatch_date / dispatched_by | — | No | |
| extraction_partner | Link:Supplier | No | External partner |
| dispatch_qty / dispatch_doc_ref | — | No | |
| incoming_qc_date/by/status/remarks | — | No | status: Pending/Passed/Failed — **Failed blocks submit** |
| assay_type | Select | No | HPLC / Spectrophotometry / Gravimetric / Other |
| extract_purity / extract_concentration | Float | No | |
| coa_attachment | Attach | No | |
| repacking_date / repacked_by | — | No | Required by `complete_extraction()` |
| extract_qty / extract_batch_no | — | No | |
| final_dispatch_date / final_customer / final_dispatch_qty | — | No | Required by `complete_extraction()` |
| coa_issued | Check | No | |
| theoretical_yield_kg | Float | Read-only | `= HB.actual_dry_weight × EXPECTED_ASTAXANTHIN_FRACTION (2.5%, hard-coded constant — flagged for a future config doctype)` |
| yield_variance_pct | Float | Read-only | `(extract_qty − theoretical) / theoretical × 100` |
| yield_variance_flag | Select | Read-only | **Normal** (≤10%) / **Warning** (≤25%) / **Critical** (>25%, `msgprint` orange warning fired) |
| status | Select | Read-only | Draft / Dispatched / Processing / Completed / Rejected |

**`validate()`:** HB status check; blocks submit if `incoming_qc_status ==
"Failed"`; runs `_calculate_yield_variance()` every save (live-updates as
`extract_qty` is entered).

**`on_submit`:** requires `incoming_qc_status` in `(Passed, Pending)`; sets
`status = "Dispatched"`; HB `status = "Dispatched"`.

**`on_cancel`:** `status = "Draft"`; HB `status = "Approved"`.

**Whitelisted methods:**
- `mark_extract_received(received_date, received_by)` — `Dispatched →
  Processing`, requires `extract_qty` entered.
- `complete_extraction()` — `Processing → Completed`, requires
  `repacking_date` + `final_dispatch_date`.

---

### 5.16 Contamination Incident

**Naming Series:** `CI-.YYYY.-.####`

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| incident_date | Date | Yes | |
| production_batch | Link:Production Batch | Yes | |
| mother_batch | Link:Production Batch | Read-only | `fetch_from: production_batch.mother_batch` — the ultimate lineage origin, for at-a-glance contamination investigation |
| reactor_stage | Select | No | Flask / 25L PBR / 275L PBR / 925L PBR / 6600L PBR |
| reported_by | Link:User | Yes | |
| culture_phase_at_incident | Select | No | N/A / Green Phase / Red Phase |
| status | Select | No | Open / Under Investigation / Resolved / Closed |
| contamination_type | Select | Yes | Bacterial / Fungal / Yeast / Mixed / Unknown |
| visual_observation / microscopy_observation | Text | No | |
| root_cause_category | Select | Yes (to submit) | Operator Error / Equipment Failure / Media Contamination / Environmental / Unknown |
| root_cause_analysis | Text | No | |
| decision | Select | Yes (to submit) | Pending / Harvest Immediately / Dispose / Continue with Monitoring |
| decision_date / decision_by / decision_rationale | — | Auto-filled | Set when `decision` moves off Pending |
| action_taken | Text | No | |
| batch_disposed | Check | No | Auto-sets `disposal_date`/`disposal_by` when ticked |
| corrective_action / preventive_action | Text | No | |
| follow_up_date / done / notes | — | No | |

**`validate()`:** auto-fills `decision_date`/`decision_by` when `decision`
leaves Pending; auto-fills `disposal_date`/`disposal_by` when `batch_disposed`
is ticked.

**`after_insert()`:** immediately flags the linked Production Batch —
`contamination_status = "Contaminated"`, `status = "Contaminated"` — **before**
the incident is even submitted, so downstream Scale Up is blocked as soon as an
incident is logged, not only once it's formally closed.

**`before_submit`:** `decision` cannot be Pending; `status` must be
Resolved/Closed; `root_cause_category` required (GMP traceability requirement).

**`on_cancel`:** re-checks for *other* open/unsubmitted incidents on the same
Production Batch — if none remain, restores it to `contamination_status =
"Clean"`, `status = "Active"`.

---

### 5.17 Cultivation Return Event

**Naming Series:** `CRE-.YYYY.-.####` — **entirely read-only fields**, created
exclusively by `ProductionBatch.create_return_batch()`.

| Field | Type | Notes |
|-------|------|-------|
| source_batch / child_batch | Link:Production Batch | Both required, both read-only |
| source_stage / source_phase | Data | Snapshot at time of return |
| withdrawal_volume | Float | |
| dilution_medium_batch | Link:Final Medium Batch | |
| dilution_volume / total_volume_to_flask | Float | |
| return_date / returned_by / reason | — | |
| status | Select | Always "Completed" |

**`validate()`:** if this is a new document and `source_batch` is empty,
`frappe.throw` — "do not create manually," enforcing that this doctype is only
ever populated via the whitelisted method, never by hand.

---

## 6. Stock Solution Formulations

### A1 — Green Trace Element Stock (1 L)

**Storage:** 2–8°C | **Expiry:** 1 year | **Sterilization:** Autoclave

| Chemical | Formula | Qty (per 1L) |
|----------|---------|-------------|
| Manganese II Chloride | MnCl₂·4H₂O | 41 mg |
| Zinc Chloride | ZnCl₂ | 5 mg |
| Cobalt Chloride | CoCl₂·6H₂O | 2 mg |
| Sodium Molybdate | Na₂MoO₄·2H₂O | 4 mg |

**Usage in media:** 18 mL per 1L Green Medium

### A2 — Vitamin Stock (500 mL)

**Storage:** 2–8°C Dark | **Expiry:** 1 year | **Sterilization:** 0.22µm Filter (NOT autoclave)

| Chemical | Formula | Qty (per 500mL) |
|----------|---------|----------------|
| Vitamin B12 | C₆₃H₈₈CoN₁₄O₁₄P | 25 mg |
| Biotin | C₁₀H₁₆N₂O₃S | 100 mg |
| Thiamine HCl | C₁₂H₁₇N₄OSCl·HCl | 500 mg |

**Usage in media:** 2 mL per 1L Green Medium

### A3 — Ferric Citrate Stock (500 mL)

**Storage:** RT or 2–8°C | **Expiry:** 2 years | **Sterilization:** Autoclave

| Chemical | Formula | Qty (per 500mL) |
|----------|---------|----------------|
| Ferric Citrate | C₆H₅FeO₇·H₂O | 2.35 g |

**Usage in media:** 0.94 mL per 1L Green Medium

### A4 — Sodium Nitrate Stock (100 mL)

**Storage:** RT | **Expiry:** 3 years | **Sterilization:** Autoclave

| Chemical | Formula | Qty (per 100mL) |
|----------|---------|----------------|
| Sodium Nitrate | NaNO₃ | 24.67 g |

**Usage in media:** 9.48 mL per 1L Green Medium

### A5 — Phosphate Buffer Stock (100 mL)

**Storage:** RT | **Expiry:** 3 years | **Sterilization:** Autoclave

| Chemical | Formula | Qty (per 100mL) |
|----------|---------|----------------|
| Potassium Phosphate Dibasic | K₂HPO₄ | 4.535 g |
| Potassium Dihydrogen Phosphate | KH₂PO₄ | 3.58 g |

**Usage in media:** 4.4 mL per 1L Green Medium

### A5M / A6 — Trace Stock for Red Medium (1 L)

**Storage:** 2–8°C | **Expiry:** 1 year | **Sterilization:** Autoclave

| Chemical | Formula | Qty (per 1L) |
|----------|---------|-------------|
| Boric Acid | H₃BO₃ | 2.85 mg |
| Manganese II Chloride | MnCl₂·4H₂O | 1.81 mg |
| Zinc Sulphate | ZnSO₄·7H₂O | 0.2 mg |
| Cupric Sulphate | CuSO₄·5H₂O | 79 mg |
| Molybdenum Trioxide | MoO₃ | 15 mg |

**Usage in media:** 1 mL per 1L Red Medium

### A7 — Six Individual Red Medium Stocks (Each 100 mL)

**Storage:** RT (vitamins at 2–8°C dark) | **Sterilization:** Autoclave (A7-VI: 0.22µm Filter)

| Sub-stock | Key Chemical | Qty | Usage |
|-----------|-------------|-----|-------|
| A7-I — Calcium Nitrate | Ca(NO₃)₂·4H₂O | 1 g / 100mL | 1 mL per 1L Red |
| A7-II — FAC (Ferric Ammonium Citrate) | FAC | 600 mg / 100mL | 1 mL per 1L Red |
| A7-III — EDTA | C₁₀H₁₄N₂Na₂O₈·2H₂O | 1 g / 100mL | 1 mL per 1L Red |
| A7-IV — Sodium Carbonate | Na₂CO₃ | 1 g / 100mL | 1 mL per 1L Red |
| A7-V — Citric Acid | C₆H₈O₇ | 600 mg / 100mL | 1 mL per 1L Red |
| A7-VI — Vitamin B1 | C₁₂H₁₇N₄OSCl·HCl | 100 mg / 100mL | 1 mL per 1L Red |

**Important:** A7-I (calcium) must be added last during Red Medium preparation.
Calcium precipitates if mixed with sulphates/phosphates early. This is a formulation
constraint — not enforced by system, but documented for the lab.

---

## 7. Medium Preparation Recipes

### Green Medium (1 L)

**Base salts (direct, before sterilization):**

| Chemical | Qty |
|----------|-----|
| CaCl₂ | 75 mg |
| MgSO₄·7H₂O | 225 mg |
| NaCl | 75 mg |

**Process:**
1. Add ~800 mL DI water
2. Dissolve base salts
3. **QC Checkpoint 1:** Clarity check (Pass = Clear, no precipitate)
4. Autoclave base solution
5. Cool to room temperature
6. Aseptically add (via 0.22µm filter):
   - A1: 18 mL, A2: 2 mL, A3: 0.94 mL, A4: 9.48 mL, A5: 4.4 mL
7. Top up to 1L with DI water
8. **QC Checkpoint 2:** pH (spec), Clarity, Sterility (by process)
9. Release as Green Medium

**Storage:** 2–8°C (2–4 weeks) or RT (1 week)

---

### Red Medium — BG-11 Red (1 L)

**Base salts (direct, before sterilization):**

| Chemical | Qty |
|----------|-----|
| CaCl₂ | 100 mg |
| MgSO₄ | 200 mg |

**Process:**
1. Add ~800 mL DI water
2. Dissolve base salts
3. **QC Checkpoint 3:** Clarity check
4. Sterilize — preferred: filter-sterilize final medium (0.22µm); alt: autoclave base + cool
5. Aseptically add:
   - A6 (A5M): 1 mL, A7-I through A7-VI: 1 mL each
6. Top up to 1L with DI water
7. **QC Checkpoint 4:** pH (BG-11 Red spec), Clarity, Sterility
8. Release as Red Medium

---

### Final Medium (Target Volume V)

| Component | Volume |
|-----------|--------|
| Green Medium | 0.75 × V |
| Red Medium | 0.25 × V |

**Process:**
1. Enter required volume V in ERP — system auto-calculates Green and Red volumes
2. Aseptically transfer Green Medium to sterile tank
3. Aseptically add Red Medium
4. Mix
5. **QC Checkpoint 5:** pH, Clarity, Sterility
6. Release as Final Medium

**Rule: 75:25 ratio is IMMUTABLE. No deviation.**

---

## 8. QC Process Design

Pluviago has **two distinct QC processes** — both are separate from ERPNext's
built-in Quality Inspection (which is disabled for all chemical items).

### QC Process 1 — Incoming Material QC (Physical/Chemical)

**When:** On receipt of chemicals from vendor  
**What:** Check chemical identity, purity, physical appearance vs vendor COA  
**How:** Manual review — QC Manager compares vendor PDF against internal spec  
**System record:** Chemical COA doctype + `qc_status` on Raw Material Batch  
**Gate:** RMB cannot be submitted (used) unless `qc_status = Approved` AND `coa_verified = 1`

### QC Process 2 — In-Process / Preparation QC

**When:** After each preparation step (stock solution, media, each cultivation stage)  
**What:** Physical/chemical parameters of the prepared material  
**System records:**
- Stock Solution Batch: pH actual, clarity, sterile filtered, qc_status
- Green/Red/Final Medium Batch: 5 QC checkpoints (see Section 7)
- Production Batch: PAR, pH, OD, cell count, microscopy per stage

#### The 9 QC Checkpoints in Full

| # | Stage | Parameters | Decision |
|---|-------|-----------|---------|
| QC1 | Green Medium pre-steril | Clarity | Pass → autoclave / Fail → discard |
| QC2 | Green Medium final | pH, Clarity, Sterility | Pass → release / Fail → discard |
| QC3 | Red Medium pre-steril | Clarity | Pass → sterilize / Fail → discard |
| QC4 | Red Medium final | pH, Clarity, Sterility | Pass → release / Fail → discard |
| QC5 | Final Medium | pH, Clarity, Sterility | Pass → release / Fail → discard |
| QC6 | Flask (Seed Qual.) | PAR, pH, Microscopy, Cell Count, OD, Cell Size | Pass → 25L / Fail → terminate |
| QC7 | Each PBR stage | PAR, pH, Microscopy, Cell Count, OD, Cell Size, Dry Weight, Contamination | Pass → next stage / Fail → corrective action or harvest |
| QC8 | Harvest | Dry Weight | Pass → drying / Fail → investigate |
| QC9 | Post-drying | Assay % | Pass → pack / Fail → investigate |

#### Biological QC Parameters

| Parameter | Method | When |
|-----------|--------|------|
| Microscopy | Direct visual observation under microscope | Flask, all PBR stages |
| Cell count | Haemocytometer or automated counter | Flask, 25L, 275L, 925L, 6600L |
| Cell size | Microscopy measurement | Flask, 25L, 275L |
| OD (Optical Density) | Spectrophotometer | Flask, all PBR stages |
| Contamination check | Microscopy + visual | 275L, 925L (decision gate) |
| Dry weight | Filtration + oven dry | 25L onwards, Harvest |
| Assay (astaxanthin %) | HPLC or spectrophotometry | Post-drying, post-extraction |
| PAR | PAR meter | All cultivation stages |

---

## 9. User Roles & Permissions

The table below is the original SRS-level aspirational role list. **Actual
roles created in code** (via the `fixtures` list in `hooks.py`, and referenced
directly in controller logic) are a smaller, implemented subset — see the
callout beneath the table. When adding new logic, gate against the actual
roles, not the aspirational ones, unless you are also creating the missing
role.

| Role (SRS) | Key Permissions |
|------|----------------|
| Admin | Full system access, user management, configuration |
| Procurement Manager | Create PO, approve vendors, track deliveries |
| QA Analyst | Verify COA, approve/reject batches, QC entry |
| Lab Technician | Prepare stocks/media, perform and record QC tests |
| Production Operator | Enter checkpoint data, update batch status |
| Production Supervisor | Approve/reject stage transitions, handle failures |
| Harvest Operator | Record harvest, manage drying |
| Packing Operator | Execute packing, apply and verify labels |
| Engineering Manager | Asset registration, maintenance planning |
| HRMS Manager | Payroll, attendance, shift allocation |
| Accounts Manager | Transactions, reconciliation, reports |
| Sales Manager | Sales orders, payments, deliveries |
| Management | Read-only dashboards, approval of high-value transactions |

**Field-level restrictions (SRS-level intent):**
- Vendor COA Submission: only QA can approve/reject
- Production Batch QC: only Supervisor can approve stage transitions
- Accounting GL postings: only Accounts Manager
- Asset disposal: only Admin/Management

### Actual implemented roles (from `hooks.py` fixtures + code)

```
QA Head, QC Manager, Production Manager, Production Supervisor,
Production Operator, Store Keeper, Pluviago Admin
```

The only **code-enforced** role gate today is on `Production Batch.validate()`
(Section 5.11): setting `stage_decision = "Scale Up"` requires the current
user to hold one of `Production Manager, Production Supervisor, QA Head,
Pluviago Admin, System Manager`. All other role assumptions in this document
are DocType-permission-level (Frappe role permissions on the doctype), not
custom Python gates — check the DocType's Role Permissions Manager entry
directly if precise per-role CRUD behavior is needed, since it is not
hardcoded in any controller.

---

## 10. Reports Required

### Production

1. **Batch Genealogy Report** — Full lineage: Strain → Flask → 25L → 275L → 925L → 6600L → Harvest
2. **Production Batch Summary** — Batch ID, status, planned vs actual yield, cost per batch
3. **QC Compliance Report** — Pass/fail rates by stage, contamination incidents, checkpoint adherence
4. **Reactor Yield Report** — Stage-wise yield efficiency and loss analysis
5. **Raw Material Traceability Report** — Chemical batch → SSB → Medium → Reactor → Harvest → Product

### Inventory

6. **Chemical Stock & Consumption Report** — Current levels, movement history, batch expiry alerts
7. **Stock Solution Inventory Report** — A1–A7 stocks available, expiry, linked production batches
8. **Batch Expiry Alert Report** — Materials approaching or past expiry

### Quality & Compliance

9. **COA Validation History Report** — Vendor submissions, QA approvals/rejections, timeline
10. **Sampling Report** — Schedule vs actual, pass/fail trends
11. **OOS Trend Report** — Out-of-Specification events and analysis

### Asset & Maintenance

12. **Asset Lifecycle Report**
13. **Maintenance Schedule & Calibration Due Report**

### Financial

14. **Batch Costing Report** — RM cost + labor + overhead per batch
15. **Profitability Report** — Revenue, COGS, gross/net margin
16. **Zoho Books Sync Report**

### Dashboards

- Production Dashboard (batch status, stage progress, yield trends, alerts)
- QC Dashboard (pass/fail rates, contamination, assay results)
- Inventory Dashboard (stock levels, expiry alerts, low-stock)
- Financial Dashboard (batch costs, revenue, cash position)

---

## 11. Integration Requirements

### Zoho Books (Priority)

Real-time sync of purchase, production, and expense transactions to Zoho Books GL.
Uses Zoho Books API v3. All batch-wise costs auto-calculated and synced.

### Planned / Optional

| Integration | Purpose |
|-------------|---------|
| LIMS | COA template sync, test result import |
| SCADA / Reactor Automation | Real-time PAR, pH, temperature from bioreactors |
| Barcode / QR Code | Batch ID scanning, material tracking, asset ID |
| IoT Sensors | PAR probes, pH probes, temperature sensors |
| Android Mobile App | GRN receipt, attendance, checkpoint entry, asset scan |

### Mobile App Scope (Android)

- Secure role-based login
- Mark GRN receive status
- Mark attendance / shift entry
- Supervisor approvals
- Scan asset QR/barcode
- Upload maintenance photos
- Collect payments against invoices
- View financial summaries (management)
- All entries sync real-time (offline → sync on reconnect)

---

## 12. Business Rules & Constraints

### Procurement Rules

- No PO without vendor approval in AVL — soft warning fires (not hard block)
- COA template must be defined before material procurement begins
- GRN (Purchase Receipt) allowed after PO — COA review happens in parallel
- Material cannot be used in production until RMB is submitted (qc_status = Approved + coa_verified = 1)
- ERPNext Quality Inspection is **disabled** for all chemical items — replaced by COA + RMB flow

### Inventory Rules

- Every consumption must be linked to a specific RMB (batch traceability)
- Cannot use expired materials (expiry check on submit/use)
- System alerts 30 days before expiry
- Stock level alerts when below minimum; auto-generate material requisition
- Consumed qty tracked via Stock Consumption Log — source of truth

### Medium Formulation Rules

- Final Medium = 75% Green + 25% Red — IMMUTABLE — auto-calculated
- Cannot use expired or unapproved stock solutions in media preparation
- All 5 QC checkpoints must be recorded before medium is released

### Production Rules

- Cannot skip bioreactor stages (Flask → 25L → 275L → 925L → 6600L)
- Contamination at any stage → harvest early (no further scaling)
- Must pass QC gate before proceeding to next stage
- Production cycle is fixed at one month per batch
- All batches must be traceable to the strain and generation number
- Outsourced extraction: theoretical yield calculated; variance from actual return must be flagged

### QC Rules

- Cannot skip QC checkpoints
- Parameters must be within specification before stage can be approved
- Operator records checkpoint → Supervisor approves
- Failed QC → corrective action documented or batch terminated
- All QC data stored under batch record permanently

### Financial Rules

- Batch costs auto-calculated from consumed materials + labor + overhead
- Real-time sync with Zoho Books
- PO above threshold requires management approval

### Audit & Compliance (GMP)

- Full audit trail — every transaction logged with timestamp and user
- Historical records cannot be edited
- Digital batch records maintained end-to-end
- COA verification documented with reviewer name and date

---

## 13. Chemical Master Reference

All 23 chemicals are in the ERPNext Item master under item groups:
Base Salts, Trace Elements, Nutrients, Vitamins, Media Chemicals, Raw Materials.

Item codes follow pattern `CHEM-001` through `CHEM-023`.

| Chemical Name | CAS / Formula | Grade | Vendor(s) | Storage | Shelf Life |
|---------------|--------------|-------|-----------|---------|-----------|
| Calcium Chloride Dihydrate | CaCl₂·2H₂O | Extrapure AR 99.5% | SRL | RT | 5 yr |
| Magnesium Sulphate Heptahydrate | MgSO₄·7H₂O | Min assay 99% | Qualigens | RT | 5 yr |
| Sodium Chloride | NaCl | Extrapure AR 99.9% | SRL | RT | 5 yr |
| Manganese II Chloride Tetrahydrate | MnCl₂·4H₂O | 97–101% | Molychem | 2-8°C | 5 yr |
| Zinc Chloride | ZnCl₂ | Min 95% | Qualigens | RT | 5 yr |
| Cobalt Chloride Hexahydrate | CoCl₂·6H₂O | 97–102% | HIMEDIA | RT | 3 yr |
| Sodium Molybdate Dihydrate | Na₂MoO₄·2H₂O | 98–103% | HIMEDIA | RT | 3 yr |
| Vitamin B12 (Cyanocobalamin) | C₆₃H₈₈CoN₁₄O₁₄P | 96–102% | HIMEDIA | 2-8°C dark | 2–3 yr |
| Biotin | C₁₀H₁₆N₂O₃S | 99.5–100.5% | HIMEDIA | 2-8°C dark | 3 yr |
| Thiamine Hydrochloride | C₁₂H₁₇N₄OSCl·HCl | Min 98.5% | Qualigens | RT | 5 yr |
| Ferric Citrate | C₆H₅FeO₇·H₂O | Assay 18–22% | HIMEDIA | RT | 2 yr |
| Sodium Nitrate | NaNO₃ | >99% | Qualigens / Supelco | RT | 5 yr |
| Potassium Dihydrogen Phosphate | KH₂PO₄ | 99–101% | Qualigens | RT | 5 yr |
| Potassium Phosphate Dibasic | K₂HPO₄ | 98–102% | HIMEDIA | RT | 3 yr |
| Boric Acid | H₃BO₃ | Min 99.5% | SRL | RT | 5 yr |
| Zinc Sulphate Heptahydrate | ZnSO₄·7H₂O | 99.5% | SRL / NICE | RT | 5 yr |
| Cupric Sulphate Pentahydrate | CuSO₄·5H₂O | 99.5–100.5% | Qualigens | RT | 5 yr |
| Ammonium Molybdate | (NH₄)₆Mo₇O₂₄·4H₂O | Min 98% | Qualigens | RT | 5 yr |
| Calcium Nitrate Tetrahydrate | Ca(NO₃)₂·4H₂O | 98–99% | NICE / SRL | RT | 4 yr |
| Ammonium Ferric Citrate (FAC) | C₆H₈O₇·xFe³⁺·yNH₃ | 16.5–22.5% | NICE / Rankem / SRL | RT | 3 yr |
| EDTA Disodium Dihydrate | C₁₀H₁₄N₂Na₂O₈·2H₂O | Min 98% | Qualigens | RT | 5 yr |
| Sodium Carbonate | Na₂CO₃ | Min 99.5% | Qualigens | RT | 5 yr |
| Citric Acid Monohydrate | C₆H₈O₇ | Min 99.5% | Qualigens | RT | 4 yr |

---

## 14. Implementation Status

> Rewritten from an actual audit of the codebase — the prior version of this
> table significantly understated progress; Production Batch, Harvest, Drying,
> and Extraction were marked "planned"/"pending" but are fully built with
> working state machines and business-rule gates.
>
> Roy's "Batch Numbering – Mother Culture Logic" requirement asks for three
> fields: Mother Batch ID, Generation No., Lineage Status. An audit found
> Generation No. (`generation_number` + `STAGE_TO_GEN`) and Lineage Status
> (`lineage_status`, `mark_returned()`/`archive_batch()`) were **already fully
> compliant** before this change — the only genuine gap was Mother Batch ID,
> now closed (see below and Section 15).

### Done (built, gated, and covered by e2e tests unless noted)

**Procurement & Incoming QC**
| Component | Status |
|-----------|--------|
| Approved Vendor — 1-vendor : N-items via `Approved Vendor Item` child doctype | Done |
| PO hard-block on unapproved/expired AVL (item-group based, not `startswith("CHEM")`) | Done |
| `item_utils.py` — central item-group classification (Purchased vs In-house) | Done |
| Purchase Receipt → Draft RMB auto-creation ("Create Raw Material Batches" button) | Done |
| 4 custom pharma fields on PR Item (`custom_supplier_batch_no`, `custom_mfg_date`, `custom_expiry_date`, `custom_storage_condition`) | Done |
| Chemical COA doctype + `get_spec_parameters()` "Load Spec Template" | Done (now optional, not mandatory) |
| Raw Material Batch — `batch_source` (Purchased/In-house) conditional submit gates | Done |
| In-house raw material flow (DI Water — no vendor, no COA, still SCL-tracked) | Done |
| `bulk_submit_rmbs()` whitelisted batch-submit with per-item error reporting | Done |
| QC Parameter Spec doctype | Done |
| Stock Consumption Log + `recalculate_remaining_qty()` reconciliation | Done |
| Disable ERPNext QI on all 23 CHEM items (`patches/v1_0/disable_chemical_qi.py`) | Done |
| `pluviago/tests/e2e_procurement_test.py` — 45 assertions (AVL, PO block, PR→RMB, Purchased + In-house RMB lifecycle, PR link filter) | Done |

**Stock Solutions & Media**
| Component | Status |
|-----------|--------|
| Preparation Formula + Formula Item — scaled recipe engine (`get_formula_with_batches`) | Done |
| Stock Solution Batch — full ingredient consumption, UOM-compatibility check, Draft→QC Pending→Released/Wasted state machine | Done |
| Medium Batch (unified Green/Red) — direct chemicals + SSB draws, per-type QC checkpoint enforcement, corrective-action / `quality_flag` logic, same state machine as SSB | Done |
| `get_medium_formula()` — scaled base salts + SSB requirements + computed DI Water row | Done |
| Final Medium Batch — 75:25 auto-calculated `FMB Medium Source` rows, QC Checkpoint 5, deducts litres from each source Medium Batch | Done |
| `stock_utils.py` — centralized deduct/reverse for RMB qty, SSB mL, Medium/FMB litres, all fail-fast before any write | Done |
| `pluviago/pluviago_biotech/tests/e2e_medium_test.py` — validation guards, cancel reversal, expiry enforcement | Done |

**Cultivation & Downstream**
| Component | Status |
|-----------|--------|
| Production Batch — stage sequence + generation-number enforcement, contamination gate, role-gated Scale Up, reactor capacity check | Done |
| Mother Batch ID (`mother_batch`) — ultimate lineage root, auto-computed, fetched onto Contamination Incident, surfaced on Batch Genealogy report, backfilled for existing records | Done |
| Production Batch QC child table — Process QC / Biological QC split (client requirement honored) | Done |
| Return-to-Cultivation (`create_return_batch`) — Material Transfer semantics, new Flask always Gen 1, `Cultivation Return Event` audit log | Done |
| Split Batch (`create_split_batches`) — 2–10 sibling children, inoculum pre-allocation validated | Done |
| Green Phase → Red Phase transition (`record_phase_transition`, one-way) | Done |
| Contamination Incident — auto-flags PB on insert, decision/root-cause gate before submit, auto-clears PB status on cancel if no other open incidents | Done |
| Harvest Batch — 1:1 with PB, harvest-state validation, `confirm_packing()` | Done |
| Drying Batch — 1:1 with Harvest Batch, yield % auto-calc, writes results back to HB | Done |
| Extraction Batch — outsource dispatch, `mark_extract_received()`, `complete_extraction()`, yield-variance flag (Normal/Warning/Critical) | Done |
| Pluviago Strain doctype (with cryopreservation fields) | Done |
| `pluviago/pluviago_biotech/tests/e2e_cultivation_test.py` (1300+ lines) | Done |

### Known gaps / not yet started

| Component | Notes |
|-----------|-------|
| Packing as its own doctype | Currently folded into Harvest Batch's `confirm_packing()` — no separate Packing Batch doctype exists |
| HRMS & Workforce Management | Not started |
| Asset Management | Not started |
| Sales Management | Not started |
| Zoho Books integration | Not started |
| Android Mobile App | Not started (separate scope) |
| Reports & Dashboards (Section 10 list) | None of the 16 listed reports exist yet as Report/Dashboard doctypes |
| `EXPECTED_ASTAXANTHIN_FRACTION` in `extraction_batch.py` | Hard-coded constant (2.5%) — flagged in-code for replacement by a config doctype once real yield data is available |
| QC Parameter Spec `applicable_doctype` options | Still lists legacy "Green Medium Batch"/"Red Medium Batch" option strings even though the actual doctype is unified `Medium Batch` — cosmetic drift, harmless unless someone filters on it literally |
| ~~`add_pr_pharma_fields` patch not registered~~ | Stale — it **is** registered in `patches.txt` (`[post_model_sync]`), alongside `disable_chemical_qi` and the new `backfill_mother_batch` |

---

## 15. Key Design Decisions

### Why Not ERPNext BOM/Work Order

Evaluated and rejected. ERPNext manufacturing is for discrete production (units).
Pluviago's process is biological — batch quantities change continuously, culture
can fail at any stage, lineage tracking is multi-generational. Custom DocTypes
were the correct choice.

### COA Verification is Manual

The client confirmed: COA is a manual process. QC Manager reads the vendor PDF,
compares visually against internal spec, and ticks the `coa_verified` checkbox.
The system records the decision — it does not automate the comparison.
Parameter entries in Chemical COA are informational/audit trail only. The
Chemical COA document itself was later made **optional** (see below) — the
checkbox can be ticked directly on the RMB without creating a COA record.

### AVL Check is now a Hard Block (superseded an earlier soft-warning design)

**This reverses an earlier decision recorded in this document.** The original
implementation fired a `frappe.msgprint` warning (dismissible) when a PO used a
supplier not on the Approved Vendor List, to allow emergency procurement. This
was later changed to a hard `frappe.throw()` block in
`overrides/purchase_order.py` — a PO cannot be submitted at all if a raw
material line item's supplier isn't approved for that item. If you are
building anything that creates POs programmatically (e.g. auto-reorder logic),
it must account for this being a hard stop, not a warning to catch and ignore.

### Chemical COA Made Optional; AVL Restructured to 1-to-N

Two related simplifications, both documented in `docs/CHANGES.md`
(2026-04-06 "Simplified QC & Improved AVL Schema"):
1. Creating a full Chemical COA document is no longer required just to flip
   `coa_verified` on an RMB — that checkbox can be ticked manually.
2. `Approved Vendor` moved from a 1-vendor:1-chemical model (15 vendor records
   needed if a vendor supplies 15 chemicals) to a 1-vendor:N-chemicals model via
   the `Approved Vendor Item` child table. This child table was first built as a
   Custom Field (fast to ship) then rebuilt as a **proper app DocType** once it
   became clear Custom Fields don't survive `bench clear-cache` / fresh
   deployments reliably — see the next decision.

### Item-Group-Based Raw Material Detection (not item-code prefixes)

Early code identified "is this a raw material" via
`item_code.startswith("CHEM")`. This was fragile — renaming a naming series or
adding a new prefix would silently break AVL/PR logic. `item_utils.py` is now
the single source of truth: raw materials are identified by ERPNext **Item
Group** (`Base Salts`, `Trace Elements`, `Nutrients`, `Vitamins` = purchased;
`Lab Consumables` = in-house, e.g. DI Water). Any new logic touching "which
items are raw materials" must import from `item_utils.py`, never re-derive it.

### Medium Batch Unification (Green + Red merged into one DocType)

The original SRS split Green Medium Batch and Red Medium Batch into separate
doctypes. In implementation these were merged into a single `Medium Batch`
doctype with a `medium_type` Select field (Green/Red), because ~90% of the
schema and all of the state-machine logic (Draft→QC Pending→Released/Wasted,
corrective actions, quality_flag derivation) is identical between the two —
only the QC checkpoint numbering (1&2 vs 3&4), allowed SSB types, and base-salt
formulation constants differ, and those are handled in Python
(`_GREEN_SSB_TYPES`/`_RED_SSB_TYPES`, `_GREEN_BASE_SALTS`/`_RED_BASE_SALTS`)
rather than as separate schemas. `QC Parameter Spec.applicable_doctype` still
has stale "Green Medium Batch"/"Red Medium Batch" option strings from before
this merge (Section 14 gaps).

### Return-to-Cultivation Modeled as Material Transfer, Not Manufacturing

Per the client's (Roy's) explicit requirement: withdrawing culture from a live
275L/6600L reactor and back-propagating it to a new Flask must not be treated
as a manufacturing/yield-producing event, or ERP yield calculations and
genealogy reports would be distorted. Implemented as
`ProductionBatch.create_return_batch()` — it does not close or consume the
source batch's yield, only marks its `lineage_status = "Returned"` and creates
an independent new batch at Generation 1 with a full audit trail
(`Cultivation Return Event`, itself locked to system-only creation).

### Mother Batch ID — Root Reference, Not a Re-Walk

Roy's spec requires a "Mother Batch ID" distinct from `parent_batch` (which
only records the immediate one-hop parent) — needed for contamination
investigation, genealogy tracing, audit readiness, and strain stability
monitoring across a full multi-generation lineage. Two ambiguities had to be
resolved before implementing:

1. **Root vs. immediate parent** — the business docs use inconsistent wording.
   Resolved as **ultimate root batch**: every root batch self-references
   (`mother_batch = self.name`); every descendant inherits its parent's
   `mother_batch` unchanged, regardless of how many scale-up/split/return hops
   occurred.
2. **Batch vs. Strain link** — Roy's parenthetical ("Strain ID reference")
   suggested linking to Pluviago Strain, but that's already captured via the
   existing `strain` field and would be far less useful for tracing one
   specific contamination back to one specific originating culture. Resolved
   as **Link → Production Batch**.

**Computation is O(1) per save, not a recursive walk:** `_set_mother_batch()`
(called from `before_validate()`) reads only the immediate parent's
already-computed `mother_batch` — each save only ever does one extra
`frappe.db.get_value()` lookup, regardless of lineage depth. Both
`create_return_batch()` and `create_split_batches()` already set
`child.parent_batch` before `insert()`, so this fires correctly for both flows
with no changes to those methods.

**Survives Return-to-Cultivation unchanged** — unlike `generation_number`
(which resets to 1 on every return, per Roy's requirement), `mother_batch`
carries the true biological origin forward across the return, since the two
fields answer different questions ("how many hops deep" vs. "where did this
ultimately come from").

**Backfill for pre-existing records:** since this field didn't exist when
earlier batches were created, a one-time patch
(`patches/v1_0/backfill_mother_batch.py`, registered in `patches.txt`) walks
each existing batch's `parent_batch` chain to its root and sets `mother_batch`
accordingly, with a cycle guard (`frappe.log_error`) as a defensive measure.

### ERPNext QI Disabled

ERPNext's `inspection_required_before_purchase` was blocking Purchase Receipt
submissions for all CHEM items. Since Pluviago uses Chemical COA + RMB qc_status
as their QC system (parameter-level + batch-level decision), ERPNext QI is
redundant. Disabled via `patches/v1_0/disable_chemical_qi.py`.

### Stock Consumption Log as Source of Truth

RMB fields (`remaining_qty`, `consumed_qty`) are maintained incrementally but
the SCL is the authoritative audit trail. `recalculate_remaining_qty()` can
always recompute from SCL if drift occurs. This prevents data inconsistency.

### Two-Company Setup

- `Softland India Ltd (SIL)` — parent/owner company
- `Pluviago Biotech Pvt. Ltd. (PB)` — operational company for all production

All PO/PR/RMB work must use `Pluviago Biotech Pvt. Ltd.` as company. Warehouses
belong to PB company. Default company in ERPNext may show SIL — always verify.

---

## 16. Known Issues & Technical Notes

### Frappe-Specific Gotchas

| Issue | Root Cause | Fix |
|-------|-----------|-----|
| `'DocType' object has no attribute 'naming_series'` | Custom doctypes need `doc.naming_series = "..."` set before `insert()` | Set it explicitly after `frappe.get_doc({...})` |
| "Value cannot be changed for Series" | `set_only_once: 1` on naming_series field conflicts with cancelled docs | Remove `set_only_once: 1` from all custom doctype JSON |
| `fetch_from` not working server-side | `fetch_from` is client-side JS only | Use explicit `frappe.db.get_value()` in Python |
| Group warehouse error | Parent warehouse nodes cannot receive stock | Use leaf warehouse (e.g., `Chemical Store RT - PB`, not `Raw Material Store - PB`) |
| `server_script_enabled` not working | Was in `site_config.json` — Frappe reads it from `common_site_config.json` only | Added to `/sites/common_site_config.json` |
| Dynamic Link validation failure in tests | `source_document` Dynamic Link validates linked doc exists — fake test names fail | Omit `source_doctype`/`source_document` in test inserts, or use real doc names |
| `remaining_qty = 0` after RMB submit | `on_submit` was not initializing stock fields | Added `db_set("remaining_qty", self.received_qty)` in `on_submit` |
| Date comparison `str vs datetime.date` | `frappe.utils.getdate()` not used | Always use `frappe.utils.getdate()` for date comparisons |
| Custom Fields don't survive `clear-cache`/redeploy | Frappe rebuilds DocType metadata cache from JSON files, not from ad-hoc `create_custom_fields()` calls made outside a patch | For anything structural (a child table, a required relationship), add a proper DocType JSON, not a Custom Field — see the `Approved Vendor Item` history in Section 15 |
| Litre vs mL unit confusion across the stock chain | RMB/`quantity` fields are whatever UOM was received in; SSB `available_volume` is stored in **L** but `volume_used` is stored in **mL**; Medium/FMB volumes are all **L** | Every deduction function in `stock_utils.py` has a single, explicit conversion point (e.g. `_ssb_remaining_ml()`) — never inline a ×1000/÷1000 conversion elsewhere; call the existing helper or add a new single-purpose one next to it |
| Two "medium" naming schemes historically | Docs and `QC Parameter Spec.applicable_doctype` still reference "Green/Red Medium Batch" as if they were separate doctypes | The real doctype is unified `Medium Batch` with `medium_type` — always check the doctype's actual field list before assuming a doc-per-color design |

### File Paths

```
Custom app root:            /home/silpc-068/replica-bench/apps/pluviago/
Project context (this file): PROJECT_CONTEXT.md
Companion docs:              docs/PLUVIAGO_BUSINESS_FLOW.md (pure business/SRS view,
                              no implementation detail), docs/CHANGES.md (dated changelog
                              of design pivots — read this for *why*, not just *what*),
                              docs/MANUAL_TEST_STEPS.txt
Main doctype dir:            pluviago/pluviago_biotech/doctype/
Overrides (ERPNext hooks):   pluviago/pluviago_biotech/overrides/
                              (purchase_order.py/.js, purchase_receipt.py/.js)
Utils:                       pluviago/pluviago_biotech/utils/stock_utils.py
                              pluviago/pluviago_biotech/utils/item_utils.py
Client JS assets:            pluviago/public/js/ (load_formula.js, load_medium_formula.js,
                              pluviago_workspace.js, stock_lineage.js)
Patches:                     pluviago/patches/v1_0/
Patches index:                patches.txt (app root) — `[post_model_sync]` lists
                              `disable_chemical_qi`, `add_pr_pharma_fields`, and
                              `backfill_mother_batch` (all three registered)
Legacy test script:           pluviago/test_flow.py (early, still runnable)
Current e2e test suites:      pluviago/tests/e2e_procurement_test.py
                              pluviago/pluviago_biotech/tests/e2e_medium_test.py
                              pluviago/pluviago_biotech/tests/e2e_cultivation_test.py
Hooks:                        pluviago/hooks.py
Site config:                  /home/silpc-068/replica-bench/sites/common_site_config.json
```

### Which site to use

`hooks.py`/docs reference `replica1.local`, but the **active bench site for
this environment is `production.local`** — always target that site for
`bench console` / `bench execute` / direct `mariadb` calls (see the
`project_pluviago_bench` memory note). Verify with `bench --site
production.local list-apps` if unsure which site has the `pluviago` app
installed before running anything destructive.

### Common Bench Commands

```bash
# Activate virtualenv
source /home/silpc-068/replica-bench/env/bin/activate

# Migrate after doctype JSON changes
bench --site production.local migrate

# Run the legacy test script (entry point is run(), not run_all_tests)
bench --site production.local execute pluviago.test_flow.run

# Run an e2e test suite directly — all three share the same entry point name `run()`
bench --site production.local execute pluviago.tests.e2e_procurement_test.run
bench --site production.local execute pluviago.pluviago_biotech.tests.e2e_medium_test.run
bench --site production.local execute pluviago.pluviago_biotech.tests.e2e_cultivation_test.run

# Run a specific patch
bench --site production.local execute pluviago.patches.v1_0.disable_chemical_qi.execute

# Clear cache after JS changes
bench --site production.local clear-cache

# Restart server
bench restart
```
