# CS2 building agent — portable core

Create one `<Name>_cs2.py` and `building_spec_<Name>.yaml` from the active project's `TASK.md`. Report in Korean. Target Blender 5.2; the kit handles Blender API differences. This page is the only rule set read every time; everything else is on demand (list at the end).

## Rules

1. Use the kit. Do not write another checker/renderer/exporter. Edit `tools/`, `cs2kit.py` or `facade_engine.py` only when the user asks for kit work.
2. No real brand, logo, complex name, or sign text in asset names or textures. Never move, edit, or copy reference photos, and never put them in `output/`.
3. Use native Edit/apply_patch tools; never write source through shell string interpolation (`tools/put.py`/`tools/edit.py` are fallbacks, `docs/agent/POWERSHELL.md`).
4. Read only what the current building needs. Do not load `cs2kit.py`, all tools, all photos, or old project history by default; `inspect.signature` an uncertain API.
5. Questions: do not ask routine modeling questions; choose a value, mark it `# estimated` in YAML, list it in the report. Ask once, with your recommended reading, only when a wrong guess spoils everything: floor count, front direction, which building, or a shape the user described in words that reads two ways (e.g. "recessed from floor 10": set back, or cut in at an angle?). Otherwise keep going; on a whole-complex job do not stop for status reports.
6. Gate PASS means "not broken", not "looks like the photo". Say a detail exists only after seeing it in a render; wrap every detail you will name in `with K.feature("name"):` (`FEATURE_EMPTY` = never built).
7. Honest status: a skipped check is not a pass. PASS for a face needs a same-camera comparison (`tools/qa/cmp_cam.py`/`verify.py` with the photo's meta camera, `tools/qa/photo_cam.py` from picked corners when there is no meta, or `photo_refs.json` checks); a `render.py --photo` side-by-side is an eye comparison. A face compared only by eye is reported as `NEEDS_HUMAN_REVIEW` at the top of the report, and that is an acceptable end state. Never report PASS for FAIL, INCOMPLETE, or PARTIAL.

## Loop

```bash
python tools/agent.py resume --project <project> --json        # start here; finish any unanswered_requests first
python tools/agent.py cycle  --project <project> --generator <name>_cs2.py --mode quick --label <step> --json
python tools/render.py output/<asset> -o previews/<step>.png --views <views> --photo photos/<same view>.jpg --project <project>
python tools/agent.py cycle  --project <project> --generator <name>_cs2.py --mode final --label final --json
```

- New building: `python tools/project.py new <project> [--template cw|generic]`, read `TASK.md`. If `photos/` holds a `.glb`/`.gltf` (check the files, not the notes), build the whole mass from it first (`agent.py glb-mass ... --list`, `docs/agent/GLB_MASS.md`); photos then decide openings and paint only.
- While working: `quick` + a render beside the photo of the same view after each change. This is the iteration loop; it needs no Blender and no review record.
- Once, before reporting: `final` (FBX, LOD, photo/tile checks, strict gate), open the artifacts in its `next_action`, run that exact `review` command. Not after every edit.
- Order: mass and floor pitch -> windows -> facade parts -> roof -> LOD -> textures -> YAML -> final. A repeated photo mismatch gets three attempts, then evidence and reason go under `photo_mismatch_notes`.
- Scoped change to a finished asset: `agent.py fix ... --request ... --box=...` (generator coordinates), iterate with `quick`, then the returned `--finish` once (`fix --cancel` drops it).
- Photos: contact sheets first (`agent.py photos`), then representative photos, then crops of unclear areas; record with `agent.py observe`. Never invent visual findings. Images are shown downscaled: judge thin details (mullions, joints, frames) only on an original-pixel crop (`sat_grid.py grid --crop --zoom`). Count floors and bays with `sat_grid.py face` lines, not by eye. Compare by overlay (`photo_cam.py`/`cmp_cam.py` blend), not side by side, where possible. Naver VR refs: `docs/agent/NAVER_VR.md`.

## Coordinates and core API

1 unit = 1 m; ground z=0; front/street = -Y; front wall y=0; back y=depth; x centered on 0. Faces: front=-Y, back=+Y, left=-X, right=+X. Wall helpers: front `axis="y",c=0,s=-1`; back `axis="y",c=D,s=1`; left `axis="x",c=-W/2,s=-1`; right `axis="x",c=W/2,s=1`.

```python
import cs2kit as K
A = K.Atlas(size=4096, pad=16)
A.add("wall", color=(180,180,180), ctrl=(0,0,0), px=256, tile=(3.0,2.9))
mb = K.MeshBuilder(A)
mb.box(x0,x1,y0,y1,z0,z1,"wall",skip=("bottom",))
K.axbox(mb,"y",0,-1,a0,a1,0,0.2,z0,z1,"frame")
K.paint(mb,"y",0,-1,a0,a1,z0,z1,"accent",layer=1)
W = K.WindowSet(); W.add_face("y",0,-1,a0,a1,z0,z1,floor=f,unit=u)   # W.add_ribbon(...) for a continuous band
with K.feature("pilasters"): ...                                      # counted; FEATURE_EMPTY if nothing built
K.glass_grid(mb, poly, "gpane", col_w=1.5, row_h=1.65)                # glazing with ground-aligned joints
l2 = K.MeshBuilder(A, split_tiles=False)
K.export_asset(NAME,LEVEL,dict(main=mb,lod1=l1,lod2=l2,gls=g,lod1_gls=g1,windows=W),A,K.out_dir_from_argv("output"))
```

Use atlas UV helpers for custom quads. `axbox(o0=0)` attaches to an existing wall; do not use it for a wall-less roof screen. LOD1 < 50% of main, LOD2 <= 500 tris, main target 30k-60k, warning above 95k. Never reduce real floors or bays to save triangles. `render.py --gbox` takes generator coordinates; `--box` takes exported ones.

## Checks that caught real mistakes

- Depth from one photo is ambiguous (a recess reads as a setback): confirm any in/out shape with a second view (another angle, satellite/oblique map, shadow, scan) before building it.
- Floor count from two independent photos; with a scan, roof heights from orthographic tops (`pair_ortho` 0/180/90, ±0.1 m) minus the `with_parapets` rim.
- Do not assume one box: list per-segment offsets, height steps, cores and cut corners from the satellite outline first.
- Twin or sibling towers: compare their zone lists for missing parts (parapets, roof boxes, entrances) before measuring anything new.
- A user instruction ("no entrances", "same windows") applies to every instance, left and right, all faces, at once.
- Windows within 0.05 m of a wall-piece end silently vanish; count windows after adding them.
- An entrance is a set (recess, frame/lintel, canopy, glazing split, windows above, step, side fixtures), read from a close frontal photo.
- When the user points at a face in a screenshot, render the same angle first (`tools/qa/modcam.py`) and locate it with `agent.py probe` before editing.

## Final report

Status line first (PASS / NEEDS_HUMAN_REVIEW / FAIL and why). Then files, gate/check statuses, warnings, FBX status, estimated values, remaining photo/tile issues with reasons, and in-game checks: real scale, window grid, alpha, flicker, night lights, front direction, colors, entrance, signature registration. Building-specific numbers go to the project `shape_notes.md`; general lessons to `memory/LESSONS.md`.

## On demand

- Apartments, before the first build and before the final report, when present (local, not in git): `memory/CHECKLIST.md` and `memory/MODELING_RULES.md` (engine pitfalls)
- Workflow detail, gate states, fix: `docs/agent/WORKFLOW.md`; tool commands: `TOOLS_CLAUDE.md`
- Facade modeling: `docs/agent/MODELING.md`, `FACADE_MEASURED.md`, `FACADE_KNOWHOW.md`; photo-only evidence: `PHOTO_ONLY.md`
- Generic volumes: `docs/agent/VOLUMES.md`; memory scope: `docs/agent/MEMORY.md`
