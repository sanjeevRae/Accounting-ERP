# Billing and operations

## Edit an item and count stock

As Owner, open **Inventory → Items** or **Low stock**. Choose **Edit item** to change the SKU, name, default selling price, VAT treatment, low stock threshold or pack and promotion settings. Prices are in NPR. Price list overrides remain in Billing. Existing invoice lines keep their recorded names, prices and tax. Check open drafts before posting. Changing the SKU also changes scanner lookup, so replace printed labels.

Choose **Adjust stock** to enter a physical count at one warehouse. Enter the actual quantity in base units, including zero for an empty shelf. For example, if the screen shows 3 and you counted 5, enter 5 and the acquisition cost per extra unit. A decrease uses the existing valuation method. Add a reason. Opening inventory is available for an unused item at that warehouse and offsets account 3300. Subsequent adjustments use 5800. Review the voucher and item history after saving.

For tracked stock, list codes for the difference only. To add two serials enter `S1,S2`. To remove five units from two batches enter `A:2,B:3`. Use matching manufacture and expiry dates when adding to an existing batch. Select an item to check each warehouse’s current quantity and value.

Unit, inventory type, tracking and valuation are locked after stock movements. Finish or reject affected open orders before changing VAT or stock settings. If a save reports changed data, reload and review the latest record or recount the stock.

## Counter sales

Open **Billing** in the sidebar. Owners and accountants can post. The [Cashier role](review-desk.md) has a separate register. F2 opens a POS sale and F4 opens a credit invoice. Choose **Open register** to track drawer cash by cashier. Sales made without a register still post to the ledger. The initial payment account defaults to bank 1010. Select your cash ledger for notes and coins.

- Enter an item SKU and press Enter. Scanning the same SKU increments quantity. Use **Inventory → Items → select an item → Barcode label** for Code 39 labels. Print at actual size and test with your scanner. A product must have a compatible SKU.
- Use **Billing → Price lists** as owner to define wholesale, dealer or individual customer suggestions. Enter zero to remove a rule. Retail checks the selected customer first. Rates remain editable. Choose customer and tier before editing prices. A tier or customer change can replace line rates. Use these suggestions for NPR. For foreign invoices enter the agreed foreign rates.
- A line discount and an invoice discount are absolute amounts in the selected currency. The invoice discount is divided in proportion to line values after line discounts. Cumulative rounding allocates every paisa once. VAT applies after both discounts. The printed discount column combines the two.
- For a POS split, enter the second payment and use **Add payment** for further ledgers. Use each cash or bank account once. The first receives the remainder. To record a wallet transaction, use a dedicated bank book ledger and enter a unique provider reference. No provider is contacted. Use a credit invoice and a receipt to record a partially paid credit sale.
- **Hold** or F8 on the Billing page saves an encrypted draft. Resume from **Held bills** or **Drafts**. Wait for confirmation. A draft has no ledger or stock effect.
- If the open tab detects that the browser is offline, submitting a POS sale asks whether to queue it. Confirmation requires encrypted browser storage. Keep that tab open. The request is retried on the online event and checked against the current user, company, role, register, date, VAT and stock. Only issue a receipt after seeing a voucher number. After a restart or failure, sign in online, check Billing and review Drafts. A restart requires manual review. Cold startup requires a connection. An outage with the browser still reporting online follows normal retry and draft recovery.
- Use **Close register** to enter counted cash or expand the denomination counter. Enter whole counts. Only cash book portions of register sales and cash refunds on the cashier's open register affect expected cash. Reconcile other cash movements separately.
- Open a voucher and use **Print / PDF** for the customer copy. Choose A4, A5, 80 mm or 58 mm. Select the matching roll in the printer driver. Use the browser's Save as PDF option. **Bill layout** lets the owner change heading, logo, footer and default paper for subsequent sales, quotations and credit notes. Logos render in a 160 × 64 pixel box. Reprinting uses the saved layout. This is a commercial document layout. Statutory tax invoice approval is outstanding.

## Stock and production

Set **Stock tracking** when adding a stocked item. Receive or count batches and serials before selling. On purchase, enter the identifier and optional manufacture and expiry dates. Reuse the same dates for additional purchases of an existing batch. Each SKU appears once per voucher. Use comma-separated codes for multiple serials or batch quantities as described in the [Control desk guide](control-desk.md). A serial represents exactly one unit. Tracked stock supports orders, purchases, sales, transfers, returns and reversals. Opening stock imports and manufacturing require untracked items. Costing defaults to moving average by warehouse. Choose FIFO before the first movement if needed.

**Billing → Batches & serials** shows available quantity, expiry alerts within 30 days and movement history. Sales after the recorded expiry date are blocked. **Reorder** suggests whole units using the previous 30 days of net sales plus the threshold less stock on hand. Review for expiry, open orders, fractional units and lead times. The supplier comparison uses the latest active purchase line per supplier, net of VAT and discounts.

In **Inventory → Production**, owners save numbered bills of materials. Select a version during a production run to scale components to output. The server checks quantities, component availability and version. Overhead reclassifies previously recorded costs from the selected expense ledger to inventory. For example, NPR 160 of components and NPR 20 of recorded labor create NPR 180 of output. Verify the eligible overhead and remaining expense balance before posting. A run records completed output immediately.

## Finance and payroll

- **Billing → Cheques** records a pending incoming or outgoing cheque against an open document. A pending cheque has no journal impact. Cancel or record a bounce before posting, or process on or after its date to record a receipt or payment. The outstanding balance is rechecked. Other settlement methods can reduce it while the cheque is pending. Bank clearance is separate. For a subsequent bounce undo any bank match and clearance, then use Bounce on the deposited cheque.
- **Operations → Bank matches → Review exact matches** shows unique matches on bank, date, direction and amount. Choose rows for confirmation. Ambiguous entries stay available for manual review.
- **Accounting → Ledger groups** lets owners assign parent and child group paths separated by a slash. Group balances include child amounts at each level. Do not sum parents and children together. With at least two projects, journal and expense forms allow a percentage to a second cost centre. The first gets the remainder. A reversal offsets both shares.
- **Finance desk → Loans → Schedule → Pay off loan** records all remaining principal with the final interest quoted by the lender. The forecast excludes future dues once paid. Reversing the payoff restores the schedule.
- **Payroll & assets → Attendance** records a daily status and overtime in minutes. An owner can correct records until pay is posted or a period is locked. Under **Employees → Pay salary**, choose the month and enable the attendance calculation. Gross pay equals monthly salary plus overtime, bonus and allowances less recorded unpaid days multiplied by the entered daily deduction. Missing records have no deduction. Review completeness before posting.
- Enter applicable employee and employer SSF, PF and CIT percentages. Individual salary entry supports a separate contribution base. Batches use gross pay. The employee share and manually reviewed withholding reduce take-home pay. Employer shares increase salary expense. Each fund gets a separate payable ledger. Remit using the ledger and actual bank payment. Review the owner-only payslip before printing. No statutory rates or benefit eligibility are assumed.
- **Enter BS** on supported date fields converts Latin or Devanagari digits to an AD posting date. Payroll months and history files use AD dates.

## Operations and limitations

Use the [history import guide](migration.md#historical-vouchers) for prior transactions. On upgrade, take a backup and apply all migrations through 0023, deploy matching static assets, run `verify_books` and check the [VPS runbook](vps.md). Existing products use standard tracking. A new deployment can enforce MFA with `KHATA_REQUIRE_MFA=1`. Changing a password invalidates other sessions. Production monitors and off-site storage need configuration on the target host.
