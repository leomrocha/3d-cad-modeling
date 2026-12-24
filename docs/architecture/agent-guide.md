# 3dmodeling agent guide

Follow the owning project's scope, decisions and instructions. Identify the requested effect and the geometry that must remain unchanged. [User guide and system context](overview.md).

## Execution paths

```mermaid
C4Container
    title Modeling tools and project ownership
    Person(owner, "Designer", "Defines the result and authorized scope")
    System_Ext(client, "Agent client", "Loads the relevant modeling skills")
    Container_Boundary(local, "Local modeling environment") {
        Container(tools, "Modeling scripts", "Python", "Inspect, plan, convert and check")
        Container(intake, "Source intake", "Python", "Pins a source revision and runs an explicitly scoped raster extraction")
        Container(consumer, "Component job consumer", "Python", "Verifies required visual observation receipts before use")
        ContainerDb(catalog, "Operation catalogue", "Local records", "Lists available methods and dependencies")
        ContainerDb(files, "Project files", "Models and records", "Keep inputs, revisions and results")
    }
    System_Ext(cad, "Selected CAD application", "Native session or any CAD MCP server")
    Rel(owner, client, "Requests a result")
    Rel(client, tools, "Calls a matching operation")
    Rel(client, intake, "Supplies authorized views in a request or component job")
    Rel(intake, tools, "Traces missing outlines and tries the next permitted view after clipping or failure")
    Rel(tools, catalog, "Finds compatible methods")
    Rel(intake, files, "Verifies revisions; stores pixel evidence and separate estimates")
    Rel(intake, consumer, "Links each job revision to the verified observation and permitted use")
    Rel(consumer, files, "Verifies retained evidence before returning required observations")
    Rel(tools, files, "Reads sources and writes permitted outputs")
    Rel(client, cad, "Adapts and invokes an MCP operation")
    Rel(tools, cad, "Uses a configured native connection")
```

**Figure 1.** File operations and live application operations have different dependencies. A file conversion need not start a live session. A planned server call needs a selected endpoint and an operation mapping.

## Choose the operation

| Task | Entry point | Inputs, result and recovery |
|---|---|---|
| Start a component or resume work | [Existing-model procedure](../../skills/cad-ocs-engineering/references/existing-model-start-check.md), [inventory](../../scripts/model_inventory.py) | Match actual files, component ID, configuration, work records and drawing references. Resolve a missing or conflicting record before construction. Reuse a completed matching model. |
| Select a method | [Operation selection](../modeling-operation-selection.md), [catalogue](../../scripts/operation_catalogue.py) | Match the required output and available inputs. Prefer unchanged reuse, parameter edit, existing tool, guided skill, then uncovered work. Record a failed method and retain usable partial results. |
| Inspect or identify | [Source intake](../../skills/cad-source-intake/SKILL.md), [drawing inspection](../../skills/cad-drawing-inspection/SKILL.md), [navigation](../../skills/cad-model-navigation/SKILL.md) | Pin the original revision, units, axes and visible features. Reuse prior observations. A missing scale prevents the dependent physical measurement. |
| Plan geometry and assemblies | [Component plan](../../scripts/model_plan.py), [assembly plan](../../scripts/assembly_plan.py), [CAD engineering](../../skills/cad-ocs-engineering/SKILL.md) | Resolve member purpose, occurrence identity, prerequisites, placements and mating geometry. Select another eligible view for a hidden boundary. Preserve unaffected work. |
| Adapt a CAD application | [MCP operation procedure](../../skills/cad-mcp-translator/references/operations.md) | Match application, bridge, connection, schema, document and operation. Reuse a matching mapping or adapt it. Preserve the write intent and recover an uncertain outcome with the original identity before retrying. |
| Convert, repair or assign material | [Format translation](../../skills/cad-format-translator/SKILL.md), [repair](../../skills/cad-model-repair/SKILL.md), [materials](../../skills/material-catalogue/SKILL.md) | Preserve the original. Identify the derivative, affected geometry or assignment, information retained or lost and exact output destination. |
| Check and deliver | [CAD review](../../skills/cad-ocs-engineering/references/cad-review.md), [assembly verification](../../scripts/assembly_verification.py) | Compare the requested property under the applicable rule. Record the observed effect and protected features. Reuse valid checks. Follow required native save, persistence and document cleanup procedures when applicable. |

**Example.** A revised placement can change the clearance of a mounting flange. Preserve the source model, invalidate dependent placement checks and report the limiting surfaces. An unchanged measurement can support a new verdict after a requirement change. Do not infer a physical acceptance limit from mesh precision.

## Documentation procedure

Apply this procedure to every development change, including fixes, removals and changed defaults. The implementer owns the affected documentation. The coordinator reviews it with the same change.

1. **Identify the impact.** Compare the old and new behavior. Identify the affected task, audience, entry point, inputs, defaults, permissions, outputs and recovery. Use the table below to find the owning document. Fix stale guidance encountered on that path.
2. **Update the relevant instructions during the change.** Give users an example, the expected result and the action to take on a material failure. Give agents the exact entry point, prerequisites, evidence, side effects, protected state and retry condition. Remove obsolete instructions when the behavior changes. Link to the authoritative procedure instead of maintaining another copy.
3. **Keep the diagrams accurate.** Change the context view when actors, authority, storage or external connections change. Change the agent view when routing, dependencies, execution, recovery or data ownership changes. Distinguish current behavior, optional configuration and proposed work. Update captions and accessible text with the diagram.
4. **Verify once before the result commit.** Compare changed examples with the implementation and the existing result from the affected check. Check changed links and inspect changed diagrams. Exercise a command only if the existing evidence cannot establish the documented behavior and the action is authorized. Do not repeat an unchanged build or operation for documentation.
5. **Account for the result.** Include affected pages, diagrams, verification and any gap in the normal handoff. For an internal change with no documentation impact, give the reason there. Avoid cosmetic edits or separate logs. Keep a material discrepancy open until the instructions and behavior agree. Never claim installation, publication or activation from a source change alone.

| Change affects | Update where applicable |
|---|---|
| Installation, usage, tool support or examples | [README](../../README.md), [site entry](../index.md), [project overview](overview.md), relevant operator guide and examples |
| Skill selection, operation ownership or dependencies | [Skill catalogue](../../skills/README.md), [tool index](../tools.md), [operation selection](../modeling-operation-selection.md), task table and diagrams |
| Model, drawing or evidence lifecycle | Relevant skill reference, [visual evidence guide](visual-evidence.md), operation inputs, retained outputs and recovery instructions |
| Reusable script, dependency, generated package or skill instructions | [Packaging procedure](../skill-packaging.md) and [repository requirements](../../AGENTS.md). Update canonical sources and follow package completion for qualifying changes. Keep generated copies synchronized. |

Keep component-specific evidence in the owning project. Distinguish the project documentation from the files an installed skill can resolve. A documentation-only edit does not by itself change the skill packages.
