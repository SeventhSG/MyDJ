import hashlib
import http.server
import json
import pickle
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

from mydj import onnxrt


class Graphs(unittest.TestCase):
    def test_graphs_and_manifests_ship_without_weights(self):
        for name in ("htdemucs", "beat", "genre"):
            spec = json.loads((onnxrt.DATA / f"{name}.weights.json").read_text(encoding="utf-8"))
            self.assertLess((onnxrt.DATA / f"{name}.onnx").stat().st_size, spec["size"] + 8_000_000)
            end = max(t[3] + int(np.prod(t[2])) * np.dtype(t[1]).itemsize for t in spec["tensors"])
            self.assertLessEqual(end, spec["size"])


class Checkpoint(unittest.TestCase):
    def test_a_hostile_pickle_runs_nothing(self):
        class Evil:
            def __reduce__(self):
                return (eval, ("__import__('os').environ.__setitem__('MYDJ_PWNED', '1')",))

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.th"
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("archive/data.pkl", pickle.dumps({"state": {}, "extra": Evil()}))
            self.assertEqual(onnxrt.read_checkpoint(f), {})
        import os
        self.assertNotIn("MYDJ_PWNED", os.environ)


class Signal(unittest.TestCase):
    def test_spectrogram_round_trip(self):
        x = np.random.default_rng(0).normal(0, 0.1, (2, 44100)).astype(np.float32)
        z = onnxrt._stft(x, 4096, 1024, 2)
        y = onnxrt._istft(z, 4096, 1024, x.shape[1], 2)
        self.assertLess(float(np.abs(x - y).max()), 1e-4)

    def test_neighbouring_peaks_become_one(self):
        v = np.full(100, -5.0, np.float32)
        v[[10, 11, 50]] = 2.0, 2.0, 1.0
        np.testing.assert_allclose(onnxrt._peaks(v), [10.5 / 50, 1.0])


class Download(unittest.TestCase):
    def test_resumes_and_rejects_damage(self):
        data = np.random.default_rng(0).bytes(3_000_000)
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                start = int(self.headers.get("Range", "bytes=0-")[6:-1])
                seen.append(start)
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                self.wfile.write(data[start:])

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/m"
        try:
            with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"NO_PROXY": "127.0.0.1"}):
                dest = Path(d) / "m"
                (Path(d) / "m.part").write_bytes(data[:1_000_000])
                onnxrt._download(url, dest, hashlib.sha256(data).hexdigest(), None)
                self.assertEqual(dest.read_bytes(), data)
                self.assertEqual(seen, [1_000_000])
                with self.assertRaises(OSError):
                    onnxrt._download(url, Path(d) / "n", "0" * 64, None)
                self.assertFalse((Path(d) / "n.part").exists())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
