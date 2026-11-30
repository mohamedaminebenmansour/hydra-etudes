# spec_M5: Reinforced concrete design (BAEL 91 + Fascicule 74 practice)

## 1. Materials (all as CalcSteps, reference ref_01 must be green)
- `ft28 = 0.6 + 0.06 fc28`
- `Eij = 11000 · fc28^(1/3)`, `Evj = 3700 · fc28^(1/3)`
- `fbu = 0.85 fc28 / (θ γb)`, γb = 1.5 (durable), 1.15 (accidental)
- `σbc = 0.6 fc28` (ELS)
- `fsu = fe / γs`, γs = 1.15 (durable), 1.0 (accidental)
- ELS steel stress by cracking class (BAEL 91, η = 1.6 for HA):
  - FP (préjudiciable): `σs = min(2/3 fe, 110 √(η ft28))`
  - FTP (très préjudiciable): `σs = min(0.5 fe, 90 √(η ft28))` → **used for all water-retaining elements**
- `τu` limit (shear), cover (config: ≥ 3 cm for water-retaining elements, 5 cm for foundations)

## 2. Wall: hoop (circumferential) steel per band (pure tension, ELS governs)
- `As_i = T_i / σs` (FTP), split in 2 layers (inner/outer)
- Concrete tension check for watertightness (Fascicule 74 practice; criterion and limit from config, flag "to confirm by engineer"): `σb = T / (e · 1 m + 15 As) ≤ σb_lim`
- If NOT OK → increase thickness e (iteration)
- Minimum steel (config, e.g. tension member `As_min = B · ft28 / fe` or % of section)
- Choose bars from config list (HA8…HA20) and spacing (10 ≤ s ≤ 20 cm): output "2 × 5 HA12/ml" style + area provided

## 3. Wall: vertical bending at base (wall fixed in bottom slab)
- Moment from cylindrical-shell coefficient method (config table of coefficients vs `H²/(D e)`; demo option: simplified `M = γw H³ / 6 × k`, k from config). Record method used.
- Section design: rectangular 1 m strip, ELU and ELS FTP: `μ = Mu / (b d² fbu)`, `α = 1.25(1 − √(1 − 2μ))`, `z = d(1 − 0.4α)`, `As = Mu / (z fsu)`; ELS check `σs ≤ σs_FTP`, `σbc ≤ 0.6 fc28`.

## 4. Ring beams (ceintures)
- Top ring: tension from roof/dome thrust `T = H_dome · R` → `Au = Tu / fsu` (check vs ref_02: Tu = 0.423 MN → Au ≈ 12.16 cm²), ELS check with FTP.
- Bottom ring: tension/compression from bottom element; bending from support.

## 5. Bottom slab (flat, circular)
- Circular plate, radius a, uniform load p = water + self-weight. Moments (Timoshenko, Poisson ν from config):
  - simply supported: `Mr(0) = Mt(0) = (3 + ν) p a² / 16`
  - fixed edge: `Mr(a) = −p a² / 8`, `Mr(0) = (1 + ν) p a² / 16`
  - real edge is partly fixed: config choice or envelope of both (default envelope)
- Section design as §3.

## 6. Roof (flat slab or dome)
- Dome: meridian force `Nφ = −p R_d / (1 + cos φ)`, hoop `Nθ = p R_d (1/(1+cos φ) − cos φ)`; horizontal thrust at base → top ring beam tension.
- Minimum steel governs usually.

## 7. Shaft (fût): annular section under N + M
- Compute steel by equivalent method: check `σ = N/A ± M/W` (ELS) and ELU interaction for annular section (numerical integration over the ring with parabola-rectangle concrete law and elastic-plastic steel; this is fast with numpy).
- Minimum vertical steel ratio and horizontal steel (config).
- Openings (door) ignored in v1 (note it).

## 8. Output per element (like real notes)
Element, internal force, As required, As min, bars chosen, As provided, spacing, checks ELU/ELS ✔/✘. Steel weight per element (for M8).
