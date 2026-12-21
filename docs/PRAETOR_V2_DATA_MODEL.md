# PRAETOR V2 data model rollout

## Scope
This migration is additive. It creates `domains`, `scans`, `findings`,
`payment_orders`, and `subscriptions`. It deliberately does not alter the
existing `public.leads` or `public.reports` schemas because the Flask legacy
persistence layer expects a different `leads` contract.

## Ownership
- Supabase Auth: identity.
- Supabase Postgres: organizations, membership, domains, scans, findings,
  report metadata, payment-order references, and subscription state.
- Supabase Storage: generated PDFs and scan artifacts; store object paths in
  `public.reports.storage_path`, not file bytes in Postgres.
- Flask on Render: trusted API, scanner orchestration, report generation,
  Stripe Checkout/webhook verification, and writes using server-only
  service-role credentials.
- Base44: frontend and presentation; never hold a service-role key or become
  a second source of truth.
- Stripe: payment processor and billing lifecycle authority; persist only
  verified event state and provider identifiers in Supabase.

## Important compatibility boundary
The current Flask `app.py` persists legacy payment leads using columns such
as `report_id`, `plan`, `paid_date`, `stripe_session`, `pdf_file`, and
`pdf_data`. Existing Supabase `public.leads` instead has organization-centric
columns. Do not point that legacy repository code at Supabase `public.leads`
until a dedicated repository adapter or explicit compatibility table is
implemented and tested. Do not run its `CREATE TABLE IF NOT EXISTS leads`
as a schema migration: it will not retrofit the existing table.

## Relationships
- organization -> domains -> scans -> findings
- reports can be linked to scans through `scans.report_id`
- payment_orders can reference existing leads and reports
- subscriptions belong to an organization

## Rollout gates
1. Review this SQL and apply it only to a non-production Supabase project.
2. Verify RLS with two test organizations and at least two users per organization.
3. Implement Flask repository adapters for the V2 tables; keep legacy payment flow
   isolated until migration tests pass.
4. Add integration tests for tenant isolation, scan lifecycle, idempotent Stripe
   webhook handling, and Storage object access.
5. Deploy to Render staging manually; verify health, database reads/writes,
   scan lifecycle, and PDF Storage retrieval.
6. Only then propose production rollout. No live Stripe checkout tests.

## Security notes
- Never expose Supabase service-role credentials to Base44 or browser clients.
- Backend endpoints must authenticate callers and derive organization membership
  server-side; never trust a client-supplied `organization_id` by itself.
- Stripe state changes must follow signature-verified webhooks and idempotency.
- Payment and subscription writes are intentionally not granted to
  `authenticated` client roles.
