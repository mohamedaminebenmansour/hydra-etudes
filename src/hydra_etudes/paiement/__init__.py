"""Attachements, décomptes and payment folders of a works contract (docs/spec_paiement.md).

from hydra_etudes.paiement import service, verifier
e = service.etat(MarcheStore(folder))         # marché + attachements + every décompte
verifier.verifier("Décompte N°3.xls")          # real workbook recalculated, differences listed
"""
