# Real Tunisian sources for testing the network module

## Private documents (from your work, DO NOT publish, DO NOT commit to a public GitHub repo)
- PL-07 Zaghdoud execution profile (PDF): already converted to `data/real/zaghdoud_pl07_profile.csv`.
- PV de réception PEHD Bestoplast lots 225/226: values in `ref_06_pehd_pv.yaml`.
⚠️ Your GitHub repo `hydra-etudes` is **public**. Before committing `data/real/`, either make the repo private (GitHub → Settings → Danger zone → Change visibility) or add `data/real/` to `.gitignore`. Same for any document from the owner.

## Public Tunisian AEP studies (JICA / DGGREE programme 2001, French)
Detailed design studies of real rural AEP projects: structure, criteria, annexes (hydraulic calculation, reservoir behaviour). Good to compare the format of our outputs and, where tables are readable, as extra test cases.
| Project | Governorate | Link |
|---|---|---|
| Chaâmba (APD) | Le Kef | https://openjicareport.jica.go.jp/pdf/11645686_01.PDF |
| Sidi Hammed (criteria, ventouses/vidanges rules, slopes) | Nabeul | https://openjicareport.jica.go.jp/pdf/11645108_01.PDF |
| Hmidet (faisabilité) | **Kairouan** | https://openjicareport.jica.go.jp/pdf/11645801_01.PDF |
| Zgainia (étude d'exécution phase II) | | https://openjicareport.jica.go.jp/pdf/11645819_01.PDF |
| Gudiffet | | https://openjicareport.jica.go.jp/pdf/11645793.PDF |
| Echguiguia | Médenine | https://openjicareport.jica.go.jp/pdf/11646718.PDF |
| Rouissat-Bougarnine | | https://openjicareport.jica.go.jp/pdf/11645181_01.PDF |
| Complexe AEP Barbara | | https://openjicareport.jica.go.jp/pdf/11645553_01.PDF |
| Médenine piquage SONEDE (pressure 2 bar rule) | Médenine | https://openjicareport.jica.go.jp/pdf/11646692.PDF |

## Tools
- WNTR (EPANET in Python): https://usepa.github.io/WNTR/
- TSNet (water hammer on top of WNTR, v2): https://tsnet.readthedocs.io/
- ODA File Converter (free DWG → DXF): https://www.opendesign.com/guestfiles/oda_file_converter
- Leaflet + OpenStreetMap (maps in the Studio, free)
