-- Text business IDs and the columns the tool contract writes.
-- Does not drop order_item_id or episode_id.

BEGIN;

CREATE SEQUENCE IF NOT EXISTS public.callback_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.episode_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.profile_fact_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.snapshot_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.outbox_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.tool_call_id_seq;
CREATE SEQUENCE IF NOT EXISTS public.handoff_ticket_seq;
CREATE SEQUENCE IF NOT EXISTS public.order_request_seq;

DO $remap$
DECLARE
  ref record;
  old_id text;
  new_id text;
  next_number integer;
  action_clause text;
BEGIN
  IF to_regclass('public.conversation_sessions') IS NULL THEN
    RETURN;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.conversation_sessions
    WHERE session_id !~ '^S[0-9]{6}$'
  ) THEN
    RETURN;
  END IF;

  CREATE TEMP TABLE session_id_map (
    old_id text PRIMARY KEY,
    new_id text UNIQUE
  ) ON COMMIT DROP;
  CREATE TEMP TABLE session_fk_map (
    src_table text,
    src_column text,
    delete_action text
  ) ON COMMIT DROP;

  SELECT COALESCE(MAX(substring(session_id FROM '^S([0-9]+)$')::integer), 0)
  INTO next_number
  FROM public.conversation_sessions
  WHERE session_id ~ '^S[0-9]+$';

  FOR old_id IN
    SELECT session_id
    FROM public.conversation_sessions
    WHERE session_id !~ '^S[0-9]{6}$'
    ORDER BY session_id
  LOOP
    next_number := next_number + 1;
    new_id := 'S' || lpad(next_number::text, 6, '0');
    INSERT INTO session_id_map (old_id, new_id) VALUES (old_id, new_id);
  END LOOP;

  FOR ref IN
    SELECT c.conname,
           src.relname AS src_table,
           att.attname AS src_column,
           c.confdeltype
    FROM pg_constraint AS c
    JOIN pg_class AS src ON src.oid = c.conrelid
    JOIN pg_namespace AS ns ON ns.oid = src.relnamespace
    JOIN pg_class AS dst ON dst.oid = c.confrelid
    JOIN pg_attribute AS att
      ON att.attrelid = c.conrelid
     AND att.attnum = c.conkey[1]
    WHERE c.contype = 'f'
      AND ns.nspname = 'public'
      AND dst.relname = 'conversation_sessions'
      AND array_length(c.conkey, 1) = 1
  LOOP
    action_clause := CASE ref.confdeltype
      WHEN 'c' THEN 'ON DELETE CASCADE'
      WHEN 'n' THEN 'ON DELETE SET NULL'
      WHEN 'd' THEN 'ON DELETE SET DEFAULT'
      WHEN 'r' THEN 'ON DELETE RESTRICT'
      ELSE 'ON DELETE NO ACTION'
    END;
    INSERT INTO session_fk_map (src_table, src_column, delete_action)
    VALUES (ref.src_table, ref.src_column, action_clause);
    EXECUTE format(
      'ALTER TABLE public.%I DROP CONSTRAINT %I',
      ref.src_table,
      ref.conname
    );
    EXECUTE format(
      'UPDATE public.%I AS child
       SET %I = map.new_id
       FROM session_id_map AS map
       WHERE child.%I = map.old_id',
      ref.src_table,
      ref.src_column,
      ref.src_column
    );
  END LOOP;

  UPDATE public.conversation_sessions AS session
  SET session_id = map.new_id
  FROM session_id_map AS map
  WHERE session.session_id = map.old_id;

  FOR ref IN
    SELECT m.src_table, m.src_column, m.delete_action FROM session_fk_map AS m
  LOOP
    EXECUTE format(
      'ALTER TABLE public.%I
       ADD CONSTRAINT %I
       FOREIGN KEY (%I) REFERENCES public.conversation_sessions (session_id)
       %s',
      ref.src_table,
      ref.src_table || '_' || ref.src_column || '_fkey',
      ref.src_column,
      ref.delete_action
    );
  END LOOP;
