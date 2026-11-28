# ASR postprocessing v13

Catalog model mentions are matched as complete spans, with digit-by-digit model
pronunciations and bounded X/Y letter names. Identifier matching runs before number
rendering. Ordinary negation is retained.

Malformed consecutive numeric tails and repeated tens are rejected. This is a
conservative extension to the existing parser, not a complete grammar replacement.

Entity extraction bounds addresses before order clauses and removes trailing
conversation particles. Agreeing readbacks can contribute an explicit street marker;
conflicting addresses produce a warning without selecting a value. Explicit customer
size_new is preserved over generic inventory size mentions. Gift conditions do not
select the main SKU. Standard acronym capitalization is restored in entity values.

Immediate question/answer context supports warranty months, return days and complete
10-digit phone answers beginning with zero. No missing digit is inserted or extra
digit trimmed. Entity candidates retain source turn and evidence text.

Scorer, ground truth, audio and model are not changed. TTS defects and ambiguous
pronunciations are not used to add per-dialogue aliases. Regression controls contain
no benchmark dialogue IDs. The existing 222 cases have already been inspected and
must not be presented as an unseen holdout.

Validation output is in runs/asr-v13-postprocess. Replay uses fixed decoded text,
segmentation and cached Qwen choices; it is not a fresh WAV inference or a latency
benchmark. Main reports retain all 222 cases, including suspected data defects.
