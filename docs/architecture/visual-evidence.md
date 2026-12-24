---
layout: default
title: How a drawing becomes engineering evidence
---

# How a drawing becomes engineering evidence

Suppose you need to fit a pump inside a machine. You have a drawing, a photograph and a space constraint. For a first layout, you need the pump’s envelope and the clearance around its connections. To drill the mounting plate you also need the hole pattern, its reference surfaces and the applicable tolerances. The same picture can help with the first decision and leave the second unresolved.

**What works today.** The 3dmodeling scripts can register sources, extract contours, process local detections and masks, rank suitable views and calculate measurements from supplied references. Source intake dispatches a scoped raster request using a named source, page label, feature ID, pixel region, threshold and foreground polarity. It verifies the published source revision, saves or reuses the pixel contours and overlay, and reports missing calibration separately. Its result includes an evidence receipt with the artifact digest, units, permitted use and dependencies. A component job can list the receipt ID in `required_observations`; `model_plan.py` verifies the receipt and artifact before returning it to the caller. Availability depends on installed dependencies and permissions.

**Integration boundary.** The project supplies authorized local views and regions. Intake tries the listed views in order and links each consuming job to the selected observation. The caller binds the observation ID to its path and digest in the stage evidence.

## What to ask for

Give the project the intended decision, the source revision, what may change and what you want to inspect. Supply known reference dimensions or drawing units when available. The project should recover anything it already knows.

> Check whether the pump fits the available space. Use the current outline drawing and installation photograph. Preserve the existing model. Show the limiting surfaces and tell me which dimensions the sources support.

The useful result is a marked overview, a close-up of the limiting feature and a clearance calculation when the evidence supports one. The report should name both surfaces, the measured direction and units, the reference dimension, the uncertainty and the applicable requirement. If the photograph hides the rear connection, the report should identify which clearance still needs a different view. The project can finish the other measurements.

## Who does what

![Context diagram. The owner defines the goal and receives decisions. The engineering workflow reads project sources and works on the authorized project outputs.](c4-context.svg)

**Figure 1.** The project owner sets the scope. Asking for an assessment authorizes the assessment. A model edit requires its own authority. When sources disagree, the project should show the competing evidence, the rule or preference that governs the choice and the effect on the result.

| Responsibility | What it contributes |
|---|---|
| Project owner | Defines the intended use, permitted actions and decisions to reserve, such as approval of the layout before fabrication detail. |
| Project workflow | Knows the product, its current configuration, the relevant technical rules and where to keep its records. Carries out authorized work. |
| Engineering Skills integration | Selects the research procedure, finds earlier results, identifies missing evidence and connects the answer to the operation that uses it. |
| 3dmodeling | Supplies local image, drawing and geometry operations. Each operation has specific input requirements. |

## How evidence moves through the current integration

![Container diagram. The project caller asks Engineering Skills for evidence. The runtime checks task records and the knowledge reader. The caller runs local tools only for missing observations and registers saved results. Source intake returns a digest-bound observation receipt, and the component job consumer verifies it before use.](c4-containers.svg)

**Figure 2.** The source-intake to component-job path is implemented. A matching result lets the caller skip extraction and estimation. When something changes, the caller repeats only the operations that depend on the changed input. The boxes describe programs and storage that can share one workstation.

**Working memory** holds the active question, current revision, observation references, unfinished work and next eligible action. The **Associative Memory and Retrieval Module** follows links among earlier tasks, sources, procedures, results and corrections. The project keeps the actual images and measurement files. A reference lets another operation use a result without loading the complete source collection into a conversation.

The **knowledge reader** uses the Model Context Protocol (MCP) to query permitted collections and follow a result to an original page or figure. A host and a project can expose different collections. The project must identify its own collection before drawing conclusions from an empty search.

## How the research question changes the search

