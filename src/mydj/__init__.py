import os

# numpy and scipy each load their own OpenBLAS, and each reserves a buffer for every CPU thread as
# soon as it is imported: about 780 MB on a 12-core PC before a single song is loaded. The engine
# only does small matrix work, so two threads are as fast (measured: 38 s against 42 s for the
# same benchmark) and the engine idles at about 140 MB. Set before numpy is imported anywhere;
# an explicit setting in the environment still wins.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")


def main() -> None:
    print("Hello from mydj!")
