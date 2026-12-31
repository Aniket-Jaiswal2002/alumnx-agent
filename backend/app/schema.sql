create table if not exists conversations (
  id uuid primary key default gen_random_uuid(),
  browser_id uuid not null,
  title text not null default 'New chat',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists conversations_browser on conversations (browser_id, updated_at desc);

create table if not exists messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references conversations on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  kind text,
  category text,
  meta jsonb not null default '{}',
  created_at timestamptz not null default clock_timestamp()
);
create index if not exists messages_conversation on messages (conversation_id, created_at);

create table if not exists llm_calls (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid references conversations on delete set null,
  message_id uuid references messages on delete set null,
  stage text not null,
  provider text not null,
  model text not null,
  input_tokens int not null default 0,
  cached_tokens int not null default 0,
  output_tokens int not null default 0,
  cost_usd numeric(12, 8) not null default 0,
  latency_ms int,
  status text not null check (status in ('reserved', 'ok', 'failed')),
  created_at timestamptz not null default clock_timestamp()
);
create index if not exists llm_calls_model on llm_calls (model, created_at);
create index if not exists llm_calls_conversation on llm_calls (conversation_id);
create index if not exists llm_calls_message on llm_calls (message_id);

create table if not exists provider_events (
  id uuid primary key default gen_random_uuid(),
  stage text not null,
  from_model text not null,
  to_model text,
  reason text not null,
  created_at timestamptz not null default clock_timestamp()
);

alter table llm_calls add column if not exists error text;
alter table provider_events add column if not exists message_id uuid references messages on delete set null;
alter table provider_events add column if not exists from_provider text;
alter table provider_events add column if not exists to_provider text;
create index if not exists llm_calls_provider on llm_calls (provider, created_at);
create index if not exists provider_events_message on provider_events (message_id);
create index if not exists messages_question on messages ((meta ->> 'question_id'));

create table if not exists feedback (
  message_id uuid primary key references messages on delete cascade,
  conversation_id uuid not null references conversations on delete cascade,
  value text not null check (value in ('happy', 'neutral', 'not_happy')),
  created_at timestamptz not null default now()
);

create table if not exists sentiment (
  conversation_id uuid primary key references conversations on delete cascade,
  value text not null check (value in ('happy', 'neutral', 'not_happy')),
  reason text not null,
  scored_through timestamptz not null,
  created_at timestamptz not null default now()
);

create table if not exists resume_profiles (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references conversations on delete cascade,
  profile jsonb not null,
  created_at timestamptz not null default now()
);

create table if not exists job_results (
  id uuid primary key default gen_random_uuid(),
  message_id uuid not null references messages on delete cascade,
  jobs jsonb not null,
  created_at timestamptz not null default now()
);

create table if not exists eval_runs (
  id uuid primary key default gen_random_uuid(),
  kind text not null,
  model text not null,
  total int not null,
  passed int not null,
  results jsonb not null,
  created_at timestamptz not null default now()
);

create extension if not exists vector;

-- 40 or so rows: comparing with every one is exact and takes about a millisecond, so there is no vector index.
create table if not exists kb_chunks (
  id text primary key,
  section_id text not null,
  path text not null,
  content text not null,
  embedding vector(768) not null,
  version text not null,
  search tsvector generated always as (
    setweight(to_tsvector('english', path), 'A') || setweight(to_tsvector('english', content), 'C')
  ) stored
);
