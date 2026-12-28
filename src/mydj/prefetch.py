"""Download the AI models' weights ahead of time, so the first set on a new PC does not wait
on (or fail at) a download. The app runs it in the background after setup: python -m mydj.prefetch.
Each model is fetched on its own and tried again if the download breaks. A model that still fails
gives exit code 1, so the app asks again later, and is fetched anyway when first needed."""

from __future__ import annotations

import sys
import time

from mydj import onnxrt


def _progress(line: str) -> None:
    print(line, flush=True)


def _beats() -> None:
    onnxrt.build("beat", _progress)


def _stems() -> None:
    onnxrt.build("htdemucs", _progress)
    onnxrt.build("genre")          # ships with MyDJ, nothing to download


def _lyrics() -> None:
    from faster_whisper import WhisperModel

    from mydj.words import MODEL

    WhisperModel(MODEL, device="cpu", compute_type="int8")


MODELS = (("beat tracking", 80, _beats), ("vocal separation", 80, _stems), ("lyrics", 460, _lyrics))
TRIES = 3


def main() -> int:
    failed = 0
    for k, (name, mb, fetch) in enumerate(MODELS, 1):
        print(f"AI model {k} of {len(MODELS)}: {name} (about {mb} MB)", flush=True)
        for attempt in range(1, TRIES + 1):
            try:
                fetch()
                break
            except Exception as e:  # noqa: BLE001 - one model failing must not stop the others
                print(f"The {name} model did not download ({type(e).__name__}: {e}).", flush=True)
                if attempt == TRIES:
                    failed += 1
                else:
                    time.sleep(10 * attempt)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
