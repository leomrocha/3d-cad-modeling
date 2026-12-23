---
layout: default
title: 3dmodeling architecture
---

# How 3dmodeling works

Start with the decision you need to make. A layout might need only a machine's envelope, service access and connections. A replacement component may need a detailed feature, a specified fit and an editable model. State the target, what must stay fixed, the desired output and the level of detail.

![System context. A designer defines the result. The modeling workflow checks sources and existing parts, uses CAD tools and returns the product and evidence.](modeling-context.svg)

**Figure 1.** The same workflow can inspect a drawing, reuse an existing model, edit one feature or assemble several components. The project keeps its original files, working geometry and results.

## Choose a starting point

- **Existing part or assembly.** Name the part, configuration and source folder. The agent checks the model inventory and the relevant geometry. A matching model can satisfy the request unchanged. A compatible parametric model may need only one adjustment.
- **Drawing, photograph or sketch.** Identify the feature or question. Source intake records the original revision. Drawing inspection can recover entities, contours and dimensions. [Visual evidence](visual-evidence.md) explains which operations need supplied inputs and which automatic connections remain proposed.
- **New design.** Start with the functional requirements, principal shapes and interfaces. Resolve access constraints early. Add the details needed for the next decision and respect any approval point you set before manufacturing detail.
- **Conversion or inspection.** Specify the source, target, units and properties you need to retain. The format translator handles the conversion route. Navigation and repair skills support inspection and targeted corrections.

## Use your CAD application

**3dmodeling supports any CAD application that presents an MCP server.** The Model Context Protocol (MCP) gives the agent a way to discover the server's tools. The CAD MCP translator adapts the chosen operation to your application and connection. The project can keep the mapping, scripts and verification results for reuse.

For example, ask to change one bore while preserving its centre and the rest of the plate. The translator identifies how that server represents the bore, how to set its diameter and how to read the result. The agent distinguishes a documented method, an observed tool schema, an offline check and a live result. If the server omits a required capability, the agent identifies the missing operation and looks for an eligible alternative within your instructions.

The [MCP translator guide](../cad-mcp-translator.md) covers adapting an operation. The [format translator guide](../cad-format-translator.md) covers moving geometry between formats. Local file operations can run without opening a native CAD session.

## Follow one job

> Check whether the pump and its pipe connections fit inside the cabinet. Reuse the current pump model. Keep the cabinet geometry unchanged and report the limiting clearance.

1. **Find the right model.** Check the variant, units, placement, connection locations and existing results. An outline drawing can help identify a pump. The actual component file supplies the geometry for the assembly.
2. **Choose the least work that answers the question.** A verified envelope can settle an obvious interference. If clearance depends on a flange, inspect that flange and its neighbour. Defer thread geometry unless it affects the answer.
3. **Perform the requested check.** Identify the two surfaces, reference frame and clearance requirement. Keep a measured distance available even when the project lacks an acceptance limit.
4. **Return a usable result.** Show the limiting view, measured clearance, units, source revision and applicable rule. Identify any hidden feature or unresolved connection. An inspection leaves the model unchanged.

If you later move the pump, the affected clearance measurements need new positions. The component geometry and applicable source dimensions remain reusable when their inputs match. If an edit loses its connection during a save, the agent should recover the original operation's outcome before attempting another write.

## Installation and ownership

The skills installer copies the selected skill folders. The project supplies its parts sources, models, target locations and permitted applications. The local operation catalogue records available methods and their dependencies. An installation alone grants no permission to edit a model, download resources or publish work.

[Installation and examples](https://github.com/leomrocha/3d-cad-modeling/blob/master/README.md#installing) · [Skill catalogue](https://github.com/leomrocha/3d-cad-modeling/blob/master/skills/README.md) · [Agent workflow and development procedure](https://github.com/leomrocha/3d-cad-modeling/blob/master/docs/architecture/agent-guide.md)
