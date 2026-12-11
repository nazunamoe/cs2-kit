# Portable agent workflow

Use this file when building, resuming, or fixing an asset. CLI-specific files should contain only tool preferences.

## 1. Start

Run from the kit root. Agent commands always require an explicit project; do not rely on `projects/.current`.

```bash
python tools/agent.py doctor --project <project> --json
python tools/agent.py resume --project <project> --json
```

Read `TASK.md`, the selected generator, and only references needed for that building type. Use native editing tools when available. Never interpolate source into shell strings. `tools/put.py` and `tools/edit.py` are fallbacks.

If GLB/GLTF exists, reconstruct the mass before drawing it manually. `doctor` lists scans and returns a `glb-mass --list` action for a new project. Select building meshes, generate simplified multi-height footprints into `generic_spec.json`, and inspect `previews/glb/shape.png` plus its report. See `docs/agent/GLB_MASS.md`. Source geometry and textures remain references only.

## 2. Photos without repeated image reads

```bash
python tools/agent.py photos --project <project> --page 0 --page-size 16 --json
```

Inspect one contact-sheet page. Select representative, non-duplicate images and crop only ambiguous regions with `tools/sat_grid.py`. Record observations so unchanged photos need not be read again:

```bash
python tools/agent.py observe --project <project> --photo photos/front.jpg --side front --note "36 rows; left 3 bays obscured" --json
```

Create `photo_refs.json` when images can be inspected. An existing but empty refs file is a failed configuration, not a skipped check. If image input is unavailable, do not invent observations: use supplied refs or report that visual review is unavailable.

## 3. Build loop

Iterate with `quick` plus a render beside the photo of the same view; run `final` once, before the report (not after every edit: it builds FBX, LOD and the strict gate and needs a recorded review). Add `--brief` for a minimal model-facing result.

```bash
python tools/agent.py cycle --project <project> --generator <name>_cs2.py --mode quick --label mass --brief --json
python tools/agent.py cycle --project <project> --generator <name>_cs2.py --mode visual --label windows --brief --json
python tools/agent.py cycle --project <project> --generator <name>_cs2.py --mode final --label final --brief --json
```

- `quick`: normal Python, OBJ, geometry/spec checks. The default after every change; follow it with `render.py ... --photo <same view>`.
- `visual`: OBJ, preview, and photo checks when refs exist. Optional checkpoint when `photo_refs.json` exists.
- `final`: Blender FBX/.blend, preview, shared photo/tile analysis, full LOD, and strict gate. Once per finished request.

Add `--jsonl work/gates.jsonl` to append one record per run (time, mode, label, status, checks, hashes, gate path). The history survives state resets and makes failure patterns greppable:

```bash
python tools/agent.py cycle --project <project> --generator <name>_cs2.py --mode final --label final --jsonl work/gates.jsonl --json
jq -c 'select(.status!="PASS")' <project>/work/gates.jsonl
```

Follow the JSON `next_action`. Do not parse full logs unless the summary points to them. Detailed reports are in `output/<asset>/_check/gate.json`; raw output is in `work/logs/last_cycle.log`.

Build order: mass -> windows -> facade parts -> roof -> LOD -> textures -> YAML -> final. Correct mass and floor pitch before detail.

## 4. Gate meaning and visual evidence

- `PASS`: every requested check and required review passed.
- `FAIL`: a requested check ran and failed.
- `INCOMPLETE`: a required check or visual review did not run.
- `NEEDS_HUMAN_REVIEW`: automated retries stopped or visual input is unavailable.
- `NOT_APPLICABLE`: no `photo_refs.json` exists.
- `NOT_CHECKED`: never treat this as verified.
- `PARTIAL`: some required review artifacts were not inspected. The gate sets it; it is not a `review --status` value (that takes `PASS`, `FAIL`, `NEEDS_HUMAN_REVIEW`: use `NEEDS_HUMAN_REVIEW` for a partly checked image).

After visual/final, run the exact review command returned in `next_action`. It includes `--artifact` for the current preview and required photo/tile images. Inspect those images before executing it. Example shape:

```bash
python tools/agent.py review --project <project> --status PASS --note "reviewed current images" --artifact previews/<asset>.png --artifact previews/photo_check/facade_front.png --json
```

Use `--status FAIL` when images disagree. Use `--status NEEDS_HUMAN_REVIEW` with a note when a face was compared only by eye (no same-camera photo comparison) or image input is unavailable; do not claim PASS. A NEEDS_HUMAN_REVIEW with a note and artifacts is an acceptable end state: report it first, and the Stop hook does not block it. Changing the generator or rendering a new preview resets the review. Review records artifact paths and hashes.

A final strict run requires Blender, FBX, executed photo/tile checks when refs exist, LOD, and visual review. Tile scores are advisory; execution failures and explicit photo mismatches are not.

## 5. Resume and retry limits

`work/agent_state.json` stores generator/preview hashes, last gate, next action, stable mismatch IDs/count, and review artifacts. `work/state.yaml` projects the same run into per-stage records (`quick`, `windows`, `final`, `fix`) with gate status and artifact hashes, so a later run can see which stage produced which preview/FBX. Read these instead of replaying old conversations; `work/state.yaml` is a projection, not the gate authority.

```bash
python tools/state.py --project P --json
```

A failing gate also writes `work/logs/builder_brief.md`: a deterministic grouping of the failed checks into `build`, `geometry`, `texture`, `lod`, `photo_match`, or `gate`, with the first structured errors. Use it to brief the builder; it does not replace reading the gate JSON and the listed artifacts.

Do not repeat an unchanged failing command. After three attempts with the same wall+metric mismatch, the agent returns `NEEDS_HUMAN_REVIEW` instead of another visual loop. Record evidence and reasons in `building_spec_<Name>.yaml` under `photo_mismatch_notes`.

## 6. Scoped fix

Begin before editing. Use the current asset from the last gate or pass `--asset`.

```bash
python tools/agent.py fix --project <project> --generator <name>_cs2.py --request "change only entrance railing" --box=x0,x1,y0,y1,z0,z1 --json   # generator coordinates
```

Edit only the requested scope, iterate with `quick` and renders, then run the exact returned `--finish` command once. This runs final and `compare.py diff`. A mesh change outside `--box` fails the fix. If the current build fails or produces another asset, compare is `NOT_CHECKED`; stale output is never used as a successful diff. Inspect the returned artifacts and record review before final PASS.

## 7. Final report

Report changed files, final gate/check statuses, warnings, FBX status, estimated values, remaining photo/tile issues with reasons, and in-game checks. Never report final PASS for FAIL, INCOMPLETE, PARTIAL, or NEEDS_HUMAN_REVIEW.