END
$remap$;

ALTER TABLE public.orders
  ADD COLUMN IF NOT EXISTS payment text,
  ADD COLUMN IF NOT EXISTS delivery_address text,
  ADD COLUMN IF NOT EXISTS idempotency_key text;

CREATE UNIQUE INDEX IF NOT EXISTS orders_idempotency_key_unique
  ON public.orders (idempotency_key)
  WHERE idempotency_key IS NOT NULL;

ALTER TABLE public.callbacks
  ADD COLUMN IF NOT EXISTS note text;

ALTER TABLE public.turns
  ADD COLUMN IF NOT EXISTS customer_id text REFERENCES public.customers (customer_id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS client_retry_key text;

CREATE UNIQUE INDEX IF NOT EXISTS turns_client_retry_key_unique
  ON public.turns (session_id, client_retry_key)
  WHERE client_retry_key IS NOT NULL;

DO $turns$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'turns'
      AND column_name = 'turn_id' AND udt_name = 'uuid'
  ) THEN
    RETURN;
  END IF;

  ALTER TABLE public.tool_calls DROP CONSTRAINT IF EXISTS tool_calls_turn_id_fkey;
  ALTER TABLE public.profile_fact_versions
    DROP CONSTRAINT IF EXISTS profile_fact_versions_source_turn_id_fkey;

  ALTER TABLE public.turns ADD COLUMN turn_id_text text;
  UPDATE public.turns
  SET turn_id_text = session_id || '-T' || lpad(turn_number::text, 3, '0')
  WHERE session_id ~ '^S[0-9]{6}$';
  IF EXISTS (SELECT 1 FROM public.turns WHERE turn_id_text IS NULL) THEN
    RAISE EXCEPTION 'turns.session_id must match S###### before turn_id can change';
  END IF;

  ALTER TABLE public.tool_calls ADD COLUMN turn_id_text text;
  UPDATE public.tool_calls AS call
  SET turn_id_text = turn.turn_id_text
  FROM public.turns AS turn
  WHERE call.turn_id = turn.turn_id;

  IF to_regclass('public.profile_fact_versions') IS NOT NULL THEN
    ALTER TABLE public.profile_fact_versions ADD COLUMN source_turn_id_text text;
    UPDATE public.profile_fact_versions AS version
    SET source_turn_id_text = turn.turn_id_text
    FROM public.turns AS turn
    WHERE version.source_turn_id = turn.turn_id;
  END IF;

  ALTER TABLE public.turns DROP CONSTRAINT turns_pkey;
  ALTER TABLE public.turns DROP COLUMN turn_id;
  ALTER TABLE public.turns RENAME COLUMN turn_id_text TO turn_id;
  ALTER TABLE public.turns ALTER COLUMN turn_id SET NOT NULL;
  ALTER TABLE public.turns ADD PRIMARY KEY (turn_id);

  ALTER TABLE public.tool_calls DROP COLUMN turn_id;
  ALTER TABLE public.tool_calls RENAME COLUMN turn_id_text TO turn_id;
  ALTER TABLE public.tool_calls ALTER COLUMN turn_id SET NOT NULL;
  ALTER TABLE public.tool_calls
    ADD CONSTRAINT tool_calls_turn_id_fkey
    FOREIGN KEY (turn_id) REFERENCES public.turns (turn_id) ON DELETE CASCADE;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'profile_fact_versions'
      AND column_name = 'source_turn_id'
  ) THEN
    ALTER TABLE public.profile_fact_versions DROP COLUMN source_turn_id;
    ALTER TABLE public.profile_fact_versions
      RENAME COLUMN source_turn_id_text TO source_turn_id;
    ALTER TABLE public.profile_fact_versions
      ADD CONSTRAINT profile_fact_versions_source_turn_id_fkey
      FOREIGN KEY (source_turn_id) REFERENCES public.turns (turn_id) ON DELETE SET NULL;
  END IF;
