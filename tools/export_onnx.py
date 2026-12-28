"""Write the ONNX graphs of the AI models into src/mydj/data, without their weights.

    uv run --group export python tools/export_onnx.py

The Demucs weights are licensed for scientific use only, so MyDJ neither carries nor hosts them.
For each model this writes <name>.onnx (the network's shape, every weight "external") and
<name>.weights.json (which tensor of the official checkpoint goes where). On the user's PC,
mydj.onnxrt downloads the checkpoint from its authors and fills <name>.bin from it. Needed again
only if a model or the genre network changes.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnx
import torch
from onnx import TensorProto, numpy_helper
from onnx.external_data_helper import set_external_data

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mydj import genrenet, onnxrt  # noqa: E402

OUT = Path(onnxrt.__file__).parent / "data"
ALIGN = 64


class Demucs(torch.nn.Module):
    """htdemucs without the STFT and its inverse (ONNX has no good form of them; mydj.onnxrt
    does them in numpy): (wave, spectrogram as channels) -> (spectrogram outputs, wave outputs)."""

    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, mix, mag):
        m, got = self.m, {}
        m._spec = lambda x: mag
        m._magnitude = lambda z: z
        m._mask = lambda z, o: o

        def ispec(z, length=None, scale=0):
            got["z"] = z
            return 0.0

        m._ispec = ispec
        wave = m(mix)
        for k in ("_spec", "_magnitude", "_mask", "_ispec"):
            del m.__dict__[k]
        return got["z"], wave


class Beat(torch.nn.Module):
    def __init__(self, n):
        super().__init__()
        self.n = n

    def forward(self, spect):
        o = self.n(spect)
        return o["beat"], o["downbeat"]


class Genre(torch.nn.Module):
    def __init__(self):
        super().__init__()

        def block(i, o):
            nn = torch.nn
            return nn.Sequential(nn.Conv2d(i, o, 3, 2, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU(),
                                 nn.Conv2d(o, o, 3, 1, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU())

        self.bn = torch.nn.BatchNorm1d(genrenet.BANDS)
        self.p = torch.nn.Linear(512, 256)
        self.f = torch.nn.Sequential(block(1, 32), block(32, 64), block(64, 128), block(128, 256))

    def forward(self, mel):
        h = self.f(self.bn(mel)[:, None]).mean(2)
        return torch.relu(self.p(torch.cat([h.mean(2), h.amax(2)], 1))).mean(0)


def strip(model: torch.nn.Module, args: tuple, name: str, weights: dict[str, np.ndarray],
          prefix: str, into: str = "", **kw):
    """Export model and move every weight out of the graph. weights: checkpoint key -> array. The
    graph calls a weight prefix + something that the checkpoint calls into + something."""
    with tempfile.TemporaryDirectory() as d, torch.no_grad():
        raw = Path(d) / "m.onnx"
        # No constant folding: the weights stay as the checkpoint has them, under their own names.
        # ONNX Runtime folds constants itself when it loads the model.
        torch.onnx.export(model, args, str(raw), opset_version=17, dynamo=False,
                          do_constant_folding=False, **kw)
        net = onnx.load(str(raw))
    by_shape: dict[tuple, list[str]] = {}
    for key, v in weights.items():
        by_shape.setdefault(v.shape, []).append(key)
    manifest, offset, unmatched = [], 0, []
    for init in net.graph.initializer:
        a = numpy_helper.to_array(init)
        key, transpose = into + init.name.removeprefix(prefix), False
        if not (key in weights and np.array_equal(weights[key], a)):
            # Exporters rename some weights (and transpose matrices): find those by value. A few
            # numbers would match anything, so tiny constants are only ever taken by name.
            key = None
            if a.size > 8:
                key = next((k for k in by_shape.get(a.shape, []) if np.array_equal(weights[k], a)), None)
            if key is None and a.size > 8 and a.ndim == 2:
                key = next((k for k in by_shape.get(a.shape[::-1], []) if np.array_equal(weights[k].T, a)), None)
                transpose = key is not None
        if key is None:
            # Shape constants and the like, from the code. Anything bigger must be a known weight.
            if a.size > 4096:
                unmatched.append((init.name, a.shape))
            continue
        if init.data_type not in (TensorProto.FLOAT, TensorProto.INT64):
            raise SystemExit(f"{name}: unexpected type for {init.name}")
        nbytes = a.nbytes
        init.ClearField("float_data")
        init.ClearField("int64_data")
        init.raw_data = b"\0"                      # set_external_data wants the field present
        set_external_data(init, f"{name}.bin", offset=offset, length=nbytes)
        init.ClearField("raw_data")
        init.data_location = TensorProto.EXTERNAL
        manifest.append([key, str(a.dtype), list(a.shape), offset, transpose])
        offset += (nbytes + ALIGN - 1) // ALIGN * ALIGN
    if unmatched:
        raise SystemExit(f"{name}: weights with no source in the checkpoint: {unmatched}")
    del net.graph.value_info[:]
    for node in net.graph.node:
        node.doc_string = ""
        del node.metadata_props[:]
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}.onnx").write_bytes(net.SerializeToString())
    (OUT / f"{name}.weights.json").write_text(json.dumps({"size": offset, "tensors": manifest},
                                                         separators=(",", ":")) + "\n", encoding="utf-8")
    used = {m[0] for m in manifest}
    print(f"{name}: graph {(OUT / f'{name}.onnx').stat().st_size / 1e6:.1f} MB, "
          f"weights {offset / 1e6:.1f} MB in {len(manifest)} tensors, "
          f"{len(set(weights) - used)} checkpoint tensors unused")


def main() -> None:
    from beat_this.inference import load_model
    from demucs.pretrained import get_model

    torch.backends.mha.set_fastpath_enabled(False)      # the fused attention op does not export

    bag = get_model("htdemucs")
    m = bag.models[0] if hasattr(bag, "models") else bag
    m.eval()
    assert int(m.segment * m.samplerate) == onnxrt.SEG and m.nfft == onnxrt.NFFT
    assert m.sources == ["drums", "bass", "other", "vocals"]
    state = {k: v.numpy().astype(np.float32) for k, v in m.state_dict().items()}
    mix = torch.randn(1, 2, onnxrt.SEG) * 0.1
    mag = m._magnitude(m._spec(mix))
    strip(Demucs(m), (mix, mag), "htdemucs", state, "m.",
          input_names=["mix", "mag"], output_names=["spec", "wave"])

    bt = load_model("final0", "cpu").eval()
    state = {"model." + k: v.numpy() for k, v in bt.state_dict().items()}
    strip(Beat(bt), (torch.randn(1, 1500, 128),), "beat", state, "n.", "model.",
          input_names=["spect"], output_names=["beat", "downbeat"],
          dynamic_axes={"spect": {1: "t"}, "beat": {1: "t"}, "downbeat": {1: "t"}})

    data = genrenet._data()
    state = {k: v.astype(np.float32) if v.dtype == np.float16 else v
             for k, v in data.items() if k.startswith("net.")}
    net = Genre()
    net.load_state_dict({k[4:]: torch.from_numpy(np.asarray(v)) for k, v in state.items()})
    strip(net.eval(), (torch.randn(3, genrenet.BANDS, genrenet.FRAMES),), "genre", state, "", "net.",
          input_names=["mel"], output_names=["emb"])


if __name__ == "__main__":
    main()
