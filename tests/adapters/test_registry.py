"""Tests del registro de proveedores."""
import pytest

from melian.adapters.base import IModelProvider
from melian.adapters.providers.stub import StubProvider
from melian.adapters.registry import available, get_provider, register


def test_stub_registered():
    assert "stub" in available()


def test_get_provider_returns_instance():
    p = get_provider("stub")
    assert isinstance(p, StubProvider)
    assert isinstance(p, IModelProvider)


def test_unknown_provider_raises_with_available_list():
    with pytest.raises(ValueError, match="not registered"):
        get_provider("no-existe")


def test_register_decorator():
    @register
    class TempProvider(StubProvider):
        name = "temp-test"

    try:
        assert "temp-test" in available()
        assert isinstance(get_provider("temp-test"), TempProvider)
    finally:
        from melian.adapters.registry import _REGISTRY
        del _REGISTRY["temp-test"]