END
$turns$;

DO $items$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'order_items'
      AND column_name = 'order_item_id' AND udt_name = 'uuid'
  ) THEN
    RETURN;
  END IF;

  ALTER TABLE public.order_items ADD COLUMN order_item_id_text text;
  UPDATE public.order_items AS item
  SET order_item_id_text = ranked.order_id || '-I' || lpad(ranked.rn::text, 2, '0')
  FROM (
    SELECT order_item_id,
           order_id,
           row_number() OVER (PARTITION BY order_id ORDER BY order_item_id) AS rn
    FROM public.order_items
  ) AS ranked
  WHERE item.order_item_id = ranked.order_item_id;

  ALTER TABLE public.order_items DROP CONSTRAINT order_items_pkey;
  ALTER TABLE public.order_items DROP COLUMN order_item_id;
  ALTER TABLE public.order_items RENAME COLUMN order_item_id_text TO order_item_id;
  ALTER TABLE public.order_items ALTER COLUMN order_item_id SET NOT NULL;
  ALTER TABLE public.order_items ADD PRIMARY KEY (order_item_id);
END
$items$;

DO $cast$
DECLARE
  spec record;
  row_count bigint;
BEGIN
  IF to_regclass('public.profile_fact_versions') IS NOT NULL THEN
    ALTER TABLE public.profile_fact_versions
      DROP CONSTRAINT IF EXISTS profile_fact_versions_fact_id_fkey;
  END IF;
  IF to_regclass('public.memory_outbox') IS NOT NULL THEN
    ALTER TABLE public.memory_outbox
      DROP CONSTRAINT IF EXISTS memory_outbox_episode_id_fkey;
    ALTER TABLE public.memory_outbox
      DROP CONSTRAINT IF EXISTS memory_outbox_fact_version_id_fkey;
  END IF;

  FOR spec IN
    SELECT *
    FROM (VALUES
      ('callbacks', 'callback_id', true),
      ('episodes', 'episode_id', true),
      ('memory_outbox', 'outbox_id', true),
      ('inventory_snapshots', 'snapshot_id', true),
      ('policy_versions', 'policy_version_id', true),
      ('tool_calls', 'tool_call_id', true),
      ('profile_facts', 'fact_id', false),
      ('profile_fact_versions', 'version_id', true),
      ('profile_fact_versions', 'fact_id', false),
      ('memory_outbox', 'episode_id', false),
      ('memory_outbox', 'fact_version_id', false)
    ) AS column_spec(table_name, column_name, is_primary_key)
  LOOP
    IF NOT EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_schema = 'public'
        AND table_name = spec.table_name
        AND column_name = spec.column_name
        AND udt_name = 'uuid'
    ) THEN
      CONTINUE;
    END IF;
    EXECUTE format('SELECT count(*) FROM public.%I', spec.table_name) INTO row_count;
    IF row_count > 0 THEN
      RAISE EXCEPTION
        'public.%.% still has % rows; map those IDs before casting UUID to text',
        spec.table_name, spec.column_name, row_count;
    END IF;
    EXECUTE format(
      'ALTER TABLE public.%I ALTER COLUMN %I DROP DEFAULT',
      spec.table_name,
      spec.column_name
    );
    EXECUTE format(
      'ALTER TABLE public.%I ALTER COLUMN %I TYPE text USING %I::text',
      spec.table_name,
      spec.column_name,
      spec.column_name
    );
  END LOOP;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'profile_fact_versions'
      AND column_name = 'fact_id' AND udt_name = 'text'
  ) AND EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'profile_facts'
      AND column_name = 'fact_id' AND udt_name = 'text'
  ) THEN
    ALTER TABLE public.profile_fact_versions
      ADD CONSTRAINT profile_fact_versions_fact_id_fkey
      FOREIGN KEY (fact_id) REFERENCES public.profile_facts (fact_id) ON DELETE CASCADE;
  END IF;

  IF to_regclass('public.memory_outbox') IS NOT NULL
     AND to_regclass('public.episodes') IS NOT NULL THEN
    ALTER TABLE public.memory_outbox
      ADD CONSTRAINT memory_outbox_episode_id_fkey
      FOREIGN KEY (episode_id) REFERENCES public.episodes (episode_id) ON DELETE CASCADE;
    ALTER TABLE public.memory_outbox
      ADD CONSTRAINT memory_outbox_fact_version_id_fkey
      FOREIGN KEY (fact_version_id)
      REFERENCES public.profile_fact_versions (version_id) ON DELETE CASCADE;
  END IF;