| You need | Research procedure | When the answer is useful |
|---|---|---|
| One value for a known variant | Factual retrieval | The exact row, revision, units and operating conditions match. |
| An explanation across several sources | Documentary investigation | The relevant original pages, figures, references and conflicting evidence support a specific finding. |
| A precedent from another application | Comparative investigation | The comparison explains what transfers and what changes with scale, loading, material or installation. |
| An estimate of an incomplete design | Engineering reconstruction | The evidence and physical constraints support a range or a choice within the owner's authority. |
| The cause of a discrepancy | Failure investigation | An observation distinguishes the plausible causes and identifies the affected operation. |
| A choice between designs | Design investigation | The alternatives face the same requirements and the result explains the consequences of the choice. |

One lookup can settle a part number. A comparison may require the manufacturer’s drawing, a service manual and the installation view. The first matching search result cannot substitute for the remaining evidence. Two documents can state the same dimension in different units. An outline width and an installation clearance describe different quantities. Only incompatible claims about the same property under matching conditions constitute a contradiction.

## What the local tools need today

The table names the existing entry points in the repository's `scripts/` directory. A project can call these tools separately. Start with the [operation selection guide](../modeling-operation-selection.md) to identify reusable results, available methods and their dependencies.

| Operation | Existing tool | Necessary input or limitation |
|---|---|---|
| Record a source and its revision; dispatch scoped pixel extraction | `source_intake.py` | Job scope and original files. A separate visual request identifies a source, page, feature, region in stored pixels, threshold, polarity, permitted use and pixel units. The output path must be authorized by the source scope. |
| Select drawing geometry | `dxf_inspect.py`, `source_vector_paths.py` | Drawing entities or supported vector paths and their coordinate system. Use them directly when they identify the feature. |
| Extract contours from a selected region | `source_intake.py`, `raster_features.py` | An authorized stored-pixel region and foreground threshold. Boundary-touching contours are marked as clipped and need a wider region before boundary closure is supported. |
| Separate pixels belonging to a feature | `sam_mask.py`, `vision_provider_sam2.py` | A point or box and compatible local model files. SAM 2 can use an existing detection from the same image. |
| Connect a mark with a feature | `image_observations.py`, `raster_text.py` | Original image coordinates, transforms and a text region. Check the dimension symbol and which leader touches which feature. |
| Choose a useful view | `drawing_review.py`, `assembly_plan.py` | Candidate views, evidence of visibility, alignment references and effort. The selector prioritizes visible boundaries and skips matching previous attempts. |
| Estimate dimensions | `calibrated_trace.py`, `photo_height.py`, `photo_constraints.py` | A valid scale or geometric reference for the relevant plane, direction and camera setup. |
| Combine views | `camera_reconstruction.py`, `calibrated_views.py`, `multiview_part.py` | Corresponding views and the calibration or coverage each method requires. |

The proposed automatic path uses local scripts. Where authorized, these scripts can run installed vision models for detection, segmentation or optical character recognition. They make **zero calls to agents or language models** in that path. The path excludes remote inference and downloads. If a method lacks its inputs, the workflow should try a suitable available method, retain useful partial evidence and identify the remaining dependency.

### Example using the current contour tool

For a drawing with dark lines on a light background, use an existing Python environment with OpenCV and NumPy. From the repository root, set `SOURCE_IMAGE` to the input image, `NEW_RESULT` to a new directory in the project's working folder and `THRESHOLD` to the foreground cutoff for that image (an integer from 0 to 255).

```sh
python3 scripts/raster_features.py "$SOURCE_IMAGE" "$NEW_RESULT" --threshold "$THRESHOLD" --dark
```

The script writes `features.json` and `overlay.png`. The JSON identifies the original image by hash and gives the contour coordinates in pixels. The top-left pixel centre is the origin. The horizontal axis points right and the vertical axis points down. The overlay shows which lines the script followed. If the drawing contains lettering inside a part, a contour around a letter can look like a hole. Keep the distinction between an extracted loop and a physical opening.

The command above ends at the two files. Source intake can instead publish the evidence receipt and a component job can retrieve it by ID after checking the artifact digest and permitted use. A physical measurement also needs scale and geometry evidence.

