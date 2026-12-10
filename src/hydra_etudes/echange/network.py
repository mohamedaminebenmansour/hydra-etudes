"""Networks (reseau): EPANET .inp, GeoJSON, Shapefile (.shp or .zip), KML / KMZ, GeoPackage, DXF.

Adapter over the M13 readers and writers (m13_reseau.io_gis, io_inp), which already keep the
values, ids and geometry through a round trip. Import = a new ouvrage `reseau_carte` whose input
reseau.json is the imported network (values read: origin « import », others DEMO, said by M13).
Export = the network of an ouvrage `reseau_carte` in the chosen formats.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from typing import Any

from hydra_etudes.echange.base import Adapter, ImportReport, register
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

FORMATS = ("inp", "geojson", "kml", "gpkg", "dxf", "shp")
KIND = "reseau_carte"
INPUT = "reseau.json"


def _shp_from_zip(path: Path, tmp: Path) -> Path:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        bad = [n for n in names if ".." in Path(n).parts or Path(n).is_absolute()]
        if bad:
            raise ProjectError(f"archive refusée : chemin {bad[0]!r}")
        for n in names:
            if Path(n).suffix.lower() in (".shp", ".shx", ".dbf", ".prj", ".cpg"):
                (tmp / Path(n).name).write_bytes(z.read(n))
    shp = sorted(tmp.glob("*.shp"))
    if not shp:
        raise ProjectError("archive sans fichier .shp")
    return shp[0]


def read_network(path: Path, name: str, epsg: int | None) -> Any:
    from hydra_etudes.m13_reseau import io_gis

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = tmp / name
        src.write_bytes(Path(path).read_bytes())
        if src.suffix.lower() == ".zip":
            src = _shp_from_zip(src, tmp)
        try:
            return io_gis.import_file(src, name=Path(name).stem, crs_epsg=epsg)
        except io_gis.NetworkFileError as exc:
            raise ProjectError(exc.errors) from None


def network_ouvrages(p: Project) -> list[str]:
    return [o.id for o in p.ouvrages if o.kind == KIND]


@register
class Network(Adapter):
    key = "reseau"

    def read(self, repo: ProjectRepository, p: Project, path: Path, **options: Any) -> ImportReport:
        from hydra_etudes.m13_reseau import model as m13

        name = Path(options.get("name") or path.name).name
        imp = read_network(Path(path), name, p.epsg)
        title = options.get("ouvrage_name") or Path(name).stem
        p = wf.add_ouvrage(p, KIND, title)
        oid = p.ouvrages[-1].id
        with tempfile.TemporaryDirectory() as t:
            js = m13.save(imp.project, Path(t) / INPUT)
            p = wf.attach_file(repo, p, oid, INPUT, js.read_bytes())
        n_nodes, n_pipes = len(imp.project.nodes), len(imp.project.pipes)
        rep = ImportReport(p, changed=[f"{oid}/{INPUT}"], ouvrage=oid)
        rep.messages += [
            f"réseau {name} : {n_nodes} nœud(s), {n_pipes} conduite(s) → ouvrage {oid}",
            *imp.warnings,
        ]
        return rep

    def write(
        self, repo: ProjectRepository, p: Project, folder: Path, **options: Any
    ) -> list[Path]:
        from hydra_etudes.m13_reseau import io_gis, io_inp
        from hydra_etudes.m13_reseau import model as m13

        oid = options.get("ouvrage") or next(iter(network_ouvrages(p)), None)
        if oid is None:
            raise ProjectError("aucun ouvrage « réseau sur la carte » dans le projet")
        o = p.ouvrage(oid)
        if o.kind != KIND:
            raise ProjectError(f"ouvrage {oid!r} : pas un réseau sur la carte")
        src = next((repo.inputs(p.id) / f for f in o.inputs if f.lower().endswith(".json")), None)
        if src is None:  # same rule as the runner: the first .json of its inputs
            raise ProjectError(f"ouvrage {oid!r} : aucun fichier .json dans ses entrées")
        net = m13.load(src)
        formats = options.get("formats") or FORMATS
        bad = [f for f in formats if f not in FORMATS]
        if bad:
            raise ProjectError(f"format(s) {', '.join(bad)} inconnu(s) ({', '.join(FORMATS)})")
        stem = Path(folder) / oid
        out: list[Path] = []
        notes: list[str] = []
        writers = {
            "inp": lambda: [io_inp.export_inp(net, stem.with_suffix(".inp"))],
            "geojson": lambda: [io_gis.export_geojson(net, stem.with_suffix(".geojson"))],
            "kml": lambda: [io_gis.export_kml(net, stem.with_suffix(".kml"))],
            "gpkg": lambda: [io_gis.export_geopackage(net, stem.with_suffix(".gpkg"))],
            "dxf": lambda: [io_gis.export_dxf(net, stem.with_suffix(".dxf"))],
            "shp": lambda: [
                s
                for shp in io_gis.export_shapefile(net, stem)
                for s in sorted(Path(shp).parent.glob(f"{Path(shp).stem}.*"))
            ],
        }
        for f in formats:
            try:
                out += [Path(x) for x in writers[f]()]
            except (io_gis.NetworkFileError, ValueError) as exc:  # GeoJSON / KML need a CRS
                notes.append(f"{f} : {exc}")
        if not out:
            raise ProjectError(notes or ["aucun fichier écrit"])
        self.notes = notes
        return out
