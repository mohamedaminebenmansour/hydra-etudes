"""Quantities of an AEP project (spec_M11 §2.6). PROTOTYPE, not for construction.

Distribution network: length per DE / PN from the network (DE from the internal diameter, PN from
the rule of the config: `project.run_network` -> PipeClass), net lengths (compared with the study)
and ordered lengths (+ network_costs.yaml length_extra_pct, DEMO). Rising main: each variant of
config projects.<name>.pumping, separately (none is chosen). Per DE / PN:
  L = sum(L_i) ; L_cde = L (1 + x / 100) ; m = pi (DE - e) e rho_PE (M10 mass_per_metre) ;
  trench h = cover + DE ; V_deblai = l h L ; V_tube = pi DE² / 4 L ; V_remblai = V_deblai - V_tube ;
  V_evac = V_tube
Appurtenances: the study's counts (project.yaml distribution.appurtenances). Every amount is DEMO
(network_costs.yaml prices, etude_aep.yaml quantities). Ids M11.QTY.*.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pipes as pe
from hydra_etudes.m10_reseau.quantities import QuantityRow, mass_per_metre
from hydra_etudes.m11_etude_aep.project import ProjectNetwork, run_network
from hydra_etudes.m11_etude_aep.settings import settings
from hydra_etudes.m11_etude_aep.study_input import Inconsistency, ProjectData, read_project
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "2.6"
REF = "spec_M11 §2.6 ; config/etude_aep.yaml quantities ; network_costs.yaml"


class ClassQuantities(BaseModel):
    key: str  # DE110_PN10
    DE_mm: float
    PN_bar: float
    series: str
    e_mm: float
    pipes: list[str]
    length_m: float  # net
    length_order_m: float
    mass_kg: float
    trench_depth_m: float
    excavation_m3: float
    pipe_volume_m3: float
    backfill_m3: float
    spoil_m3: float


class LineQuantities(BaseModel):
    id: str
    label: str
    classes: list[ClassQuantities]
    length_m: float
    rows: list[QuantityRow]
    total: float  # DEMO


class Comparison(BaseModel):
    key: str
    ours_m: float | None
    study_m: float | None
    diff_m: float | None
    status: str  # « conforme » | « différent »
    note: str = ""


class QuantitiesResult(BaseModel):
    name: str
    total_length_m: float
    by_DE_PN_m: dict[str, float]  # engine's PN
    by_DE_PN_study_pn_m: dict[str, float]  # INFO: PN of the study's table (config study_pn_info)
    comparison: list[Comparison]  # engine's by_DE_PN vs project.yaml distribution.by_DE_PN_m
    distribution: LineQuantities
    rising_main: dict[str, LineQuantities]
    appurtenances: LineQuantities
    total_distribution: float  # DEMO: network + appurtenances
    total_with_variant: dict[str, float]  # DEMO: + rising main of each variant
    currency: str
    price_label: str
    excluded: str
    text: str
    notes: list[Inconsistency]


def class_key(DE: float, PN: float) -> str:
    return f"DE{DE:g}_PN{PN:g}"


def group_lengths(
    lengths: Mapping[str, float], classes: Mapping[str, tuple[float, float]]
) -> dict[str, dict[str, float]]:
    """{pipe: L}, {pipe: (DE, PN)} -> {DE_PN key: {pipe: L}}, keys by decreasing DE then PN."""
    out: dict[str, dict[str, float]] = {}
    for pid, L in lengths.items():
        DE, PN = classes[pid]
        out.setdefault(class_key(DE, PN), {})[pid] = L
    order = sorted(out, key=lambda k: tuple(-float(x[2:]) for x in k.split("_")))
    return {k: out[k] for k in order}


def trench(
    DE: float, L: float, width: float, cover: float
) -> tuple[float, float, float, float, float]:
    """h = cover + DE ; V_d = l h L ; V_c = pi DE² / 4 L ; V_r = V_d - V_c ; V_e = V_c (m, m3)."""
    h = cover + DE
    V_d = width * h * L
    V_c = math.pi * DE**2 / 4.0 * L
    return h, V_d, V_c, V_d - V_c, V_c


def line(
    id: str,
    label: str,
    groups: Mapping[str, Mapping[str, float]],
    designations: Mapping[str, tuple[float, float]],
    cfg: Mapping[str, Any],
    costs: Mapping[str, Any],
    pn_note: str = "",
) -> tuple[LineQuantities, list[CalcStep]]:
    """Pipe and trench quantities of one line (network or rising main), per DE / PN, DEMO cost."""
    q, prices, cur = costs["quantities"], costs["unit_prices"], costs["currency"]
    plabel = costs["price_label"]
    w, cover, x, rho = q["trench_width_m"], cfg["quantities"]["cover_m"], \
        q["length_extra_pct"], q["pe_density_kg_m3"]  # fmt: skip
    rec = Recorder(f"M11.QTY.{id}", REF)
    classes: list[ClassQuantities] = []
    rows: list[QuantityRow] = []
    for key, members in groups.items():
        DE_mm, PN = designations[key]
        pipe, _ = pe.select(DE_mm, PN_bar=PN)
        DE, e = pipe.DE_mm / 1000.0, pipe.e_mm / 1000.0
        L = rec(
            f"{key}.L", SECTION, f"Longueur nette {pipe.designation} ({label})", "L = somme(L_i)",
            {f"L_{pid}": v for pid, v in members.items()}, lambda **v: sum(v.values()), "m",
            note=f"Conduites {', '.join(members)}" + (f". {pn_note}" if pn_note else ""),
        )  # fmt: skip
        L_cde = rec(
            f"{key}.L_cde", SECTION, f"Longueur à commander {pipe.designation} ({label})",
            "L_cde = L * (1 + x / 100)", {"L": L, "x": x}, lambda L, x: L * (1.0 + x / 100.0), "m",
            "network_costs.yaml quantities.length_extra_pct", note="x DEMO – à confirmer",
        )  # fmt: skip
        m = rec(
            f"{key}.m", SECTION, f"Masse du tube par mètre {pipe.designation}",
            "m = pi * (DE - e) * e * rho_PE", {"DE": DE, "e": e, "rho_PE": rho},
            lambda DE, e, rho_PE: mass_per_metre(DE, e, rho_PE), "kg/m",
            "network_costs.yaml quantities.pe_density_kg_m3 ; pipes.yaml",
        )  # fmt: skip
        M = rec(
            f"{key}.M", SECTION, f"Masse de tube à fournir {pipe.designation}", "M = m * L_cde",
            {"m": m, "L_cde": L_cde}, lambda m, L_cde: m * L_cde, "kg",
        )  # fmt: skip
        h = rec(
            f"{key}.h", SECTION, f"Profondeur de tranchée {pipe.designation}", "h = c + DE",
            {"c": cover, "DE": DE}, lambda c, DE: c + DE, "m", "etude_aep.quantities.cover_m",
            note="Couverture DEMO – à confirmer ; profil en long non donné : une profondeur "
            "pour tout le réseau.",
        )  # fmt: skip
        Vd = rec(
            f"{key}.V_d", SECTION, f"Déblai {pipe.designation}", "V_d = l * h * L",
            {"l": w, "h": h, "L": L}, lambda l, h, L: l * h * L, "m3",  # noqa: E741
            "network_costs.yaml quantities.trench_width_m", note="Parois verticales, sans "
            "foisonnement ; nature du terrain non connue : terrain ordinaire.",
        )  # fmt: skip
        Vc = rec(
            f"{key}.V_c", SECTION, f"Volume occupé par le tube {pipe.designation}",
            "V_c = pi * DE^2 / 4 * L", {"DE": DE, "L": L},
            lambda DE, L: math.pi * DE**2 / 4.0 * L, "m3",
        )  # fmt: skip
        Vr = rec(
            f"{key}.V_r", SECTION, f"Remblai {pipe.designation}", "V_r = V_d - V_c",
            {"V_d": Vd, "V_c": Vc}, lambda V_d, V_c: V_d - V_c, "m3",
        )  # fmt: skip
        Ve = rec(
            f"{key}.V_e", SECTION, f"Déblais excédentaires {pipe.designation}", "V_e = V_d - V_r",
            {"V_d": Vd, "V_r": Vr}, lambda V_d, V_r: V_d - V_r, "m3",
        )  # fmt: skip
        classes.append(ClassQuantities(
            key=key, DE_mm=pipe.DE_mm, PN_bar=pipe.PN_bar, series=pipe.series, e_mm=pipe.e_mm,
            pipes=list(members), length_m=L, length_order_m=L_cde, mass_kg=M, trench_depth_m=h,
            excavation_m3=Vd, pipe_volume_m3=Vc, backfill_m3=Vr, spoil_m3=Ve,
        ))  # fmt: skip
        items = [
            ("tube", f"Fourniture de tube {pipe.designation}", "kg", M, "pipe_supply_per_kg"),
            ("pose", f"Pose et soudure {pipe.designation}", "m", L, "pipe_laying_per_m"),
            ("deblai", f"Déblai {pipe.designation}", "m3", Vd, "excavation_per_m3"),
            ("remblai", f"Remblai compacté {pipe.designation}", "m3", Vr, "backfill_per_m3"),
            ("evacuation", f"Évacuation des déblais {pipe.designation}", "m3", Ve, "spoil_per_m3"),
        ]
        rows += [
            QuantityRow(
                id=f"{key}.{k}", label=t, unit=u, quantity=v, unit_price=prices[p],
                amount=rec(
                    f"{key}.COST.{k}", SECTION, f"Montant DEMO : {t}", "C = Q * p",
                    {"Q": v, "p": prices[p]}, lambda Q, p: Q * p, cur,
                    f"network_costs.yaml unit_prices.{p}", note=plabel,
                ),
            )
            for k, t, u, v, p in items
        ]  # fmt: skip
    total_L = rec(
        "L", SECTION, f"Longueur nette totale ({label})", "L_tot = somme(L)",
        {f"L_{c.key}": c.length_m for c in classes}, lambda **v: sum(v.values()), "m",
    )  # fmt: skip
    total = rec(
        "COST.total", SECTION, f"Montant DEMO ({label})", "C_tot = somme(C)",
        {}, lambda: float(sum(r.amount for r in rows)), cur, note=plabel,
    )  # fmt: skip
    return LineQuantities(
        id=id, label=label, classes=classes, length_m=total_L, rows=rows, total=total
    ), rec.steps


def appurtenances(
    counts: Mapping[str, Any], cfg: Mapping[str, Any], costs: Mapping[str, Any]
) -> tuple[LineQuantities, list[CalcStep]]:
    """The study's counts, DEMO prices; one chamber per unit for the types marked `chamber`."""
    spec, prices, cur = cfg["quantities"]["appurtenances"], costs["unit_prices"], costs["currency"]
    q, plabel = costs["quantities"], costs["price_label"]
    rec = Recorder("M11.QTY.EQUIP", REF)
    rows: list[QuantityRow] = []
    n_chambers: dict[str, int] = {}
    for key, n in counts.items():
        if key not in spec:
            raise ValueError(
                f"Équipement {key!r} sans libellé ni prix dans etude_aep.yaml quantities"
            )
        s = spec[key]
        if "unit_price_key" in s:
            price, pref = (
                prices[s["unit_price_key"]],
                f"network_costs.yaml unit_prices.{s['unit_price_key']}",
            )
        else:
            price, pref = s["unit_price_tnd"], f"etude_aep.yaml quantities.appurtenances.{key}"
        N = rec(
            f"N_{key}", SECTION, f"Nombre : {s['label']}", "N = nombre de l'étude", {},
            lambda n=n: int(n), "u", "project.yaml distribution.appurtenances",
        )  # fmt: skip
        if s.get("chamber"):
            n_chambers[key] = N
        rows.append(QuantityRow(
            id=key, label=s["label"], unit="u", quantity=N, unit_price=price,
            amount=rec(f"COST.{key}", SECTION, f"Montant DEMO : {s['label']}", "C = N * p",
                       {"N": N, "p": price}, lambda N, p: N * p, cur, pref, note=plabel),
        ))  # fmt: skip
    size = f"{q['chamber_length_m']:.2f} × {q['chamber_width_m']:.2f} m"
    Nr = rec(
        "N_regard", SECTION, f"Nombre de regards {size}", "N_r = n_r * somme(N)",
        {"n_r": q["chambers_per_equipment"], **{f"N_{k}": v for k, v in n_chambers.items()}},
        lambda n_r, **v: n_r * sum(v.values()), "u",
        "network_costs.yaml quantities.chambers_per_equipment",
        note="Un regard par " + ", ".join(spec[k]["label"].lower() for k in n_chambers),
    )  # fmt: skip
    p = prices["chamber_each"]
    rows.append(QuantityRow(
        id="regard", label=f"Regards {size}", unit="u", quantity=Nr, unit_price=p,
        amount=rec("COST.regard", SECTION, f"Montant DEMO : regards {size}", "C = N * p",
                   {"N": Nr, "p": p}, lambda N, p: N * p, cur,
                   "network_costs.yaml unit_prices.chamber_each", note=plabel),
    ))  # fmt: skip
    total = rec(
        "COST.total", SECTION, "Montant DEMO des équipements", "C_tot = somme(C)", {},
        lambda: float(sum(r.amount for r in rows)), cur, note=plabel,
    )  # fmt: skip
    return LineQuantities(
        id="EQUIP", label="Équipements", classes=[], length_m=0.0, rows=rows, total=total
    ), rec.steps


