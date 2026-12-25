"""Collect and analyse AI and data-engineering job ads in Germany."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("jobmarket")
except PackageNotFoundError:  # running from a source checkout without installing
    __version__ = "0+unknown"
