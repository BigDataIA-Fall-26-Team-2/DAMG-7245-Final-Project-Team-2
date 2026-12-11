"""Read the Loans pipeline."""
import os

# The conda MKL math library crashes on this Windows setup (0xc06d007f) in its threaded mode when solving
# least squares; single-threaded mode loads correctly. Must be set before numpy is imported.
os.environ.setdefault("MKL_THREADING_LAYER", "SEQUENTIAL")
