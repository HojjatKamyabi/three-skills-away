"""All source adapters, by name. Add a new source here after writing its module."""

from jobmarket.sources.arbeitnow import Arbeitnow
from jobmarket.sources.arbeitsagentur import Arbeitsagentur
from jobmarket.sources.ashby import Ashby
from jobmarket.sources.base import Source
from jobmarket.sources.greenhouse import Greenhouse
from jobmarket.sources.lever import Lever
from jobmarket.sources.personio import Personio

SOURCES: dict[str, type[Source]] = {
    source.name: source
    for source in (Arbeitsagentur, Arbeitnow, Greenhouse, Ashby, Lever, Personio)
}

__all__ = ["SOURCES", "Source"]
