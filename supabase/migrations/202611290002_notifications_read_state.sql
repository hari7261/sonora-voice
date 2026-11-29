create table if not exists vachaspati_private.vachaspati_notification_reads (
  user_id uuid not null references vachaspati_private.vachaspati_users(id) on delete cascade,
  source_type text not null check (source_type in ('announcement', 'incident')),
  source_id uuid not null,
  read_at timestamptz not null default now(),
  primary key (user_id, source_type, source_id)
);

create index if not exists vachaspati_notification_reads_user
  on vachaspati_private.vachaspati_notification_reads(user_id, read_at desc);

alter table vachaspati_private.vachaspati_notification_reads enable row level security;
revoke all on table vachaspati_private.vachaspati_notification_reads from anon, authenticated;
