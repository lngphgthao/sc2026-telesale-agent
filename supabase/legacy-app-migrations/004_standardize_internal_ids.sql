-- Standardize event/turn IDs and remove redundant order/episode keys.
-- Existing event UUIDs are retained in event_id_migration_map for recovery.
BEGIN;

DO $preflight$
BEGIN
  IF to_regclass('public.working_events') IS NULL
     OR to_regclass('public.order_items') IS NULL
     OR to_regclass('public.episodic_memory') IS NULL THEN
    RAISE EXCEPTION
      '004 requires public.working_events, public.order_items, and public.episodic_memory';
  END IF;
END
$preflight$;

LOCK TABLE public.working_events IN ACCESS EXCLUSIVE MODE;
LOCK TABLE public.order_items IN ACCESS EXCLUSIVE MODE;
LOCK TABLE public.episodic_memory IN ACCESS EXCLUSIVE MODE;

DO $ensure_business_sequences$
DECLARE
  max_number BIGINT;
BEGIN
  IF to_regclass('public.customer_id_seq') IS NULL THEN
    CREATE SEQUENCE public.customer_id_seq START WITH 1;
    EXECUTE $query$
      SELECT MAX(substring(customer_id FROM '^C([0-9]+)$')::bigint)
      FROM public.customers WHERE customer_id ~ '^C[0-9]+$'
    $query$ INTO max_number;
    PERFORM setval('public.customer_id_seq', GREATEST(COALESCE(max_number, 1), 1),
      COALESCE(max_number, 0) > 0);
  END IF;

  IF to_regclass('public.order_id_seq') IS NULL THEN
    CREATE SEQUENCE public.order_id_seq START WITH 1;
    max_number := NULL;
    EXECUTE $query$
      SELECT MAX(substring(order_id FROM '^OD([0-9]+)$')::bigint)
      FROM public.orders WHERE order_id ~ '^OD[0-9]+$'
    $query$ INTO max_number;
    PERFORM setval('public.order_id_seq', GREATEST(COALESCE(max_number, 1), 1),
      COALESCE(max_number, 0) > 0);
  END IF;

  IF to_regclass('public.session_id_seq') IS NULL THEN
    CREATE SEQUENCE public.session_id_seq START WITH 1;
    max_number := NULL;
    EXECUTE $query$
      SELECT MAX(substring(session_id FROM '^S([0-9]+)$')::bigint)
      FROM public.conversation_sessions WHERE session_id ~ '^S[0-9]+$'
    $query$ INTO max_number;
    PERFORM setval('public.session_id_seq', GREATEST(COALESCE(max_number, 1), 1),
      COALESCE(max_number, 0) > 0);
  END IF;
END
$ensure_business_sequences$;

CREATE SEQUENCE IF NOT EXISTS public.event_id_seq START WITH 1;

