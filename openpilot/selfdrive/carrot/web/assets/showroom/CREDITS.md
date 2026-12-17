# Formosa cockpit showcase assets

These independent display meshes use the local cluster OBJ files as inputs. Meshes retain their respective licenses. Original works were simplified and remapped for the cluster. The cockpit conversion recenters, rotates, quantizes position and normal data and replaces material names with shader indices for lighting, recoloring and decorative finishes. No manufacturer CAD, endorsement or model year equivalence is implied.

| File | Source and author | License |
| --- | --- | --- |
| ev6.bin | [2022 Kia EV6 GT-Line](https://sketchfab.com/3d-models/2022-kia-ev6-gt-line-e14126e97cd14ad3a991fd32f5ec878b) by Nazh Design | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| ev9.bin | [2024 Kia EV9 GT-Line](https://sketchfab.com/3d-models/2024-kia-ev9-gt-line-1e3c87edd3224342bc4eac5bf15a2d90) by Ddiaz Design | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), including this adapted mesh. Noncommercial use only. |
| sportage.bin | [Kia Sportage](https://sketchfab.com/3d-models/kia-sportage-98a84407998a4bc6b4dee912b289f15b) by karaman.arman | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| carnival.bin | [2022 Kia Carnival](https://sketchfab.com/3d-models/2022-kia-carnival-d7c438d0d2d64ce092e396fa802d7830) by tonielpro520 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| ioniq5.bin, ioniq5n.bin | [Hyundai Ioniq 5 - Lowpoly](https://sketchfab.com/3d-models/hyundai-ioniq-5-lowpoly-675e78311e8440d88714bd212cb7a8fb) by andikapratamaw | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| tucson.bin, tucsonpremium.bin | [2025 Hyundai Tucson L Turbo Hybrid](https://sketchfab.com/3d-models/2025-hyundai-tucson-l-turbo-hybrid-9f633163211e418f93aedaf6da97435d) by Ddiaz Design | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), including both adapted meshes. Noncommercial use only. |
| staria.bin, stariavan.bin, stariacamper.bin | [Hyundai Staria](https://sketchfab.com/3d-models/hyundai-staria-d499b10731194ae0b122a76e099eb2b5) by SLB | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

The N, Premium, Van and Camper illustrations use the corresponding family mesh with changes to trim, wing, windows or roof. Other vehicles are original procedural illustrations. Visual references include [Kia Taiwan](https://www.kia.com/tw/main.html), [Sorento](https://www.kia.com/tw/showroom/sorento/gallery.html), [dimensions](https://www.kia.com/tw/showroom/sorento/specification.html) and [Hyundai Taiwan](https://www.hyundai-motor.com.tw/). Manufacturer images and CAD files are not included. Indicator positions and flash timing are illustrative.

### Sorento MQ4

* `sorento.bin` retains the original preset ID. It uses a 2025 facelift exterior from the owner-provided SketchUp COLLADA export, plus interior parts from twr422 below. The black split-spoke rims with machined silver tips are procedural meshes based on the owner’s reference photos. The contributor confirmed permission for public distribution of the converted exterior with the cockpit. No separate license is granted here for the source file.
* `sorento2022.bin` uses [2022 Kia Sorento PHEV Executive Line](https://sketchfab.com/3d-models/2022-kia-sorento-phev-executive-line-340ded1d34c149a095b3281a1232494a) by [twr422](https://sketchfab.com/twr422), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The same license and credit apply to the adapted seating, dash, liners and door trim used in the facelift preview.
* Adaptations include surface selection, simplification, coordinate and normal conversion, material and lamp mapping, interior inserts and grouping for display animations. Neither source establishes OEM CAD tolerances. The 2025 display envelope follows the [Kia Taiwan specification, pp. 1–2](https://www.kia.com/content/dam/kwcms/tw/zh/pdf/specification/2026/ThenewSorento_2606.pdf). The 2022 appearance uses the same display scale. Door, hood, hatch and flap motion is illustrative.
* The original downloads stay outside the repository. To rebake both meshes and their joint ranges, run `python tools/carrot_android/sorento_mesh.py <2025-collada> <2022-2k.glb>` with NumPy 2.4.3, SciPy 1.18.1 and fast-simplification 0.2.0. The importer checks the source hashes. Rebuild the web bundle with `node build.mjs` from the web directory when updating the ranges.

Verify the imported Sorento buffers and rebuild the remaining showroom models with Python 3 via `tools/carrot_android/build_showroom.py`. Run `node build-scene-assets.mjs` from the web directory for the other cockpit silhouettes and observation icons. Meshes are for display only.
