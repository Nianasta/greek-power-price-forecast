"""Entry point. From the repository root, after installing requirements:

    python run.py
"""

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

from grprices.pipeline import main

if __name__ == "__main__":
    main()
