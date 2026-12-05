"""Makes ``support`` importable and sets the Hypothesis profiles.

There is no time limit per example: it would measure how busy the machine is, and speed is measured
by the benchmark. In Docker the profile is "reproducible", so everybody gets the same examples.
"""

import os
import sys
from pathlib import Path

# One BLAS thread per process, as in the image: 28 test workers with 28 BLAS threads each exhaust
# the memory of a 16 GB laptop. Set before numpy is imported.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

from hypothesis import settings  # noqa: E402 - after the thread limits

sys.path.insert(0, str(Path(__file__).parent))

settings.register_profile("default", deadline=None)
settings.register_profile("reproducible", deadline=None, derandomize=True)
settings.register_profile("thorough", deadline=None, max_examples=2000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))
