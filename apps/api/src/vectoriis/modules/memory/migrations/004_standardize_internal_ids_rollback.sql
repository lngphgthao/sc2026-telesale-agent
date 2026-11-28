-- This migration changes primary-key values and removes identifier columns.
-- Restore a full database snapshot taken before 004 to roll back safely.
-- The *_migration_map tables preserve original identifiers for auditing,
-- but this repository intentionally does not attempt an automatic reverse DDL.
DO $rollback$
BEGIN
  RAISE EXCEPTION
    'Migration 004 is forward-only. Restore a pre-004 database snapshot; do not drop migration maps or reverse keys manually.';
END
$rollback$;
