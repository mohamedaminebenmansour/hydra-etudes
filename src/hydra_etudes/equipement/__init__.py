"""Equipment of the ouvrages: valves, flanges, collars, fittings (docs/spec_equipement.md).

- `model`: Nomenclature -> Ouvrage -> Ligne -> Piece, with the document and article of each piece.
- `lecture`: reads a bordereau des prix (any layout with a « Désignation » column).
- `calcul`: justified calculations of each line (velocity, head losses, overflow and drain
  capacity, flanged joints and bolts, thrust, network structures, prices) as CalcSteps « EQP.* »,
  and the list of questions for the owner when a document does not give a value.
- `sortie`: note de calcul (12 chapters), nomenclature Excel, questions.
"""
