"""Download the AI models' weights ahead of time, so the first set on a new PC does not wait
on (or fail at) a download. The installer runs it: python -m mydj.prefetch. Each model is
fetched on its own; a failure is reported and the app fetches that one when it first needs it."""

from __future__ import annotations

import sys


def _beats() -> None:
    from beat_this.inference import Audio2Beats

    Audio2Beats(checkpoint_path="final0", device="cpu", dbn=False)


def _stems() -> None:
    from demucs.pretrained import get_model

    get_model("htdemucs")


def _lyrics() -> None:
    from faster_whisper import WhisperModel

    from mydj.words import MODEL

    WhisperModel(MODEL, device="cpu", compute_type="int8")


def main() -> int:
    failed = 0
    for name, fetch in (("beat tracking", _beats), ("vocal separation", _stems), ("lyrics", _lyrics)):
        print(f"Downloading the {name} model...", flush=True)
        try:
            fetch()
            print(f"The {name} model is ready.", flush=True)
        except Exception as e:  # noqa: BLE001 - one model failing must not stop the others
            failed += 1
            print(f"The {name} model will download on first use ({type(e).__name__}: {e}).", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
