# Discover, execute and verify a conversion

## Choose the representation

1. Inspect source headers and project metadata. For a Python project, inspect the entry point, modeling library, imports, external assets and project-defined parameters. Record the generator runtime and hashes of all dependencies that influence geometry. Executing an arbitrary script can read files or launch processes. Run only reviewed, authorized code in the owning project's environment.
2. Specify receiving units, origin, axes and required information. An assembly may require individual occurrences, names, transforms and analytic faces. A drawing projection needs a view plane, scale and layer policy. IFC needs class, spatial containment, unit, placement and property requirements. A tessellated surface carries different information from an analytic cylinder. Identify permitted losses before choosing an exporter.
3. Probe optional runtimes without installing them. The planner and source translator require only Python. Source rendering needs OpenSCAD on PATH. CadQuery operations need the caller-selected Python environment with CadQuery. Use an existing project exporter for other Python dialects. Preserve input dependencies, use an owned working directory, stage to a new artifact and keep its check receipt with the job.

## IFC export handoff

1. Use the existing exporter selected for the source model. Follow the controls for the installed release. Identify the documented scope and settings before invoking it.
2. Give the user the IFC file the exporter wrote. Report any failure using the application's or command's existing diagnostics, including its log when it provides one. The IFC export workflow ends at delivery of that file.
3. Identify capability limits from the publisher's documented behavior or a retained observation for the selected route. Distinguish a documentation gap from a known limitation. Keep separately requested model edits and verification outside the export procedure.

## Use any configured MCP server

