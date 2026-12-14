"""Pydantic contract models, generated from contracts/schema/*.json (do not edit generated/)."""

from . import generated
from .generated import *

CONTRACT_VERSION = 3

__all__ = ["CONTRACT_VERSION", *generated.__all__]  # noqa: PLE0604