CREATE TABLE IF NOT EXISTS public.event_id_migration_map (
  old_event_id UUID PRIMARY KEY,
  new_event_id TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS public.order_item_id_migration_map (
  old_order_item_id UUID PRIMARY KEY,
  order_id TEXT NOT NULL,
  line_number INTEGER NOT NULL,
  UNIQUE (order_id, line_number)
);
CREATE TABLE IF NOT EXISTS public.episode_id_migration_map (
  old_episode_id UUID PRIMARY KEY,
  session_id TEXT NOT NULL UNIQUE
);

CREATE TEMP TABLE event_fk_restore (
  table_schema TEXT NOT NULL,
  table_name TEXT NOT NULL,
  constraint_name TEXT NOT NULL,
  column_name TEXT NOT NULL,
  definition TEXT NOT NULL
) ON COMMIT DROP;

DO $migration$
DECLARE
  event_type TEXT;
  event_attnum SMALLINT;
  row_count BIGINT;
  mapped_count BIGINT;
  missing_count BIGINT;
  ref RECORD;
  fk RECORD;
  pk RECORD;
  order_item_type TEXT;
  episode_type TEXT;
BEGIN
  SELECT format_type(a.atttypid, a.atttypmod), a.attnum
    INTO event_type, event_attnum
  FROM pg_attribute a
  WHERE a.attrelid = 'public.working_events'::regclass
    AND a.attname = 'event_id'
    AND NOT a.attisdropped;
  IF event_type IS DISTINCT FROM 'uuid' THEN
    RAISE EXCEPTION 'Expected working_events.event_id UUID before migration; found %', event_type;
  END IF;

  INSERT INTO public.event_id_migration_map (old_event_id, new_event_id)
  SELECT event_id,
         'EVT' || CASE
           WHEN length(event_number::text) < 6 THEN lpad(event_number::text, 6, '0')
           ELSE event_number::text
         END
  FROM (
    SELECT event_id,
           row_number() OVER (ORDER BY event_id::text) AS event_number
    FROM public.working_events
  ) ordered_events
  ON CONFLICT (old_event_id) DO NOTHING;

  SELECT COUNT(*) INTO row_count FROM public.working_events;
  SELECT COUNT(*) INTO mapped_count FROM public.event_id_migration_map m
    JOIN public.working_events e ON e.event_id = m.old_event_id;
  IF mapped_count <> row_count THEN
    RAISE EXCEPTION 'Event ID mapping is incomplete: % of % rows mapped', mapped_count, row_count;
  END IF;

  IF EXISTS (
    SELECT 1
    FROM pg_constraint c
    JOIN pg_class child ON child.oid = c.conrelid
    JOIN pg_namespace child_ns ON child_ns.oid = child.relnamespace
    WHERE c.contype = 'f'
      AND c.confrelid = 'public.working_events'::regclass
      AND c.confkey @> ARRAY[event_attnum]::SMALLINT[]
      AND child_ns.nspname <> 'public'
  ) THEN
    RAISE EXCEPTION 'Foreign keys to working_events.event_id exist outside public; migrate them first';
  END IF;

  FOR fk IN
    SELECT c.oid, child_ns.nspname AS table_schema, child.relname AS table_name,
           c.conname, c.conkey, c.confkey, local_att.attname AS column_name,
           pg_get_constraintdef(c.oid, true) AS definition
    FROM pg_constraint c
    JOIN pg_class child ON child.oid = c.conrelid
    JOIN pg_namespace child_ns ON child_ns.oid = child.relnamespace
    JOIN pg_attribute local_att
      ON local_att.attrelid = c.conrelid AND local_att.attnum = c.conkey[1]
    WHERE c.contype = 'f'
      AND c.confrelid = 'public.working_events'::regclass
      AND c.confkey @> ARRAY[event_attnum]::SMALLINT[]
  LOOP
    IF array_length(fk.conkey, 1) <> 1 OR array_length(fk.confkey, 1) <> 1 THEN
      RAISE EXCEPTION 'Composite foreign key % on %.% references event_id; manual migration required',
        fk.conname, fk.table_schema, fk.table_name;
    END IF;
    INSERT INTO event_fk_restore
      VALUES (fk.table_schema, fk.table_name, fk.conname, fk.column_name, fk.definition);
    EXECUTE format('ALTER TABLE %I.%I DROP CONSTRAINT %I',
      fk.table_schema, fk.table_name, fk.conname);
  END LOOP;

  -- Convert every public UUID column named for an event reference, including
  -- references without a declared FK, after proving every value has a map.
  FOR ref IN
    SELECT c.table_schema, c.table_name, c.column_name
    FROM information_schema.columns c
    WHERE c.table_schema = 'public' AND c.udt_name = 'uuid'
      AND c.column_name LIKE '%event_id%'
      AND c.table_name <> 'event_id_migration_map'
      AND NOT (c.table_name = 'working_events' AND c.column_name = 'event_id')
    UNION
    SELECT f.table_schema, f.table_name, f.column_name
    FROM event_fk_restore f
  LOOP
    EXECUTE format(
      'SELECT COUNT(*) FROM %I.%I r LEFT JOIN public.event_id_migration_map m '
      'ON r.%I = m.old_event_id WHERE r.%I IS NOT NULL AND m.old_event_id IS NULL',
      ref.table_schema, ref.table_name, ref.column_name, ref.column_name
    ) INTO missing_count;
    IF missing_count > 0 THEN
      RAISE EXCEPTION '%.% contains % event references without a working event',
        ref.table_name, ref.column_name, missing_count;
    END IF;
    EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I TYPE TEXT USING %I::text',
      ref.table_schema, ref.table_name, ref.column_name, ref.column_name);
    EXECUTE format(
      'UPDATE %I.%I r SET %I = m.new_event_id '
      'FROM public.event_id_migration_map m WHERE r.%I = m.old_event_id::text',
      ref.table_schema, ref.table_name, ref.column_name, ref.column_name
    );
  END LOOP;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND udt_name = '_uuid'
      AND column_name LIKE '%event_id%'
      AND table_name <> 'event_id_migration_map'
      AND NOT (table_name = 'episodic_memory' AND column_name = 'source_event_ids')
  ) THEN
    RAISE EXCEPTION 'Unsupported UUID array event reference found in public schema';
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'episodic_memory'
      AND column_name = 'source_event_ids' AND udt_name = '_uuid'
  ) THEN
    EXECUTE $sql$
      SELECT COUNT(*)
      FROM public.episodic_memory e
      CROSS JOIN LATERAL unnest(e.source_event_ids) AS ids(old_event_id)
      LEFT JOIN public.event_id_migration_map m ON m.old_event_id = ids.old_event_id
      WHERE ids.old_event_id IS NOT NULL AND m.old_event_id IS NULL
    $sql$ INTO missing_count;
    IF missing_count > 0 THEN
      RAISE EXCEPTION 'episodic_memory.source_event_ids has % unmapped event IDs', missing_count;
    END IF;
    ALTER TABLE public.episodic_memory
      ADD COLUMN source_event_ids_text_migration TEXT[];
    UPDATE public.episodic_memory e
    SET source_event_ids_text_migration = ARRAY(
      SELECT CASE WHEN ids.old_event_id IS NULL THEN NULL ELSE m.new_event_id END
      FROM unnest(e.source_event_ids) WITH ORDINALITY AS ids(old_event_id, ordinal)
      LEFT JOIN public.event_id_migration_map m ON m.old_event_id = ids.old_event_id
      ORDER BY ids.ordinal
    );
    ALTER TABLE public.episodic_memory ALTER COLUMN source_event_ids DROP DEFAULT;
    ALTER TABLE public.episodic_memory DROP COLUMN source_event_ids;
    ALTER TABLE public.episodic_memory
      RENAME COLUMN source_event_ids_text_migration TO source_event_ids;
    ALTER TABLE public.episodic_memory
      ALTER COLUMN source_event_ids SET DEFAULT '{}'::TEXT[],
      ALTER COLUMN source_event_ids SET NOT NULL;
  END IF;

  ALTER TABLE public.working_events ALTER COLUMN event_id DROP DEFAULT;
  ALTER TABLE public.working_events ALTER COLUMN event_id TYPE TEXT USING event_id::text;
  UPDATE public.working_events e
  SET event_id = m.new_event_id
  FROM public.event_id_migration_map m
  WHERE e.event_id = m.old_event_id::text;

  FOR fk IN SELECT * FROM event_fk_restore LOOP
    EXECUTE format('ALTER TABLE %I.%I ADD CONSTRAINT %I %s',
      fk.table_schema, fk.table_name, fk.constraint_name, fk.definition);
  END LOOP;

  SELECT MAX(substring(new_event_id FROM '^EVT([0-9]+)$')::bigint)
    INTO mapped_count
  FROM public.event_id_migration_map;
  PERFORM setval('public.event_id_seq', GREATEST(COALESCE(mapped_count, 1), 1),
    COALESCE(mapped_count, 0) > 0);

  SELECT format_type(a.atttypid, a.atttypmod) INTO order_item_type
  FROM pg_attribute a WHERE a.attrelid = 'public.order_items'::regclass
    AND a.attname = 'order_item_id' AND NOT a.attisdropped;
  IF order_item_type IS NOT NULL THEN
    IF order_item_type <> 'uuid' THEN
      RAISE EXCEPTION 'Expected order_items.order_item_id UUID; found %', order_item_type;
    END IF;
    IF EXISTS (
      SELECT 1 FROM public.order_items
      GROUP BY order_id, line_number HAVING COUNT(*) > 1
    ) THEN
      RAISE EXCEPTION 'Duplicate (order_id, line_number) values prevent composite primary key';
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_constraint c
      WHERE c.contype = 'f' AND c.confrelid = 'public.order_items'::regclass
        AND c.confkey @> ARRAY[(SELECT attnum FROM pg_attribute
          WHERE attrelid = 'public.order_items'::regclass AND attname = 'order_item_id')]::SMALLINT[]
    ) THEN
      RAISE EXCEPTION 'Foreign keys reference order_items.order_item_id; manual migration required';
    END IF;
    INSERT INTO public.order_item_id_migration_map (old_order_item_id, order_id, line_number)
      SELECT order_item_id, order_id, line_number FROM public.order_items
      ON CONFLICT (old_order_item_id) DO NOTHING;
    SELECT c.conname,
      array_agg(a.attname::text ORDER BY k.ordinality) AS columns
      INTO pk
    FROM pg_constraint c
    CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
    WHERE c.contype = 'p' AND c.conrelid = 'public.order_items'::regclass
    GROUP BY c.conname;
    IF pk.columns IS DISTINCT FROM ARRAY['order_item_id']::TEXT[] THEN
      RAISE EXCEPTION 'Unexpected order_items primary key: %', pk.columns;
    END IF;
    EXECUTE format('ALTER TABLE public.order_items DROP CONSTRAINT %I', pk.conname);
    ALTER TABLE public.order_items DROP COLUMN order_item_id;
    ALTER TABLE public.order_items
      ADD CONSTRAINT order_items_pkey PRIMARY KEY (order_id, line_number);
    FOR pk IN
      SELECT c.conname
      FROM pg_constraint c
      WHERE c.contype = 'u' AND c.conrelid = 'public.order_items'::regclass
        AND (
          SELECT array_agg(a.attname::text ORDER BY k.ordinality)
          FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
        ) = ARRAY['order_id', 'line_number']::TEXT[]
    LOOP
      EXECUTE format('ALTER TABLE public.order_items DROP CONSTRAINT %I', pk.conname);
    END LOOP;
  ELSE
    SELECT array_agg(a.attname::text ORDER BY k.ordinality) AS columns INTO pk
    FROM pg_constraint c
    CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
    WHERE c.contype = 'p' AND c.conrelid = 'public.order_items'::regclass
    GROUP BY c.conname;
    IF pk.columns IS DISTINCT FROM ARRAY['order_id', 'line_number']::TEXT[] THEN
      RAISE EXCEPTION 'order_items.order_item_id is absent but composite primary key is not present';
    END IF;
  END IF;

  SELECT format_type(a.atttypid, a.atttypmod) INTO episode_type
  FROM pg_attribute a WHERE a.attrelid = 'public.episodic_memory'::regclass
    AND a.attname = 'episode_id' AND NOT a.attisdropped;
  IF episode_type IS NOT NULL THEN
    IF episode_type <> 'uuid' THEN
      RAISE EXCEPTION 'Expected episodic_memory.episode_id UUID; found %', episode_type;
    END IF;
    IF EXISTS (SELECT 1 FROM public.episodic_memory WHERE session_id IS NULL)
       OR EXISTS (SELECT 1 FROM public.episodic_memory GROUP BY session_id HAVING COUNT(*) > 1) THEN
      RAISE EXCEPTION 'episodic_memory session_id is null or duplicated';
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_constraint c
      WHERE c.contype = 'f' AND c.confrelid = 'public.episodic_memory'::regclass
        AND c.confkey @> ARRAY[(SELECT attnum FROM pg_attribute
          WHERE attrelid = 'public.episodic_memory'::regclass AND attname = 'episode_id')]::SMALLINT[]
    ) THEN
      RAISE EXCEPTION 'Foreign keys reference episodic_memory.episode_id; manual migration required';
    END IF;
    INSERT INTO public.episode_id_migration_map (old_episode_id, session_id)
      SELECT episode_id, session_id FROM public.episodic_memory
      ON CONFLICT (old_episode_id) DO NOTHING;
    SELECT c.conname,
      array_agg(a.attname::text ORDER BY k.ordinality) AS columns
      INTO pk
    FROM pg_constraint c
    CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
    WHERE c.contype = 'p' AND c.conrelid = 'public.episodic_memory'::regclass
    GROUP BY c.conname;
    IF pk.columns IS DISTINCT FROM ARRAY['episode_id']::TEXT[] THEN
      RAISE EXCEPTION 'Unexpected episodic_memory primary key: %', pk.columns;
    END IF;
    EXECUTE format('ALTER TABLE public.episodic_memory DROP CONSTRAINT %I', pk.conname);
    ALTER TABLE public.episodic_memory DROP COLUMN episode_id;
    ALTER TABLE public.episodic_memory
      ADD CONSTRAINT episodic_memory_pkey PRIMARY KEY (session_id);
    FOR pk IN
      SELECT c.conname
      FROM pg_constraint c
      WHERE c.contype = 'u' AND c.conrelid = 'public.episodic_memory'::regclass
        AND (
          SELECT array_agg(a.attname::text ORDER BY k.ordinality)
          FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
        ) = ARRAY['session_id']::TEXT[]
    LOOP
      EXECUTE format('ALTER TABLE public.episodic_memory DROP CONSTRAINT %I', pk.conname);
    END LOOP;
  ELSE
    SELECT array_agg(a.attname::text ORDER BY k.ordinality) AS columns INTO pk
    FROM pg_constraint c
    CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
    WHERE c.contype = 'p' AND c.conrelid = 'public.episodic_memory'::regclass
    GROUP BY c.conname;
    IF pk.columns IS DISTINCT FROM ARRAY['session_id']::TEXT[] THEN
      RAISE EXCEPTION 'episodic_memory.episode_id is absent but session_id primary key is not present';
    END IF;
  END IF;
END
$migration$;

COMMIT;
