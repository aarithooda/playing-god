import pytest

from backend import universes


@pytest.fixture(autouse=True)
def _plain_merges(request):
    """Collisions have real outcomes everywhere, and a body without a material gets one assumed from its type (owner decision D-072).
    A pair without any material is then no longer the exact plain merge. That path still exists (a body type without an assumed
    material, `legacy-merge`), and the tests that pin its arithmetic are marked `plain_merges`: for them no material is assumed.
    Nothing else is changed."""
    if not request.node.get_closest_marker("plain_merges"):
        yield
        return
    from backend.simulation import SimulationService

    with pytest.MonkeyPatch.context() as patch:  # its own context: a test's `monkeypatch.undo()` must not end it early
        patch.setattr(SimulationService, "ASSUME_MATERIALS", False)
        yield


@pytest.fixture(autouse=True)
def registry(monkeypatch, _plain_merges):
    """A fresh registry (and so a fresh default universe) for every test: no state leaks between tests, and none of them opens the
    universes saved on this machine (a test that starts the whole app would load them and write them back)."""
    monkeypatch.setenv("PG_DATA_DIR", "off")
    fresh = universes.UniverseRegistry()
    monkeypatch.setattr(universes, "_registry", fresh)
    return fresh