1. Check the applicable operations in installed FreeCAD, OpenCADStudio and OpenSCAD where possible. For an application unavailable locally, use its official application documentation to implement the workflow and identify the documented capabilities and release. Bind to the connection selected by the user. First reuse the saved local capability inventory for that connection and workflow. Query the connected server only when information needed for the workflow is missing. On the first connection, tell the user before checking which tools and operations the server exposes. When discovery is needed, collect all pages of the current tools/list inventory, relevant schemas, host version and units. Use local workspace labels; keep credentials private. Record official application documentation separately from connected-server findings. Inspect publisher docs and actual tool contracts to map reader, writer, generator or direct conversion semantics. Never infer support from a brand or from suggestive tool names. The [MCP tool specification](https://modelcontextprotocol.io/specification/latest/server/tools) defines discovery.
2. Immediately after discovery, report the observed tools, supported operations and missing workflow capabilities to the user. Save the sanitized observations in the local job. Keep partial results as an incomplete discovery receipt and use complete inventories for planning. For a mapped operation in the CAD MCP Translator skill, its existing `translator.py` accepts the client’s complete snapshot JSON on standard input with `--capture-snapshot --snapshot PATH --connection ID` and the selected application, bridge and operation arguments. An existing snapshot at PATH is reused without reading a new capture. Use a new local snapshot path whenever fresh discovery is required. For the format planner, prepare and save its route inventory from the observed tool contracts before invoking a conversion. Use the [example inventory](../fixtures/inventory.json) as a schema example. Populate operations with actual representation identifiers, input argument bindings, format direction, supported properties, documented losses, explicit handoff representation, path visibility and evidence. Use a distinct intermediate identifier for each compatible handle contract. Include document/workspace scope, units, version and settings in the inventory. Set complete only after uninterrupted discovery. An ambiguous capability remains a gap until clarified or tested.
3. Pass the saved route inventory as the first positional argument to the [planner](../scripts/routes.py), followed by the connection, source and target representations. This command uses the bundled example inventory:

```sh
python3 "$SKILL_ROOT/scripts/routes.py" "$SKILL_ROOT/fixtures/inventory.json" --connection workshop-fixture --source step-solid --target stl-mesh --require mm
```

4. Compare all candidate routes and expected losses. For direct conversion, bind source and output to exact schema fields. For import/export, use an owned scratch document, take the actual handle from import, pass it to the selected writer, and read the result reported by each tool. For IFC export, apply the [IFC export handoff](#ifc-export-handoff). For other conversions, require an accessible output and independent readback. For generator tools, record text/asset delivery, runtime and parameters. Any cloud upload requires explicit permission. After an uncertain write inspect actual state before taking another action; preserve user documents during cleanup.
5. Store the inventory, plan binding, chosen steps and resolved arguments in the caller's job. Retain the exporter-reported result for IFC export. For other conversions, also retain artifact hashes and the verification receipt. Repeat the planner with --previous and the stored binding before reuse. A matching binding permits reusing the candidate mapping. Only the matching directional fixture results establish verified behavior.

## Bundled conversions

Use the [conversion command](../scripts/convert.py) in a runtime with the required optional dependency. Each command requires a new output filename. For `scad-ifc`, `python-ifc` and `fusion-ifc`, follow the [IFC export handoff](#ifc-export-handoff). These commands report the object GlobalId and the temporary log path.

For the non-IFC commands below, the JSON result contains primary input and output hashes. Redirect the result to a new receipt path. Pass `--dependency PATH` for each reviewed include, sibling module or data file to pin its bytes before and after conversion. Supplement that receipt with the project dependency map, host settings and feature checks specific to the job.

```sh
python3 "$SKILL_ROOT/scripts/convert.py" scad-stl "$SKILL_ROOT/fixtures/plate.scad" plate.stl --trusted-source
python3 "$SKILL_ROOT/scripts/convert.py" scad-python "$SKILL_ROOT/fixtures/plate.scad" editable.py
python3 "$SKILL_ROOT/scripts/convert.py" python-step editable.py plate.step --trusted-source
python3 "$SKILL_ROOT/scripts/convert.py" step-stl plate.step exchange.stl
```

1. **SCAD → STL.** The OpenSCAD CLI renders the saved source, including its normal local dependencies. Use a millimetre source convention. The reader checks finite triangles, reciprocal closed edges, positive volume and extents. Supply a separate feature check for the part. [OpenSCAD CLI](https://files.openscad.org/documentation/manual/Using_OpenSCAD_in_a_command_line_environment.html).
2. **SCAD → editable CadQuery Python.** The [source translator](../scripts/scad_source.py) supports top-level scalar assignments and references, signed numeric literals, origin-based cubes, fixed-facet cylinders with named h/d, translation, difference and linear extrusion of an origin-based square. Use positive dimensions and a single resulting shape. Modules, loops, arbitrary expressions and unsupported statements produce a source-line diagnostic. The default emits a polygonal cylinder at the explicit facet count. Opt in to --analytic-cylinders to replace that polygon by a circular surface with the same nominal diameter. Record this geometry change. Change a named parameter in both programs and compare independently reopened results.
3. **Trusted Python → STEP.** The example generator exposes a CadQuery Shape, Workplane or Assembly named model. Run it with its required modules and inputs available to the selected interpreter. The helper writes a shape and compares solid count, cylinder radii, bounds and volume after STEP import. For an Assembly, the helper uses the assembly writer and compares the reopened tree, labels, local transforms and geometry at each path. Colors, materials and constraints require separate checks. [CadQuery exchange](https://cadquery.readthedocs.io/en/latest/importexport.html).
4. **STEP solid → STL.** CadQuery imports and triangulates the input. Read back ASCII STL as closed triangles and compare signed volume to the input using a 1% screening threshold. STL units follow the documented millimetre convention. Assemblies with touching surfaces and non-closed outputs need a different qualified route. Functional tolerances must come from the job.
5. **IFC and other formats.** Use capability discovery and the [IFC export handoff](#ifc-export-handoff) for an export request. IFC model authoring requires semantic inputs even when an existing solid supplies shape. Inspect project, classification, placement and geometry in the authored model when requested. [IfcOpenShell geometry creation](https://docs.ifcopenshell.org/ifcopenshell-python/geometry_creation.html).

## Export one placed OpenSCAD object to IFC4

1. Select one reviewed `.scad` source that defines the named object in its local frame. Use a host Python with IfcOpenShell and NumPy and the local OpenSCAD executable.
2. Select the object's exact saved ID in a `spatial_positions.py` output record. Its declared unit applies to both the source coordinates and the placement translation. Supply the object's authored name and three tags from the job record or model author. The exporter places the rendered mesh using the saved world matrix, retains the position ID as the IFC occurrence identifier and writes the tags as editable IFC properties.
3. Use a new destination. The result is one generic IFC building element with the rendered mesh and supplied metadata. This route carries geometry and placement for one object. The existing command omits catalogue materials, room boundaries and native storey or zone relationships.

```sh
python3 "$SKILL_ROOT/scripts/convert.py" scad-ifc part.scad part.ifc \
  --positions positions.json --position P0001 --object "Panel A" \
  --type-tag "Panel" --level-tag "Ground floor" --thermal-zone-tag "West zone" \
  --trusted-source
```

Give the user the resulting IFC and report errors from the command's temporary export log. The retained fixture used OpenSCAD 2021.01 to render the selected object.

## Export one CadQuery assembly occurrence to IFC4

1. Use a reviewed CadQuery `.py` source and its local dependencies with a Python environment that provides CadQuery, IfcOpenShell and NumPy. The source exposes a CadQuery `Assembly` as `model`. Select one shape-bearing occurrence using its full name path, including the root. The exporter composes the occurrence's native `Location` with its parent locations. [CadQuery Assembly class](https://cadquery.readthedocs.io/en/latest/classreference.html#cadquery.Assembly)
2. Read the selected occurrence's existing `Assembly.metadata` values for `type`, `level` and `thermal-zone` as text. Supply the model's declared unit with `--unit` (`mm`, `cm`, `m`, `in` or `ft`). The IFC uses metres. The occurrence name and path become the IFC name and occurrence identifier, and the three values remain editable IFC object tags.
3. Give the native tessellator a positive `--tessellation-tolerance`. It is a dimensionless relative deflection factor applied to an edge measured in the declared source unit. CadQuery's angular deflection defaults to 0.1 rad and can be set with `--angular-tolerance`. The result is a mesh approximation of the selected object. CadQuery can reuse existing triangulation. [CadQuery Shape.tessellate](https://cadquery.readthedocs.io/en/latest/classreference.html#cadquery.Shape.tessellate) · [CadQuery tessellation implementation](https://cadquery.readthedocs.io/en/latest/_modules/cadquery/occ_impl/shapes.html#Shape.mesh)

```sh
python3 "$SKILL_ROOT/scripts/convert.py" python-ifc building.py panel.ifc \
  --object "Building/Upper/Panel A" --unit mm \
  --tessellation-tolerance 0.01 --trusted-source
```

Use a new destination. Give the user the resulting IFC and report errors from the command's temporary export log. This route writes one selected occurrence as a generic IFC building element. The existing command omits catalogue materials, other assembly members, room boundaries and native storey or zone relationships. The retained fixture exercised the command with a CadQuery API double.

## Export IFC from a CAD application

Use the native IFC exporter in the selected application and follow the [IFC export handoff](#ifc-export-handoff). The native application instructions below come from publisher documentation for the named releases. The bundled commands indicate observed behavior or behavior established by their implementation.

### Archicad 28

1. Choose `File > Save as`, set an IFC file type and select an export translator. Set `Elements to Export` to the required selection, visible elements or the full project. Review the translator's Model Filter for further limits by element type, story, layer, owner, domain or structural function. Publisher exports visible elements from its views. `File > Interoperability > IFC > Merge to IFC Model` adds content to an existing unopened IFC. [Graphisoft, Export IFC Model from Archicad](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-4.htm) · [Graphisoft, Filter Model at Export](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-45.htm)
2. Select IFC2x3 or IFC4 for the receiving application. In the export translator, review the type, geometry, property, data and unit conversion presets. Use `Info` to read conflicts with the selected schema or Model View Definition before saving. [Graphisoft, Translators for Export](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-33.htm)
3. Use Data Conversion to include Building Material properties or classifications where required. Graphisoft documents that IFC2x3 associates this data with the element and IFC4 associates it with the IFC material. A composite can use `IfcMaterialLayerSet` with extruded geometry or `IfcMaterialList` with boundary representation geometry. For IFC2x3, review the Geometry Conversion option for splitting elements to preserve materials. [Graphisoft, Data Conversion for IFC Export](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-42.htm) · [Graphisoft, IFC Data Types](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-48.htm) · [Graphisoft, Geometry Conversion for IFC Export](https://help.graphisoft.com/AC/28/INT/_AC28_Help/121_IFC/121_IFC-37.htm)

The retained route evidence does not establish exact transfer of the reviewed catalogue revision for the selected translator.

### Revit 2025

1. Choose `File > Export > IFC`. Set the output path and `Current selected setup`, then choose `Export`. Autodesk's optional Revit IFC app uses this interface and replaces the built-in exporter when installed. Read the schema and view definition in the selected setup. The 2025 exporter help lists IFC2x2, IFC2x3 and IFC4 setups, including IFC4 Reference View and Design Transfer View. [Autodesk, Export a Project to IFC](https://help.autodesk.com/cloudhelp/2025/ENU/Revit-DocumentPresent/files/GUID-14037C31-EBAD-41A8-9099-E6DD65BB626E.htm) · [Autodesk, Revit IFC 2025 exporter help](https://up1.autodesk.com/2025/RVT/ADSKIFCExporterHelp_25_2.htm)
2. Set phase and export scope. Use the current view option when the deliverable calls for visible elements only. Review linked files, parts, coordinate base and whether walls and columns are split by level. Choose common, Revit or user-defined property sets and parameter mapping as required by the receiving workflow. [Autodesk, Revit IFC 2025 exporter help, Options](https://up1.autodesk.com/2025/RVT/ADSKIFCExporterHelp_25_2.htm)
3. If export fails, report the application's diagnostic from the export log in the target folder beside the IFC. [Autodesk, Export a Project to IFC](https://help.autodesk.com/cloudhelp/2025/ENU/Revit-DocumentPresent/files/GUID-14037C31-EBAD-41A8-9099-E6DD65BB626E.htm)

The selected setup controls scope and boundary level. The retained route evidence does not establish transfer of the exact catalogue revision or room-zone relationships for every setup.

### AutoCAD Architecture 2027 and AutoCAD MEP 2025 toolsets

1. In AutoCAD Architecture 2027, open a drawing from the Constructs, Views or Sheets tab in Project Navigator. If an object to be exported has a changed classification, the drawing must be saved before export. Save the drawing only when authorized. Choose `Export > IFC` or run `IFCEXPORT`. Set the destination, select the drawing files, assign IFC structure labels, and review `Options` and `Resource and Assignment` before exporting. [Autodesk, To Export a Drawing From an AutoCAD Architecture 2027 Toolset Project](https://help.autodesk.com/cloudhelp/2027/ENU/AutoCAD-Architecture/files/GUID-4B021E54-BA99-4B4D-8337-0503AD316204.htm)
2. Autodesk documents `IFCEXPORT` in the AutoCAD MEP 2025 toolset. Use the export settings available in that toolset. [Autodesk, IFC Workflow Enhancements for AutoCAD Architecture and MEP 2025](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-MEP-WhatsNew/files/GUID-2921E23A-D249-4857-9891-41E0233B5FCF.htm)
3. Verify the installed toolset and selected schema. Autodesk documents IFC2x3 import and export certification and IFC4_ADD1 import and export support for AutoCAD Architecture 2027. Check the receiving application's view definition requirements before choosing IFC4_ADD1. Autodesk lists Reference View and Design Transfer View as examples of unsupported IFC4_ADD1 model view definitions for its Architecture and MEP toolsets. [Autodesk, About Importing and Exporting IFC Files](https://help.autodesk.com/cloudhelp/2027/ENU/AutoCAD-Architecture/files/GUID-39E247EA-AF9E-4BF4-8821-040A405F3778.htm)

The retained documentation establishes the toolset commands and schema options. Material and room-zone mappings depend on the actual toolset and preset. For base AutoCAD, the existing [assigned DXF solid route](#export-an-assigned-dxf-solid-to-ifc) applies to eligible DXF input.

### SketchUp 2026

1. Choose `File > Export > 3D Model`. Set the file type to `IFC File (*.ifc)` and open `Options`. Choose IFC2x3 or IFC4 and set the spatial hierarchy, hidden geometry, selection scope and `Tessellation` or `Body` geometry. Choose `Export`. [SketchUp Help, Exporting an IFC File](https://help.sketchup.com/en/importing-and-exporting-ifc-files)
2. Verify that the source uses the required IFC classifications. SketchUp documents that most IFC class attributes are exported and that some entities may be omitted. On SketchUp 2025 and earlier, IFC2x3 export is Windows-only and IFC4 is the macOS export option. [SketchUp Help, Importing and Exporting IFC Files](https://help.sketchup.com/en/importing-and-exporting-ifc-files)

The retained documentation describes scope and classifications. It does not establish the exact catalogue revision, room relationships or construction layers in the output for a selected model.

### FreeCAD BIM and Arch

1. Select the objects to export. The BIM and Arch IFC export includes descendants of the selected objects. Choose `File > Export` and select `Industry Foundation Classes`. [FreeCAD, BIM modeling manual](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Manual_BIM_modeling.md)
2. Check the installed IfcOpenShell build and IFC export preference. FreeCAD documents IFC2x3 or IFC4 depending on the build. Its Arch IFC page says IfcOpenShell 0.6 or later uses the IFC version in Arch preferences. The FreeCAD 1.0 preferences documentation places NativeIFC options under BIM preferences. [FreeCAD, Arch IFC](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Arch_IFC.md) · [FreeCAD, Import and Export Preferences](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Import_Export_Preferences.md)
3. Review the objects' `IFC Type` and IFC properties before export. FreeCAD documents export of IFC properties and the use of `IfcBuildingElementProxy` for non-Arch objects. [FreeCAD, Arch IFC](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Arch_IFC.md)

The retained local launch did not reach a source document. The instructions above come from FreeCAD's documentation and installed exporter registration. Persistence of a specific authored material or reference in that local build remains unobserved.

### Autodesk Fusion

Autodesk documents its available `File > Export` formats and subscription-dependent availability. The export lists exclude IFC. [Autodesk, Supported file formats](https://help.autodesk.com/cloudhelp/ENU/Fusion-Designs/files/TPD-SUPPORTED-FILE-FORMATS.htm) · [Autodesk, Export designs](https://help.autodesk.com/view/fusion360/ENU/?contextId=TPD-DESIGN-EXPORT)

For transformation data on a Fusion entity, `entity.attributes.add(groupName, name, value)` stores `value` as a string. Pass JSON as serialized text. Keep the existing attribute's exact group and name from the selected model. If needed, inspect the attribute through a configured connection that exposes it. [Autodesk, Fusion Attributes API User Manual](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/Attributes_UM.htm)

### Export a selected Fusion solid to IFC4

1. Select one solid body in the open Fusion Design. Select a root body or a body in a direct occurrence of the root component. The [Fusion solid exchange helper](../scripts/fusion_exchange.py) reads the native body's triangle mesh in component coordinates. For a direct occurrence it applies `transform2` relative to the root. Fusion Design geometry and placement lengths use centimetres. The IFC writes metres. [Autodesk, components and proxies](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/ComponentsProxies_UM.htm) · [Autodesk, occurrence transform2](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Occurrence_transform2.htm) · [Autodesk, Fusion units](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/Units_UM.htm)
2. Use the existing attribute group and name on the native body. For an attribute on the direct occurrence, pass `attribute_on_occurrence=True`. When the model has no attribute group and name for this data, pass `None` for both. [Autodesk, attributes](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/Attributes_UM.htm)
   1. The chosen attribute's JSON object supplies any authored `type`, `level` and `thermal-zone` text values. Export geometry when the attribute is missing or empty. When at least one of the three tags has a value, the other tag fields are editable and their values stay unset.
   2. When the attribute contains a reviewed `CADTOOLS_MATERIAL_V1` catalogue reference in the existing assignment format, pass the local catalogue directory. The material export uses the reference independently of the object tags. [Catalogue assignment](#assign-a-catalogue-material-to-an-open-ifc-object)
3. Use a new IFC destination. Call `export_selected_body` from the `run(context)` function in a local Python script run through **Scripts and Add-Ins**. Make the installed skill's `scripts` directory available to that script. When the Fusion interpreter can load the local IFC writer dependencies, omit `python`. Otherwise pass the path to the existing Python interpreter that can load them. The capture then reaches that interpreter through standard input. [Autodesk, creating a script](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/WritingDebugging_UM.htm)
4. The IFC contains one mesh object with the Fusion body name and editable object tags. IFC `Tag` retains the native body token and, when there is a direct occurrence, its browser path and token. Resolve saved tokens with `Design.findEntityByToken` in the source design. Autodesk documents that token strings and readable occurrence names may change. The export returns the new IFC object ID and temporary export log. [Autodesk, token lookup](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Design_findEntityByToken.htm) · [Autodesk, occurrence token](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Occurrence_entityToken.htm) · [Autodesk, occurrence path](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Occurrence_fullPathName.htm)

Example call from a local Fusion script. Set the skill path, existing attribute identifiers, IFC output path and IFC writer interpreter for the current job before running.

```python
import sys

import adsk.core
import adsk.fusion

sys.path.insert(0, "<installed cad-format-translator scripts directory>")
from fusion_exchange import export_selected_body


def run(context):
    app = adsk.core.Application.get()
    design = adsk.fusion.Design.cast(app.activeProduct)
    selections = app.userInterface.activeSelections
    if design is None or selections.count != 1:
        app.log("Open a Fusion Design and select one solid body.")
        return
    body = adsk.fusion.BRepBody.cast(selections.item(0).entity)
    try:
        app.log(export_selected_body(
            design, body, "<existing attribute group>", "<existing attribute name>",
            "<new .ifc path>", python="<existing IFC writer Python executable>",
        ))
    except ValueError as error:
        app.log(str(error))
```

The route writes one proxy mesh and can use a reviewed material assignment supplied in its source metadata. The retained code and API-double evidence establishes this route's call and file handling. An actual Fusion session was not part of that evidence.

### Blender with Bonsai

1. Use the Bonsai IFC project commands when the model is an IFC project in an existing Bonsai installation. Bonsai 0.9.0post1 documents `File > New IFC Project > New Project Wizard` with IFC2X3, IFC4 and IFC4X3 schema choices. Use `File > Save IFC Project` to write the IFC. Blender's `File > Save` writes the `.blend` scene. [Bonsai, Starting a New IFC Project](https://docs.bonsaibim.org/studio/guides/authoring/starting_new_project.html) · [Blender, Importing and Exporting Files](https://docs.blender.org/manual/en/latest/files/import_export/index.html)
2. Review the IFC material assigned to the selected object. The Bonsai material guide describes single materials, material layer sets with individual thicknesses and IFC4 material properties. Keep render textures in the `.blend` scene. [Bonsai, Material Assignment](https://docs.bonsaibim.org/guides/authoring/advanced_modeling/material_assignment.html)

The retained Bonsai documentation establishes the save action and material controls. Exact catalogue provenance and construction usage depend on the authored IFC project.

### Existing IFC model

Use the selected IFC application's existing save operation for an authored IFC project. Its model edition and existing records govern the result. For a separately requested modelling operation, use [the open IFC model procedure](#review-and-revise-an-ifc-building-classification).

### OpenCADStudio

Use the existing CAD assignment and save procedures for the selected DWG or DXF object. The retained OpenCADStudio 2026.42 source-model check observed the same catalogue reference after save, reopen and a layer move. For eligible assigned modelspace DXF solid input, follow [the existing DXF export route](#export-an-assigned-dxf-solid-to-ifc). The native DWG save and the DXF-to-IFC command are separate operations. Treat the connected tool inventory as capability evidence for the selected connection and operation.

## Export an assigned DXF solid to IFC

1. Use the CAD application's direct IFC exporter when available. For a DXF file with a reviewed catalogue assignment on a modelspace `3DSOLID`, the [standalone export command](../scripts/ifc_dxf.py) reads the selected solid and writes a new IFC file directly. Choose a local Python with ezdxf and IfcOpenShell. Provide the installed `cad-ocs-engineering` and `material-catalogue` scripts directories through `PYTHONPATH`.
2. Select the object's handle, local catalogue directory and required IFC schema. Use the drawing's units. If the DXF has no usable length unit, supply the known `--metres-per-unit` value. The command carries world coordinates and the original handle into an IFC proxy because the DXF solid has no IFC class or spatial containment. The DXF display layer supplies no construction layer sequence.
3. Use a new output path. The reader exports SAT or SAB ACIS solids with straight-edged planar faces and one closed shell per component. It preserves the enclosing boundary and any inner boundaries of each face. A closed ACIS700 SAB solid with matching planar caps and straight or complete cylindrical lateral faces can export as a native IFC extrusion. Its section uses polygon or full circular bounds, including through-openings. The reader uses the native straight and circular trims, verifies the cap and lateral relationships, and retains the rigid source frame. If the reader cannot recover every face, the export stops with an error and displays the path to its temporary log. The command leaves the source unchanged.
4. The IFC associates the exact reviewed catalogue record with the object. Supported reviewed scalar conductivity, specific heat capacity and density use typed IFC properties. The catalogue metadata carries the original values, units and sources. Where reviewed values differ, the export keeps their evidence without choosing one value.

Example with IFC4X3_ADD2 as the selected schema:

```sh
PYTHONPATH="$CAD_SKILL_ROOT/scripts:$CATALOGUE_SKILL_ROOT/scripts" \
  python3 "$SKILL_ROOT/scripts/ifc_dxf.py" assigned.dxf solid.ifc \
  --handle 32 --catalogue-directory "$CATALOGUE_DIRECTORY" --schema IFC4X3_ADD2
```

5. Give the user the resulting IFC and report errors from the command's temporary export log.

## Review and revise an IFC building classification

1. Keep the same open IFC4 or IFC4X3 IfcOpenShell model with native history enabled. For review, read the current names, class, owning storey, display layers, user properties and zone memberships. For confirmed object creation or insertion, [name or classify the selected occurrence](#name-or-classify-a-selected-object-in-an-open-ifc-model) and [assign the confirmed storey](#assign-an-ifc-object-to-a-storey). For a requested building-wide update, run [storey classification](#classify-an-ifc-model-by-storey). It fills missing names and assigns presentation layers by storey. Report names, classes, storeys, resulting layer IDs and unresolved assignments by GlobalId.
2. On confirmed room creation or a request for default zones, [assign provisional thermal zones](#create-provisional-thermal-zones-from-ifc-rooms). Each eligible unassigned room gets its own zone. Existing thermal memberships, including a prior grouping or split, are retained. For review, use `room_zone_memberships(model, room_ids)` to identify zones. Follow the [room membership readback](../../cad-model-navigation/references/thermal-zones.md#ifc-room-and-zone-selection) and [regrouping relationship lookup](#group-and-split-ifc-room-zones) to read the exact membership relationship GlobalId from the room inverse references or its `HasAssignments` for direct legacy thermal group membership. Report each room, zone and membership relationship GlobalId. Use [the related-feature lookup](#find-features-related-to-ifc-rooms-or-zones) to report feature and feature relationship GlobalIds separately. For shared walls, [read each side separately](#read-thermal-assignments-on-each-side-of-an-ifc-wall).
3. [Search the current model](#find-objects-in-an-ifc-model), show matching names, classes and GlobalIds, and refine within the earlier IDs. Select the confirmed GlobalIds in [one selected-edit session](#edit-the-selected-ifc-objects-and-restore-selection). To display a selection in a graphical host, resolve each GlobalId to a selectable host object and read its identity back. Report zones or other IDs that have no selectable host object.
4. Apply the requested change on the confirmed targets.
   1. [Rename an object or zone](#rename-an-object-in-an-open-ifc-model), or [set the confirmed native class](#name-or-classify-a-selected-object-in-an-open-ifc-model). Keep a nonblank authored name through repeat classification.
   2. [Change the owning storey](#assign-an-ifc-object-to-a-storey) for a spatial move, or [move between authored presentation layers](#move-an-ifc-object-between-presentation-layers) for a display change.
   3. [Edit group membership](#edit-membership-in-an-ifc-object-group) using the group's GlobalId and the exact membership relationship GlobalId.
   4. [Read native classification and edit user properties](#read-ifc-classification-and-preserve-user-properties). Follow the [direct thermal assignment and readback procedure](../../cad-model-navigation/references/thermal-zones.md#ifc-room-and-zone-selection) to check existing references, choose one eligible existing thermal spatial zone, set the requested direct element assignment and verify the resulting reference and room-side relationships.
   5. [Group or split rooms](#group-and-split-ifc-room-zones) using the selected room and membership relationship GlobalIds. Use a destination zone ID for an existing zone or supply a name for a new one.
5. Read back the selection, changed fields and relationships. Check a sibling and the selected objects' material references where applicable. When classification is requested again, compare the authored names, storeys, display layers, user tags, group and zone memberships and reported conflicts by exact ID. Read the zone features and wall sides again after a room edit.
6. [Use history in the same model](#edit-the-selected-ifc-objects-and-restore-selection). To redirect a pending edit, select the new targets. To reverse an applied edit, inspect the next undo step, undo that transaction as requested, then select and edit the revised targets. Save the authored IFC when requested. For a separate export request, follow the [IFC export handoff](#ifc-export-handoff).

## Assign an IFC object to a storey

1. In the open IFC4 or IFC4X3 authoring model, identify the occurrence and the confirmed `IfcBuildingStorey` by GlobalId. Two storeys can have the same name. Identify any `IfcSpace` by its actual class and `PredefinedType`, its `ObjectType` when supplied, and its occupancy data when available. An interior room, a `GFA` space recording gross floor area and an `EXTERNAL` space can share a name.
2. During creation or a requested assignment, call `assign_model_storey(model, object_global_id, storey_global_id)`. Products use primary spatial containment. An `IfcSpace` uses spatial aggregation. An existing room or host relationship that already identifies the confirmed storey stays in place. Explicit references to additional storeys, such as for spanning objects, remain separate.
3. Tell the user the reported `storey_name`, `storey_global_id`, `floor_layer_id` and any `unresolved` items. The floor display layer uses the storey identity and applies to occurrence-owned representation wrappers. An explicitly assigned presentation layer is a separate display property. A shared representation or independent floor display assignment is preserved and reported. Moving a room to another storey can also move the existing generated floor layer of its dependent objects while keeping their room containment.
4. Reparenting retains the occurrence's world placement. Save, undo or redo the edit with the same model editor. To move an object between authored display layers, use [the presentation-layer edit](#move-an-ifc-object-between-presentation-layers).

```python
from ifc_architecture import assign_model_storey

result = assign_model_storey(model, selected_global_id, confirmed_storey_global_id)
```

## Classify an IFC model by storey

1. Use the [IFC classification command](../scripts/ifc_architecture.py) with a local Python that imports IfcOpenShell. Pass the authored IFC and a new output path for the requested modelling edit. The command gives each unnamed IFC product a readable name based on its class and identity. It preserves authored names and user property sets. Use the existing exporter for an IFC export request and hand back the file it writes.
2. The command follows existing containment and decomposition to the owning storey. For openings and their fillings, it also follows the native host relationships `IfcRelVoidsElement` and `IfcRelFillsElement`. Conflicting storeys are reported. References to other storeys remain separate. The command adds or reuses a native presentation layer identified by the storey and assigns its occurrence-owned representation wrappers. Existing geometry, placements, identifiers, materials and unrelated layers are preserved.
3. Read the reported unresolved identifiers for objects with no owning storey, multiple owning storeys, shared representations or conflicting storey layers. An IFC presentation layer needs at least one representation or representation item, so a storey with no assignable geometry is reported without an empty layer.
4. To classify an open model, import `classify` from `ifc_architecture` and call `classify(model)`. With IfcOpenShell history enabled, a changed classification records one undo step. If a transaction is already open, classification joins it and the caller controls when it ends.
5. Use `model.undo()` and `model.redo()` on the same model instance after ending the transaction. A classification that makes no edit preserves the current redo step. Save the IFC separately when requested.

Example:

```sh
python3 "$SKILL_ROOT/scripts/ifc_architecture.py" building.ifc classified.ifc
```

## Name or classify a selected object in an open IFC model

1. Use the same open IFC4 or IFC4X3 authoring model when creating or inserting an occurrence, or when the user requests classification. Select it by GlobalId. If several objects are named `Panel`, refine the search with the source storey, native type or authored properties and confirm the exact GlobalId.
2. Keep the existing name or supply the authorised `name`. For an unnamed product the helper fills a readable name from its native class and GlobalId. Supply `ifc_class` only when the intended concrete IFC element class is confirmed by the source or author. The operation retains populated attributes, object IDs and inverse relationships. A class that cannot retain those attributes or its assigned type is rejected before the edit.
3. Report the resulting `global_id`, `name`, `ifc_class` and `unresolved` fields to the user. The storey and thermal zone fields describe existing native relationships. Keep assigned types, classifications, quantities, styles, planned or installed finishes, manufacturer data and user properties on their existing owners.
4. Use the same model for `undo()` and `redo()`, and reacquire the occurrence by its GlobalId after class replacement and history operations. When redirecting an edit, confirm the new GlobalId first. Save the authored model when requested.

Example for an occurrence confirmed to be a wall:

```python
from ifc_architecture import classify_model_object

result = classify_model_object(model, selected_global_id, ifc_class="IfcWall")
print(result["name"], result["ifc_class"], result["unresolved"])
```

## Find objects in an IFC model

1. Use the existing [IFC architecture command](../scripts/ifc_architecture.py) in `search` mode with a local Python that imports IfcOpenShell and its selector. Supply the IFC path and at least one search clue:
   - `--query` accepts a native IfcOpenShell selector. Use existing data such as class, name, GlobalId, type, material, group, classification or property values.
   - `--storey` matches the exact name or GlobalId of the unique owning storey reached through containment, decomposition or native opening and filling host relationships. Use the GlobalId to distinguish storeys with the same name.
   - `--layer` matches the exact name or identifier of a native presentation layer.
   - `--representation-type` matches the stored `RepresentationType` on at least one of the product's own shape representations, such as `SweptSolid`. For a mapped representation it matches the occurrence's stored type.
   - Repeat `--within GLOBAL_ID` for the earlier result IDs to keep in scope. Use IDs from the same model revision. An unknown ID reports an error.
2. Combine these options to narrow the matches. Each result gives the IFC GlobalId, native class and authored name. The command reads the source IFC and writes no file.
3. Use clues present in the model. The command does not infer a shape or colour from rendered geometry. Native names, groups, classifications and property data keep their existing meanings.
4. To find a room zone by name, use a selector such as `IfcZone, Name="Room A"`. To find it by GlobalId, pass the GlobalId as the selector. Pass that result to the [related-feature command](#find-features-related-to-ifc-rooms-or-zones) or the [rename operation](#rename-an-object-in-an-open-ifc-model).
5. To find an object group, use the selector in [Edit membership in an IFC object group](#edit-membership-in-an-ifc-object-group). Search for groups and room zones with `--query` or their exact IDs with `--within`. Storey, layer and representation type clues restrict results to products.
6. To refine a search by assigned IFC type, use `get_type` from `ifcopenshell.util.element` on a matching occurrence in the open model. Read the assigned type's `Name` and `GlobalId` when a type is present. The occurrence class describes the object, for example `IfcWall`. The assigned type is a separate IFC record that can be shared by multiple occurrences.
7. Use `type="..."` in `--query` or `search(model, query=...)` to compare the supplied value with both the assigned type's name and GlobalId. Combine the query with the existing storey and layer filters. When the request specifies one exact type, keep only the candidates whose assigned type is the selected type in the same model.
8. Use `search(model, within=[obj.GlobalId for obj in previous], ...)` to refine an earlier result in Python. An empty list keeps the search empty. Use `search(model, within=chosen_ids)` alone to resolve the chosen occurrences in the open IFC model. For editor selection, use the configured host's native selection and readback with the verified IFC-to-host identity mapping described in [host selection](../../cad-model-navigation/references/thermal-zones.md#select-blender-objects-and-read-back-the-selection).

Example in the active Python session:

```python
from ifc_architecture import search
from ifcopenshell.util.element import get_type

occurrence = model.by_guid(selected_global_id)
assigned_type = get_type(occurrence)
if assigned_type is not None:
    print(assigned_type.Name, assigned_type.GlobalId)
    candidates = search(model, query=f'type="{assigned_type.GlobalId}"',
                        storey=storey_global_id, layer=layer_name)
    matches = [candidate for candidate in candidates if get_type(candidate) == assigned_type]
```

Example on the command line:

```sh
python3 "$SKILL_ROOT/scripts/ifc_architecture.py" search building.ifc --query 'IfcWall, Name*="Panel"' --storey "Level 2"
```

## Read IFC classification and preserve user properties

1. In the active model, pass the selected product or room's GlobalId to `read_object_classification(model, object_global_id)`. The result contains:
   1. `ifc_class`: the occurrence class, such as `IfcWall`.
   2. `storey_global_id`: the unique owning storey reached through native relationships.
   3. `thermal_zone_global_id`: for an element with a direct thermal zone reference, the unique explicitly assigned zone. Otherwise this reports the unique thermal zone reached through the model's native zone and room relationships.
   4. `unresolved`: reasons for missing or ambiguous assignments. The corresponding GlobalId is null.
2. Use a native class selector with the exact storey name or GlobalId. Query the actual room or zone from [room zone memberships](#create-provisional-thermal-zones-from-ifc-rooms). Follow its [feature relationships](#find-features-related-to-ifc-rooms-or-zones) for products on a physical room boundary.
3. Keep authored properties, including user entries alongside historical classification fields. Use the model editor's ordinary property controls or the [editable IFC occurrence tags procedure](../../cad-model-navigation/references/object-tags.md#ifc4-and-ifc4x3). Confirm the selected occurrence, exact property set and field. If the set is shared, use an occurrence-specific edit to protect other objects. Save or undo through the same model. Classification reads the native relationships for class, storey and thermal zone.

```python
from ifc_architecture import read_object_classification, search

matches = search(model, query="IfcWall", storey=storey_global_id)
print(read_object_classification(model, selected_global_id))
```

## Edit the selected IFC objects and restore selection

1. In the Python console or agent session holding the open IFC4 or IFC4X3 authoring model, create one `SelectedEditSession(model)`. Its selection contains the ordered GlobalIds of objects in that model. Keep the session with the model when passing control between console and agent. Native model undo and redo also move the selection cursor. If branching or history eviction removes all session entries, select the targets again. Each changed selection and each batch of edits occupies one model transaction.
2. Select exact GlobalIds from search results. Use `refine` to search within the current selection. Use `select` with different GlobalIds to redirect subsequent edits. An empty selection clears the targets. Inspect `session.selection` after each operation.
3. Apply a per-object architecture operation to all selected objects with `session.edit`. Supported examples include `rename_object`, `move_object_layer`, `edit_model_user_tags` and `assign_model_element_thermal_zone`. Supply the arguments required by that operation after the function name. Use `session.group(group_id, relationship_id)` to add the selected products to the specified group relationship or pass `remove=True` to remove them. A failed operation rolls back the batch.
   1. For a thermal zone regroup or split, select the rooms by GlobalId and call `session.regroup_rooms(memberships, name=requested_name)` for a new zone or pass `destination_zone_id` for an existing zone. Supply the (room GlobalId, membership relationship GlobalId) pairs for exactly those rooms. A split selects only the rooms to move. [Thermal membership procedure](#group-and-split-ifc-room-zones)
4. For a transaction made by this session, use `session.undo()` or `session.redo()`. Each returns the restored ordered selection and refuses to cross a transaction made by another caller. Direct operations such as building classification and provisional room assignment use `model.undo()` and `model.redo()` on the same open IFC model. Native history commands follow the current transaction cursor and can reach transactions made outside the selected-edit session. Read the affected properties and relationships and then read `session.selection` after a native history command. It reflects the latest applied session transaction's ending selection, or the next session transaction's starting selection when all session transactions are ahead of the cursor.
   1. Enable native history and close any open transaction before a session action. Selection and edit steps occupy separate transactions. A failed batch rolls back. An unchanged operation leaves the redo branch available. A changed action after undo replaces that branch.
   2. Native history capacity limits the available steps. When both native stacks contain no entry from the session, the selection is empty. Select the targets again before editing. Reopening the IFC begins a new model and history session.
5. For a graphical CAD host, discover its model identity mapping, exact selection readback, transactional edit and undo/redo operations. Verify the active object and selected identities on that host after each step. The IFC session records Python-side selection. [Native Blender selection](../../cad-model-navigation/references/thermal-zones.md#select-blender-objects-and-read-back-the-selection)

```python
from ifc_architecture import SelectedEditSession, rename_object, search

# Both GlobalIds come from the user's confirmed search results in this open model.
session = SelectedEditSession(model)
panels = search(model, query='IfcWall, IfcColumn, Name="Panel"',
                within=[wall_global_id, column_global_id])
session.select(panel.GlobalId for panel in panels)
session.refine(query="IfcWall")
session.edit(rename_object, "West panel")
session.select([column_global_id])
session.edit(rename_object, "East column")

session.undo()  # Revert the column rename. The column remains selected.
session.undo()  # Undo the redirect. The wall is selected.
model.redo()    # Redo the redirect through the native history.
print(session.selection)  # The column is selected.
```

## Rename an object in an open IFC model

1. Use [IFC object search](#find-objects-in-an-ifc-model) to identify the GlobalId of the product or room zone. To find the zones for a known room, use [room zone memberships](#create-provisional-thermal-zones-from-ifc-rooms).
2. In the Python session holding the open IfcOpenShell model, import `rename_object` from the [installed architecture helper](../scripts/ifc_architecture.py). Pass the open model, exact GlobalId and requested name. A room zone rename preserves its room memberships.
3. With IfcOpenShell history enabled, a rename has one native undo step. If a transaction is already open, the rename joins that transaction and its caller controls when it ends. Use `model.undo()` and `model.redo()` on the same model instance after ending the transaction. A different edit after undo replaces the old redo choice.
4. Keep the same open model for the edit and its history. A new process or reopening the IFC starts with empty history. Save the IFC separately when requested.

Example in the active Python session:

```python
from ifc_architecture import rename_object

rename_object(model, selected_global_id, requested_name)
model.undo()
model.redo()
```

## Assign a catalogue material to an open IFC object

1. Use [IFC object search](#find-objects-in-an-ifc-model) and select the owning object by GlobalId in the open IFC4 or IFC4X3 model. Choose one assignment scope.
   1. **Occurrence.** Select an `IfcElement`, excluding `IfcFeatureElementSubtraction` and `IfcVirtualElement`, an `IfcStructuralMember` or an `IfcPort`. The selected occurrence owns the assignment.
   2. **Type.** Select the intended `IfcElementType` when the material should apply to its occurrences. Existing direct occurrence assignments remain on those occurrences.
2. In the Python session holding the model, import `assign_model_catalogue_material` from the [architecture helper](../scripts/ifc_architecture.py). Provide the installed `cad-ocs-engineering` and `material-catalogue` scripts directories through `PYTHONPATH`.
3. Pass the reviewed source ID, release, resource ID, source record ID and revision. A missing revision asks for the exact revision. An empty revision is invalid. The operation adds a new assignment through `IfcRelAssociatesMaterial`.
   1. A direct occurrence assignment takes precedence over its type's material. The operation preserves the type material and its other occurrences.
   2. Repeating an exact assignment with its catalogue reference, publication references and structured observations present leaves the model and redo history intact.
   3. An exact reviewed assignment whose material belongs to the selected object alone can gain missing references and structured observations as an undoable model edit. Existing authored evidence is preserved.
   4. The operation reports and preserves a shared material with missing evidence, a conflicting reference or observation, a different assignment, or an inherited material on an occurrence with no direct assignment.
4. Inspect the new material from the selected object's `HasAssociations`. Follow the material's `HasExternalReferences` to the `IfcLibraryReference`, then inspect `ReferencedLibrary` for the catalogue and release. The library reference identifies the source record and publisher resource. Use the material's catalogue identity properties for the exact local reviewed revision. A supplied publication has a separate `IfcDocumentReference`. The catalogue grade retains its source meaning.
5. Use the same open model for native undo and redo. An assignment joins the caller's transaction when one is open. After undo or redo, read the current assignment by GlobalId. Save the authored model when requested.

```python
from ifc_architecture import assign_model_catalogue_material

assign_model_catalogue_material(model, selected_global_id, catalogue_directory=catalogue_directory,
                                source_id=source_id, release=release, resource_id=resource_id,
                                source_record_id=source_record_id, revision=revision)
```

## Inspect material source observations in an open IFC model

1. Select the occurrence or type by GlobalId in the edited IFC4 or IFC4X3 model. Use its direct `IfcRelAssociatesMaterial` to identify the material that owns the observations. For inherited material, inspect the assigned type. Keep a direct occurrence override distinct from the type's assignment.
2. Find `Catalogue source observations` in the assigned `IfcMaterial.HasProperties`. Each `IfcComplexProperty` holds one reviewed observation, with its property name and ID, evidence status, original and normalized value and unit where each was supplied. The property is absent for an omitted field. An empty `IfcText` represents a supplied empty value.
3. Read each observation's `Condition` entries. The entries belong to that observation and keep repeated condition names separate. An exact ISO measurement date has an `IfcDate` value as well as the original literal. Follow the observation's `HasExternalReferences` to its exact publication locator or catalogue record. Where supplied, the source filename, URL and SHA-256 identify the original dataset. The dataset reference supplements the values in the model.
4. A numeric source interval such as `280 to 310` has an `IfcPropertyBoundedValue`. Its original unit remains on the observation. Each sourced spectral observation holds its own angular conditions and an `IfcPropertyTableValue` with measured wavelength pairs. `Unavailable wavelengths` records missing coordinates separately. Use the original value and wavelength-axis literals to recover the source precision and order. Standard scalar density and thermal properties remain on their applicable material property groups.

Example for offline inspection in the Python session holding the authored model:

```python
owner = model.by_guid(selected_global_id)
assignment, = (link for link in owner.HasAssociations if link.is_a("IfcRelAssociatesMaterial"))
material = assignment.RelatingMaterial
source_properties, = (group for group in material.HasProperties if group.Name == "Catalogue source observations")
for observation in source_properties.Properties:
    fields = {prop.Name: prop.NominalValue.wrappedValue for prop in observation.HasProperties
              if prop.is_a("IfcPropertySingleValue")}
    conditions = [prop for prop in observation.HasProperties if prop.is_a("IfcComplexProperty")]
    references = [link.RelatingReference for link in observation.HasExternalReferences]
    print(observation.Name, fields, conditions, references)
```

## Inspect scalar properties of an IFC model material

1. Select the occurrence or element type by GlobalId in the open IFC4 or IFC4X3 model. Read the selected object's `IfcRelAssociatesMaterial.RelatingMaterial`. For an inherited material, inspect the assigned type. For layered or constituent materials, inspect each identified `IfcMaterial` separately.
2. Read the material with `read_model_material_scalars(material)` from `ifc_architecture`. It returns values by catalogue property ID in SI units:
   1. `density`: `Pset_MaterialCommon.MassDensity` as `IfcMassDensityMeasure`, in kg/m³.
   2. `thermal_conductivity`: `Pset_MaterialThermal.ThermalConductivity` as `IfcThermalConductivityMeasure`, in W/(m·K).
   3. `specific_heat_capacity`: `Pset_MaterialThermal.SpecificHeatCapacity` as `IfcSpecificHeatCapacityMeasure`, in J/(kg·K).
3. Use the scalar property's explicit `Unit` when present. Otherwise use the applicable unit in `IfcProject.UnitsInContext`. The reader verifies both the dimension exponents and the scale. It reports an invalid explicit unit, such as W/K for conductivity, even if a valid project unit is present.
4. Compare the returned values with the exact reviewed catalogue record. Use the [source observations](#inspect-material-source-observations-in-an-open-ifc-model) to inspect original literals, evidence status and conditions. An unavailable observation or conflicting value stays in the source evidence. A selected library default retains its source status. An unassigned scalar is absent from the returned values.

```python
from ifc_architecture import read_model_material_scalars

scalars = read_model_material_scalars(material)
```

## Inspect construction in an open IFC model

1. Select the occurrence or element type by GlobalId in the open IFC4 or IFC4X3 model. Call `read_model_construction(model, global_id)` from the [architecture helper](../scripts/ifc_architecture.py). It returns the assignment owner and the existing `IfcRelAssociatesMaterial` relationship. It reads a direct assignment first and follows the assigned type when the occurrence has no direct assignment. It returns `(None, None)` for an unassigned object and reports competing assignments for review. The operation reads the model without creating assignments or history entries.
2. Read `relationship.RelatingMaterial` in its native IFC form:
   1. **Occurrence layer usage.** Read the ordered `ForLayerSet.MaterialLayers`. Keep each layer's material, thickness and any `IfcMaterialLayerWithOffsets` axis and offsets. Keep the usage's axis, direction sense, offset and any extent. Interpret the reference line in the occurrence's local frame using its existing `ObjectPlacement`. Read lengths in the project's declared length unit.
   2. **Type layer stack.** Read the ordered `IfcMaterialLayerSet.MaterialLayers` from the assigned type. Occurrence orientation and offset come from an authored usage relationship when present.
   3. **Constituents and profiles.** Keep constituent fractions and any profile usage, cardinal point and extent in their native structures. Describe them as constituents or profiles.
   4. **Parts and single materials.** Follow the existing decomposition relationships and inspect each independently modelled part by its own GlobalId. A single `IfcMaterial` keeps its own assignment.
3. Use the existing authoring operation for the requested model edit and save the authored model when requested. Preserve its material relationships, construction records and reference frame. Inspect each identified layer material with the [scalar property procedure](#inspect-scalar-properties-of-an-ifc-model-material) and its [source observations](#inspect-material-source-observations-in-an-open-ifc-model) where relevant.

```python
from ifc_architecture import read_model_construction

owner, relationship = read_model_construction(model, global_id)
if relationship is not None:
    construction = relationship.RelatingMaterial
    print(owner.GlobalId, construction.is_a())
```

## Edit membership in an IFC object group

1. Use [IFC object search](#find-objects-in-an-ifc-model) with a selector such as `IfcGroup, Name="Objects"` or the known group GlobalId. Choose the `IfcGroup` result by GlobalId when names repeat.
2. In the open IfcOpenShell model, use `model.by_guid(group_global_id)` to read the selected group's `IsGroupedBy` relationships. Review the `RelatedObjects` and GlobalId of each relationship. Two relationships can have the same members and different GlobalIds.
3. Call `edit_object_group` with that group GlobalId and the selected relationship GlobalId. Pass the product GlobalIds to add or remove. The edit changes the selected relationship. Other memberships, layers and room zones keep their current assignments.
4. If an edit removes the last member, the relationship is removed where the IFC schema allows it. IFC2X3 requires a membership relationship for the group, so an edit that would leave it without one leaves the model unchanged.
5. Keep the same open model for native undo and redo. Save separately when requested.

Example in the active Python session:

```python
from ifc_architecture import edit_object_group

edit_object_group(model, group_global_id, relationship_global_id,
                  add_product_ids=selected_additions, remove_product_ids=selected_removals)
model.undo()
model.redo()
```

## Move an IFC object between presentation layers

1. In the open IFC model, identify the object by GlobalId and the source and destination presentation layers by their STEP entity IDs. Layer names can repeat.
2. Call `move_object_layer(model, selected_global_id, source_layer_id, destination_layer_id)`. It moves the object's own representations that are directly assigned to the selected source layer. The object keeps its storey, generated floor layer, geometry, material and other layer memberships. Shared representations and item-level memberships stay intact.
3. If the move would leave the source layer empty, the operation leaves the model unchanged. IFC requires a presentation layer to contain at least one assigned item. The same applies if the destination layer's schema accepts individual representation items only.
4. Keep the same open model for native undo and redo. Save separately when requested.

## Create provisional thermal zones from IFC rooms

1. During confirmed room creation or a requested automatic assignment, select the room GlobalIds in the open IFC4 or IFC4X3 model. Use the authored room purpose or ask the user to confirm ambiguous spaces. Area-only and exterior spaces are outside the room assignment.
2. Call `assign_model_room_zones(model, room_ids)`. For each room without a thermal assignment, it creates an `IfcSpatialZone` with `PredefinedType=THERMAL` and an `IfcRelReferencedInSpatialStructure` whose `RelatingStructure` is the zone and whose `RelatedElements` contains the room.
3. Tell the user which zone is assigned to each room and whether the operation created it. Review every reported conflict by room and zone GlobalId. Existing thermal memberships and daylight references stay intact.
4. Use the same model for undo and redo. Save the authored model when requested.

## Group and split IFC room zones

1. Select the rooms and the exact native membership relationships to move by GlobalId. Inspect `model.get_inverse(room)` for an `IfcRelReferencedInSpatialStructure` whose `RelatedElements` contains the room and whose `RelatingStructure` is a thermal spatial zone. Use that relationship's GlobalId. Use the room's `HasAssignments` to identify a direct membership in a designated legacy thermal group.
2. Call `regroup_model_rooms(model, memberships, destination_zone_id=...)` with the selected `(room_id, source_relationship_id)` pairs. Use `None` as a source relationship for an unassigned room. To split into a new zone, omit the destination GlobalId and provide its name.
3. When another thermal membership remains, report it and obtain the exact relationship selection before editing. Factored and inherited group relationships stay intact. Ordinary groups, ordered nesting, daylight zones and unrelated members keep their assignments.
4. Read the resulting room and wall-side assignments in the same model. Keep the same model for undo and redo and save the authored model when requested.

## Read thermal assignments on each side of an IFC wall

1. Call `read_model_zone_assignment(model, wall_global_id)` on the selected object. Report its class and native storey, and review its thermal assignment alongside the `sides` results.
2. Use each `boundary_global_id` and `room_global_id` to identify the authored side. Tell the user the zone GlobalIds of each room. One shared wall can have a different thermal zone on each side. A side that relates to an `IfcExternalSpatialElement` reports its `exterior_spatial_element_global_id` and `exterior_placement_id`. Its room and thermal-zone fields are empty.
3. Follow the returned connection-geometry STEP ID and room or object placement STEP IDs to the authored geometry and frames. Read the physical/virtual and internal/external flags. When supplied, follow the opposite-side boundary and opening's parent boundary by GlobalId. Missing geometry or relationships are reported as absent on that specific side.
4. Use [the related feature results](#find-features-related-to-ifc-rooms-or-zones) and the side's exact relationship ID to select the wall or opening in the native model.

## Find features related to IFC rooms or zones

1. Select rooms or zones by GlobalId. Pass `--room` for an `IfcSpace` or `--zone` for an `IfcZone` or `IfcSpatialZone` in `related` mode. Repeat either option for multiple selections. Group selections include rooms and spatial zones in nested zone memberships.
2. Read each result as source room or spatial zone, related feature, feature class, feature name, relationship class and relationship GlobalId. The command reads native room boundaries, containment and spatial references. For a spatial zone, native containment links feature objects. When a spatial reference links a room to the zone, the command follows that room's existing boundary links. A shared boundary feature appears under each room that has a boundary relationship to it.
3. Use the feature GlobalIds with [IFC object search](#find-objects-in-an-ifc-model) to select the required objects. The relationships describe how the source room relates to a feature. The command leaves the IFC model and its zone assignments unchanged.

```sh
python3 "$SKILL_ROOT/scripts/ifc_architecture.py" related building.ifc --zone "$IFC_ZONE_ID"
```

## Blender native files (.blend)

1. **Determine scale before writing.** Inspect the active scene, selected mesh, world transform, scene unit system and Unit Scale. For a metric or imperial scene, Unit Scale gives metres per Blender unit (BU). The displayed length label alone does not determine scale. STL coordinates have no embedded unit. If the job and file leave a scale unknown or disagree, pause and ask: “Which physical length does one source unit represent, and which unit should the destination use? Alternatively, which feature should match which dimension on your reference model?” For a new Blender scene, also obtain its intended metric or imperial system and physical length per BU.
2. **Calibrate from another model.** Identify the same two points on both models, measure their separation in world coordinates and record the reference model, feature and physical unit. Divide the known length in metres by the measured source distance. For example, 4 BU matching 6 inches gives 0.0381 m per BU. Use a second known dimension to check the result when available. If dimensions imply different factors along different axes, ask which geometry or measurement to use before converting.
3. **Write a new derivative.** The [Blender exchange script](../scripts/blend_exchange.py) uses Blender's native scene reader/writer and STL operators. It keeps Y forward and Z up in both directions and applies the unit factor once. Run from the local job using a Blender executable with these operators. Examples assume the shown units and object name have already been established.

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python "$SKILL_ROOT/scripts/blend_exchange.py" -- part.stl part.blend --stl-unit mm --scene-system METRIC --metres-per-bu 0.01
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python "$SKILL_ROOT/scripts/blend_exchange.py" -- design.blend part-inches.stl --object Bracket --stl-unit in
```

4. **Apply a reference measurement.** On Blender export, pass `--reference 4 6 in` when a 4 BU distance represents 6 inches. On STL import, replace `--stl-unit mm` with `--stl-reference 4 6 in` for the equivalent measurement in STL coordinates. An explicit Blender scale overrides scene metadata. Record the user's choice when they conflict.
5. **Check the handoff.** Reopen the derivative, compare the reference feature and world-space bounds in the same physical unit, and record the tolerance and result. A new .blend holds the imported triangle mesh and scene units. STL export writes the selected mesh's evaluated triangles in world placement. Materials, scene hierarchy and editable modifiers stay in the original .blend. For another format or an assembly that needs these properties, qualify the specific reader, writer and receiving software through the capability procedure above.

### Export a selected Blender mesh to IFC4

1. Use the existing native IFC exporter when available for the source model. For a Blender scene without that route, select one mesh by object name in the active view layer. Supply its existing `navigation_id` if names repeat.
2. Read the selected object's authored Blender Custom Properties `type`, `level` and `thermal-zone` as text. The export writes them to the IFC object's editable tag property set. It uses the scene's metric or imperial Unit Scale and the evaluated object matrix. The result is a generic IFC building element with mesh faces, object placement and the source tags. Room boundaries and spatial relationships require a source route that provides them.
3. Use a host Python with IfcOpenShell and the local Blender executable. If the source object carries `CADTOOLS_MATERIAL_V1`, also supply the local catalogue directory and use the same installed catalogue and CAD scripts as the [IFC material assignment route](#assign-a-catalogue-material-to-an-open-ifc-object). The writer retains the recorded catalogue identity and reviewed material values.

```sh
python3 "$SKILL_ROOT/scripts/blend_exchange.py" --ifc design.blend panel.ifc --object Panel
```

4. Give the user the IFC written by the command. Use the reported object GlobalId and temporary log when describing its result. The retained Blender 5.0.1 fixture covers one selected mesh and its supplied material metadata.

## Inspect STEP bodies by occurrence

Run `python scripts/convert.py step-inspect INPUT.step REPORT.json` with the available CadQuery interpreter. Read `source_length_units` for the distinct length-unit names declared in the STEP shape representation contexts. Read `shape_representations_without_length_unit` for the number of shape representations without a declared length-unit name. A positive count beside a nonempty list indicates partial unit declarations. An empty list means no length-unit name was read. The report uses millimetres for measurements. Each shape occurrence has a 4 × 4 `component_to_world` matrix. Multiply the matrix by a component-local column vector [x, y, z, 1] in millimetres to get its position in the assembly frame. The final column includes the accumulated translation in millimetres. Read component-local planar face centres (mm) and unit normals with the full occurrence path. A validated closed solid provides its volume in cubic millimetres. Use measured planes for surface work. A closure-unknown body requires a separate closure check before a volume operation. The report preserves mixed assemblies and identifies bodies without usable faces.
