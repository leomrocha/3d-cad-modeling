# Material catalogue and CAD modelling requirements

## Goal and scope

The 3dmodeling skills help users find material data, build a local material catalogue, assign materials and classify CAD objects. Use the existing exporter selected for the CAD route and return the IFC file it writes.

### Minimum CAD application coverage

1. Archicad
2. Revit
3. AutoCAD
4. SketchUp

### CAD applications with existing 3dmodeling routes

1. OpenCADStudio
2. FreeCAD
3. Autodesk Fusion
4. OpenSCAD
5. Blender
6. CadQuery in Python

### Scope exclusions

1. LibreCAD is outside this phase.
2. ACIS work is outside scope.
3. The OpenCADStudio IFC plugin is outside scope.
4. Further DXF expansion is outside scope.

## Material catalogue skill

1. **Find catalogue sources.** Search by material name, product or property. Show the publisher, catalogue release, download location and access terms.
2. **Download selected files.** Use a separate, user-authorized download command for the source files the user selects.
3. **Compile material data.** Read downloaded and locally supplied files. Convert units where needed and preserve the source of each value.
4. **Improve local entries.** Add sourced values and correct errors in local catalogue entries. Keep the publisher’s original files intact.
5. **Build a local catalogue.** Save the compiled entries as a searchable catalogue that the user can update.
6. **Assign materials in CAD.** Apply the selected material to the intended CAD object. Keep the catalogue name, release and material ID with the assignment.

## CAD modelling

1. **Name and classify objects.** Assign the object name, actual type, floor and any required thermal zone during creation or at the user's request. Tell the user what was assigned.
2. **Use standard IFC modelling structures.** Use the actual IFC object class for the type. Use the spatial relationship for the building storey and the room-to-zone relationship for thermal zoning. IFC 4.3 is the modelling reference. Use IFC 4 or later for new modelling procedures.
3. **Preserve user data.** Keep authored names, properties and tags in the source model during modelling edits and export. Keep the object ID used by the source model available for model editing.
4. **Record the assigned material.** When authoring IFC material data, include all available details and a standard IFC reference to the exact source record. Include the revision when the source provides it.
5. **Preserve construction layers in the model.** Retain layer materials, order, thickness and reference side where the source model supplies them.

## IFC export and documented coverage

1. **Export route.** Use the selected existing exporter. Return its IFC file as written, with the object IDs and other data the exporter supplies.
2. **Export errors.** Report errors from the selected exporter's existing diagnostics.
3. **Documented limits.** The current single-object OpenSCAD and CadQuery routes omit assigned material data. Record this limitation for those routes.
4. **Application evidence.** Use local modelling checks in FreeCAD, OpenCADStudio and OpenSCAD where possible. Use official release-specific documentation for applications unavailable locally. Identify documented capability and connected-server observations separately. Follow the [CAD conversion and MCP procedure](../skills/cad-format-translator/references/conversion.md#use-any-configured-mcp-server).
