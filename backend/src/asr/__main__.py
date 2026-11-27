import argparse
from pathlib import Path
from dotenv import load_dotenv

from .pipeline import transcribe_file, write_hypothesis


def main():
    parser = argparse.ArgumentParser(description="Local Zipformer RNNT: audio to hypothesis JSON")
    parser.add_argument("audio", type=Path)
    parser.add_argument("--call-id", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--recorded-at", help="ISO8601 timestamp with timezone; omit if unknown")
    parser.add_argument("--num-threads", type=int, default=4)
    parser.add_argument("--decoding-method", choices=("greedy_search", "modified_beam_search"))
    parser.add_argument("--max-active-paths", type=int, help="Beam width; default 4")
    parser.add_argument("--decode-padding-seconds", type=float, help="Decoder-only audio padding; default 0.16")
    parser.add_argument("--segmentation-method", choices=("silence", "silero"), default="silero")
    parser.add_argument("--vad-model-path", type=Path,
                        help="Path to silero_vad.onnx when --segmentation-method=silero")
    parser.add_argument("--diarization", action=argparse.BooleanOptionalAction, default=True,
                        help="Separate an agent/customer call before decoding (default: on; --no-diarization disables)")
    parser.add_argument("--diarization-threshold", type=float, default=0.65,
                        help="Deprecated compatibility argument; the clean-window recipe fixes one/two clusters")
    parser.add_argument("--diarization-min-duration-on", type=float, default=0.3,
                        help="Deprecated compatibility argument; clean-window recipe uses fixed settings")
    parser.add_argument("--diarization-min-duration-off", type=float, default=0.5,
                        help="Deprecated compatibility argument; clean-window recipe uses fixed settings")
    parser.add_argument("--single-speaker-customer", action="store_true",
                        help="Declare a one-voice recording as customer-only; requires --diarization")
    parser.add_argument("--audio-stream-index", type=int,
                        help="Zero-based audio stream index for media with multiple audio streams")
    args = parser.parse_args()
    if args.single_speaker_customer and not args.diarization:
        parser.error("--single-speaker-customer requires --diarization")
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    dialogue = transcribe_file(args.audio, args.call_id, args.model_dir,
                               args.recorded_at, num_threads=args.num_threads,
                               segmentation_method=args.segmentation_method,
                               vad_model_path=args.vad_model_path,
                               diarization=args.diarization,
                               single_speaker_customer=args.single_speaker_customer,
                               diarization_threshold=args.diarization_threshold,
                               diarization_min_duration_on=args.diarization_min_duration_on,
                               diarization_min_duration_off=args.diarization_min_duration_off,
                               audio_stream_index=args.audio_stream_index,
                               decoding_method=args.decoding_method,
                               max_active_paths=args.max_active_paths,
                               decode_padding_seconds=args.decode_padding_seconds)
    for path in write_hypothesis(dialogue, args.output_dir):
        print(path.resolve())


if __name__ == "__main__":
    main()
