"""Data of a works contract (marché) and of its attachements (docs/spec_paiement.md §1).

A marché = identity + parameters (rates of the CCAP, over config/paiement.yaml `defaults`) +
the bordereau des prix (articles: code, unit, contract quantity, unit price HT) + optional avance
and price revision. An attachement N = what was measured during the period: quantities of the
month (typed or from métré lines), supplies on site, and the data of its décompte (type, indices,
days of delay). The previous quantities are never typed: they are the cumulative of N - 1.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hydra_etudes.config import load_config


def cfg() -> dict[str, Any]:
    return load_config("paiement")


class Article(BaseModel):
    """One price of the bordereau des prix (BPU / devis estimatif)."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(description="N° de prix, e.g. '1.2.3'.")
    designation: str
    unite: str = ""
    qte_marche: float = Field(ge=0.0, description="Quantité du marché (devis estimatif).")
    pu_ht: float = Field(ge=0.0, description="Prix unitaire HT [DT].")
    serie: str = ""
    nature: Literal["travaux", "fourniture"] = "travaux"

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = str(v).strip()
        if not v:
            raise ValueError("code d'article vide")
        return v


class TermeRevision(BaseModel):
    """One term b × I / I0 of the revision formula."""

    model_config = ConfigDict(extra="forbid")

    nom: str
    b: float = Field(ge=0.0, le=1.0)
    i0: float = Field(gt=0.0, description="Index of the month of the prices (mois zéro).")


class Revision(BaseModel):
    """P = P0 × (a + Σ b_j × I_j / I0_j), on the work of each period (CCAP)."""

    model_config = ConfigDict(extra="forbid")

    active: bool = False
    a: float = Field(default=0.0, ge=0.0, le=1.0, description="Fixed part.")
    termes: list[TermeRevision] = Field(default_factory=list)


class Marche(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Short id used in file names, e.g. 'guattar-t1'.")
    intitule: str = ""
    maitre_ouvrage: str = ""
    entreprise: str = ""
    numero: str = ""
    mode: str = ""
    date_approbation: str = ""
    delai_jours: int = Field(default=0, ge=0)
    parametres: dict[str, Any] = Field(default_factory=dict)
    revision: Revision = Field(default_factory=Revision)
    articles: list[Article]

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        v = str(v).strip()
        if not v or any(c in v for c in "/\\:. ") or len(v) > 60:
            raise ValueError(f"identifiant de marché {v!r} : lettres, chiffres, « - » ou « _ »")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> Marche:
        seen: set[str] = set()
        dup = [a.code for a in self.articles if a.code in seen or seen.add(a.code)]  # type: ignore[func-returns-value]
        if dup:
            raise ValueError(f"articles en double : {', '.join(dup)}")
        unknown = set(self.parametres) - set(cfg()["defaults"])
        if unknown:
            raise ValueError(f"paramètre(s) inconnu(s) : {', '.join(sorted(unknown))}")
        return self

    def param(self, key: str) -> Any:
        """Rate of the marché: its own value, else config/paiement.yaml `defaults`."""
        if key in self.parametres:
            return self.parametres[key]
        return cfg()["defaults"][key]

    def param_source(self, key: str) -> str:
        return "marché (CCAP)" if key in self.parametres else f"config/paiement.yaml defaults.{key}"

    def article(self, code: str) -> Article:
        for a in self.articles:
            if a.code == code:
                return a
        raise KeyError(f"article {code!r} absent du bordereau du marché {self.id}")

    def codes(self) -> list[str]:
        return [a.code for a in self.articles]


class LigneMetre(BaseModel):
    """One line of a métré (quantity justification) of an article.

    kind `dimensions`: q = nombre × longueur × largeur × hauteur (factors left empty = 1);
    kind `acier`: q = nombre × longueur × kg/m(diamètre) [kg];
    kind `quantite`: q typed (e.g. a count read on site).
    """

    model_config = ConfigDict(extra="forbid")

    article: str
    libelle: str = ""
    type: Literal["dimensions", "acier", "quantite"] = "dimensions"
    nombre: float = 1.0
    longueur: float | None = None
    largeur: float | None = None
    hauteur: float | None = None
    diametre_mm: float | None = None
    quantite: float | None = None
    signe: Literal[1, -1] = 1  # -1 = à déduire (openings, overlaps)

    @model_validator(mode="after")
    def _fields(self) -> LigneMetre:
        if self.type == "acier" and (self.diametre_mm is None or self.longueur is None):
            raise ValueError(f"métré acier de {self.article} : diamètre et longueur requis")
        if self.type == "quantite" and self.quantite is None:
            raise ValueError(f"métré de {self.article} : quantité requise")
        if self.type == "dimensions" and all(
            v is None for v in (self.longueur, self.largeur, self.hauteur)
        ):
            raise ValueError(f"métré de {self.article} : au moins une dimension")
        return self


class DonneesDecompte(BaseModel):
    """What the décompte of an attachement needs besides the quantities."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["provisoire", "definitif"] = "provisoire"
    date: str = ""
    indices: dict[str, float] = Field(default_factory=dict, description="I_j of the period.")
    jours_retard: int = Field(default=0, ge=0, description="Cumulative days of delay.")
    liberer_retenue: bool = Field(
        default=False, description="Définitif after réception définitive: retention paid back."
    )
    acomptes_payes: float | None = Field(
        default=None,
        description="Sum of the instalments already paid, when it differs from the previous "
        "décomptes of this file (e.g. the first décompte of an imported marché).",
    )


class Attachement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numero: int = Field(ge=1)
    date: str = ""
    periode: str = ""
    quantites: dict[str, float] = Field(
        default_factory=dict, description="Quantities of the month by article (typed)."
    )
    metres: list[LigneMetre] = Field(default_factory=list)
    approvisionnements: dict[str, float] = Field(
        default_factory=dict,
        description="Supplies on site, not yet laid, at the date (a state, not cumulative).",
    )
    precedent_impose: dict[str, float] = Field(
        default_factory=dict,
        description="Previous cumulative quantities, only for the first attachement of a marché "
        "started outside Hydra (imported). Later ones are always computed.",
    )
    decompte: DonneesDecompte = Field(default_factory=DonneesDecompte)

    @field_validator("quantites", "approvisionnements", "precedent_impose")
    @classmethod
    def _keys(cls, v: dict[str, float]) -> dict[str, float]:
        return {str(k).strip(): float(q) for k, q in v.items()}
