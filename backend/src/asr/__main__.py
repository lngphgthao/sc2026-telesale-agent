import argparse
from pathlib import Path

from .pipeline import transcribe_file, write_hypothesis


def main():
    parser = argparse.ArgumentParser(description="Local Zipformer RNNT: audio to hypothesis JSON")
    parser.add_argument("audio", type=Path)
    parser.add_argument("--call-id", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--recorded-at", help="ISO8601 timestamp with timezone; omit if unknown")
    parser.add_argument("--num-threads", type=int, default=4)
    args = parser.parse_args()
    dialogue = transcribe_file(args.audio, args.call_id, args.model_dir,
                               args.recorded_at, num_threads=args.num_threads)
    for path in write_hypothesis(dialogue, args.output_dir):
        print(path.resolve())


if __name__ == "__main__":
    main()
