"""REBOUND retries `import numpy` on every particle access; without numpy that must not search the disk each time (see backend/__init__.py)."""
import sys

import backend.simulation  # noqa: F401 - the application's own import order
import rebound


class _Spy:
    def __init__(self):
        self.asked = []

    def find_spec(self, name, path=None, target=None):
        self.asked.append(name)
        return None


def test_reading_a_particle_never_searches_for_a_module():
    sim = rebound.Simulation()
    sim.add(m=1.0)
    spy = _Spy()
    sys.meta_path.insert(0, spy)
    try:
        for _ in range(5):
            sim.particles[0].x
    finally:
        sys.meta_path.remove(spy)
    assert spy.asked == []
