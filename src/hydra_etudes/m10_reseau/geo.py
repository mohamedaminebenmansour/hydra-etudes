"""Plan coordinates of a pipe -> longitude and latitude WGS 84, for the map (config network_dxf).

pyproj works on this computer only: its network access (download of grids) is switched off. Levels
are not transformed: they stay in m NGT.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pyproj
from pyproj import CRS, Transformer
from pyproj.enums import TransformDirection

from hydra_etudes.config import load_config

pyproj.network.set_network_enabled(False)

WGS84 = 4326
XY = tuple[float, float]


def _datum_operation(code: int) -> Transformer:
    return Transformer.from_pipeline(f"urn:ogc:def:coordinateOperation:EPSG::{code}")


def accuracy_m(epsg: int, cfg: Mapping[str, Any] | None = None) -> float:
    """Accuracy of the datum transformation [m], as given by the EPSG registry; 0 if none."""
    cfg = cfg or load_config("network_dxf")
    code = cfg["epsg"]["systems"][epsg]["datum_operation"]
    return float(_datum_operation(code).accuracy) if code else 0.0


def to_wgs84(xy: Sequence[XY], epsg: int, cfg: Mapping[str, Any] | None = None) -> list[XY]:
    """(longitude, latitude) in degrees of points (east, north) in metres.

    The datum operation is the one of the config: the choice of PROJ could change with its version.
    """
    cfg = cfg or load_config("network_dxf")
    code = cfg["epsg"]["systems"][epsg]["datum_operation"]
    crs = CRS.from_epsg(epsg)
    x, y = [p[0] for p in xy], [p[1] for p in xy]
    if code is None:
        lon, lat = Transformer.from_crs(crs, WGS84, always_xy=True).transform(x, y)
    else:
        lon, lat = Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True).transform(x, y)
        lat, lon = _datum_operation(code).transform(lat, lon)  # order of the registry: lat, lon
    return [(float(a), float(b)) for a, b in zip(lon, lat, strict=True)]


def from_wgs84(lonlat: Sequence[XY], epsg: int, cfg: Mapping[str, Any] | None = None) -> list[XY]:
    """(east, north) in metres of points (longitude, latitude) in degrees: inverse of `to_wgs84`.

    Same datum operation as `to_wgs84` (run backwards), so both functions round-trip.
    """
    cfg = cfg or load_config("network_dxf")
    code = cfg["epsg"]["systems"][epsg]["datum_operation"]
    crs = CRS.from_epsg(epsg)
    lon, lat = [p[0] for p in lonlat], [p[1] for p in lonlat]
    if code is not None:
        lat, lon = _datum_operation(code).transform(lat, lon, direction=TransformDirection.INVERSE)
        x, y = Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True).transform(lon, lat)
    else:
        x, y = Transformer.from_crs(WGS84, crs, always_xy=True).transform(lon, lat)
    return [(float(a), float(b)) for a, b in zip(x, y, strict=True)]


def in_area(xy: Sequence[XY], epsg: int, cfg: Mapping[str, Any] | None = None) -> bool:
    """Every point is in the area of the config. False for numbers that are no coordinates."""
    cfg = cfg or load_config("network_dxf")
    west, south, east, north = cfg["epsg"]["area"]
    return all(
        west <= lon <= east and south <= lat <= north for lon, lat in to_wgs84(xy, epsg, cfg)
    )


def epsg_of_wkt(wkt: str) -> int | None:
    """EPSG code of a WKT text (Shapefile .prj, GeoPackage definition); None if not found."""
    try:
        return CRS.from_wkt(wkt).to_epsg()
    except pyproj.exceptions.CRSError:
        return None


def wkt_of_epsg(epsg: int, esri: bool = False) -> str:
    """WKT text of an EPSG system (ESRI flavour for a Shapefile .prj)."""
    version = "WKT1_ESRI" if esri else "WKT1_GDAL"
    return CRS.from_epsg(epsg).to_wkt(version)
