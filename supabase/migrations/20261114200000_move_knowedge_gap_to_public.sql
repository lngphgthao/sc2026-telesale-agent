-- Move the six feature-owned tables, preserving table OIDs, rows and foreign keys.
-- Stop on any destination collision. DROP SCHEMA uses RESTRICT, never CASCADE.
DO $move_gap$
DECLARE
    source_name text;
    target_name text;
BEGIN
    IF to_regnamespace('knowedge_gap') IS NULL THEN
        IF to_regclass('public.knowedge_gap') IS NULL THEN
            RAISE EXCEPTION 'Neither legacy nor public gap storage exists';
        END IF;
        RETURN;
    END IF;

    FOREACH source_name IN ARRAY ARRAY['knowedge_gap','observations','feedback','history','supplements','regression_cases'] LOOP
        target_name := CASE WHEN source_name='knowedge_gap' THEN source_name ELSE 'knowedge_gap_' || source_name END;
        IF to_regclass(format('%I.%I', 'knowedge_gap', source_name)) IS NULL THEN
            RAISE EXCEPTION 'Missing legacy gap table: %', source_name;
        END IF;
        IF to_regclass(format('%I.%I', 'public', target_name)) IS NOT NULL THEN
            RAISE EXCEPTION 'Destination already exists: public.%', target_name;
        END IF;
    END LOOP;

    FOREACH source_name IN ARRAY ARRAY['knowedge_gap','observations','feedback','history','supplements','regression_cases'] LOOP
        target_name := CASE WHEN source_name='knowedge_gap' THEN source_name ELSE 'knowedge_gap_' || source_name END;
        IF target_name <> source_name THEN
            EXECUTE format('ALTER TABLE knowedge_gap.%I RENAME CONSTRAINT %I TO %I',
                           source_name, source_name || '_pkey', target_name || '_pkey');
            EXECUTE format('ALTER TABLE knowedge_gap.%I RENAME TO %I', source_name, target_name);
        END IF;
        EXECUTE format('ALTER TABLE knowedge_gap.%I SET SCHEMA public', target_name);
    END LOOP;

    DROP SCHEMA knowedge_gap RESTRICT;
END
$move_gap$;

-- Only these feature tables, never ALL TABLES IN SCHEMA public.
REVOKE ALL ON TABLE public.knowedge_gap, public.knowedge_gap_observations,
    public.knowedge_gap_feedback, public.knowedge_gap_history,
    public.knowedge_gap_supplements, public.knowedge_gap_regression_cases
    FROM PUBLIC, anon, authenticated;
