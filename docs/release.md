# Release checklist

This is a single-server pilot. Use sample or anonymized data for acceptance testing.

## Before issuing real invoices

- Have a Nepal CA verify company details, PAN/VAT registration, tax bases, exemptions, withholding, rounding, fiscal calendar, invoice format, numbering, correction procedures, record retention and statutory reports against current requirements. The application calculates configurable VAT and records manually supplied TDS. It has no IRD approval, CBMS submission, e-filing or statutory payroll engine.
- Compare opening balances and a closed month against existing books, including customer and supplier statements and physical stock. Rehearse corrections, backup restoration, lock dates and permissions. The audit history is application-level and a database administrator could change it.
- Review privacy and role design. Every member can currently read payroll and transaction details. Add granular permissions, separation of duties, comprehensive audit logging, MFA, sign-in throttling, monitoring, automated off-site backups and recovery testing before commercial use.
- Confirm software distribution rights, name availability and branding. The browser includes Lucide 0.468.0 and Inter with their notices in static/vendor. Review the exact dependencies in requirements.txt and their transitive licenses for each deployment. Decide customer agreements, privacy terms and support obligations.

## Operations

The production settings require KHATA_PRODUCTION=1, KHATA_DEMO disabled, a securely supplied KHATA_SECRET_KEY and an explicit comma-separated KHATA_HOSTS list for the intended domain. Use a trusted HTTPS endpoint, a supported application server and persistent storage. Run migrations, collectstatic and check --deploy with the target settings. Provision the initial account privately before enabling network access. Automatic registration closes after the first user in production. Confirm HTTPS handling at the server boundary. Only enable KHATA_HSTS_SUBDOMAINS and KHATA_HSTS_PRELOAD when every affected host meets the applicable long-term HTTPS requirements.

The current SQLite transaction mode serializes writers. The browser retrieves the whole company's activity and computes report totals locally. Before scaling, move reports and pagination to the server and benchmark a production database. A PostgreSQL migration requires explicit row locking for stock, numbering and settlements, plus concurrency tests. Changing the database driver alone would lose SQLite's single-writer guarantee.

## Remaining product work

- Accounting operations still need formal returns and credit notes, advance payments, opening balance migration, bank statement matching, full period-end closing and multi-currency support.
- Operations still need order fulfillment, multi-warehouse transfers, branch consolidation, stock counts, serial tracking, purchasing approvals, statutory payroll, asset disposal and document attachments.
- Commercial editions still need tenant provisioning, subscription billing, deployment packaging, licensing, update management and independent security testing.
- The longer roadmap includes projects, cost centres, manufacturing, CRM, full register and shift management, industry integrations, forecasting and optional AI assistance.