END
$cast$;

CREATE TABLE IF NOT EXISTS public.handoff_requests (
  ticket_id text PRIMARY KEY,
  customer_id text REFERENCES public.customers (customer_id) ON DELETE SET NULL,
  source_session_id text REFERENCES public.conversation_sessions (session_id) ON DELETE SET NULL,
  brief jsonb NOT NULL,
  status text NOT NULL DEFAULT 'queued',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.order_requests (
  request_id text PRIMARY KEY,
  order_id text NOT NULL REFERENCES public.orders (order_id) ON DELETE CASCADE,
  action text NOT NULL,
  status text NOT NULL,
  new_variant_sku text,
  new_address text,
  reason text,
  fee_vnd bigint NOT NULL DEFAULT 0 CHECK (fee_vnd >= 0),
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.handoff_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.order_requests ENABLE ROW LEVEL SECURITY;

DO $names$
BEGIN
  IF to_regclass('public.tool_calls') IS NULL THEN
    RETURN;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.tool_calls
    WHERE tool_name !~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'
  ) THEN
    ALTER TABLE public.tool_calls
      DROP CONSTRAINT IF EXISTS tool_calls_tool_name_dotted;
    ALTER TABLE public.tool_calls
      ADD CONSTRAINT tool_calls_tool_name_dotted
      CHECK (tool_name ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$');
  END IF;
END
$names$;

DO $grants$
DECLARE
  business_table text;
BEGIN
  FOREACH business_table IN ARRAY ARRAY[
    'customers', 'conversation_sessions', 'turns', 'tool_calls',
    'profile_facts', 'profile_fact_versions', 'episodes', 'memory_outbox',
    'orders', 'order_items', 'order_promotions', 'order_requests',
    'callbacks', 'handoff_requests', 'products', 'product_variants',
    'inventory_snapshots', 'promotions', 'promotion_products',
    'policies', 'policy_versions', 'working_events', 'episodic_memory'
  ]
  LOOP
    IF to_regclass('public.' || business_table) IS NULL THEN
      CONTINUE;
    END IF;
    EXECUTE format(
      'REVOKE ALL ON TABLE public.%I FROM anon, authenticated',
      business_table
    );
  END LOOP;
END
$grants$;

GRANT SELECT ON TABLE
  public.products,
  public.product_variants,
  public.promotions,
  public.promotion_products,
  public.policies,
  public.policy_versions
TO authenticated;

DROP POLICY IF EXISTS catalog_read ON public.products;
CREATE POLICY catalog_read ON public.products
  FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS catalog_read ON public.product_variants;
CREATE POLICY catalog_read ON public.product_variants
  FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS catalog_read ON public.promotions;
CREATE POLICY catalog_read ON public.promotions
  FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS catalog_read ON public.promotion_products;
CREATE POLICY catalog_read ON public.promotion_products
  FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS catalog_read ON public.policies;
CREATE POLICY catalog_read ON public.policies
  FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS catalog_read ON public.policy_versions;
CREATE POLICY catalog_read ON public.policy_versions
  FOR SELECT TO authenticated USING (true);

COMMIT;
