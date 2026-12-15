---
name: alct-agent
description: Analyze a reference into an editable geometry plan, then create, compose, verify, or locally revise geometry with ALCT Geometry 2.0 for UE5. Use alct-paper-layout for playable spaces and routes.
---

# ALCT Agent

## Choose fidelity and assembly

Inspect the current layout, reference image, material evidence and intended player distance. Explain the observed style and chosen production mode before generating. If uncertain, disclose the missing evidence and choose by use. A material name alone cannot identify the scene. Existing PBR environments require `asset` even for background items. Use `scene` for layout or proxies, `asset` for focal or high-detail objects. Reuse meshes without downgrading matching assets.

For one prop see `docs/pbr-assets.md`. Use `python -m alct asset --brief "..." --layout ... --output ...glb` with the current scene when available. Only use the example tourer for a compatible coupe. Preserve the manifest, semantic IDs and local pivots. Default to one Actor and fixed geometry. Separate moving components only where needed. Report sections, unique meshes and the difference between offline verification and UE checks. Reuse approved manifests on the build machine.

## Plan from the reference

1. Inspect the description and references for scale, silhouette, thickness, openings, symmetry, joints and pivots. Record inferred dimensions and hidden details that affect geometry or later edits.
2. Derive parts from the reference and the requested edits. Use separate geometry for a distinct surface, joint, moving part, interchangeable component or independently edited unit. Keep contiguous shapes together when only the silhouette or overall dimensions need editing. A planning part can map to many meshes, several parts can share a mesh, and a parent can be a planning group.
3. Use the [structure planning record](references/structure-plan.md) to link part IDs, hierarchy, reasons, strategies, operation batches and Geometry IDs. Keep this record with the working artifacts.

### Make the assembly readable

Trace the object from its supports through its joints to its working surfaces. Derive a distinctive silhouette from use and context. Match the visible depth of openings and stepped edges. For one-piece trim or turned parts, check for `section_frame` or `revolve` in capabilities and read `docs/structural-detail.md`. Keep independent pivots for parts that may move. Preserve useful quiet surfaces at a distance.

Give each object a stable technical alias and a human-readable `outliner` with `label` and `folders` in the user's language. Use the folders to reflect the assembly. Carry the alias-to-part mapping through revision. When authoring Paper data, set `category` on the structure and `part` on components instead.

## Build and revise with Geometry 2.0

4. Locate the ALCT checkout and the intended project. From the checkout, run `python -m alct capabilities --geometry-only`. Read `docs/ai-integration.md` and `schema/geometry-2.0.json` for operations and fields. Follow shape references into `schema/blockout-1.0.json` where needed. On versions without the option, read the `geometry` entry of `alct capabilities`. Query the optional kits through `alct detail list` when the user explicitly selects that workflow.
5. Match geometry to each edit unit. Use a parameterized shape when its controls fit, combine shapes when they express separable masses or an opening, and use explicit vertices and triangles when the silhouette or topology needs direct control. Reuse matching definitions. Use parent-local transforms in centimeters and degrees. If the required operation is unavailable, choose a supported expression or record the precise missing capability and its effect.
6. Submit a batch preview with the current `expected_revision` and a unique `request_id`. Check the relevant bounds, orientation, joins, support, openings, silhouette and instance sharing. Apply to the authorized project target and record UE's independent reload result when it runs. If submission status is uncertain, retry the same payload and ID. For a stale revision, query and adjust the patch against the new head.
7. For a local edit, resolve the part through its current Geometry ID and query its shape, transform, parent and definition sharing. Use `shape.patch` with `scope: "instance"` when changing one instance. Query the current `shape_sha256` before using topology indices. Compare the preview changes with the intended scope, verify the affected relationships and update the planning record.

For flickering surfaces, inspect face direction, separation and overlap in the local frame. Give each exposed patch one rendered surface. Trim hidden material or give an intentional trim strip physical depth, keeping mating surfaces, clearances and pivots. Recheck suspected flicker in UE with a moving viewpoint.

For playable spaces, use `alct-paper-layout` for routes, level checks and handoff.
