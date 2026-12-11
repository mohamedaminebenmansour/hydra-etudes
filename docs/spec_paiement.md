# spec_paiement — attachements, décomptes and payment folders

Works contracts (marchés de travaux) of Tunisian public owners: from the bordereau des prix to the
certificat de paiement. Every amount is calculated by the engine, recorded as a CalcStep
(module `PAI`) and rounded to the millime (ROUND_HALF_UP) where it is written on paper. Rates:
config/paiement.yaml `defaults`, overridden per marché by `marche.yaml` `parametres` (the CCAP
wins). Every default is DEMO, to confirm against the CCAP and the finance law of the year.

## 1. Data (paiement/model.py)

- **Marché**: id, intitulé, maître d'ouvrage, entreprise, n°, mode, date d'approbation, délai,
  `parametres`, `revision` {active, a, termes [{nom, b, i0}]}, `articles`
  [{code, designation, unite, qte_marche, pu_ht, serie, nature travaux | fourniture}].
- **Attachement N**: `quantites` of the month by article, or `metres` lines (dimensions:
  n × L × l × h; acier: n × L × ρ π d²/4; quantité typed; signe −1 to deduct), `approvisionnements`
  = supplies on site not yet laid (a state at the date), `precedent_impose` (first attachement of a
  marché started outside Hydra only), `decompte` {type provisoire | definitif, date, indices,
  jours_retard, liberer_retenue, acomptes_payes}. The previous quantities of N are the cumulative
  of N − 1; they are never typed again.

## 2. Décompte N (paiement/calcul.py)

| step | formula | default |
|------|---------|---------|
| M_HT, M_TTC | Σ Q_marché × PU ; × (1 + t) | |
| line | M_i = Q_cum,i × PU_i ; check Q_cum ≤ Q_marché | |
| approvisionnements | MA_i = A_i × PU_i × c | c = 80 % |
| révision | K = a + Σ b_j I_j / I0_j (check a + Σ b = 1) ; R_n = (K − 1) × (HT_t − HT_t,prec) | off |
| HT, TVA, TTC | HT = HT_t + HT_a + R_cum ; TVA = HT × t ; TTC = HT + TVA | t = 19 % |
| avancement | τ = HT_t / M_HT | |
| masse | check HT_t ≤ M_HT × (1 + s) | s = 20 % |
| retenue de garantie | RG = rg × TTC (or HT) ; 0 with a caution or when released | 10 % of TTC |
| avance | AV = A × clamp((τ − d0) / (d1 − d0), 0, 1) ; 1 on the définitif | none |
| pénalités | P = min(p × j × M_TTC, cap × M_TTC) | 1 ‰ / day, cap 5 % |
| reste à payer | N = TTC − RG − AV − P | |
| acompte | a = N − N_prec (or acomptes_payes) ; check a ≥ 0 | |
| retenues | RAS = r × a ; RTVA = a × t / (1 + t) × r_t (only if a ≥ seuil) | 1 %, 25 %, 1000 DT |
| net à virer | a − RAS − RTVA ; acompte in words (dinars et millimes) | |

The récapitulatif (report des mois antérieurs, dépenses du mois, total) is kept in `montants`
(`RECAP.PREC.*`, `RECAP.MOIS.*`).

## 3. Files (paiement/store.py)

`<folder>/marche.yaml` + `<folder>/attachements/att-NN.yaml`. In a Studio project the folder is
`<project>/paiement/` (one marché per project).

## 4. Import (paiement/importer.py)

Any workbook whose sheets are named Attachement N / Décompte N / Recap… / Certificat… (words in
config `import.sheets`). The header row holds « Désignation » and a unit word; the row under it
may hold Précédente / du mois / cumulée. The bordereau (codes, PU) comes from the latest décompte
sheet with prices; quantities of the month from each attachement sheet. A code not in that
bordereau is matched by designation + unit (codes renamed between décomptes) and reported.
`.xls` is converted by LibreOffice (`soffice`) when installed.

## 5. Check of a real workbook (paiement/verifier.py)

Recalculates the chain and compares, per décompte: totals HT / TVA / TTC, récapitulatif (report and
totals of dépenses, retenue, reste à payer; acompte), retenues and net, certificat (montant à
payer), and every cumulative quantity. Remarks: TTC row labelled HT, sheet title with another
number, amounts typed instead of a formula, small constants added to a formula (± 0.00x), cumulée
≠ précédente + du mois (value in the wrong column). Tolerance: `verification.tolerance_dt`.

## 6. Workbook (paiement/classeur.py)

Attachement N, Métré, Décompte N, Récapitulatif, Certificat with **live formulas** (ROUND to the
millime where the engine rounds), Contrôle (Excel formula vs engine value, verdict) and Note de
calcul (every step). The previous décompte's amounts are written as values (report).

## 7. Entry points

- CLI: `python -m hydra_etudes paiement verifier|importer|calculer|classeur|dossier`.
- API: see paiement/api_routes.py (GET / importer / verifier / marche / attachements / classeur /
  dossier under `/api/projets/{pid}/paiement`).
- Studio: step « Paiements » (config/workflow.yaml): import or check a workbook, décomptes table,
  detail with failed checks and amount in words, form of the next attachement, Excel and zip.
- Payment zip: 00 bordereau d'envoi (pieces produced + checklist of pieces to join), 01 workbook,
  02 Word note, 03 data (YAML, reloadable).

## 8. Not yet

`.hydra` archives do not carry `paiement/`; sub-contractor attachements; « travaux non terminés »
line (partial payment of an unfinished item); price revision on supplies; several marchés per
project.
