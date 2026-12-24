import sys
import unittest

from mydj import audio


class Run(unittest.TestCase):
    def test_output_bigger_than_the_pipe(self):
        n = audio.PIPE_BYTES * 2 + 123
        code, out, _ = audio._run([sys.executable, "-c", f"import sys; sys.stdout.buffer.write(b'x' * {n})"])
        self.assertEqual((code, len(out)), (0, n))

    def test_error_text_and_code(self):
        code, out, err = audio._run([sys.executable, "-c", "import sys; sys.stderr.write('bad'); sys.exit(3)"])
        self.assertEqual((code, out, err), (3, b"", b"bad"))

    def test_missing_program(self):
        with self.assertRaises(OSError):
            audio._run(["no-such-program-here"])


if __name__ == "__main__":
    unittest.main()
