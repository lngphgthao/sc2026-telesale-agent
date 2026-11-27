# ASR postprocessing and evaluation

The production inference path never reads evaluation ground truth or TTS sidecars.
BTC-cap-nhat-11-2026/eval/reference_eval.py is unchanged.

## Changes

- Display text keeps numeric values in Vietnamese words; raw text remains immutable. Partial money ITN no longer corrupts whole amounts.
- Explicit zero hundreds/thousands retain their value. Money entities are integers and phone entities are strings.
- Every money mention retains role, source turn, value and evidence. Sale prices, budgets, savings and competitor quotes are separate. Direct answers can inherit the preceding question.
- Regional zero pronunciations are accepted inside introduced phone sequences. Missing digits and conflicting phone mentions are flagged, never padded or guessed.
- Generic size is a string; explicit exchanges additionally retain size_old/size_new. Color, address, use case, gift/promotion and explicit product-attribute answers are extracted from utterance evidence.
- Short voice windows require matching adjacent voices and supporting acoustic similarity. Long pauses, overlaps and unresolved voices remain boundaries. Turn indices are contiguous.
- Measured timings cover preprocessing, model load, segmentation/VAD/embedding/clustering/decoding, postprocessing phases and individual decode intervals.

## Complete benchmark

Run from the repository root in PowerShell (one command line):

~~~powershell
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe -B scripts\development\benchmark_asr.py --mode audio --ground-truth "D:\Sudo\FinalProject\Data_gen_v07\SC2026\data_gen\tts\asr_eval\ground_truth.json" --audio-dir "D:\Sudo\FinalProject\Data_gen_v07\SC2026\data_gen\tts\audio_by_call" --out runs\asr-v12-audio-222
~~~

Use a new output directory for another experiment. To continue an interrupted identical run, repeat with --resume. Resume refuses changed source, models, catalog, reference, audio or configuration. Add --limit 10 and choose another output directory for a small check.

## Replay cached raw ASR

~~~powershell
.\.venv\Scripts\python.exe -B scripts\development\benchmark_asr.py --mode replay --ground-truth "D:\Sudo\FinalProject\Data_gen_v07\SC2026\data_gen\tts\asr_eval\ground_truth.json" --replay runs\asr-benchmark-v08-20261120-spoken-numbers\hypotheses.json --out runs\asr-v12-replay-222
~~~

Replay keeps old segmentation and cached product-name selections fixed. Its measured time is postprocessing only, not fresh ASR speed.

## Reports

- manifest.json: code/model/input/scorer hashes and configuration.
- catalog_snapshot.json: product identities used by the existing name resolver.
- hypotheses.json and calls/*.json: predictions with raw text and evidence.
- btc_metrics.json: direct BTC wer_cer() output, without another text normalization.
- summary.json: official metrics, coverage and separate money/phone groups.
- entity_by_key.json: correct/total and accuracy for every key, dialogue and turn.
- calls.csv: WER/CER, entity/turn counts and measured per-call phases.
- turn_timings.csv: each recognized turn and its measured decode/Qwen timings.
- decode_timings.csv: each decoder interval, including empty recognition results.
- entity_errors.csv / money_phone_errors.csv: failed labels and other-idx diagnostics.
- turn_count_mismatches.csv: calls with unequal turn counts.
- progress.json / complete.json: progress and final completion marker.

The official full-coverage score is withheld if any selected call fails. Extra per-key counts are asserted against BTC totals. The saved reference copy is an evaluation artifact, never inference input.

## Interpretation

Dialogue entity scoring accepts any reference value when the reference is a list. Turn scoring requires the same idx and exact scalar representation. Finding the same value at another idx is a diagnostic, not automatic credit.

Source call_date is external recording-date metadata. Where capture time is unavailable, midnight +07:00 is an explicit placeholder.

Per-turn decode time sums associated measured decoder intervals; it is not an average assigned to every turn. Other per-call phases are not invented as per-turn timings.

Badly recognized English attribute names and missing phone digits remain visible. The extractor never copies catalog prices/attributes or ground-truth values. These changes do not require TTS regeneration or replacing Zipformer.
