-- Aplicada el 2026-12-05 en el proyecto Supabase agente-futbol (migración turnos_agente).
-- Registro de turnos de los agentes: bloqueo B1 de well-actually.
create extension if not exists pg_cron;

create table public.turnos_agente (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  agente text not null check (agente in ('cronista', 'entrenador')),
  origen text not null check (origen in ('produccion', 'harness')),
  conversacion_id text,
  subagente text,
  pregunta text not null,
  respuesta text,
  respuesta_verificada text,
  tool_outputs jsonb not null default '[]'::jsonb,
  modelo text,
  version text
);

create index turnos_agente_created_at_idx on public.turnos_agente (created_at);

-- Sin políticas: solo el service_role (que salta RLS) puede leer o escribir.
alter table public.turnos_agente enable row level security;

-- Los turnos de producción pueden traer datos personales (F38): se guardan 2 días.
select cron.schedule(
  'borrar_turnos_produccion_2_dias',
  '17 * * * *',
  $$delete from public.turnos_agente where origen = 'produccion' and created_at < now() - interval '2 days'$$
);

-- 2026-12-05 (migración turnos_agente_retencion_1_mes): el plazo pasa de 2 días a 1 mes.
select cron.unschedule('borrar_turnos_produccion_2_dias');
select cron.schedule(
  'borrar_turnos_produccion_1_mes',
  '17 * * * *',
  $$delete from public.turnos_agente where origen = 'produccion' and created_at < now() - interval '1 month'$$
);
