"""Progress on the terminal."""
import sys


class Progress:
    """One line that updates itself on a terminal; a line per tenth when the output goes to a file."""

    def __init__(self):
        self.live, self.last = sys.stderr.isatty(), -1

    def __call__(self, fraction, text):
        if self.live:
            print(f"\r  {text:<76}", end="", flush=True, file=sys.stderr)
        elif int(fraction * 10 + 1e-9) > self.last:
            self.last = int(fraction * 10 + 1e-9)
            print("  " + text, flush=True, file=sys.stderr)

    def done(self):
        if self.live:
            print(file=sys.stderr)
