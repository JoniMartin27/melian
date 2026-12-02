"""Smoke tests: the package imports and the base structure is correct."""
import pytest


def test_src_package_imports():
    import melian.core
    import melian.adapters
    import melian.observers
    import melian.validators
    import melian.contracts
    import melian.utils
    assert melian.core is not None


def test_pyproject_exists():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert (root / "pyproject.toml").is_file()
    assert (root / "README.md").is_file()
