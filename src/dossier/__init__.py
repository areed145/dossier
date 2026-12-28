"""Dossier: what other systems and documents say, read into facts that say where they came from."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ops-dossier")
except PackageNotFoundError:  # run from a checkout that isn't installed
    __version__ = "0"

__all__ = ["__version__"]
