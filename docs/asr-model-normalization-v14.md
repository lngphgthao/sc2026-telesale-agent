# Model identifier normalization v14

Scope: first proposal, product names and identifiers only.

- Normalize every non-overlapping complete catalog mention, preferring the longest span.
- Abstain when the same source span maps to different canonical cores.
- Preserve an already-correct identifier and following negation.
- Protect full catalog names and shortened brand/model cores from number-to-words conversion.
- Keep ordinary quantities in Vietnamese words.
- Record deterministic replacements in each turn's model_normalization_trace:
  source span, offsets, replacement, SKU, before/after text and reason.
  Offsets are relative to text_before in each trace entry; edits run right-to-left.
- Raw ASR remains unchanged.

Validation: tests under apps/api/tests/unit/test_asr_model_mentions.py plus existing
entity, model correction and shoe regression suites. Test output:
runs/asr-v14-model-fix/tests.txt. Pre-edit source backups are in that directory.

No new WAV benchmark or 222-call replay was performed for this scoped change.
Address extraction, numeric grammar, SKU clause semantics and request-state handling
remain separate follow-up work described in the v13 audit.
