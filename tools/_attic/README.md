# tools/_attic

Tools kept for reference but no longer part of the workflow: no run in the agent transcripts and no caller in the kit (2026-12-11 tool usage count).
Move one back with `git mv tools/_attic/<name>.py tools/` when it is needed again; fix its imports if it used `proj`.

- `face_map.py` - photo-to-wall face map with corner-view warning (superseded by `photo_plane_map.py` + `qa/plane_compare.py`)
- `vision_batch.py` - batch photo crops with hashes for a vision pass
- `lodcam.py` - single-LOD perspective render with back-face culling (use `render.py --lods`)