def compare_table(
    ours: Mapping[str, float], study: Mapping[str, float], tol: float, why: Mapping[str, str]
) -> tuple[list[Comparison], list[CalcStep]]:
    """Per DE / PN key: ours vs the report's table (rounded lengths), |diff| <= tol = conforme."""
    rec = Recorder("M11.QTY.CMP", REF)
    out: list[Comparison] = []
    for key in [*ours, *(k for k in study if k not in ours)]:
        a, b = ours.get(key), study.get(key)
        if a is None or b is None:
            diff = None
            status = "différent"
            rec.info(key, SECTION, f"Comparaison {key}",
                     f"{key} : moteur {'absent' if a is None else f'{a:.2f} m'}, étude "
                     f"{'absent' if b is None else f'{b:g} m'}",
                     "project.yaml distribution.by_DE_PN_m")  # fmt: skip
        else:
            diff = rec(
                key, SECTION, f"Écart de longueur avec l'étude, {key}", "ecart = L - L_etude",
                {"L": a, "L_etude": float(b)}, lambda L, L_etude: L - L_etude, "m",
                "project.yaml distribution.by_DE_PN_m (rapport, arrondi au mètre)",
            )  # fmt: skip
            status = "conforme" if abs(diff) <= tol else "différent"
            rec.steps[-1] = rec.steps[-1].model_copy(update={"note": status})
        out.append(Comparison(
            key=key, ours_m=a, study_m=None if b is None else float(b), diff_m=diff, status=status,
            note=why.get(key, "") if status == "différent" else "",
        ))  # fmt: skip
    return out, rec.steps


