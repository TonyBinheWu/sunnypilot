# Native driving display vehicle artwork

`road_vehicles.png` contains three pre-rendered views of each of the five meshes below. The renders use the project's decimated, reoriented meshes in `openpilot/selfdrive/carrot/cluster/assets/models` with new lighting, paint and transparent backgrounds. The first row is the project's original generic passenger car. It represents other traffic without assigning a make or model to a radar return.

The following four source models are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

- [2022 Kia EV6 GT-Line](https://sketchfab.com/3d-models/2022-kia-ev6-gt-line-e14126e97cd14ad3a991fd32f5ec878b) by Nazh Design.
- [Hyundai Ioniq 5 - Lowpoly](https://sketchfab.com/3d-models/hyundai-ioniq-5-lowpoly-675e78311e8440d88714bd212cb7a8fb) by andikapratamaw.
- [Kia Sportage](https://sketchfab.com/3d-models/kia-sportage-98a84407998a4bc6b4dee912b289f15b) by karaman.arman.
- [2022 Kia Carnival](https://sketchfab.com/3d-models/2022-kia-carnival-d7c438d0d2d64ce092e396fa802d7830) by tonielpro520.

`scene_models.npz` holds the vehicles of the 3D driving view: the project's own road models from `carrot/web/assets/road-models-v1.glb`. `tools/scene_models/build.py` writes it.

`own/` holds our own car, adapted from the cockpit's showroom by `tools/scene_models/build_own.py`: hidden parts are left out, the two Sorento meshes are simplified, and every car has its real length. Authors, sources and licenses are the ones of [the showroom](../../carrot/web/assets/showroom/CREDITS.md). `ev9.npz`, `tucson.npz` and `tucsonpremium.npz` are CC BY-NC-SA 4.0, noncommercial use only.
