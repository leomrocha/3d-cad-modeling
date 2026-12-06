---
name: cad-format-translator
description: Convert CAD files, generate a model from trusted CAD source, or translate editable CAD code. Select an available library, CLI or user-selected MCP server by its demonstrated reader and writer capabilities. Use for format changes and generator translation; native modeling in place uses the existing modeling skills.
---

# Translate CAD files and editable programs

Use the [operation selection procedure](references/modeling-operation-selection.md) for component reuse, provider capability checks and job evidence. Apply it to the requested operation. Open the local operation catalogue on first use and after a request to refresh available skills.

For an IFC export request, use the [IFC export handoff](references/conversion.md#ifc-export-handoff). Invoke the selected existing exporter and give the user its IFC file as written. Report export errors from its own diagnostics. The handoff completes every IFC export route, including MCP. Model editing and delivery checks each require their own request.

1. Tell the user that source files, derivatives, verification evidence and any new conversion scripts stay in the local job. Ask before contributing improvements.
2. Identify the source representation and requested deliverable: file conversion, generation from trusted code, or editable source translation. Record units, coordinate frame, destination and properties the user requires. For the conversion and generation routes that require hashes, record the source and dependency hashes. Inspect scripts as text before execution. Preserve originals.
3. Discover available software locally, including the user's selected MCP connection. Follow the [route and conversion procedure](references/conversion.md). Direct library and CLI commands handle the listed formats. For other capabilities, map the actual tools on that connection without restricting the product name. A format name alone does not establish fidelity.
   For a Blender file (`.blend`) in either direction, follow the [Blender unit and reference procedure](references/conversion.md#blender-native-files-blend). Ask for the intended units and physical scale or a reference-model dimension whenever scale is ambiguous.
   For [Blender mesh export to IFC4](references/conversion.md#export-a-selected-blender-mesh-to-ifc4), use the verified object and scene metadata.
   For [OpenSCAD export to IFC4](references/conversion.md#export-one-placed-openscad-object-to-ifc4), select one reviewed source object and its saved world position. Use its authored tags.
   For [CadQuery export to IFC4](references/conversion.md#export-one-cadquery-assembly-occurrence-to-ifc4), select the full assembly occurrence path and use its authored metadata and declared source unit.
   For [Fusion export to IFC4](references/conversion.md#export-a-selected-fusion-solid-to-ifc4), read the selected solid and its existing attribute from a Fusion script.
4. Run the selected route only within the authorized workspace. For [native CAD export to IFC](references/conversion.md#export-ifc-from-a-cad-application), use the application's export controls and hand back its file. For [Blender mesh export to IFC4](references/conversion.md#export-a-selected-blender-mesh-to-ifc4), [OpenSCAD export to IFC4](references/conversion.md#export-one-placed-openscad-object-to-ifc4) and [CadQuery export to IFC4](references/conversion.md#export-one-cadquery-assembly-occurrence-to-ifc4), use the existing export command and hand back its file. For [direct DXF solid export to IFC](references/conversion.md#export-an-assigned-dxf-solid-to-ifc), use the existing export command and hand back its file. For [native IFC storey classification](references/conversion.md#classify-an-ifc-model-by-storey), use the reported destination and unresolved assignments and reopen only for a separate verification. For [read-only IFC object search](references/conversion.md#find-objects-in-an-ifc-model), interpret the user's clues using data available in the model and return matching object identifiers for review or selection. For non-IFC conversions, reopen the staged derivative, compare the specified features and capture tool versions, arguments, hashes, units, information changes and results. Retain qualified routes locally with their binding and invalidate them when the bridge, documentation, schemas or settings change.
5. To review or revise a building in an open IFC model, follow [Review and revise an IFC building classification](references/conversion.md#review-and-revise-an-ifc-building-classification). [Read classification from native IFC relationships](references/conversion.md#read-ifc-classification-and-preserve-user-properties) and preserve user properties. Use the existing open IfcOpenShell model for the operations below. Keep that model instance for native undo and redo. Save separately when requested.
   1. [Rename a selected IFC object](references/conversion.md#rename-an-object-in-an-open-ifc-model).
   2. [Create provisional room zones](references/conversion.md#create-provisional-thermal-zones-from-ifc-rooms).
   3. [Group and split IFC room zones](references/conversion.md#group-and-split-ifc-room-zones).
   4. [Edit membership in an IFC object group](references/conversion.md#edit-membership-in-an-ifc-object-group).
   5. [Find features related to IFC rooms or zones](references/conversion.md#find-features-related-to-ifc-rooms-or-zones) using the existing source relationships and the returned feature GlobalIds.
   6. [Inspect construction in the open IFC model](references/conversion.md#inspect-construction-in-an-open-ifc-model) by object GlobalId. Preserve the selected material assignment, layer order, dimensions and reference frame during model edits.
6. After qualifying a reusable script or route, ask if the user wants a local contribution preview. Include only shareable code, mappings and fixtures. Show the final diff, commit, destination and branch. Push and open the PR only after separate explicit approval of that exact revision and destination.

## Source-bound delivery checks

For a controlled profile retain the feature IDs and editable parent revision alongside the exchange file. Reopen in the selected reader and measure bore center, diameter and an independent datum. For a mesh record units, tessellation and whether the diameter spans opposite vertices or faces. For assembly exchange compare definition counts, occurrence identities and full transforms against the native revision.

Read the receiving DXF header and check geometry in the same physical units. If the writer reports dangling handles, retain the failing derivative, use a qualified alternate writer on the original revision and inspect its audit, block definitions, roles and placements.
