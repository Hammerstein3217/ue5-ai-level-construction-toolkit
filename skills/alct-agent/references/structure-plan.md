# Structure planning record

Keep the record alongside the source brief or reference and the Geometry 2.0 batch files. ALCT receives standard operation batches. The planning record stays with the AI's working artifacts.

```json
{
  "version": 1,
  "inputs": ["brief.md"],
  "edit_requirements": ["Rotate the upper plate independently of the base"],
  "assumptions": ["Plate thickness is estimated from the side view"],
  "parts": [
    {
      "id": "upper_plate",
      "label": "Upper plate",
      "parent_id": "assembly",
      "evidence": "Visible seam and separately requested rotation",
      "split_reason": "The plate needs an independent pivot at the joint",
      "geometry_strategy": "Extrude its silhouette and set its pivot with a local transform",
      "geometry": [{"alias": "upper_plate_mesh", "uuid": null}],
      "operation_refs": [{"request_id": "initial-01", "op_indices": [2, 3]}]
    }
  ],
  "batches": [{"request_id": "initial-01", "file": "initial.json", "status": "previewed"}],
  "checks": [{"part_id": "upper_plate", "finding": "Joint axis aligns in the geometry preview"}]
}
```

The excerpt shows one child. In a complete record include its `assembly` parent, using `parent_id: null` for a root. Use stable IDs across revisions. Explain how the edit objective affects whether pieces are split or combined. Maintain geometric parent attachments independently of the planning hierarchy.

Use the aliases from the operation batch before build and fill in the UUID after querying the committed geometry. A single part can reference multiple aliases. Multiple parts can share an alias with the reason recorded. A purely explanatory group can have an empty `geometry` array.

Each `operation_refs` entry identifies the exact batch by request ID and zero-based indices into `ops`. The batch file contains the actual operation names and parameters. Leave the references empty for proposals that have yet to run through ALCT. Record each batch artifact and actual stage using `validated`, `previewed`, `applied`, or `failed`. Keep the corresponding validation output, preview, or receipt beside it. An applied batch can also reference its UE reload verification. Record the observed scope, shape or relationship evidence in `checks` and label any remaining assumption.
