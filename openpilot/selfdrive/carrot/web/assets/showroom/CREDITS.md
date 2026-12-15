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

The Sorento MQ4 body uses original procedural geometry in `tools/carrot_android/sorento_mesh.py` with the shared wheel and body builder. Visual references include the [SQUIR Sorento 2024 preview](https://www.turbosquid.com/3d-models/kia-sorento-2024-3d-model-2179162). Version 0.8.2 refines the window profile, wheels, grille and lights using supplied Hum3D Kia 192 reference views and an instrument-cluster photo. No third-party source mesh, reference image or texture is embedded in the Sorento asset.

Rebuild all showroom buffers with Python 3 via `tools/carrot_android/build_showroom.py`. Run `node build-scene-assets.mjs` from the web directory for the other cockpit silhouettes and observation icons. Meshes are for display only.
