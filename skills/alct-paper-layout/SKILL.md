---
name: alct-paper-layout
description: Use ALCT Paper Layout to turn a level brief, references or paper whitebox into a reviewable UE5 layout, revise a draft, or build an approved Level. Covers scale, routes, urban planning, editable layout data, and UE handoff.
---

# ALCT Paper Layout

## Connect to the workspace

- Locate the ALCT checkout and intended `.uproject`. The usual workbench URL is `http://127.0.0.1:8765/`. Verify the project and project metrics through `GET /api/start`. Keep the session key in memory. Start a stopped instance using the instructions in the checkout's `docs/paper-layout-ai-install.md`. Leave active build jobs running.
- Follow `docs/paper-design-rules.md` for generation and review. Use measured capsule, speed, step and slope values from the project. Carry the saved `task_profile` forward when revising a draft. Add optional detail kits only when the user selects them.
- Use `alct-agent` for independent object planning, operation discovery and narrowly scoped geometry edits.

## Choose construction detail

- Without UE or a project, run `python -m alct_layout --offline` from this checkout. Read `docs/structural-detail.md`. With offline data, identify the source of the player metrics and report engine checks as pending.
- Read `docs/pbr-assets.md`. Default to `detail_level:auto`. Pass the current draft, snapshot or reference when available. Assess scene style before generation. Report the evidence, selected mode and focus in the user’s language. Never infer a realistic scene from asset paths alone. Mention uncertainty and let the user correct the style.
- Choose `scene` for spatial review, `asset` for close inspection or high fidelity. An established PBR scene requires `asset` even for background props. Preserve stylized art direction. Prefer shared meshes for repeated props and set `single_actor:true` for independent props. Reserve component pivots for actual articulation. Trace approach, recognition and interaction. Express reasons for specific overhangs, recesses, shoulder clearances and support in the structure intent.
- Set human-readable `category`, `part` and `label`. Keep stable IDs. Inspect the review's `detail` hints alongside player sightlines and source evidence. For a single change, prefer `/api/refine` or an explicit local component edit. Recheck the full layout and compare IDs, attachment, openings and walking space.

## Check urban routes and entrances

- Use the city planning pass in `urban-block@1`. For an existing draft, `POST /api/city-plan` with `current` and an optional `brief`, then poll the returned job. The planning record stays attached to the matching draft. Use the upstream Open World City Planner Skill when installed and relevant to broader planning, or the rubric shipped with ALCT under `docs/references/open-world-city-planner`.
- Follow each usable route from the street or parcel edge through its actual entrance. Check separate pedestrian, vehicle and service movements against paved surfaces, physical walls, entrances, grade changes, stair landings and clearances. Use geometry measurements to resolve suspected crossings. Report unresolved movement and camera tests as pending.
- If the user requests easier UE outliner editing, use `ue_actor_groups` for static components that should move as one group, such as a main road or a local street network. Preserve source component IDs for edits and preview the resulting Actor counts.

## Revisit a level with playable spawn or exit points

When the brief includes spawn or extraction, inspect the actual active level and GameMode. Use solid geometry at player eye height to assess spawn exposure and a capsule sweep to check the first steps. Place the exit trigger within the host facility's working space. Walk there in PIE and check the interaction in the intended state. Keep stable point IDs on paper when round-tripping editor actors. The optional source example in `examples/raid_workflow` covers tagged PlayerStarts, exit triggers, and socket transforms.

## Generate, review and hand off

For enclosed room/corridor entries and bends, declare both wall-end pairs in each connection's `wall_junctions` as described in `docs/paper-design-rules.md`. The compiler fits actual wall faces. Check the returned seam and clear-width measurements and preserve explicitly open ends.

1. Record the required spaces, adjacency, flow, metrics and review scope. Identify the source of each constraint and record assumptions that affect dimensions or access.
2. Generate or revise the layout. Read deterministic checks and independent design findings, then verify the affected geometry. Inspect real openings, route support, headroom and landings. At facade, slab and paving joins, check for nearly coplanar visible faces. Trim hidden overlap while preserving the visible shape, support and openings. Use a moving UE viewpoint to verify flicker when possible.
3. Present the editable source in the Studio 3D viewport or its floor plan. Hold the right mouse button to look around in place and use WASD to fly. Use Alt + middle drag to orbit and middle drag to pan. A viewport selection identifies source components in UE world coordinates. Publish through the project's `Saved/ALCT/Desktop/alct-cli.cmd publish <layout.json>` or save through `/api/save`. With Studio open, `alct-cli.cmd status` reports the layout displayed. The API also returns a relative URL for reopening the draft.
4. Treat review scores and design findings as advisory. Use the review panel to locate the affected component or world position where available. Saving a valid draft and previewing or confirming a build can proceed with outstanding findings.
5. Build after confirmation of the specific layout and UE target. Use **指定现有 Level** for incremental edits and their supported UE overrides. Use **覆盖已有 Level** for an explicit full replacement of a previously built Paper Level. Preview the package path and backup location, and let the user click **确认覆盖** when they retain that step. Wait for save and independent reload if authorized to build. Report the package path, revision, Actor count and any pending runtime checks.