For a completed source index, `source_intake.py --revision SOURCE_INDEX --visual-request REQUEST --visual-output DIRECTORY` uses the same operation without creating a new intake. The saved pixel identity excludes calibration controls. A matching request reuses the contour evidence; controls with source hash, independent held-out points and a residual limit produce a separate millimetre estimate. A missing or invalid control leaves the pixel evidence and reports the exact calibration issue.

For example, the pump job can include a `visual_request` for its listed port feature. If the front crop clips the port, add `"alternate_views": [{"source_id":"rear","page":"rear","region_px":[10,10,80,80]}]` to the request. These illustrative pixel coordinates assume the registered rear image contains the port in that region. Set `require_complete_boundary` to true for a closed outline.

```sh
python3 scripts/source_intake.py --revision "$SOURCE_INDEX" --component-job "$JOB" --visual-output "$DIRECTORY"
```

Inspect `attempts` and the overlay. Use `component_job.path` for planning. A second job can use its own link to the same observation. If every outline is clipped, a complete boundary check stays open. Supply a wider authorized view and repeat the request. Each view needs its own calibration for physical dimensions.

For a planar estimate in millimetres, set `"require_calibrated_estimate": true` in the visual request. Source intake tries the next authorized view if calibration fails. Without a usable estimate, intake retains the pixel evidence and reports `PARTIAL`. Supply matching controls and retry with the same index. The planner verifies the estimate against the pixel artifact, controls identifier, units and digest before returning its reference.

```mermaid
flowchart LR
    pixels[Saved contours in pixels] --> calibration[Check controls and error limit]
    calibration -->|Within limit| estimate[Estimate in millimetres]
    calibration -->|Missing or invalid controls| alternate[Try next authorized view]
    estimate --> verify[Planner checks saved estimate and pixel reference]
    pixels -->|Pixel task| ordinary[Planner checks pixel reference]
```

## Read a result and correct it

**Illustrative example.** The drawing shows a front face and a mounting slot. The photograph shows a pipe behind the pump. The project needs a front width and a rear clearance.

| Observation | Supported use | What the next operation should do |
|---|---|---|
| A drawing dimension identifies the front width and its endpoints. | Width of the indicated face for this variant. | Use the dimension and its units. Skip new image measurements for that width. |
| A mask follows the visible slot. No scale applies to this view. | Slot location in the picture and visible outline. | Keep the outline. Find the dimensioned view before determining a machining size. |
| The pump hides the pipe connection in the photograph. | Evidence that this view cannot resolve the rear interface. | Select a side view or section. Preserve the width result. |
| A different drawing revision places the pipe elsewhere. | A possible configuration difference. | Identify the applicable variant. If both sources govern the same configuration, show the disagreement and its effect on clearance. |

The project should keep a source reference, an overview with the observed region marked, a detail view, the method, the measurement and its uncertainty, and the result that used it. A measured pixel distance remains in pixels until the geometry supports a physical conversion. A recognition score cannot establish a manufacturing tolerance.

If you correct the scale, the workflow should reuse the existing outline and update dependent lengths. If you correct the required clearance, it should reuse the measurements and update the decision. If the source image changes, it should identify which observations came from that image and refresh those alone.

## Where the records belong

| Record | Location and use |
|---|---|
| Original source | The project's source collection. Keep its identity, revision and attribution. |
| Reusable crop, mask, overlay and measurements | The project's persistent working folder. Store a derivative once and reference it from later work. |
| Current task | Working memory holds the observation IDs, supported uses, limits and links to the files. |
| Failure and correction history | The project's private append-only log. Link each correction to the original event. |
| Disposable processing files | Project scratch space. Keep any file still needed to support a decision or unresolved failure. |
| User delivery | The requested report or model revision. Show what changed, what remains uncertain and which engineering decision depends on it. |

To investigate a failure, start with the affected feature and its source reference. The record should tell you what the tool received, what it returned, which operation used that result and what remains possible. An accurate answer about one visible feature keeps its value when another feature needs a better view.
