# Real public documents to read and use

Download these PDFs into `docs/sources/` (create the folder). **Don't commit them to a public repo** (they belong to their authors). Use them to learn the structure of a real note de calcul and to compare numbers.

| # | Document | Why useful | Link |
|---|---|---|---|
| 1 | Master thesis, Univ. Ouargla: *Étude d'un réservoir surélevé (château d'eau)*, 1000 m³, Sidi Khouiled | Hydraulic part + civil part, BAEL 91, NV65, clear numbers → **ref_02** | https://dspace.univ-ouargla.dz/jspui/bitstream/123456789/37820/1/%D8%AA%D8%B5%D8%AD%D9%8A%D8%AD%20%D8%A7%D9%84%D9%85%D8%B0%D9%83%D8%B1%D8%A9_compressed.pdf |
| 2 | Master thesis ABOUB, Univ. Ouargla 2021/2022: 1000 m³ château d'eau, shaft 30 m | Full element weights table, wind, periods, reinforcement per element | https://dspace.univ-ouargla.dz/jspui/bitstream/123456789/31477/1/ABOUB.pdf |
| 3 | PFE École Polytechnique de Thiès (1987): *Conception d'un château d'eau de 100 m³* | Same size as our demo; BAEL; old scan (numbers hard to read) | https://beep.ird.fr/collect/thies/index/assoc/HASH01b4.dir/pfe.gc.0637.pdf |
| 4 | PFE Thiès: AEP Mbane villages, includes **EPANET verification** with pipe/velocity tables | Shows how EPANET results are presented in a study | https://beep.ird.fr/collect/thies/index/assoc/HASH5a54.dir/pfe.gc.0556.pdf |
| 5 | PFE Thiès: complete AEP study of a village (capacity, overflow pipe, ground bearing, tank pre-sizing) | Hydraulic chapter structure | https://beep.ird.fr/collect/thies/index/assoc/HASH01d8.dir/pfe.gc.0083.pdf |
| 6 | Thesis Univ. Béjaïa: circular reservoir 1500 m³ | Circular plate moment tables (dome/slab) like spec_M5 §5 | https://www.univ-bejaia.dz/dspace/bitstream/handle/123456789/6638/reservoir%201500%20m3.pdf?sequence=1&isAllowed=y |
| 7 | Thesis Univ. Aïn Témouchent: 2000 m³ circular RC reservoir, Housner method flowchart | Housner hydrodynamic study step by step | https://dspace.univ-temouchent.edu.dz/bitstream/123456789/2866/1/DIMENSIONNEMENT%20ET%20ETUDE%20D%E2%80%99UN%20RESERVOIR%20D%E2%80%99EAU%20CIRCULAIRE%20DE%20CAPACITE%202000%20m%C2%B3%20EN%20BETON%20ARME.pdf |
| 8 | WNTR documentation (EPA) | How to drive EPANET from Python | https://usepa.github.io/WNTR/ |
| 9 | PyNite documentation | Structural FE in Python | https://pynite.readthedocs.io/ |

## How to add a new reference case from a document (later, also for the owner's real projects)
1. Copy `ref_02_sidi_khouiled_1000m3.yaml` → `ref_0X_<name>.yaml`.
2. Fill `inputs` with the data from the document, `expected` with its results, add `status` (exact / approx / inconsistent) and a `note`.
3. Run `python -m hydra_etudes validate`. Every new real project = a new test. **This is how the engine learns from old studies**: not by training an AI, but by accumulating verified test cases.
