---
layout: default
title: Translate CAD files and editable programs
---

# Translate CAD files and editable programs

Use `cad-format-translator` when the deliverable is a different file or an editable generator. Tell the agent the source, target, units and properties you want to retain.

```sh
npx skills add . --skill cad-format-translator
```

Run that command from a checkout containing the skill. Select the skill in the normal repository installer when installing a published revision that contains it.

1. **Convert an existing file.** Example: “Convert this STEP solid to a closed STL in millimetres. Report the change in volume.” The supplied CadQuery route checks the STEP solid, writes triangles, and reads the STL back.
2. **Generate a model.** Example: “Run this reviewed Python generator using its project environment and export a STEP assembly. Keep names and placements.” The supplied helper understands a CadQuery shape, workplane or assembly named model. For another Python project, the agent first identifies its own entry point, libraries and project data.
3. **Translate editable code.** Example: “Translate this OpenSCAD plate to Python and keep bore diameter editable.” The supplied translator handles a bounded set of primitives, extrusion, translation and subtraction. Unsupported syntax gets a source location. Fixed-facet cylinders stay polygonal by default; replacing them with analytic circular cylinders is an explicit option.
4. **Use an unfamiliar MCP server.** Select the connection and show the agent its tool inventory. The agent maps actual tools and argument schemas to directional operations, including a single conversion call or an import followed by export from an owned scratch document. It checks required properties, dependencies, path access and known losses before proposing a route. A synthetic inventory ships with the skill so the planner works offline.

The local conversions use whichever optional runtime the route requires. The planner and SCAD-to-Python translator use the Python standard library. A successful local CLI or library check applies to that route. Each live MCP endpoint needs its own readback evidence.

## SOLIDWORKS file exchange

1. Use STEP AP214 for 3D geometry in either direction. Specify the length units, coordinate origin and axes, and required assembly hierarchy and component placements. Use the existing STEP route to inspect the delivered geometry. Confirm the AP214 schema on files sent to SOLIDWORKS. [STEP inspection and conversion](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/cad-format-translator/references/conversion.md)
2. Use DWG or DXF for 2D drawings or sketches. Specify the sheets or sketch, units, origin and scale.
3. Use Pack and Go when the recipient needs editable SOLIDWORKS parts, assembly mates, linked drawings, or other referenced files. Include a separate STEP copy if the recipient also needs exchange geometry. [SOLIDWORKS file handoff](solidworks-workflows.md#3-file-exchange)

## Blender native files

Convert an STL mesh to a new Blender scene (.blend), or export a named mesh from a .blend file to STL. Specify the receiving unit. If the source has no physical scale, the agent asks how long one coordinate unit is or which dimension should match another model. For example, “Export the Bracket mesh in millimetres. The two mounting-hole centres should be 50.8 mm apart, as on the reference part.” The agent reopens the result and checks that distance.
