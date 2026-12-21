-- PRAETOR V2 additive data model.
-- Safe by design: does not alter legacy public.leads or public.reports columns.
-- Apply only after review in Supabase staging; backend writes use service_role
-- credentials server-side and must never expose them to Base44/browser clients.

begin;

create table if not exists public.domains (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  hostname text not null,
  normalized_hostname text generated always as (lower(btrim(hostname))) stored,
  verification_status text not null default 'unverified'
    check (verification_status in ('unverified','verified','failed')),
  verified_at timestamptz,
  created_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint domains_hostname_nonempty check (length(btrim(hostname)) between 1 and 253),
  constraint domains_org_hostname_unique unique (organization_id, normalized_hostname),
  constraint domains_org_id_unique unique (organization_id, id)
);

create unique index if not exists reports_org_id_id_unique
  on public.reports(organization_id, id);

create table if not exists public.scans (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null,
  domain_id uuid not null,
  report_id uuid,
  scan_type text not null default 'express'
    check (scan_type in ('express','pro','corporate','monitoring')),
  status text not null default 'queued'
    check (status in ('queued','running','completed','failed','cancelled')),
  risk_score numeric(5,2) check (risk_score between 0 and 100),
  summary jsonb not null default '{}'::jsonb,
  started_at timestamptz,
  completed_at timestamptz,
  error_code text,
  error_message text,
  requested_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint scans_domain_same_org_fk
    foreign key (organization_id, domain_id)
    references public.domains(organization_id, id) on delete cascade,
  constraint scans_report_same_org_fk
    foreign key (organization_id, report_id)
    references public.reports(organization_id, id) on delete restrict,
  constraint scans_org_id_unique unique (organization_id, id)
);

create table if not exists public.findings (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null,
  scan_id uuid not null,
  fingerprint text not null,
  category text not null,
  severity text not null
    check (severity in ('info','low','medium','high','critical')),
  title text not null,
  description text,
  evidence jsonb not null default '{}'::jsonb,
  remediation text,
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  constraint findings_scan_same_org_fk
    foreign key (organization_id, scan_id)
    references public.scans(organization_id, id) on delete cascade,
  constraint findings_scan_fingerprint_unique unique (scan_id, fingerprint)
);

create table if not exists public.payment_orders (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete restrict,
  lead_id uuid references public.leads(id) on delete set null,
  report_id uuid references public.reports(id) on delete set null,
  provider text not null default 'stripe' check (provider in ('stripe')),
  checkout_session_id text unique,
  payment_intent_id text unique,
  customer_id text,
  plan_code text not null,
  amount_minor bigint check (amount_minor >= 0),
  currency text not null default 'mxn' check (currency = lower(currency)),
  status text not null default 'pending'
    check (status in ('pending','paid','failed','cancelled','refunded','requires_review')),
  paid_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.subscriptions (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete restrict,
  provider text not null default 'stripe' check (provider in ('stripe')),
  provider_subscription_id text not null unique,
  customer_id text,
  plan_code text not null,
  status text not null
    check (status in ('trialing','active','past_due','paused','cancelled','incomplete','unpaid')),
  current_period_start timestamptz,
  current_period_end timestamptz,
  cancel_at_period_end boolean not null default false,
  cancelled_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_domains_org on public.domains(organization_id);
create index if not exists idx_scans_org_created on public.scans(organization_id, created_at desc);
create index if not exists idx_scans_domain_created on public.scans(domain_id, created_at desc);
create index if not exists idx_findings_org_severity on public.findings(organization_id, severity);
create index if not exists idx_findings_scan on public.findings(scan_id);
create index if not exists idx_payment_orders_org_created on public.payment_orders(organization_id, created_at desc);
create index if not exists idx_payment_orders_report on public.payment_orders(report_id);
create index if not exists idx_subscriptions_org_status on public.subscriptions(organization_id, status);

alter table public.domains enable row level security;
alter table public.scans enable row level security;
alter table public.findings enable row level security;
alter table public.payment_orders enable row level security;
alter table public.subscriptions enable row level security;

drop policy if exists domains_select_org on public.domains;
create policy domains_select_org on public.domains
  for select to authenticated using (private.is_org_member(organization_id));
drop policy if exists domains_insert_analysts on public.domains;
create policy domains_insert_analysts on public.domains
  for insert to authenticated
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists domains_update_analysts on public.domains;
create policy domains_update_analysts on public.domains
  for update to authenticated
  using (private.has_org_role(organization_id, array['owner','admin','analyst']))
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists domains_delete_admins on public.domains;
create policy domains_delete_admins on public.domains
  for delete to authenticated
  using (private.has_org_role(organization_id, array['owner','admin']));

drop policy if exists scans_select_org on public.scans;
create policy scans_select_org on public.scans
  for select to authenticated using (private.is_org_member(organization_id));
drop policy if exists scans_insert_analysts on public.scans;
create policy scans_insert_analysts on public.scans
  for insert to authenticated
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists scans_update_analysts on public.scans;
create policy scans_update_analysts on public.scans
  for update to authenticated
  using (private.has_org_role(organization_id, array['owner','admin','analyst']))
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists scans_delete_admins on public.scans;
create policy scans_delete_admins on public.scans
  for delete to authenticated
  using (private.has_org_role(organization_id, array['owner','admin']));

drop policy if exists findings_select_org on public.findings;
create policy findings_select_org on public.findings
  for select to authenticated using (private.is_org_member(organization_id));
drop policy if exists findings_insert_analysts on public.findings;
create policy findings_insert_analysts on public.findings
  for insert to authenticated
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists findings_update_analysts on public.findings;
create policy findings_update_analysts on public.findings
  for update to authenticated
  using (private.has_org_role(organization_id, array['owner','admin','analyst']))
  with check (private.has_org_role(organization_id, array['owner','admin','analyst']));
drop policy if exists findings_delete_admins on public.findings;
create policy findings_delete_admins on public.findings
  for delete to authenticated
  using (private.has_org_role(organization_id, array['owner','admin']));

-- Payment and subscription state is written only by the trusted backend/webhook.
drop policy if exists payment_orders_select_org on public.payment_orders;
create policy payment_orders_select_org on public.payment_orders
  for select to authenticated using (private.is_org_member(organization_id));
drop policy if exists subscriptions_select_org on public.subscriptions;
create policy subscriptions_select_org on public.subscriptions
  for select to authenticated using (private.is_org_member(organization_id));

revoke all on public.domains, public.scans, public.findings,
  public.payment_orders, public.subscriptions from anon;
grant select, insert, update, delete on public.domains, public.scans, public.findings to authenticated;
grant select on public.payment_orders, public.subscriptions to authenticated;
grant all on public.domains, public.scans, public.findings,
  public.payment_orders, public.subscriptions to service_role;

commit;
