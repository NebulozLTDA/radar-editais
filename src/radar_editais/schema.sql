create extension if not exists vector;
create extension if not exists unaccent;

-- Português com acentos ignorados: "licitação" e "licitacao" são o mesmo termo.
do $$ begin
  if not exists (select 1 from pg_ts_config where cfgname = 'pt') then
    create text search configuration pt (copy = portuguese);
    alter text search configuration pt
      alter mapping for hword, hword_part, word with unaccent, portuguese_stem;
  end if;
end $$;

create table if not exists editais (
  id            text primary key,
  objeto        text not null,
  orgao         text not null,
  municipio     text,
  uf            text,
  valor         numeric,
  encerramento  timestamp,
  meta          jsonb not null,
  vetor         vector(384)  -- do objeto da contratação
);
alter table editais add column if not exists vetor vector(384);

create table if not exists trechos (
  id         bigint generated always as identity primary key,
  edital_id  text not null references editais on delete cascade,
  doc        int  not null,
  tipo       text not null,
  pagina     int  not null,
  ordem      int  not null,
  texto      text not null,
  n_termos   int  not null default 0,
  vetor      vector(384),
  unique (edital_id, doc, pagina, ordem)
);

-- Índice invertido próprio: dá BM25 (com IDF), que ts_rank não oferece.
create table if not exists termos (
  lexema     text   not null,
  trecho_id  bigint not null references trechos on delete cascade,
  tf         int    not null
);

create table if not exists frequencia (lexema text primary key, df int not null);
create table if not exists corpus (unico boolean primary key default true check (unico), n int, media real);
