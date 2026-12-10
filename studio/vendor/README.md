# Vendored libraries (plan phase 7: the 3D works without Internet)

| Library | Version | Licence | Files | Source |
|---|---|---|---|---|
| three.js | 0.180.0 | MIT (`three@0.180.0/LICENSE`) | `build/three.module.min.js`, `build/three.core.min.js`, `examples/jsm/controls/OrbitControls.js`, `examples/jsm/renderers/CSS2DRenderer.js` | `npm pack three@0.180.0` (registry integrity checked by npm) |

Unchanged copies. To update: `npm pack three@<version>`, copy the same files, change the import map in
`studio/index.html` and this table.
