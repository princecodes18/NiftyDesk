"""NiftyDesk — local research and paper execution only."""

import os

# Tiny tabular batches run faster without per-prediction multi-thread startup.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