def run(
    project: ProjectData,
    net: ProjectNetwork,
    cfg: Mapping[str, Any] | None = None,
    costs: Mapping[str, Any] | None = None,
) -> tuple[QuantitiesResult, list[CalcStep]]:
    """Distribution network (classes of `net`), rising-main variants, appurtenances, DEMO cost."""
    cfg = load_config("etude_aep") if cfg is None else cfg
    costs = load_config("network_costs") if costs is None else costs
    pcfg = settings(cfg, project.name)
    dist = project.raw.get("distribution") or {}
    lengths = {p.id: p.length_m for p in net.input.pipes}
    missing = [pid for pid, c in net.classes.items() if c.de_mm is None]
    if missing:
        raise ValueError(f"Conduites sans DE (diamètre intérieur hors correspondance) : {missing}")
    cls = {pid: (float(c.de_mm), float(c.pn)) for pid, c in net.classes.items()}  # type: ignore[arg-type]
    groups = group_lengths(lengths, cls)
    designations = {class_key(*v): v for v in cls.values()}
    pn_rule = next((n for n in net.notes if n.key == "distribution.pn_rule"), None)
    pn_note = "PN : règle de la config (M11.NET.PN.P<conduite>)"
    steps: list[CalcStep] = []
    d, s = line("RES", "réseau de distribution", groups, designations, cfg, costs, pn_note)
    steps += s
    by = {c.key: c.length_m for c in d.classes}

    # INFO: PN of the study's table for the pipes of config study_pn_info (never used above)
    override = {
        str(k): float(v) for k, v in (pcfg.get("quantities") or {}).get("study_pn_info", {}).items()
    }
    cls_study = {pid: (de, override.get(pid, pn)) for pid, (de, pn) in cls.items()}
    by_study: dict[str, float] = {}
    for key, members in group_lengths(lengths, cls_study).items():
        by_study[key] = sum(members.values())
    ri = Recorder("M11.QTY.INFO", REF)
    ri.info(
        "PN_etude", SECTION, "Longueurs par DE / PN avec le PN de l'étude (information)",
        " ; ".join(f"{k} {v:.2f} m" for k, v in by_study.items())
        + f" (PN de l'étude pour les conduites {', '.join(override) or 'aucune'} : non utilisé "
        "dans les quantités du moteur)",
        f"etude_aep.projects.{project.name}.quantities.study_pn_info",
    )  # fmt: skip
    steps += ri.steps

    why: dict[str, str] = {}
    if pn_rule is not None:
        for pid, (de, pn) in cls.items():
            if pid in override and override[pid] != pn:
                for key in (class_key(de, pn), class_key(de, override[pid])):
                    why[key] = (f"Conduite {pid} : PN{pn:g} par la règle écrite, "
                                f"PN{override[pid]:g} "
                                f"dans l'étude (INCONSISTENT {pn_rule.key})")  # fmt: skip
    study_table = {str(k): float(v) for k, v in (dist.get("by_DE_PN_m") or {}).items()}
    comparison, s = compare_table(by, study_table, cfg["quantities"]["compare_tol_m"], why)
    steps += s

    rising: dict[str, LineQuantities] = {}
    main_length = float(project.raw["rising_main"]["length_m"])
    for key, spec in pcfg["pumping"]["rising_main_variants"].items():
        g: dict[str, dict[str, float]] = {}
        des: dict[str, tuple[float, float]] = {}
        for i, sec in enumerate(spec["sections"], 1):
            DE, PN = float(sec["DE_mm"]), float(sec["PN_bar"])
            L = main_length if sec["length_m"] is None else float(sec["length_m"])
            g.setdefault(class_key(DE, PN), {})[f"T{i}"] = L
            des[class_key(DE, PN)] = (DE, PN)
        r, s = line(f"REF.{key}", f"refoulement {spec['label']}", g, des, cfg, costs)
        rising[key] = r
        steps += s
    eq, s = appurtenances(dist.get("appurtenances") or {}, cfg, costs)
    steps += s

    cur, plabel = costs["currency"], costs["price_label"]
    rt = Recorder("M11.QTY", REF)
    tot_d = rt(
        "COST.distribution", SECTION, "Montant DEMO réseau de distribution et équipements",
        "C = C_reseau + C_equip", {"C_reseau": d.total, "C_equip": eq.total},
        lambda C_reseau, C_equip: C_reseau + C_equip, cur, note=plabel,
    )  # fmt: skip
    tot_v = {
        key: rt(
            f"COST.total.{key}",
            SECTION,
            f"Montant DEMO total avec le refoulement {key}",
            "C = C_distribution + C_refoulement",
            {"C_distribution": tot_d, "C_refoulement": r.total},
            lambda C_distribution, C_refoulement: C_distribution + C_refoulement,
            cur,
            note=f"{plabel}. {costs['excluded']}",
        )  # fmt: skip
        for key, r in rising.items()
    }
    diff_keys = [c.key for c in comparison if c.status != "conforme"]
    text = (
        f"Réseau de distribution : {d.length_m:.2f} m nets ("
        + ", ".join(f"{k} {v:.2f} m" for k, v in by.items()) + ") ; "
        + ("toutes les longueurs par DE / PN conformes au tableau de l'étude"
           if not diff_keys else f"différent de l'étude pour {', '.join(diff_keys)}")
        + " ; " + " ; ".join(f"montant DEMO avec refoulement {k} : {v:,.0f} {cur}".replace(",", " ")
                             for k, v in tot_v.items())
        + f" ({plabel})"
    )  # fmt: skip
    rt.info("CONCL", SECTION, "Conclusion des quantités", text)
    steps += rt.steps
    notes = [n for n in project.notes if n.key.startswith(("distribution.", "rising_main."))]
    return QuantitiesResult(
        name=project.name, total_length_m=d.length_m, by_DE_PN_m=by, by_DE_PN_study_pn_m=by_study,
        comparison=comparison, distribution=d, rising_main=rising, appurtenances=eq,
        total_distribution=tot_d, total_with_variant=tot_v, currency=cur, price_label=plabel,
        excluded=costs["excluded"], text=text, notes=notes,
    ), steps  # fmt: skip


def run_quantities(name: str, data_dir: Path) -> tuple[QuantitiesResult, list[CalcStep]]:
    """project.yaml + network of data/real/<name>/ -> quantities (loader steps M11.PRJ.* first;
    the network steps M11.NET.* are not repeated: see run_network)."""
    cfg = load_config("etude_aep")
    project, s0 = read_project(name, data_dir, cfg)
    net, _ = run_network(name, data_dir, run_epanet=False)
    res, s1 = run(project, net, cfg)
    return res, s0 + s1
