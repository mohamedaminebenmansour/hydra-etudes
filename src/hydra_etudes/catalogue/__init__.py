"""Reservoir catalogue (plan phase 3): one plug-in per type, forms in config/catalogue.yaml."""

from hydra_etudes.catalogue.base import (
    CatalogueError,
    FormField,
    ReservoirType,
    Row,
    TypeResult,
    catalogue_json,
    form,
    get_type,
    register_type,
    resolve,
    type_keys,
)

__all__ = [
    "CatalogueError",
    "FormField",
    "ReservoirType",
    "Row",
    "TypeResult",
    "catalogue_json",
    "form",
    "get_type",
    "register_type",
    "resolve",
    "type_keys",
]
