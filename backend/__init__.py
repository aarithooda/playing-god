import importlib.util
import sys

# REBOUND 5.2 runs `import numpy` inside a try/except on EVERY `sim.particles[i]`. This project does not use numpy, and Python does not
# remember a failed import: each access searched the whole module path on disk again (3.3 ms measured on Windows, most of the time of a
# step and nearly all of the time of planning a mission). A None entry makes that import fail at once. With numpy installed nothing changes.
if "numpy" not in sys.modules and importlib.util.find_spec("numpy") is None:
    sys.modules["numpy"] = None  # type: ignore[assignment]
