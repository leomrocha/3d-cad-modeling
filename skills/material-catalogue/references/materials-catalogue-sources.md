# Material sources for Energy-sim-3d

1. **Research basis.** The 4 December 2026 reports *Material data sources for thermal simulations and IFC materials* and *Material-source register and research verification* identify 48 named sources. The research used gpt-6-luna for the institutional and commercial searches. The entries below retain the original identifiers, order, publisher links, evidence details and source classifications.
2. **Evidence status.** The entry text records the findings of that research pass. Each **Proposition for catalogue access and retrieval** describes future work. A source may be listed while its record, format or reuse permission is unavailable.
3. **Value status.** Preserve the material or assembly identity, original value and unit, applicable test or calculation conditions, and whether the value is measured, declared, calculated or a software-library default. Access cost and permission to retain, convert, calculate with or redistribute data have separate fields.
4. **Supporting evidence.** References by document title identify the existing thermal input inventory, IFC mapping report, worked example, research verification register and acquisition record. The acquired-file provenance can be matched through the named files, releases and original URLs in the entries. Repository and work-area paths are not part of the future application catalogue.
5. **Application implementation.** The companion plan defines source metadata, Python retrieval and indexing, catalogue downloads, the Materials Catalogues web listing, skills and guides. *Materials catalogue implementation plan*.

**Catalogue edition** 2026-12-04

**Catalogue schema** 1

**Source observation date** 2026-12-04

Resource routes identify publisher pages, direct files, and manual procedures. The byte counts for the Hannover CSVs and LBNL Modelica files come from the acquired originals. Published digests appear only when the publisher supplied them.

## Catalogue access and download procedure

1. **Initial state and scope.**
    1. The source directory contains 48 source records, source findings, resource routes and licence findings.
    2. A new local catalogue folder has no indexed material values. Records become indexed only after source originals or manual records are staged, validated and reviewed.
    3. Source-only findings remain searchable without a local index.
    4. Browsing source listings, searching, reading findings, inspecting a record and copying a command do not start a local fetch. Opening a publisher link may display or download publisher content according to browser and publisher behavior.
2. **Choose a source and resource.** From a checkout, run `tools/material-catalogue`; after installation, run `energy-sim-materials`.
    1. Run `tools/material-catalogue list-sources` to list source identifiers, titles and publishers.
    2. Run `tools/material-catalogue find-materials 'Creaton Visio' --grade 'Creaton Visio'` to find Hannover source 001 by its recorded grade. Replace the example query and filters with the requested material, grade or property.
    3. Run `tools/material-catalogue show-source --source 001` to inspect a source's release, evidence status, materials, grades, properties, formats, resource IDs, access routes, publisher URLs, manual procedure and each documented or `UNKNOWN` licence term with its evidence.
    4. After the Hannover record has been indexed, run `tools/material-catalogue inspect-values --source 001 --record roofing_tiles --resource brdf-am15g --release 1.0 --property brdf-am15g` to inspect its AM1.5G BRDF observations. Without an indexed record, the command reports that local material values are unavailable.
    5. The Materials Catalogues webpage provides source search, source findings, resource selection and indexed-record inspection from the same Markdown source directory.
        1. The webpage labels source-only, indexed and unavailable record states.
        2. Selecting a resource displays its publisher route and does not start the CLI fetch operation.
        3. Opening the publisher link may display or download publisher content according to browser and publisher behavior.
        4. For worked source examples, see [University of Hannover source 001](#material-source-001) and [LBNL Modelica source 002](#material-source-002).
3. **Resolve the local folder.** The CLI uses this destination order for acquisition, registration and local record operations:
    1. A command's `--destination DIRECTORY` overrides other folder settings for that command.
    2. Otherwise, `download_dir` in the selected `catalogue.toml` is used. Its value must be an absolute path.
    3. Otherwise, `project_root` in `catalogue.toml` selects `<project_root>/_local/catalogues`. Its value must be an absolute path.
    4. If `project_root` is not configured, a detected checkout selects `<checkout>/_local/catalogues`.
    5. The default configuration file is `catalogue.toml` under the user's `energy-sim-3d` configuration directory.
        1. Linux uses `$XDG_CONFIG_HOME/energy-sim-3d/catalogue.toml` when `XDG_CONFIG_HOME` is absolute; otherwise it uses `~/.config/energy-sim-3d/catalogue.toml`.
        2. macOS uses `~/Library/Application Support/energy-sim-3d/catalogue.toml`.
        3. Windows uses `%APPDATA%/energy-sim-3d/catalogue.toml` when `%APPDATA%` is set; otherwise it uses `~/AppData/Roaming/energy-sim-3d/catalogue.toml`.
    6. Example configuration with an absolute path:

       ```toml
       download_dir = "/home/user/material-catalogue"
       ```

    7. Select another configuration with global `--config FILE` or command-level `--config FILE`. Each `--destination` override applies to one command and does not rewrite the configuration.
    8. An installed CLI running outside a checkout needs an absolute `download_dir` or `project_root` in `catalogue.toml`, or a per-command `--destination DIRECTORY`, for acquisition and local record operations.
    9. The simulator server uses its own `ENERGY_SIM_MATERIAL_CATALOGUE_DIR` setting.
        1. The server does not read the CLI user's `catalogue.toml`.
        2. Set `ENERGY_SIM_MATERIAL_CATALOGUE_DIR` to a folder available to the server process before starting the server to expose indexed records from that folder.
        3. An unset variable means records are unindexed. An inaccessible or invalid configured folder means indexed records are unavailable.
        4. The server reads records locally. It does not distribute source originals or the private catalogue folder to another server or client.
4. **Retrieve one selected original.**
    1. Retrieval requires an explicit command for one resource.
    2. The CLI accepts exactly one `--resource` per `fetch` or `register` command.
    3. The CLI checks the requested release against the source directory.
    4. For a `direct` route, run `tools/material-catalogue fetch --source 001 --resource brdf-am15g --release 1.0`.
        1. This command contacts the publisher and saves the original locally.
        2. Add `--destination DIRECTORY` or `--config FILE` when required.
        3. The webpage's **Copy fetch command** action is offered only for direct resources and copies a command only.
        4. Run the copied command on the computer that should receive the file.
    5. For a `publisher` route, use the access or export procedure on the publisher page recorded under the source and resource. Save the selected original locally.
    6. For a `manual` route, or a direct route that the CLI cannot retrieve, follow the source's recorded manual procedure or publisher page. Preserve the publisher's original file and filename.
    7. Register a locally obtained original with `tools/material-catalogue register --source 001 --resource brdf-am15g --release 1.0 --file /path/to/brdf_data_am15g.csv`.
        1. Registration reports the saved path, SHA-256, status and manifest path.
        2. Use `UNKNOWN` as the release argument when the source directory records no release.
    8. If the CLI reports that the original was saved but registration is `unregistered`, retry using the displayed saved path and the same destination.
        1. Example: `tools/material-catalogue register --source 001 --resource brdf-am15g --release 1.0 --file /path/to/saved-original.csv --destination /path/to/catalogue`.
        2. Registration retries are idempotent for the same source, resource and original digest.
        3. A release or metadata conflict remains visible for review.
    9. The original bytes remain in the local catalogue folder. Its private manifest records source and resource IDs, release, publisher URL, filename, byte count, SHA-256, acquisition time and available response metadata. A publisher checksum is checked only when one is recorded in the source directory.
5. **Extract and review records.** Retrieval and record indexing are separate operations; the index remains private to the configured local folder.
    1. For a source with an extraction adapter, run `tools/material-catalogue extract --source SOURCE_ID --artifact ORIGINAL_SHA256`.
        1. If multiple registered resources match, specify `--resource RESOURCE_ID`.
        2. If an extraction adapter requires a registered supporting original, specify its digest with `--dependency SHA256`.
    2. For a manually prepared record, `extract --source SOURCE_ID --manual FILE.json` stages one `MaterialRecord` JSON object or an array of objects.
        1. Each property observation must retain its source locator, original value and unit when available, conditions, and evidence status.
    3. Record the candidate SHA-256 printed by `extract`, then run `tools/material-catalogue validate --candidate CANDIDATE_SHA256`. Validation identifies errors and findings; it does not add the candidate to the index.
    4. Review the candidate's source identity, release, material and grade, property names and units, conditions, exact locators, source digest, duplicate observations, conflicts, licence evidence and every per-term `UNKNOWN`.
        1. Do not replace missing values with zero.
        2. Do not infer licence permission from a different term.
    5. Run `tools/material-catalogue review --candidate CANDIDATE_SHA256 --reason 'Describe the review or correction'` only after review is explicitly requested.
        1. Review records the reason, adds a new record revision to the local index and preserves earlier revisions.
        2. A correction stages and reviews a new candidate. It does not overwrite the original source or prior revision.
    6. To inspect an exact revision, use `inspect-values` with `--revision N`.
        1. Without that option, the CLI shows the latest revision.
        2. The webpage displays indexed record revisions and property-level original values, units, conditions, evidence status and source locators.
6. **Recover a damaged index.**
    1. Keep the source directory and acquired originals in place.
    2. Run `tools/material-catalogue recover-index` against the same resolved folder.
        1. If the primary index is invalid or older than a valid backup, recovery restores the backup to the primary path.
        2. If the primary index is valid and the backup is absent, invalid, or has the same or earlier review history, recovery refreshes the backup from the primary.
        3. If both valid indexes have divergent review histories, recovery reports the divergence and keeps both copies.
    3. Repeat `find-materials` or `inspect-values` to read the recovered index.
    4. If neither index is valid, recovery reports that no valid reviewed index is available. Preserve the folder for diagnosis.
        1. Re-stage and review candidates from retained evidence only when explicitly requested.
    5. Completed originals and manifests remain independent of index recovery.
7. **Keep source visibility and selection explicit.**
    1. Retain all original source sections, findings, licence evidence, source originals, indexed records and revisions.
    2. The shared Markdown is rendered in the webpage and packaged for CLI lookup.
        1. The website build does not publish private local originals or automatically transfer a user's index.
    3. Do not select a preferred source unless the user selects it or explicitly delegates selection.
    4. If selection is delegated, compare the count of requested properties with applicable, traceable values.
        1. Show each value's unit and conditions.
        2. Use licence terms as a selection criterion only when requested.
        3. A tie or unclear applicability requires the user's choice.
    5. Do not combine source records without separate explicit authorization.
        1. An authorized combined entry is separate from original entries.
        2. Record the source, exact locator, unit, conditions and selection reason for each value.
        3. Retain conflicting values and all originals.

## Index of 48 named material sources

1. [Source 001 — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0](#material-source-001)
1. [Source 002 — LBNL Modelica Buildings Library material and soil records, version 15.0.0](#material-source-002)
1. [Source 027 — SpaderOptics, optical and radiative properties for space materials](#material-source-027)
1. [Source 003 — IBU.data digital environmental product declarations](#material-source-003)
1. [Source 004 — ASHRAE Handbook—Fundamentals, Chapter 26](#material-source-004)
1. [Source 028 — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2](#material-source-028)
1. [Source 005 — TU Dresden Institute of Building Climatology DELPHIN material database and `.m6` material file format](#material-source-005)
1. [Source 006 — Fraunhofer IBP WUFI material database and laboratory data services](#material-source-006)
1. [Source 007 — Standards and priced institutional publications: ISO 10456:2007](#material-source-007)
1. [Source 008 — MatWeb, MatWeb LLC](#material-source-008)
1. [Source 009 — Total Materia Horizon, Total Materia AG](#material-source-009)
1. [Source 010 — JAHM Material Property Database (MPDB), JAHM Software, Inc.](#material-source-010)
1. [Source 011 — CIBSE Knowledge Portal and guidance](#material-source-011)
1. [Source 012 — Ansys Granta Selector, EduPack and MI](#material-source-012)
1. [Source 013 — EnergyPlus DataSets and MacroDataSets](#material-source-013)
1. [Source 014 — U.S. Department of Energy / National Renewable Energy Laboratory (NREL) Building Component Library (BCL)](#material-source-014)
1. [Source 015 — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries](#material-source-015)
1. [Source 016 — AixLib, RWTH Aachen University, Modelica building simulation library](#material-source-016)
1. [Source 017 — Modelica BuildingSystems and its MASEA-derived material package](#material-source-017)
1. [Source 018 — Aalborg University thermal-properties report and companion spreadsheet](#material-source-018)
1. [Source 019 — NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81)](#material-source-019)
1. [Source 020 — MASEA, Material Data Collection for Energy Refurbishment of Existing Buildings](#material-source-020)
1. [Source 021 — HAMSTAD benchmark materials as represented in HAMFEM/HAMFEM material library](#material-source-021)
1. [Source 022 — NRC Canada legacy HygIRC material properties database](#material-source-022)
1. [Source 023 — National Research Council Canada Hygrothermal Database of Building Materials (HygDbM)](#material-source-023)
1. [Source 024 — LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB)](#material-source-024)
1. [Source 025 — LBNL Complex Glazing Database (CGDB)](#material-source-025)
1. [Source 026 — EKHI, optical and thermal-radiative property dataset](#material-source-026)
1. [Source 029 — DOE/ORNL and university building-material tables in published reports](#material-source-029)
1. [Source 030 — Thermtest Materials Thermal Properties Database, Thermtest Inc.](#material-source-030)
1. [Source 031 — INIES FDES product declarations](#material-source-031)
1. [Source 032 — DesignBuilder materials and component library](#material-source-032)
1. [Source 033 — IES VE constructions/materials database](#material-source-033)
1. [Source 034 — STEICOphaltex, STEICO SE, wood-fibre/bituminous insulation board](#material-source-034)
1. [Source 035 — ROCKWOOL ProRox PS 960 with WR-Tech, stone-wool pipe section](#material-source-035)
1. [Source 036 — HempWool natural-fibre batt, Hempitecture, Inc.](#material-source-036)
1. [Source 037 — ROCKWOOL stone wool EPDs as supporting product declarations](#material-source-037)
1. [Source 038 — Saint-Gobain Glass product pages and performance calculator](#material-source-038)
1. [Source 039 — Vitro Architectural Glass, product data sheets and construct.vitroglazings.com](#material-source-039)
1. [Source 040 — Pilkington Spectrum and product range](#material-source-040)
1. [Source 041 — Guardian Glass Analytics](#material-source-041)
1. [Source 042 — AGC Glass Europe / Yourglass configurator](#material-source-042)
1. [Source 043 — Phifer SunTex and technical screen properties](#material-source-043)
1. [Source 044 — DANOTHERM EPS board, Danosa](#material-source-044)
1. [Source 045 — ClayTec clay plaster and wood-fibre carrier board](#material-source-045)
1. [Source 046 — Mermet E-Screen textile data](#material-source-046)
1. [Source 047 — Warema fabric optical-property publications](#material-source-047)
1. [Source 048 — Sunbrella solar-protection property table](#material-source-048)

## 1. Openly licensed material data sources

### Material source 001

#### 1.1 University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0

#### Catalogue fields

1. **Publisher** University of Hannover; LUIS Forschungsdaten-Repositorium
2. **Release** 1.0
3. **Materials** clay roofing tiles; roofing tiles; roofing_tiles; ground; façade
4. **Grades** Creaton Visio
5. **Properties** bidirectional reflectance distribution function; BRDF; albedo
6. **Formats** CSV
7. **Evidence status** Inspected
8. **Original acquisition** Three original CSVs acquired and SHA-256 recorded on 2026-12-04.

#### Resource routes

1. **dataset** [dataset record and downloads][source-001-link-2]
    1. **Route** publisher
    2. **Release** 1.0
2. **materials** [materials.csv — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: CSV data file][source-001-link-3]
    1. **Route** direct
    2. **Release** 1.0
    3. **Filename** materials.csv
    4. **Format** CSV
    5. **Bytes** 2703
3. **brdf-am15g** [AM1.5G broadband BRDF CSV][source-001-link-4]
    1. **Route** direct
    2. **Release** 1.0
    3. **Filename** brdf_data_am15g.csv
    4. **Format** CSV
    5. **Bytes** 560553
4. **brdf-spectral** [spectral BRDF CSV — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: CSV data file][source-001-link-5]
    1. **Route** direct
    2. **Release** 1.0
    3. **Filename** brdf_data_spectral.csv
    4. **Format** CSV
    5. **Bytes** 9087189

#### Data licence findings

1. **Data licence** CC BY 4.0
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
2. **Local storage** Permitted with attribution
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
3. **Conversion** Permitted with attribution
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
4. **Calculation** Permitted with attribution
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
5. **Modification** Permitted with attribution
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
6. **Redistribution** Permitted with attribution
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]
7. **Obligations and conditions** Attribution, licence notice, change indication, no added restrictions and requested dataset citation
    1. **Scope** Hannover release 1.0, all three CSV resources
    2. **Evidence** [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6]

#### Source findings

1. **Publisher/version/date:** Christian Schläger, Dennis Bredemeier, Arne Dittrich, Jan Hendrik Pfau and Rolf Brendel.
    1. LUIS Forschungsdaten-Repositorium.
    2. Version 1.0.
    3. Created 2026-07-28, last updated 2026-11-16.
    4. DOI [10.25835/aq5cdmx7][source-001-link-1].
    5. Retrieved 2026-12-04.
2. **Direct sources:** [dataset record and downloads][source-001-link-2].
    1. [materials.csv — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: CSV data file][source-001-link-3].
    2. [AM1.5G broadband BRDF CSV][source-001-link-4].
    3. [spectral BRDF CSV — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: CSV data file][source-001-link-5].
3. **Families/units:** ten measured roofing, ground and façade materials.
    1. The LUH source supplies:
        1. Spectrally resolved and AM1.5G-weighted bidirectional reflectance distribution function (BRDF): sr⁻¹.
        2. Reflection-model parameters: dimensionless.
        3. Angles: degrees.
        4. Calculated surface albedo: dimensionless.
        5. Material description.
        6. Measurement date.
    2. The sample set is not a general material catalogue and has no density, heat capacity, or conductivity.
4. **Test condition/method:**
    1. The repository records these measurement conditions:
        1. Method: gonioreflectometer measurements.
        2. Laboratory: Institute for Solar Energy Research Hamelin.
        3. Wavelength range: 400–1,030 nm.
        4. Angular configurations: 1,264.
        5. Sample assumption: isotropic.
    2. The record does not provide an uncertainty value.
    3. The linked methods paper was marked “under review” at retrieval.
5. **Format/route/representative record:** CSV.
    1. Download the three acquired original CSV files from the exact links above, retain filenames/revision, then map only a reflectance quantity whose illumination/viewing and wavelength basis matches the simulation.
    2. The first `roofing_tiles` broadband row contains:
        1. θin=0°.
        2. φin=0°.
        3. θout=9°.
        4. φout=180°.
        5. BRDF=0.0412 sr⁻¹.
    3. This is directional BRDF, not a solar absorptance value.
    4. Deriving an absorptance requires a defined angular/spectral integration and surface assumptions.
6. **Price/access/data terms:** no fee stated.
    1. Public downloads.
    2. Each data resource identifies CC BY 4.0.
    3. [legal code — University of Hannover (LUH) urban-material bidirectional reflectance dataset, version 1.0: licence or use-conditions page][source-001-link-6].
    4. The data licence permits these uses, subject to attribution, licence notice, change indication and no added restrictions:
        1. Local storage.
        2. Calculation/conversion.
        3. Modification.
        4. Redistribution.
    5. This is the data licence.
    6. No software licence applies to these CSV records.
    7. The dataset requests citation: “Please cite this dataset when using the data”.
7. **Local acquisition:** exact bytes are in acquired institutional source files.
    1. File sizes, source URLs and SHA-256 values are in acquisition metadata — acquisition-metadata.md: downloaded source identities, original URLs, licences and SHA-256 digests.
    2. All three files were downloaded and hashed 2026-12-04.
    3. The acquisition record identifies the measured roofing-tile product as Creaton Visio.
8. **Evidence status:** `Inspected`.
    1. Records and licence inspected.
    2. Originals acquired and hashed.

**Proposition for catalogue access and retrieval**

1. Register the three acquired CSV files.
2. Join specimens by material ID and preserve angle, wavelength, weighting and BRDF units.
3. Verify the roofing-tile example.
4. Publish as optical evidence.
5. A derived solar absorptance requires a separately reviewed integration.

[source-001-link-1]: https://doi.org/10.25835/aq5cdmx7
[source-001-link-2]: https://data.uni-hannover.de/en/dataset/spectral-brdf-measurements-and-fitted-reflection-model-parameters-of-ten-urban-materials
[source-001-link-3]: https://data.uni-hannover.de/dataset/aa433cef-c6e3-470a-9e28-a7181fd94f42/resource/57276ffe-eddf-4dd2-a89e-1bb9ae6cd6da/download/materials.csv
[source-001-link-4]: https://data.uni-hannover.de/dataset/aa433cef-c6e3-470a-9e28-a7181fd94f42/resource/7d811a0d-54e0-4436-afb4-cc41e47fd5b1/download/brdf_data_am15g.csv
[source-001-link-5]: https://data.uni-hannover.de/dataset/aa433cef-c6e3-470a-9e28-a7181fd94f42/resource/85b65c49-67de-41d1-8d1b-6647de388c2b/download/brdf_data_spectral.csv
[source-001-link-6]: https://creativecommons.org/licenses/by/4.0/

### Material source 002

#### 1.2 LBNL Modelica Buildings Library material and soil records, version 15.0.0

#### Catalogue fields

1. **Publisher** Lawrence Berkeley National Laboratory (LBNL)
2. **Release** 15.0.0
3. **Materials** brick; concrete; insulation board; glass; gypsum board; plywood; steel; granite; basalt
4. **Grades** Solids.Concrete; Soil.Concrete
5. **Properties** thermal conductivity; density; specific heat
6. **Formats** Modelica; MO
7. **Evidence status** Inspected
8. **Original acquisition** Pinned Modelica source files and library licence page acquired and SHA-256 recorded on 2026-12-04.

#### Resource routes

1. **solids-docs** [library releases and records: solids][source-002-link-1]
    1. **Route** publisher
    2. **Release** 15.0.0
2. **soil-docs** [soil — LBNL Modelica Buildings Library material and soil records, version 15.0.0: linked page][source-002-link-2]
    1. **Route** publisher
    2. **Release** 15.0.0
3. **base-classes-docs** [generic material definitions and units][source-002-link-3]
    1. **Route** publisher
    2. **Release** 15.0.0
4. **modelica-repository** [repository — LBNL Modelica Buildings Library material and soil records, version 15.0.0: source repository or code page][source-002-link-5]
    1. **Route** manual
    2. **Release** 15.0.0
    3. **Format** Modelica
    4. **Manual procedure** Clone the repository at commit 78ae06419462eeed5f882db4e10bd1e6345ba034 and retain Solids.mo, Soil.mo and BaseClasses.mo.
5. **solids** [Solids.mo][source-002-link-6]
    1. **Route** direct
    2. **Release** 15.0.0
    3. **Filename** Solids.mo
    4. **Format** MO
    5. **Bytes** 6045
6. **soil** [Soil.mo][source-002-link-7]
    1. **Route** direct
    2. **Release** 15.0.0
    3. **Filename** Soil.mo
    4. **Format** MO
    5. **Bytes** 2544
7. **base-classes** [BaseClasses.mo][source-002-link-8]
    1. **Route** direct
    2. **Release** 15.0.0
    3. **Filename** BaseClasses.mo
    4. **Format** MO
    5. **Bytes** 7302
8. **package-version** [package.mo][source-002-link-9]
    1. **Route** direct
    2. **Release** 15.0.0
    3. **Filename** package.mo
    4. **Format** MO
    5. **Bytes** 3081

#### Data licence findings

1. **Data licence** BSD-style library licence for the source records. Separate data-only licence UNKNOWN
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
2. **Local storage** UNKNOWN
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
3. **Conversion** UNKNOWN
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
4. **Calculation** UNKNOWN
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
5. **Modification** Permitted for library source under the library licence
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
6. **Redistribution** Permitted for library source and binaries under the library licence
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]
7. **Obligations and conditions** Notices, conditions and disclaimer for library redistribution. Separate data-use conditions UNKNOWN
    1. **Scope** LBNL Buildings library source, release 15.0.0
    2. **Evidence** [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4]

#### Source findings

1. **Publisher/version/date:** Lawrence Berkeley National Laboratory (LBNL), Modelica Buildings Library.
    1. Package version 15.0.0, package version date 2026-10-05.
    2. Retrieved 2026-12-04 from branch `master` at commit `78ae06419462eeed5f882db4e10bd1e6345ba034`.
2. **Direct sources:** [library releases and records: solids][source-002-link-1].
    1. [soil — LBNL Modelica Buildings Library material and soil records, version 15.0.0: linked page][source-002-link-2].
    2. [generic material definitions and units][source-002-link-3].
    3. [library licence — LBNL Modelica Buildings Library material and soil records, version 15.0.0: licence or use-conditions page][source-002-link-4].
    4. [repository — LBNL Modelica Buildings Library material and soil records, version 15.0.0: source repository or code page][source-002-link-5].
3. **Families/units:**
    1. Solid building records provide conductivity k [W/(m K)], density d [kg/m³] and specific heat c [J/(kg K)] for:
        1. Brick.
        2. Concrete.
        3. Insulation board.
        4. Glass.
        5. Gypsum board.
        6. Plywood.
        7. Steel.
    2. Separate soil records provide the same three fields for:
        1. Granite.
        2. Concrete.
        3. Basalt.
        4. Marble.
        5. Sandstone.
    3. Generic solid records additionally carry layer thickness x [m] and derived areal resistance R [m² K/W].
    4. Other Modelica records include:
        1. Massless resistances.
        2. Glazing layers/systems.
        3. Shades.
        4. Phase-change materials.
4. **Test condition/method/uncertainty:**
    1. The scalar library-default records leave the following measurement evidence unattributed:
        1. Individual measurement source.
        2. Test method.
        3. Specimen.
        4. Temperature/moisture basis or uncertainty.
    2. This source is useful as a reproducible starter catalogue, not as evidence of a particular installed product.
5. **Representative source records:**
    1. `Solids.Concrete` source values:
        1. Thermal conductivity k=1.4 W/(m K).
        2. Density d=2,240 kg/m³.
        3. Specific heat c=840 J/(kg K).
    2. `Soil.Concrete` source values:
        1. Thermal conductivity k=3.1 W/(m K).
        2. Density d=2,000 kg/m³.
        3. Specific heat c=840 J/(kg K).
    3. `Soil.Granite` source values:
        1. Thermal conductivity k=1.9 W/(m K).
        2. Density d=1,920 kg/m³.
        3. Specific heat c=790 J/(kg K).
    4. These differ by record family and must not be collapsed into one generic concrete value.
    5. `BaseClasses.mo` defines the units.
6. **Format/route:** Modelica `.mo` source.
    1. The documented local extraction route uses these operations:
        1. Download/clone a pinned release.
        2. Parse record identifiers and parameter assignments.
        3. Retain the original record and library release.
        4. Map the identified material fields to local fields.
    2. Soil records omit thickness by design.
7. **Price/data terms:** no price stated.
    1. The LBNL page applies a BSD-style library licence to library code.
    2. It permits source and binary redistribution with or without modification, with required notices, conditions and disclaimer.
    3. The material values are contained in those source records.
    4. No separate data-only licence was found.
    5. Do not extrapolate this licence to materials from third parties outside the library.
8. **Local acquisition:** originals, source package version file, library licence page and SHA-256 records are in acquisition metadata — acquisition-metadata.md: downloaded source identities, original URLs, licences and SHA-256 digests and the same folder.
    1. Source files acquired 2026-12-04.
    2. Acquisition used the moving master branch. The direct resource links identify the same repository paths at the recorded commit.
    3. The acquisition metadata identifies version 12.1.2 as the stable documentation inspected for field definitions. The acquired source package identifies version 15.0.0.
9. **Evidence status:** `Inspected`.
    1. Records, field units and library licence inspected.
    2. Source files acquired and hashed.

**Proposition for catalogue access and retrieval**

1. Register the pinned Solids.mo, Soil.mo and BaseClasses.mo originals with the package revision and licence.
2. Parse solid and soil records separately, compare Concrete in both families, and verify their distinct source identifiers and published values.

[source-002-link-1]: https://simulationresearch.lbl.gov/modelica/releases/v15.0.0/help/Buildings_HeatTransfer_Data_Solids.html
[source-002-link-2]: https://simulationresearch.lbl.gov/modelica/releases/v15.0.0/help/Buildings_HeatTransfer_Data_Soil.html
[source-002-link-3]: https://simulationresearch.lbl.gov/modelica/releases/v15.0.0/help/Buildings_HeatTransfer_Data_BaseClasses.html
[source-002-link-4]: https://simulationresearch.lbl.gov/modelica/license.html
[source-002-link-5]: https://github.com/lbl-srg/modelica-buildings
[source-002-link-6]: https://raw.githubusercontent.com/lbl-srg/modelica-buildings/78ae06419462eeed5f882db4e10bd1e6345ba034/Buildings/HeatTransfer/Data/Solids.mo
[source-002-link-7]: https://raw.githubusercontent.com/lbl-srg/modelica-buildings/78ae06419462eeed5f882db4e10bd1e6345ba034/Buildings/HeatTransfer/Data/Soil.mo
[source-002-link-8]: https://raw.githubusercontent.com/lbl-srg/modelica-buildings/78ae06419462eeed5f882db4e10bd1e6345ba034/Buildings/HeatTransfer/Data/BaseClasses.mo
[source-002-link-9]: https://raw.githubusercontent.com/lbl-srg/modelica-buildings/78ae06419462eeed5f882db4e10bd1e6345ba034/Buildings/package.mo

### Material source 027

#### 1.3 SpaderOptics, optical and radiative properties for space materials

#### Catalogue fields

1. **Publisher** Vasiliki E. Alexopoulou; National Technical University of Athens; Zenodo
2. **Release** 1.0.0
3. **Materials** space materials
4. **Grades** UNKNOWN
5. **Properties** refractive index; reflectivity; transmissivity; absorptivity; emissivity; thermal conductivity
6. **Formats** MAT; MATLAB; HDF5; TXT; Markdown
7. **Evidence status** Inspected Zenodo record and metadata, and the deposited README.
8. **Original acquisition** README read from the publisher endpoint. Database was not downloaded.

#### Resource routes

1. **dataset** [10.5281/zenodo.23643910][source-027-link-1]
    1. **Route** publisher
    2. **Release** 1.0.0
2. **readme** [Zenodo API README content][source-027-link-2]
    1. **Route** direct
    2. **Release** 1.0.0
    3. **Filename** README.md
    4. **Format** Markdown
    5. **Bytes** 4093
    6. **Published digest** md5:cec776b199bb2f0ea4b0dc7a9c099af3
3. **software** [Zenodo 10.5281/zenodo.23645807][source-027-link-4]
    1. **Route** publisher
4. **database** [10.5281/zenodo.23643910][source-027-link-1]
    1. **Route** manual
    2. **Release** 1.0.0
    3. **Filename** SpaderOptics.mat
    4. **Format** MAT
    5. **Bytes** 1367995890
    6. **Published digest** md5:29e16a5530a898664ce88c9413f74e71
    7. **Manual procedure** Select SpaderOptics.mat in the Zenodo release file list.
5. **resampling-errors** [10.5281/zenodo.23643910][source-027-link-1]
    1. **Route** manual
    2. **Release** 1.0.0
    3. **Filename** Resampling_error_analysis_results.txt
    4. **Format** TXT
    5. **Bytes** 175200
    6. **Published digest** md5:4f35c7ed3970d0272274f112a231b546
    7. **Manual procedure** Select the resampling-error file in the Zenodo release file list.

#### Data licence findings

1. **Data licence** CC BY 4.0
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
2. **Local storage** Permitted with attribution
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
3. **Conversion** Permitted with attribution
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
4. **Calculation** Permitted with attribution
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
5. **Modification** Permitted with attribution
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
6. **Redistribution** Permitted with attribution
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
7. **Obligations and conditions** Attribution, licence notice and change indication. Upstream files have separate rights
    1. **Scope** SpaderOptics dataset release 1.0.0
    2. **Evidence** [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3]
8. **Software licence** GPL-3.0
    1. **Scope** SpaderOptics MATLAB/Python software
    2. **Evidence** [Zenodo 10.5281/zenodo.23645807][source-027-link-4]

#### Source findings

1. **Publisher/version and source links.** Vasiliki E. Alexopoulou, National Technical University of Athens, “SpaderOptics Database: optical, thermal and radiative properties of materials for space applications,” Zenodo record [10.5281/zenodo.23643910][source-027-link-1], version 1.0.0, published 2026-10-25.
    1. The record page, Zenodo public API metadata and the deposited 4.1 kB README were inspected 2026-12-04.
    2. The README download endpoint is [Zenodo API README content][source-027-link-2].
2. **Data and software licences.** Zenodo API metadata and the README identify the dataset as CC BY 4.0: [legal code — SpaderOptics, optical and radiative properties for space materials: licence or use-conditions page][source-027-link-3].
    1. Public access is open and no fee or login requirement is stated.
    2. The data licence permits these uses with attribution, licence notice and change indication:
        1. Local storage.
        2. Transformation/calculation.
        3. Modification.
        4. Redistribution.
    3. This is the data licence.
    4. The separate code record [Zenodo 10.5281/zenodo.23645807][source-027-link-4] identifies the MATLAB/Python software as GPL-3.0.
    5. that software licence does not replace the data licence.
    6. Upstream refractive-index files and ASTM E490 AM0 spectrum are not redistributed.
    7. The data README says they remain their source authors' data and must be cited.
3. **Files, size and downloadable format.** Zenodo lists `SpaderOptics.mat` as MATLAB v7.3/HDF5, 1,367,995,890 bytes (about 1.4 GB).
    1. `Resampling_error_analysis_results.txt`, 175,200 bytes; and `README.md`, 4,093 bytes.
    2. The large `.mat` file was not downloaded.
    3. The README was read from its public endpoint only.
    4. Record checksums in Zenodo metadata: README MD5 `cec776b199bb2f0ea4b0dc7a9c099af3`.
    5. error file MD5 `4f35c7ed3970d0272274f112a231b546`.
    6. database MD5 `29e16a5530a898664ce88c9413f74e71`.
4. **Properties and units available from the README.** Data are organized by material and literature source.
    1. Each material record has one or more source datasets plus a `source_spread` summary.
    2. The SpaderOptics README lists these fields:
        1. Original and resampled refractive indices.
        2. Calculation grids: angle, thickness, temperature and solar concentration multiplier.
        3. Directional/hemispherical reflectivity.
        4. Directional/hemispherical transmissivity.
        5. Directional/hemispherical absorptivity.
        6. Directional/hemispherical emissivity.
        7. Absorbed/reflected/transmitted/emitted flux.
        8. Equilibrium temperatures.
        9. Conductive flux.
        10. Thermal-conductivity data.
        11. Spectral coverage.
    3. `source_spread` includes statistical ranges and measures for hemispherical emissivity across compatible sources.
    4. README explicitly states refractive-index `n` and `k` and their resampling errors are dimensionless.
    5. relative errors are percent.
    6. The SpaderOptics README leaves units unspecified for:
        1. Physical axes.
        2. Fluxes.
        3. Thermal conductivity.
        4. Temperature fields.
    7. The paper Data Records section/code README is needed before mapping those quantities.
    8. Do not invent units from field names.
5. **Source conditions and limits.** The database combines literature refractive-index inputs with derived optical/radiative calculations.
    1. Its upstream inputs were taken from RefractiveIndex.INFO and ASTM E490 AM0 data versions retrieved 2026-05-04.
    2. It is explicitly for space materials and uses the extraterrestrial AM0 spectrum.
    3. Terrestrial atmospheres change the solar spectrum.
    4. AM0-derived flux, absorptance-weighted flux and equilibrium-temperature outputs are not equivalent to outdoor building conditions.
    5. The repository states resampling error is documented per source but the README contains the unresolved placeholder `[CONFIRM AND COMPLETE: describe exactly how the error is calculated ...]`.
    6. Exact error calculation and applicability need the paper or code documentation.
    7. No individual material record or measurement-uncertainty value was inspected.
    8. Zenodo’s record also leaves “Related paper” as `<full reference and DOI>`.
    9. The metadata is incomplete for that citation.
6. **Access and evidence status.** `Inspected`: official Zenodo record/version/rights/files/API checksums and the complete small README.
    1. The 1.4 GB database was not downloaded.
    2. Property families are broad and useful for spectral/directional radiative methods, but the explicit AM0 space application and README’s missing physical-field units make direct building-simulation transfer unverified.

**Proposition for catalogue access and retrieval**

1. Register the exact Zenodo release and its dataset licence.
2. Preserve wavelength, spectral weighting and sample origin in a separate optical record class.
3. Review upstream rights and applicability to a building surface before any conversion.

[source-027-link-1]: https://zenodo.org/records/23643910
[source-027-link-2]: https://zenodo.org/api/records/23643910/files/README.md/content
[source-027-link-3]: https://creativecommons.org/licenses/by/4.0/
[source-027-link-4]: https://zenodo.org/records/23645807

## 2. Proprietary material data sources available free of charge

### Material source 003

#### 2.1 IBU.data digital environmental product declarations

#### Catalogue fields

1. **Publisher** Institut Bauen und Umwelt (IBU)
2. **Release** UNKNOWN
3. **Materials** environmental product declarations
4. **Grades** UNKNOWN
5. **Properties** declared thermal properties; environmental indicators
6. **Formats** HTML; XML
7. **Evidence status** Inspected official access and data terms. XML records were not downloaded.
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **ibu-data** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
    1. **Route** manual
    2. **Format** XML
    3. **Manual procedure** Register as an end user and download individual XML declarations for building LCA under the IBU terms.
2. **epd-faq** [IBU EPD FAQ — IBU.data digital environmental product declarations: linked page][source-003-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** IBU own-use building LCA terms
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
2. **Local storage** Permitted for own building LCA use
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
5. **Modification** Prohibited without separate agreement
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
6. **Redistribution** Third-party transfer prohibited without separate agreement
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]
7. **Obligations and conditions** Registration for XML and non-commercial building LCA own use
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1]

#### Source findings

1. **Source/version/date:** IBU.data live XML catalogue.
    1. Publisher says current published EPD data are connected to the EPD platform, with a March 2025 notice of transfer delays.
    2. page observed 2026-12-04.
2. **Entry points:** [IBU.data and terms — IBU.data digital environmental product declarations: linked page][source-003-link-1].
    1. [IBU EPD FAQ — IBU.data digital environmental product declarations: linked page][source-003-link-2].
    2. [IBU EPD example/documentation — IBU.data digital environmental product declarations: linked page][source-003-link-3].
3. **Data scope:** machine-readable manufacturer/association Environmental Product Declarations in XML for building life-cycle assessment.
    1. EPD is environmental impact data, not a promise of complete heat-transfer inputs.
    2. Some EPD records include density or thermal conductivity where product-category rules call for it. Coverage of the following remains `UNKNOWN` until the exact EPD is inspected:
        1. Specific heat.
        2. Porosity.
        3. Sorption.
        4. Optical spectra or U-factor.
    3. Keep embodied-carbon indicators separate from physical thermal properties.
4. **Access/export:** individual HTML record reading is generally possible without registration.
    1. XML downloading requires registration and an individual database query.
    2. The EPD XML format follows ILCD/INData conventions.
    3. Public software interface access is not available automatically.
    4. IBU says interested LCA tool providers should request API access.
5. **Price and data licence:** XML download is free to registered end-users for building LCA.
    1. IBU terms grant a simple, non-exclusive, non-sublicensable free right for own use.
    2. digital data may be downloaded only for building LCA and may not be changed, passed to third parties or used commercially without a separate agreement.
    3. This is not an open data licence.
    4. Registration/account was not attempted.
6. **Limits/local route:** potential source for exact building product identity and some declared physical data, but its primary purpose is EPD/LCA.
    1. Extraction into a general thermal-material library would be outside the stated allowed use unless separately agreed.

**Proposition for catalogue access and retrieval**

1. Index the IBU.data portal.
2. Record the permitted LCA purpose of the exact XML declaration.
3. Retain the source listing until permission for thermal extraction and intended storage or publication is documented.

[source-003-link-1]: https://ibu-epd.com/ibu-data-start/
[source-003-link-2]: https://ibu-epd.com/en/faq-frequently-asked-questions/
[source-003-link-3]: https://ibu-epd.com/

### Material source 004

#### 2.2 ASHRAE Handbook—Fundamentals, Chapter 26

#### Catalogue fields

1. **Publisher** ASHRAE
2. **Release** 2025
3. **Materials** building materials; insulation; timber; masonry
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat; vapour permeance
6. **Formats** HTML; PDF
7. **Evidence status** Inspected 2025 handbook chapter pages and copyright terms.
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **chapter-ip** [2025 ASHRAE Handbook—Fundamentals, Chapter 26, “Heat, Air, and Moisture Control in Building Assemblies—Material Properties”][source-004-link-1]
    1. **Route** publisher
    2. **Release** 2025
2. **chapter-si** [SI chapter — ASHRAE Handbook—Fundamentals, Chapter 26: linked page][source-004-link-2]
    1. **Route** publisher
    2. **Release** 2025
3. **handbook-subscription** [Handbook Online pricing — ASHRAE Handbook—Fundamentals, Chapter 26: linked page][source-004-link-3]
    1. **Route** manual
    2. **Format** PDF
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** ASHRAE copyright terms
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
2. **Local storage** Subscription copy/print for individual project records. Table extraction UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
5. **Modification** No grant under inspected terms
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
6. **Redistribution** Requires permission
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]
7. **Obligations and conditions** Separate permission for republication. Local transformation terms UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5]

#### Source findings

1. **Source/version/date:** [2025 ASHRAE Handbook—Fundamentals, Chapter 26, “Heat, Air, and Moisture Control in Building Assemblies—Material Properties”][source-004-link-1], observed 2026-12-04.
    1. The chapter states values are generic and not to replace manufacturer values.
2. **Properties and source conditions:** chapter scope explicitly includes density.
    1. Conductivity, resistance, heat capacity and long-wave emissivity.
    2. Air/moisture permeability.
    3. capillary water absorption.
    4. sorption isotherms.
    5. soil conductivity.
    6. Air-cavity resistance.
    7. surface films.
    8. Solar absorptance and thermal emittance.
    9. Tables cite sources and record material forms/conditions.
    10. It warns soil conductivity varies with moisture/freezing conditions and uses moisture-content ranges.
    11. Sample Table 7 gives sorption/desorption by relative humidity for named board materials and cites Kumaran (2002) or Schumacher et al. (2020).
    12. Table 8 gives soil design values with use-specific conditions.
    13. Table 10 describes cavity/surface film assumptions.
3. **Value status:** generic reference values compiled from cited publications, not manufacturer product declarations.
    1. certain tables give measured/field-data references and conditioning notes.
    2. The chapter is a range/provenance locator for scalar and HAMT candidates.
    3. It does not expose a product-file export format or API in the public chapter.
4. **Access/price:** current 2025 chapter page is publicly readable in browser.
    1. Handbook Online is a one-year subscription.
    2. Current Handbook page lists US$342/year nonmembers and US$77/year members/student members, while its FAQ separately lists US$315/$230/$54.
    3. This is a live price discrepancy.
    4. Exact checkout pricing is `UNKNOWN` until an order page confirms it.
    5. No registration or purchase occurred.
    6. PDF/bookstore access is also listed.
5. **Copyright/licence:**
    1. ASHRAE terms identify site content as copyright-protected and do not grant rights for:
        1. Modify.
        2. Publish.
        3. Transmit.
        4. Transfer.
        5. Create derivatives or exploit content.
    2. Online subscription offers copy/print functions for individual project records.
    3. No licence to ingest full tables into a redistributed material catalogue or software was found.
    4. Local extraction/transform permission for private simulation use is not unambiguously specified.
    5. external redistribution or database republication requires permission.
    6. This is not an open data licence.
6. **Limits:**
    1. Generic building-material and HAMT values are documented for:
        1. Boards.
        2. Insulation.
        3. Masonry.
        4. Soil.
        5. Air spaces.
    2. cited primary study/standard records must be followed for case-specific measured conditions.
7. **Additional inspected links:** [SI chapter — ASHRAE Handbook—Fundamentals, Chapter 26: linked page][source-004-link-2].
    1. [Handbook Online pricing — ASHRAE Handbook—Fundamentals, Chapter 26: linked page][source-004-link-3].
    2. [pricing FAQ — ASHRAE Handbook—Fundamentals, Chapter 26: linked page][source-004-link-4].
    3. [copyright terms — ASHRAE Handbook—Fundamentals, Chapter 26: licence or use-conditions page][source-004-link-5].
    4. The original entry links the inch-pound chapter.
    5. Units follow the edition and table headings.

**Proposition for catalogue access and retrieval**

1. Obtain the authorized edition and Chapter 26 access.
2. Capture the precise table, row, temperature and moisture basis for each requested property.
3. Use a reviewed transcription only within documented permissions.

[source-004-link-1]: https://handbook.ashrae.org/Handbooks/F25/IP/F25_Ch26/F25_Ch26_ip.aspx
[source-004-link-2]: https://handbook.ashrae.org/Handbooks/F25/SI/F25_Ch26/F25_Ch26_si.aspx
[source-004-link-3]: https://www.ashrae.org/technical-resources/publications-library/ashrae-handbook/ashrae-handbook-online
[source-004-link-4]: https://www.ashrae.org/technical-resources/ashrae-handbook/ashrae-handbook-online-faq
[source-004-link-5]: https://www.ashrae.org/terms-of-use/

### Material source 028

#### 2.3 DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2

#### Catalogue fields

1. **Publisher** DIGITAL.CSIC; IETcc
2. **Release** 2
3. **Materials** ceramic tile; façade; pavement
4. **Grades** PIETRO_WHITE_ ANTI_SLIP; 1_1_ZFPZ
5. **Properties** visible reflectance; solar reflectance; visible absorptance; solar absorptance; emittance; emissivity
6. **Formats** CSV; XLSX; PDF; TXT
7. **Evidence status** Inspected repository record, DataCite metadata and a source CSV record.
8. **Original acquisition** CSV streamed for inspection. No local original retained.

#### Resource routes

1. **dataset** [DIGITAL.CSIC handle 10261/438758][source-028-link-1]
    1. **Route** publisher
    2. **Release** 2
2. **csv** [CSV source file — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: CSV data file][source-028-link-4]
    1. **Route** direct
    2. **Release** 2
    3. **Filename** UrbanMaterials_ThermoOpticalProperties_2026-07_v2.csv
    4. **Format** CSV
3. **spreadsheet** [DIGITAL.CSIC handle 10261/438758][source-028-link-1]
    1. **Route** manual
    2. **Release** 2
    3. **Filename** UrbanMaterials_ThermoOpticalProperties_2026-07_v2.xlsx
    4. **Format** XLSX
    5. **Manual procedure** Select the spreadsheet on the repository record.
4. **datasheet** [DIGITAL.CSIC handle 10261/438758][source-028-link-1]
    1. **Route** manual
    2. **Release** 2
    3. **Format** PDF
    4. **Manual procedure** Select the PDF datasheet on the repository record.
5. **readme** [DIGITAL.CSIC handle 10261/438758][source-028-link-1]
    1. **Route** manual
    2. **Release** 2
    3. **Filename** README.txt
    4. **Format** TXT
    5. **Manual procedure** Select README.txt on the repository record.

#### Data licence findings

1. **Data licence** CC BY-NC-SA 4.0
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
2. **Local storage** Permitted for non-commercial use with attribution
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
3. **Conversion** Permitted for non-commercial use with attribution
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
4. **Calculation** Permitted for non-commercial use with attribution
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
5. **Modification** Non-commercial adaptation under CC BY-NC-SA 4.0
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
6. **Redistribution** Non-commercial redistribution under CC BY-NC-SA 4.0
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]
7. **Obligations and conditions** Attribution and share alike for distributed adaptations. Commercial reuse outside grant
    1. **Scope** DIGITAL.CSIC dataset version 2 deposited files
    2. **Evidence** [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3]

#### Source findings

1. **Publisher/version and primary record.** The primary repository record is [DIGITAL.CSIC handle 10261/438758][source-028-link-1], DOI [10.20350/DIGITALCSIC/22640][source-028-link-2], “Database of visible reflectance, solar reflectance and emissivity of urban materials (Version 2),” issued July 2026 and available 2026-07-10.
    1. The issuing research body is IETcc-CSIC (Instituto de Ciencias de la Construcción Eduardo Torroja, Spanish National Research Council).
    2. The DataCite DOI API and repository HTML/file list were read 2026-12-04.
2. **Data licence and price.** The repository HTML and DataCite DOI metadata identify CC BY-NC-SA 4.0: [licence text — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: licence or use-conditions page][source-028-link-3].
    1. The DIGITAL.CSIC item is listed open access with no fee shown. Directly accessible files:
        1. CSV.
        2. XLSX.
        3. PDF.
        4. README.
    2. Local storage and non-commercial calculation/conversion are allowed with attribution.
    3. distributed adaptations must use the same licence.
    4. Commercial reuse is not granted by this licence.
    5. The dataset licence applies to these deposited files, not to the underlying standards or equipment manuals.
3. **Properties, units and sample.** Version 2 has 236 commercial façade, roof and pavement materials.
    1. The repository description includes product/manufacturer identifiers.
    2. composition/application/format.
    3. sample dimensions [mm] and weight [kg].
    4. appearance.
    5. Visible and solar reflectance and absorptance.
    6. directional thermal emittance at 20° and 60°.
    7. hemispherical thermal emittance; and CIE L*a*b* colour coordinates.
    8. Optical fractions and emittance are dimensionless.
    9. colour coordinates are dimensionless.
    10. The CSV uses semicolon field delimiters and decimal commas.
    11. It records means and standard deviations for each measured sample.
    12. These point-to-point standard deviations are not a stated complete measurement uncertainty budget.
4. **Method and test conditions.** One sample per product was tested.
    1. Reflectance spectra cover 380–1,700 nm with fibre-optic equipment.
    2. façade/roof samples used a tungsten-halogen source, integrating sphere and two spectrometers.
    3. pavement-only samples used a tungsten-halogen lamp with colour-equalizing filter and fibre-optic reflectance probe.
    4. Probe angle is 90° for non-glossy samples and 45° for glossy samples.
    5. Spectra were sampled at multiple points across each specimen.
    6. Visible/solar reflectance and absorptance are calculated using UNE EN 410:2011 procedures.
    7. because the samples are classified opaque, absorptance is 1 minus the corresponding reflectance.
    8. Colour coordinates follow UNE-EN ISO/CIE 11664-4:2020.
    9. An ET-100 emissometer measures directional-hemispherical reflectance at incidence angles 20° and 60° across six wavelength intervals spanning 1.5–21 µm.
    10. It calculates directional emittance E20/E60 and derives hemispherical total emittance EH from the 20° measurements.
    11. The repository descriptions do not state a temperature or a numerical instrument uncertainty.
5. **Direct files and local route.** The item lists `UrbanMaterials_ThermoOpticalProperties_2026-07_v2.csv`, `UrbanMaterials_ThermoOpticalProperties_2026-07_v2.xlsx` (5.53 MB), a PDF datasheet and `README.txt`.
    1. The [CSV source file — DIGITAL.CSIC/IETcc urban thermo-optical material dataset, version 2: CSV data file][source-028-link-4] was streamed through memory for a header/first-row inspection.
    2. It was not saved.
    3. Single example CSV record:
        1. Identifier: `1_1_ZFPZ`.
        2. Manufacturer: ROSA_GRES.
        3. Product: PIETRO_WHITE_ ANTI_SLIP.
        4. Material/application: ceramic façade/pavement tile.
    4. Visible reflectance 0.482 (sample SD 0.031).
    5. Solar reflectance 0.506 (SD 0.024).
    6. Visible absorptance 0.518 (SD 0.031).
    7. Solar absorptance 0.494 (SD 0.024).
    8. E20 0.913 (SD 0.003).
    9. E60 0.861 (SD 0.004).
    10. EH 0.858 (SD 0.002).
    11. Sample size 625×310×8 mm and weight 3.86 kg.
    12. The CSV delimiter and decimal notation must be preserved during import.
6. **Access and evidence status.** `Inspected`: primary DIGITAL.CSIC repository page, DataCite DOI metadata/rights/method descriptions, file list, and one CSV header/record.
    1. The 236-row CSV was streamed and parsed in memory.
    2. No output data file was retained.
    3. This dataset is a direct match for surface solar/visible reflectance/absorptance and thermal emissivity, with angular and wavelength basis documented.
    4. It does not provide conductivity, density or specific heat.

**Proposition for catalogue access and retrieval**

1. Obtain the exact DIGITAL.CSIC version 2 CSV and preserve decimal commas and semicolon delimiter in the original.
2. Record specimen and method.
3. Keep CC BY-NC-SA derivatives out of any deployment whose terms are incompatible.

[source-028-link-1]: https://digital.csic.es/handle/10261/438758
[source-028-link-2]: https://doi.org/10.20350/DIGITALCSIC/22640
[source-028-link-3]: https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode
[source-028-link-4]: https://digital.csic.es/bitstream/10261/438758/2/UrbanMaterials_ThermoOpticalProperties_2026-07_v2.csv

## 3. Paid proprietary material data sources

### Material source 005

#### 3.1 TU Dresden Institute of Building Climatology DELPHIN material database and `.m6` material file format

#### Catalogue fields

1. **Publisher** TU Dresden Institute of Building Climatology (IBK)
2. **Release** 6.0 (file specification)
3. **Materials** hygrothermal building materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat; moisture storage; vapour permeability
6. **Formats** M6; PDF
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **file-specification** [official DELPHIN material file format specification][source-005-link-1]
    1. **Route** direct
    2. **Release** 6.0
    3. **Format** PDF
2. **software-download** [current DELPHIN downloads and licence conditions][source-005-link-2]
    1. **Route** publisher
3. **database-tutorial** [DELPHIN material database tutorial][source-005-link-3]
    1. **Route** direct
    2. **Filename** Tutorial_1_D6_en.pdf
    3. **Format** PDF
4. **material-files** [current DELPHIN downloads and licence conditions][source-005-link-2]
    1. **Route** manual
    2. **Format** M6
    3. **Manual procedure** Obtain the software and customer-specific licence file, then locate the named material file.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** TU Dresden Institute of Building Climatology (IBK) material file format specification, version 6.0.
    1. report by Stefan Vogelsang, Heiko Fechner and Andreas Nicolai.
    2. published circa 2013.
    3. DELPHIN desktop software page checked 2026-12-04.
    4. latest listed software page stated DELPHIN 6.1.8 on 2026-10-27.
2. **Direct sources:** [official DELPHIN material file format specification][source-005-link-1].
    1. [current DELPHIN downloads and licence conditions][source-005-link-2].
    2. [DELPHIN material database tutorial][source-005-link-3].
    3. [documentation and tutorials — TU Dresden Institute of Building Climatology DELPHIN material database and `.m6` material file format: linked page][source-005-link-4].
3. **Families/units:**
    1. DELPHIN `.m6` files encode:
        1. Identifiers.
        2. Provider and data owner.
        3. Source/signature URL.
        4. Data-sheet URL.
        5. Categories.
        6. Storage and transport base parameters.
        7. Material functions.
    2. Function families include moisture storage, moisture transport, heat transport and air transport.
    3. DELPHIN material functions can include:
        1. Density.
        2. Porosity.
        3. Sorption.
        4. Vapour and liquid transport.
        5. Temperature/moisture dependent heat conductivity.
        6. Heat storage.
    4. Exact units follow field definitions and functions in the specification.
4. **Conditions/method/uncertainty:** individual records may identify measured/source materials, but each file must be checked.
    1. format supports functions, does not certify values.
    2. From the actual `.m6` record or linked report, record:
        1. Test method.
        2. Specimen.
        3. Condition.
        4. Uncertainty.
5. **Format/local route:** `.m6` plain-text material file, uniquely named by material and ID.
    1. Tutorial says importing a material creates a reference to a material file.
    2. If a valid software/data permission exists, save the `.m6` file and source metadata and parse the named functions.
    3. do not infer missing coefficients.
6. **Price/data terms:** software downloads require a customer-specific licence file provided after order.
    1. products/add-ons are not freely available.
    2. Software download does not prove independent permission to copy/redistribute database data.
    3. Price not stated on the viewed page.
    4. These individual material-data terms remain `UNKNOWN`:
        1. Material data.
        2. Storage.
        3. Conversion.
        4. Calculations.
        5. Modification.
        6. Redistribution.
7. **Evidence status:** `Inspected` format specification/tutorial and current software licensing page.
    1. No material database dump or material record acquired.

**Proposition for catalogue access and retrieval**

1. Request the authorized DELPHIN export and pin the .m6 format version.
2. Map curves and scalar values with units and measurement conditions.
3. Review each dataset's rights before storing or publishing converted records.

[source-005-link-1]: https://tud.qucosa.de/api/qucosa%3A27249/attachment/ATT-0/
[source-005-link-2]: https://bauklimatik-dresden.de/software/delphin/delphin-download-lizenz/
[source-005-link-3]: https://bauklimatik-dresden.de/delphin/2nd/doc/Tutorial_1_D6_en.pdf
[source-005-link-4]: https://bauklimatik-dresden.de/en/software/delphin/documentation/

### Material source 006

#### 3.2 Fraunhofer IBP WUFI material database and laboratory data services

#### Catalogue fields

1. **Publisher** Fraunhofer Institute for Building Physics (IBP)
2. **Release** UNKNOWN
3. **Materials** hygrothermal building materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; heat capacity; moisture storage; vapour permeability; liquid transport
6. **Formats** XML; PDF
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **wufi-faq** [WUFI material data and access FAQ][source-006-link-1]
    1. **Route** publisher
2. **material-database** [database content and data inclusion conditions/fees][source-006-link-2]
    1. **Route** publisher
3. **xml-import-guide** [WUFI material `.xml` import procedure][source-006-link-3]
    1. **Route** direct
    2. **Filename** How-to-import-an-xml-file.pdf
    3. **Format** PDF
4. **laboratory-services** [Fraunhofer IBP measured moisture-property services][source-006-link-4]
    1. **Route** publisher
5. **free-software** [free versions and restrictions][source-006-link-6]
    1. **Route** publisher
6. **material-xml** [WUFI material data and access FAQ][source-006-link-1]
    1. **Route** manual
    2. **Format** XML
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** Fraunhofer Institute for Building Physics (IBP) WUFI.
    1. database revision is part of the installed WUFI version and no database-wide version was stated in the pages inspected.
    2. Checked 2026-12-04.
2. **Direct sources:** [WUFI material data and access FAQ][source-006-link-1].
    1. [database content and data inclusion conditions/fees][source-006-link-2].
    2. [WUFI material `.xml` import procedure][source-006-link-3].
    3. [Fraunhofer IBP measured moisture-property services][source-006-link-4].
3. **Families/units:** broad building material database.
    1. WUFI material fields depend on material type and model. Documented fields include:
        1. Dry density.
        2. Specific heat.
        3. Dry thermal conductivity.
        4. Moisture storage/sorption functions.
        5. Vapour diffusion.
        6. Capillary absorption/transport.
        7. Porosity.
        8. Surface solar absorptivity/long-wave emissivity.
    2. The IBP moisture laboratory lists:
        1. Vapour diffusion.
        2. Capillary absorption.
        3. Sorption reference moisture.
        4. Transport coefficients.
        5. Bulk/true density.
        6. Porosity.
        7. Dimensional changes.
    3. The WUFI database may hold measured data and data prepared from independent laboratories.
4. **Conditions/method/uncertainty:** material requirements depend on material type.
    1. IBP says data must derive from institute measurements or independent laboratory certificate (preferably accredited).
    2. For surface SW absorptivity, listed representative spectral range is 300–2,500 nm.
    3. long-wave emissivity is near 10 μm and ambient temperature, preferably hemispherical.
    4. Per-record method and uncertainty must be read from its report.
5. **Format/local route:** WUFI user material datasets export/import in XML.
    1. official procedure requires a valid full WUFI version for online-shop data and adds XML into the user database.
    2. If authorized, preserve XML and report, parse curves/units, and map compatible fields.
    3. Do not confuse WUFI software material data with a public general-purpose CSV catalogue.
6. **Price/access/data terms:** software is commercial.
    1. FAQ says user can edit/add/save in full versions.
    2. It offers material-data quotes.
    3. Current public WUFI database data are not openly downloadable as a general file.
    4. Published WUFI fees concern submitting a new material, rather than buying existing data:
        1. Preparation/plausibility: €300–€1,800.
        2. Admission: €500/material.
        3. Revision: possible additional costs.
        4. Extra language: €200 per extra language.
    5. radiation coefficients price on request.
    6. The page says the data is measured/verified or derived from independent laboratory measurements but does not state external redistribution licence for each entry.
    7. Storage/conversion/calculation/modification/redistribution rights `UNKNOWN` pending entry licence.
    8. Do not misreport the submission fee as a user download fee.
7. **Evidence status:** `Inspected` FAQ, official WUFI terms/fees, XML workflow, IBP measurement scope.
    1. Record-level database access is software/licence gated.
8. **Additional commercial-access findings from the second source search**
9. **Source/version/date:** WUFI material database and WUFI software family.
    1. Current public pages observed 2026-12-04.
    2. The import guide mentions WUFI Pro 6.
    3. Current version of database entries varies by installed software and source catalogue.
10. **Entry points:** [material database entry requirements and evidence basis][source-006-link-5].
    1. [XML import guide — Fraunhofer IBP WUFI material database and laboratory data services: PDF document][source-006-link-3].
    2. [free versions and restrictions][source-006-link-6].
    3. [service overview — Fraunhofer IBP WUFI material database and laboratory data services: linked page][source-006-link-7].
11. **Families/properties:**
    1. WUFI material folders include:
        1. Fraunhofer IBP Concrete and Screeds.
        2. Green and Gravel Roofs.
        3. Insulating Materials.
        4. Masonry Bricks.
        5. Membranes.
        6. Mortar and Plaster.
        7. Natural Stone.
        8. Wooden Materials.
        9. Boards.
    2. also generic materials and partner/source databases.
    3. The material database is structured for hygrothermal simulation and its interface includes a “Hygrothermal Functions” view.
    4. The specific values vary by material.
    5. detailed property columns require individual record inspection.
12. **Value status/conditions:** IBP says database records include its in-house measured and reviewed datasets, plus datasets it compiles from independent testing-body measurements.
    1. It asks for measurement values from IBP or independent test certificates for additions.
    2. This supports a measured/tested/declaration evidence distinction, but it does not mean every library record has identical provenance.
    3. Record, specimen and test method must be inspected.
13. **Files/identifiers/local-use route:** WUFI material datasets can be imported/exported as XML.
    1. an XML dataset can be put in a user-defined database.
    2. The guide says full-version owners can download new, unpublished data from online shop “Material data / My orders” after login.
    3. That route uses an account, so it was not accessed.
    4. Local XML conversion is possible within the software.
    5. an independent non-WUFI parser's rights are not specified.
14. **Access/price:** free WUFI Light non-commercial license is limited to 4 weeks.
    1. free WUFI Plus/Passive are limited to one year, thermal-only and limit user-defined entries and export.
    2. WUFI ORNL free version is restricted to non-commercial purposes.
    3. Full product pricing not captured.
    4. Exact separately sold material dataset price unknown.
15. **Data licence, distinct from software:** WUFI software licences govern software.
    1. No general open data licence for the WUFI material catalogue was found.
    2. XML access and any commercial reuse/redistribution rights remain `UNKNOWN` unless a specific material order/license says otherwise.
    3. Do not equate no-cost software with open material data.
16. **Limits:** WUFI has documented building-product hygrothermal material catalogues, but full material data/export access may require paid full software/account or a paid order.
    1. It may include third-party libraries.
    2. Each source and record terms must be distinguished.
    3. The no-cost versions limit moisture calculations, database entries and export.

**Proposition for catalogue access and retrieval**

1. Identify the WUFI edition, exact record and authorized XML export or paid data delivery.
2. Record the original function axes and units.
3. Review the material record's reuse terms separately from software access.

[source-006-link-1]: https://wufi.de/en/service/faq/
[source-006-link-2]: https://wufi.de/en/service/service/wufi-database/
[source-006-link-3]: https://wufi.de/en/wp-content/uploads/sites/11/How-to-import-an-xml-file.pdf
[source-006-link-4]: https://www.ibp.fraunhofer.de/en/expertise/hygrothermics/hygrothermal-materials-system-testing/moisture-related-properties.html
[source-006-link-5]: https://wufi.de/de/service/dienstleistungen/wufi-materialdatenbank/
[source-006-link-6]: https://wufi.de/en/service/free-wufi-versions/
[source-006-link-7]: https://wufi.de/en/service/service/

### Material source 007

#### 3.3 Standards and priced institutional publications: ISO 10456:2007

#### Catalogue fields

1. **Publisher** International Organization for Standardization (ISO)
2. **Release** ISO 10456:2007, edition 3
3. **Materials** building materials; insulation
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; thermal resistance; design values
6. **Formats** PDF
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **standard** [official ISO publication and preview][source-007-link-1]
    1. **Route** manual
    2. **Release** ISO 10456:2007, edition 3
    3. **Format** PDF
    4. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** International Organization for Standardization (ISO), ISO 10456:2007, edition 3, published 2007-12, last reviewed and confirmed 2023.
    1. Current ISO page says it remains current and at stage “to be revised.” Checked 2026-12-04.
2. **Direct source/price:** [official ISO publication and preview][source-007-link-1].
    1. official page listed CHF 135 for PDF at retrieval.
    2. Preview is available.
    3. complete standard requires purchase.
3. **Coverage:** procedures for declared/design thermal values and conversions for temperature/moisture, and tabulated design data for common thermally homogeneous building products.
    1. relevant design ambient temperatures −30 to +60 °C.
    2. moisture/temperature conversion coefficients are stated valid at mean temperatures 0–30 °C.
4. **Format/route:** standard PDF and preview.
    1. Use as method/source and preserve clause/table row.
    2. It is not a downloadable unrestricted dataset.
    3. Any extracted ISO record needs:
        1. Material class.
        2. Table/row.
        3. Declared/design status.
        4. Conversion condition.
5. **Licence/terms:** ISO copyright.
    1. Preview and sale do not grant rights to reproduce, convert and redistribute tables.
    2. Copyright and redistribution terms require purchase/EULA confirmation.
    3. Local calculation from purchased values versus republishing extracted tables are distinct uses.
    4. permissions not inferred.
6. **Evidence status:** `Inspected` official abstract, current status, preview and current list price.
    1. full text not purchased or accessed.

**Proposition for catalogue access and retrieval**

1. Obtain access to the authorized ISO edition and applicable tables.
2. Record material class, density range and declared or design conditions.
3. Require explicit permission for any product catalogue extraction or distribution.

[source-007-link-1]: https://www.iso.org/standard/40966.html

### Material source 008

#### 3.4 MatWeb, MatWeb LLC

#### Catalogue fields

1. **Publisher** MatWeb LLC
2. **Release** UNKNOWN
3. **Materials** metals; polymers; ceramics
4. **Grades** UNKNOWN
5. **Properties** UNKNOWN
6. **Formats** HTML; ETBX; CAE export
7. **Evidence status** Inspected membership and terms pages. No individual material record was opened.
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **classic-search** [MatWeb classic search — MatWeb, MatWeb LLC: linked page][source-008-link-1]
    1. **Route** publisher
2. **premium-registration** [premium registration/pricing — MatWeb, MatWeb LLC: linked page][source-008-link-3]
    1. **Route** publisher
3. **material-export** [export help — MatWeb, MatWeb LLC: linked page][source-008-link-4]
    1. **Route** manual
    2. **Manual procedure** Use the supported export for the account and selected records within the documented terms.

#### Data licence findings

1. **Data licence** Limited MatWeb data licence
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
2. **Local storage** Up to 500 materials on one personal computer
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
3. **Conversion** Internal use under the MatWeb terms. Derived-data redistribution UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
4. **Calculation** Internal use under the MatWeb terms. Derived-data redistribution UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
5. **Modification** Permitted for own or internal business purposes
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
6. **Redistribution** Source-data redistribution and third-party access prohibited. Derived-data redistribution UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]
7. **Obligations and conditions** Personal, non-transferable. No mass export or AI/ML training
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5]

#### Source findings

1. **Source/version/date:** MatWeb online materials-property database.
    1. live public pages, observed 2026-12-04.
    2. Its membership page describes a database and data export features.
    3. No numbered data edition was exposed in the inspected pages.
2. **Entry points and accessible record:** [MatWeb classic search — MatWeb, MatWeb LLC: linked page][source-008-link-1].
    1. [membership benefits — MatWeb, MatWeb LLC: linked page][source-008-link-2].
    2. [premium registration/pricing — MatWeb, MatWeb LLC: linked page][source-008-link-3].
    3. [export help — MatWeb, MatWeb LLC: linked page][source-008-link-4].
    4. [license terms — MatWeb, MatWeb LLC: licence or use-conditions page][source-008-link-5].
    5. Search results identify material sheets, but no particular MatWeb record was opened in this session.
    6. concrete value evidence is therefore `NOT INSPECTED`.
3. **Families/properties:** broad engineering materials database with polymer, metal and other material property sheets.
    1. premium page advertises more than 1,000 searchable property criteria, and the SolidWorks help says its collection has more than 195,000 data sheets.
    2. This is general engineering coverage, not evidence that building products or moisture/spectral properties are complete.
4. **Value status/conditions:** individual records may mix supplier-reported, standard/handbook and generic values.
    1. The public pages inspected did not establish the provenance, test methods, temperature/moisture conditions or uncertainty of any specific thermal value.
    2. Record-level evaluation is required.
5. **Files, identifiers and local-use route:** Material sheets are identified by their MatWeb record/material names.
    1. MatWeb Premium supports FEA/CAD export including ETBX and formats for products such as:
        1. SolidWorks.
        2. ANSYS.
        3. ALGOR.
        4. COMSOL.
    2. registration benefit page lists ETBX.
    3. The practical authorized route is a user-selected individual record and offered export under the chosen account's data licence.
    4. This search did not register or access premium exports.
    5. No public bulk API was verified.
6. **Access/price:** public classic search does not require registration according to membership page.
    1. premium page currently displayed US$99.95/year.
    2. Registration page contains an account/payment flow.
    3. No account was made.
7. **Data licence, distinct from software:** MatWeb's terms grant a personal, limited, non-transferable licence for personal/business use and storage of subsets on one personal computer up to 500 materials.
    1. Internal modification/reproduction is allowed only for personal or internal business purposes.
    2. sale, redistribution, third-party access and mass export are prohibited.
    3. The terms also bar AI/ML training.
    4. These are database-content terms, not an open data licence.
    5. Data modifications for an internal simulator are conditionally described as permitted, but external redistribution of source data is not.
    6. Any derived simulator content/data redistribution remains `UNKNOWN` under these terms.
8. **Limits/uncertainty:** the terms limit a personal database to 500 materials and downloaded material count to 500.
    1. No systematic catalogue-building or bulk harvest is permitted.
    2. Premium export availability is documented, but its applicability to each field and exact file schema were not inspected.
    3. Before assignment, check these product-sheet details:
        1. Title.
        2. Formulation.
        3. Source.
        4. Test conditions.

**Proposition for catalogue access and retrieval**

1. Confirm the exact MatWeb grade and membership export terms.
2. Use an authorized export or a cited manual workflow where permitted.
3. Preserve measurement basis and prevent a grade match by name alone.

[source-008-link-1]: https://www.matweb.com/search/QuickText.aspx
[source-008-link-2]: https://www.matweb.com/membership/benefits.aspx
[source-008-link-3]: https://www.matweb.com/membership/regstart.aspx
[source-008-link-4]: https://matweb.com/folders/ListFolders.aspx
[source-008-link-5]: https://www.matweb.com/reference/terms.aspx

### Material source 009

#### 3.5 Total Materia Horizon, Total Materia AG

#### Catalogue fields

1. **Publisher** Total Materia AG
2. **Release** UNKNOWN
3. **Materials** metals; alloys
4. **Grades** UNKNOWN
5. **Properties** density; thermal conductivity; specific heat; mechanical properties
6. **Formats** CAE export
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **product** [product information — Total Materia Horizon, Total Materia AG: linked page][source-009-link-4]
    1. **Route** publisher
2. **material-export** [Horizon export documentation — Total Materia Horizon, Total Materia AG: linked page][source-009-link-2]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** Non-transferable without written approval
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
2. **Local storage** Supported exports for account use. Systematic saving prohibited
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]
7. **Obligations and conditions** 2,000 viewed pages per month per licence. Automated gathering prohibited
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1]

#### Source findings

1. **Source/version/date:** Total Materia Horizon online material data and CAE exporter.
    1. Public documentation and terms observed 2026-12-04.
    2. The product/version identifier of any current licensed database was not available without an account.
2. **Entry points:** [Terms of use — Total Materia Horizon, Total Materia AG: licence or use-conditions page][source-009-link-1].
    1. [Horizon export documentation — Total Materia Horizon, Total Materia AG: linked page][source-009-link-2].
    2. [FAQ — Total Materia Horizon, Total Materia AG: linked page][source-009-link-3].
    3. [product information — Total Materia Horizon, Total Materia AG: linked page][source-009-link-4].
3. **Families/properties:** broad materials records and referenced property data for engineering.
    1. exporter documentation lists generic XML and Excel and CAE formats.
    2. The inspected Total Materia page leaves coverage unestablished for:
        1. Moisture.
        2. Sorption.
        3. Spectral optics or shade fabrics.
    3. Exact available properties depend on material record and subscribed module.
4. **Value status/conditions:** sourced/referenced material properties are presented in database records.
    1. No specific thermal record or source-reference cell was inspected.
    2. The terms disclaim warranties including data accuracy and standardized performance.
    3. Recover the following for each Total Materia record:
        1. Temperature.
        2. Condition.
        3. Uncertainty.
        4. Provenance.
5. **Files/identifiers/local-use route:** exporter is accessed from a material page, permits selected values and produces more than 25 documented formats, including XML, Excel and formats for several named CAE packages.
    1. Route is record selection → field selection → export within an authorized license.
    2. Terms prohibit systematic manual or automated harvesting, scraping and bots; therefore no independent bulk extraction route is authorized by the inspected terms.
6. **Access/price:** vendor says free trial/test accounts vary by product.
    1. paid subscriptions generally have a one-year minimum.
    2. Exact price is `UNKNOWN` from public pages inspected.
    3. No trial/account was requested.
7. **Data licence, distinct from software:** license is non-transferable without written approval.
    1. Terms set a fair-usage ceiling of 2,000 viewed pages/month/license and forbid systematic manual saving or automated gathering.
    2. No onward data redistribution right was found.
    3. The product software and database are licensed.
    4. These terms are not an open data licence.
    5. Local use within a named account is possible through supported exports but no permission to redistribute extracted properties is established.
8. **Limits/uncertainty:** candidate value for temperature-dependent engineering properties and interoperability, but suitability for building thermal and HAMT values is not confirmed.
    1. Relevant public evidence is feature documentation, not a sampled material dataset.
    2. Data row conditions, sources and product version need inspection after lawful access.

**Proposition for catalogue access and retrieval**

1. Confirm the Total Materia subscription and selected record export rights.
2. Preserve grade, temperature dependence and dataset ID.
3. Load only exported fields the intended use permits.

[source-009-link-1]: https://www.totalmateria.com/terms-of-use/
[source-009-link-2]: https://docs.totalmateria.com/material-console/export
[source-009-link-3]: https://www.totalmateria.com/en-us/faq/
[source-009-link-4]: https://www.totalmateria.com/

### Material source 010

#### 3.6 JAHM Material Property Database (MPDB), JAHM Software, Inc.

#### Catalogue fields

1. **Publisher** JAHM Software, Inc.
2. **Release** UNKNOWN
3. **Materials** elements; non-element engineering materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat; emissivity; permeability; refractive index
6. **Formats** tabular data; Excel equation; C/C++; Fortran; C#; Python; SOLIDWORKS; Abaqus
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **mpdb-product** [MPDB product overview — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-1]
    1. **Route** publisher
2. **order** [order page — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-3]
    1. **Route** publisher
3. **demo** [free demo — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-4]
    1. **Route** publisher
4. **material-export** [README and export instructions][source-010-link-5]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** MPDB desktop application and material-property dataset.
    1. Current product/price pages observed 2026-12-04.
    2. A licence PDF identifies terms effective for licensees accepting on or after 2014-09-05.
    3. No release number was established by the public pages inspected.
2. **Entry points and public sample:** [MPDB product overview — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-1].
    1. [properties/materials and prices — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-2].
    2. [order page — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-3].
    3. [free demo — JAHM Material Property Database (MPDB), JAHM Software, Inc.: linked page][source-010-link-4].
    4. [README and export instructions][source-010-link-5].
    5. [software licence — JAHM Material Property Database (MPDB), JAHM Software, Inc.: PDF document][source-010-link-6].
    6. Demo documentation states element data are free.
    7. non-element demo properties are randomly multiplied and must not be used.
    8. No building product sample was retrieved.
3. **Families/properties:**
    1. The JAHM product overview states over 20,000 materials, 240,000 data curves and 45 properties. Listed temperature-dependent property examples:
        1. Thermal conductivity.
        2. Density.
        3. Specific heat.
        4. Emissivity.
        5. Permeability.
        6. Refractive index.
        7. Other properties are also stated; exact availability varies by material.
    2. Exact property availability varies by material.
    3. This is temperature-dependent general materials coverage.
    4. No building-material hygrothermal sorption model coverage was established.
4. **Value status/conditions:** records provide property-versus-temperature curves.
    1. README allows conditions/orientations and notes that some source data are representative supplier values with material-specific variation.
    2. The README says values in the source database have references for non-elements in licensed product.
    3. orientation-dependent complete CAE files may require manual preparation.
    4. Conditions and uncertainty are record-specific.
    5. No numerical thermal material row was inspected.
5. **Files/identifiers/local-use route:**
    1. The JAHM application writes curves in these formats:
        1. Tabular data.
        2. Excel equation.
        3. C/C++ function/subroutine.
        4. FORTRAN function/subroutine.
        5. C# function/subroutine.
        6. Python function/subroutine.
    2. direct formats for SOLIDWORKS and Abaqus are documented.
    3. README also documents direct import of a data file into Abaqus.
    4. Data identifiers include material name and property, with phase/condition and orientation/condition fields.
    5. This is a practical local route after purchase: select material and property, choose temperature/units and export tabular/formatted data.
    6. No stand-alone open data-file download was found.
6. **Access/price:** free demo includes full element data and invalid/randomized non-element data.
    1. The inspected JAHM order page lists these perpetual-licence prices:
        1. One licence: US$695.
        2. 3–5 licences: US$520 each.
        3. 6–10 licences: US$450 each.
        4. More than 10 licences: US$420 each.
    2. page says no annual charge.
    3. The order page uses third-party checkout.
    4. No purchase occurred.
    5. Academic price shown on product overview differs (US$300 per license for 1–2 and lower tiers).
    6. eligibility requires university purchase order.
7. **Data licence, distinct from software:** published licence grants a perpetual, non-exclusive, non-transferable limited right to install and use the software for a single user, with restrictions on distribution, hosting, derivative work and source-code reverse engineering.
    1. The inspected agreement is chiefly a software licence.
    2. The public pages did not clearly grant blanket rights to extract, redistribute or republish the database curves.
    3. Keep data-export/third-party use permission `UNKNOWN` pending the actual license/order terms.
    4. User-added local datasets are supported by the software.
8. **Limits/uncertainty:** highly relevant for temperature dependence, but source-page access and usable materials data require the paid program.
    1. JAHM coverage remains unestablished for:
        1. Construction-product optical properties.
        2. Solar glazing systems.
        3. Air cavities or moisture sorption curves.
    2. Demo non-element numerical values are explicitly not usable.

**Proposition for catalogue access and retrieval**

1. Confirm JAHM database edition, licence, exact record and export format.
2. Keep each temperature-dependent series and its conditions.
3. Review required permissions before using records outside the licensed environment.

[source-010-link-1]: https://www.jahm.com/
[source-010-link-2]: https://www.jahm.com/about_mpdb.html
[source-010-link-3]: https://www.jahm.com/order.html
[source-010-link-4]: https://www.jahm.com/demo_version.html
[source-010-link-5]: https://www.jahm.com/pdfs/README.html
[source-010-link-6]: https://www.jahm.com/pdfs/MPDB_license.pdf

### Material source 011

#### 3.7 CIBSE Knowledge Portal and guidance

#### Catalogue fields

1. **Publisher** CIBSE
2. **Release** UNKNOWN
3. **Materials** building materials; assemblies
4. **Grades** UNKNOWN
5. **Properties** thermal design data; thermal properties
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **publications** [publications/portal — CIBSE Knowledge Portal and guidance: linked page][source-011-link-2]
    1. **Route** manual
    2. **Format** PDF
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **knowledge-faq** [Knowledge FAQ — CIBSE Knowledge Portal and guidance: linked page][source-011-link-1]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** CIBSE site and publication copyright terms
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
2. **Local storage** Own-use download/copy. Table storage terms UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
6. **Redistribution** FAQ prohibits emailing PDFs or extracted text. Derived-data redistribution UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]
7. **Obligations and conditions** Site reproduction conditions include accuracy and source/copyright attribution. Third-party material requires permission
    1. **Scope** Material data reported in this source entry
    2. **Evidence** [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3]

#### Source findings

1. **Source/version/date:** CIBSE Engineering Guidance / Knowledge Portal.
    1. live pages observed 2026-12-04.
    2. Public pages describe current guidance, including Guide A, but the relevant paid edition and pages were not downloaded.
2. **Entry points:** [Knowledge FAQ — CIBSE Knowledge Portal and guidance: linked page][source-011-link-1].
    1. [publications/portal — CIBSE Knowledge Portal and guidance: linked page][source-011-link-2].
    2. [terms and copyright — CIBSE Knowledge Portal and guidance: licence or use-conditions page][source-011-link-3].
3. **Data scope:** CIBSE guidance can contain thermophysical data, design tables and methods, but the public evidence inspected only establishes a guidance publication portal.
    1. a specific material table/property record was not inspected.
    2. It is not treated as a machine-readable material catalogue.
4. **Access/price/format:** member access depends on current membership.
    1. non-members can register and purchase PDFs.
    2. PDF/copy-and-paste is permitted for the downloader's own use, but the FAQ prohibits emailing PDFs or extracted text to others.
    3. Price for a specific relevant edition was not verified.
    4. Some publications are free to all.
    5. Exact documents vary.
5. **Data rights/local use:** CIBSE says its site and publication material is copyright-protected.
    1. free download/printing is not blanket redistribution authority.
    2. Site terms allow reproduction only when accurate, not misleading/derogatory, and with source/copyright attribution when issued to others.
    3. separate permission is needed for other uses and third-party material.
    4. For using a table in a private local model, the FAQ's own-use language is relevant, but storing/transformation and derived-data redistribution are not clearly addressed; latter is `UNKNOWN`.
6. **Limits:** available as a published reference, not a primary source for manufacturer-specific properties unless a named product dataset cites the manufacturer/test.
    1. After authorized CIBSE access, inspect:
        1. The exact table.
        2. Edition.
        3. Units.
        4. Source citation.

**Proposition for catalogue access and retrieval**

1. Identify the exact CIBSE publication, edition and table.
2. Inspect a licensed copy before defining the extraction mapping.
3. Keep this entry as a publication lead until a relevant record and its permitted use are established.

[source-011-link-1]: https://www.cibse.org/knowledge-research/knowledge-faqs/
[source-011-link-2]: https://www.cibse.org/publications
[source-011-link-3]: https://www.cibse.org/about-cibse/terms-and-conditions/

### Material source 012

#### 3.8 Ansys Granta Selector, EduPack and MI

#### Catalogue fields

1. **Publisher** Ansys
2. **Release** 2025 R1 (Selector/EduPack rights); 2026 R1 (MI help)
3. **Materials** engineering materials
4. **Grades** UNKNOWN
5. **Properties** density; specific heat; thermal conductivity
6. **Formats** CAE export
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **selector-to-mi** [Selector-to-MI Pro export procedure][source-012-link-2]
    1. **Route** manual
    2. **Release** 2026 R1 (MI help)
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **mi-exporter** [MI exporter setup — Ansys Granta Selector, EduPack and MI: linked page][source-012-link-3]
    1. **Route** manual
    2. **Release** 2026 R1 (MI help)
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** Ansys Granta Selector and Granta EduPack licensing/copyright attribution page for 2025 R1, and Ansys Granta MI 2026 R1 help, observed 2026-12-04.
    1. [Selector/EduPack rights and attribution][source-012-link-1].
    2. [Selector-to-MI Pro export procedure][source-012-link-2].
    3. [MI exporter setup — Ansys Granta Selector, EduPack and MI: linked page][source-012-link-3].
    4. [exported Selector properties — Ansys Granta Selector, EduPack and MI: linked page][source-012-link-4].
2. **Data families/properties:** Selector and EduPack are general materials-selection datasets.
    1. a specific building-material table, moisture function or source record was not inspected.
    2. MI data are database-, table- and model-specific.
    3. Current data scope, temperature coverage and construction-related subset are therefore `UNKNOWN` from these pages.
3. **Export route and format:** official MI help documents export of up to 10 Selector records in one operation to an SI-consistent text file for import into Granta MI Pro.
    1. It warns that only the first of multiple curves is imported and the user may need to select the desired curve by parameters such as temperature/stress ratio.
    2. Granta MI exporters use `.exp` XML configuration files and `.xslt` transforms to create CAD/CAE/PLM material cards.
4. **Access/price:** product licence, account requirements and current price were not verified.
    1. `UNKNOWN`.
    2. No account or trial was accessed.
5. **Data licence, separate from software:** Ansys says material included in Selector/EduPack is copyrighted by Ansys or affiliates unless otherwise stated.
    1. The rights page lists separately licensed software libraries, including some CC-BY-4.0 items, but does not establish that the material property database records themselves are CC-BY.
    2. Database record reuse, local conversion and redistribution require the exact dataset-specific rights; not established here.
    3. Ansys software licence terms are not data licence terms.
6. **Limits:**
    1. Material export is documented for interoperability; these details are tied to the licensed database/table:
        1. Source ownership.
        2. File fields.
        3. Record provenance.
        4. Data rights.
    2. Do not infer open material-data status from CC-BY entries for software libraries bundled with the product.

**Proposition for catalogue access and retrieval**

1. Identify the Granta database, release, rights holder and permitted export.
2. Record grade, record ID, original units and property qualifiers.
3. Import only authorized records from the selected data module.

[source-012-link-1]: https://innovationspace.ansys.com/wp-content/uploads/granta/2025R1/grantaedupack/
[source-012-link-2]: https://ansyshelp.ansys.com/public/Views/Secured/Granta/v261/en/MI_Pro/MI_Pro/exporting_data_from_granta_selector.html
[source-012-link-3]: https://ansyshelp.ansys.com/public/Views/Secured/Granta/v261/en/Granta_MI/mi_admin_and_config/defining_exporter_configurations.html
[source-012-link-4]: https://ansyshelp.ansys.com/public/Views/Secured/Granta/v261/en/MI_Pro/MI_Pro/supported_selector_properties.html

## 4. Material data sources with unconfirmed access or licence conditions

### Material source 013

#### 4.1 EnergyPlus DataSets and MacroDataSets

#### Catalogue fields

1. **Publisher** U.S. Department of Energy; EnergyPlus
2. **Release** UNKNOWN
3. **Materials** building materials; assemblies
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat; thermal absorptance; solar absorptance; visible absorptance
6. **Formats** IDF
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **developer-guide** [DataSets developer guide — EnergyPlus DataSets and MacroDataSets: linked page][source-013-link-1]
    1. **Route** publisher
2. **installed-datasets** [DataSets installed-file guide — EnergyPlus DataSets and MacroDataSets: linked page][source-013-link-2]
    1. **Route** manual
    2. **Format** IDF
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
3. **repository** [EnergyPlus repository][source-013-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** U.S. Department of Energy-supported EnergyPlus.
    1. Current project requirements inspect installed EnergyPlus schema 26.2.0 on 2026-12-04.
    2. The online dataset guide is versioned documentation and the installed build provides the locally downloadable dataset files.
2. **Direct sources:** [DataSets developer guide — EnergyPlus DataSets and MacroDataSets: linked page][source-013-link-1].
    1. [DataSets installed-file guide — EnergyPlus DataSets and MacroDataSets: linked page][source-013-link-2].
    2. [EnergyPlus repository][source-013-link-3].
3. **Families/units:**
    1. EnergyPlus IDF snippets cover:
        1. Material properties.
        2. Construction layers.
        3. Composite constructions.
        4. Other model inputs.
    2. Material record fields follow the relevant EnergyPlus object schema.
    3. EnergyPlus scalar material inputs use units including:
        1. W/(m K).
        2. Kg/m³.
        3. J/(kg K).
        4. M.
        5. M² K/W.
        6. Dimensionless absorptances.
    4. Material entries are preset inputs, not necessarily test data.
4. **Conditions/method/uncertainty/IDs:** inspect each named record and its comments/source fields.
    1. A generic preset may omit source conditions, test method and uncertainty.
    2. Keep EnergyPlus object name, dataset file and version with the value.
5. **Format/local route:** IDF snippet files.
    1. obtain from the matching EnergyPlus release’s `DataSets/` and `MacroDataSets/` folders, parse with a matching IDD/schema, then map only fields whose units and native object model match the target.
6. **Price/data terms:** files are publicly downloadable with EnergyPlus.
    1. No independent dataset licence was established for each embedded material value in this review.
    2. A software licence does not by itself establish the rights to each third-party data record.
    3. Local storage/calculation/conversion/modification/redistribution terms are `UNKNOWN` pending the release-level and item-level licence notices.
    4. No registration fee observed.
    5. not treated as a reuse licence.
7. **Evidence status:** `Inspected` for official data-set description and local requirements/schema.
    1. Individual repository data files and each record’s provenance/terms not inspected.

**Proposition for catalogue access and retrieval**

1. Pin the EnergyPlus release and exact DataSets or MacroDataSets file.
2. Resolve IDF objects and construction references under the matching schema.
3. Review per-file notices and treat library values as defaults.

[source-013-link-1]: https://energyplus.readthedocs.io/en/stable/guides/module-developer/3.6-datasets.html
[source-013-link-2]: https://energyplus.readthedocs.io/en/latest/guides/getting-started/8.2-data-sets.html
[source-013-link-3]: https://github.com/NatLabRockies/EnergyPlus

### Material source 014

#### 4.2 U.S. Department of Energy / National Renewable Energy Laboratory (NREL) Building Component Library (BCL)

#### Catalogue fields

1. **Publisher** U.S. Department of Energy; National Renewable Energy Laboratory (NREL)
2. **Release** UNKNOWN
3. **Materials** OpenStudio components; building materials
4. **Grades** UNKNOWN
5. **Properties** component-specific thermal properties
6. **Formats** IDF; ZIP; OpenStudio
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **component-search** [BCL search/API landing page][source-014-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **contributor-repositories** [GitHub repositories linked by BCL][source-014-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** U.S. Department of Energy and National Renewable Energy Laboratory.
    1. Current BCL landing page describes a GitHub-based, API-focused library.
    2. catalog entry notes dataset update 2025-05-19.
    3. Checked 2026-12-04.
2. **Direct sources:** [BCL search/API landing page][source-014-link-1].
    1. [DOE catalog record — U.S. Department of Energy / National Renewable Energy Laboratory (NREL) Building Component Library (BCL): linked page][source-014-link-2].
    2. [GitHub repositories linked by BCL][source-014-link-3].
3. **Families/units:**
    1. Reusable BCL building-model component types include:
        1. Physical building elements, such as walls.
        2. Physical building elements, such as roofs.
        3. Physical building elements, such as windows.
        4. Materials.
        5. Constructions.
        6. Schedules.
        7. Software measures.
    2. Property fields and units vary by component type.
    3. inspect the component schema and source file.
    4. Each item is intended to have a unique identity and provenance metadata.
4. **Conditions/method/uncertainty/IDs:** item-level provenance can identify data source, metadata and associated files.
    1. applicability conditions and test/uncertainty evidence vary by entry.
    2. Preserve the following BCL component identity:
        1. UUID/name.
        2. Version.
        3. Repository revision.
        4. Item source.
5. **Format/local route:** search site or follow the item’s source Git repository/API and download its component archive/IDF or OpenStudio-compatible form.
    1. Parse the material/construction object from the record.
    2. do not treat an assembly component as a single material record.
6. **Price/data terms:** public search/download is shown.
    1. No price was displayed on the landing page.
    2. Content comes from many contributors and is stored in multiple repositories.
    3. Licence must be checked per component/repository.
    4. The following rights are item-specific and `UNKNOWN` until each source licence is inspected:
        1. Storage.
        2. Conversion.
        3. Calculation.
        4. Modification.
        5. Redistribution.
    5. BCL software/API access does not define the data licence.
7. **Evidence status:** `Inspected` for BCL landing page and official catalog description.
    1. No individual material entry or item licence inspected.

**Proposition for catalogue access and retrieval**

1. Identify the exact BCL component, version and package terms.
2. Inspect the package metadata and material object before choosing a mapping.
3. Keep package rights and constituent material data rights distinct.

[source-014-link-1]: https://bcl.nlr.gov/
[source-014-link-2]: https://catalog.data.gov/dataset/building-component-library
[source-014-link-3]: https://github.com/NatLabRockies

### Material source 015

#### 4.3 International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries

#### Catalogue fields

1. **Publisher** IBPSA Modelica Working Group
2. **Release** UNKNOWN
3. **Materials** building materials; simulation libraries
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat
6. **Formats** Modelica; MO
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **working-group** [IBPSA library working group][source-015-link-1]
    1. **Route** publisher
2. **aixlib** [AixLib repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-3]
    1. **Route** publisher
3. **building-systems** [BuildingSystems repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-4]
    1. **Route** publisher
4. **ideas** [IDEAS repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-5]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publishers/version/date:** IBPSA Modelica Working Group.
    1. Related Modelica libraries include:
        1. LBNL Buildings.
        2. RWTH Aachen AixLib.
        3. UdK BuildingSystems.
        4. KU Leuven IDEAS.
    2. The libraries have distinct releases and licences.
    3. check each package revision.
    4. Checked 2026-12-04.
2. **Direct sources:** [IBPSA library working group][source-015-link-1].
    1. [IBPSA Modelica library licence][source-015-link-2].
    2. [AixLib repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-3].
    3. [BuildingSystems repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-4].
    4. [IDEAS repository — International Building Performance Simulation Association (IBPSA) Modelica Library and related building simulation libraries: source repository or code page][source-015-link-5].
3. **Families/units:**
    1. Building heat-transfer models and reusable Modelica material records commonly express:
        1. Conductivity k: W/(m K).
        2. Density: kg/m³.
        3. Specific heat: J/(kg K).
        4. Thickness: m.
        5. Thermal resistance: m² K/W.
    2. Some packages include MASEA-derived or other material records.
    3. These are library content, not independent material tests.
4. **Conditions/method/uncertainty/IDs:** no common record-level test basis.
    1. A material may be mirrored from a named external source, such as MASEA, or may be a scalar example.
    2. Keep the following Modelica record provenance:
        1. Library.
        2. Release.
        3. Qualified record name.
        4. Comments.
        5. Upstream attribution.
    3. Do not treat shared model-validation claims as validation of each material constant.
5. **Format/local route:** Modelica `.mo` package source.
    1. clone or download a pinned library version and parse record declarations.
    2. Map explicitly.
    3. retain the full qualified record and any upstream source ID.
6. **Price/data terms:** libraries are described as free/open software and licences are available for Modelica source code.
    1. Those software licences are not blanket dataset licences for embedded or upstream third-party data.
    2. The IBPSA Modelica License 2 says it is intended for the following content; confirm terms for the exact licensed package and third-party notices:
        1. Libraries.
        2. Software.
        3. Images.
        4. Documents.
        5. Data files.
    3. Do not infer data rights from a repository being open source.
    4. No fee observed for public source code.
    5. No one price or data licence for the entire family.
7. **Evidence status:** `Inspected` for IBPSA library scope and licence statement, AixLib/BuildingSystems landing pages.
    1. Material-source coverage and rights vary by package and are not confirmed as one dataset.

**Proposition for catalogue access and retrieval**

1. Pin the owning IBPSA repository and commit.
2. Parse allowed Modelica material records with declared parameter units.
3. Compare ancestry against LBNL and AixLib before creating independent records.

[source-015-link-1]: https://ibpsa.github.io/modelica-working-group/
[source-015-link-2]: https://ibpsa.github.io/project1/license.html
[source-015-link-3]: https://github.com/RWTH-EBC/AixLib
[source-015-link-4]: https://github.com/UdK-VPT/BuildingSystems
[source-015-link-5]: https://github.com/open-ideas/IDEAS

### Material source 016

#### 4.4 AixLib, RWTH Aachen University, Modelica building simulation library

#### Catalogue fields

1. **Publisher** RWTH Aachen University; E.ON Energy Research Center
2. **Release** UNKNOWN
3. **Materials** building materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat
6. **Formats** Modelica; MO
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **aixlib** [AixLib GitHub repository and BSD-3-Clause notice][source-016-link-1]
    1. **Route** manual
    2. **Format** Modelica
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **package-documentation** [AixLib package documentation — AixLib, RWTH Aachen University, Modelica building simulation library: linked page][source-016-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** RWTH Aachen University, E.ON Energy Research Center, Institute for Energy Efficient Buildings and Indoor Climate.
    1. Check the `package.mo` version for each pinned revision.
    2. repository was inspected 2026-12-04.
2. **Direct sources:** [AixLib GitHub repository and BSD-3-Clause notice][source-016-link-1].
    1. [AixLib package documentation — AixLib, RWTH Aachen University, Modelica building simulation library: linked page][source-016-link-2].
3. **Families/units/conditions:** reusable building/plant models and building data.
    1. Material data may be in library records, but this pass did not inspect a representative AixLib material record or a data-specific condition/method/uncertainty statement.
4. **Format/local route:** Modelica package.
    1. inspect `AixLib.DataBase` and material records in a pinned repository version, then trace any stated upstream source before mapping.
5. **Price/data terms:** library code is described as BSD 3-clause.
    1. Whether that notice covers any specific embedded third-party material data is not established by the repository landing page.
    2. No price displayed.
    3. Individual data rights `UNKNOWN`.
6. **Evidence status:** `Inspected` for repository and software licence statement.
    1. candidate material records still need item-level inspection.

**Proposition for catalogue access and retrieval**

1. Pin the AixLib release and owning Modelica records.
2. Resolve inheritance and units and compare the source ancestry against IBPSA and LBNL.
3. Register a separate record only when its revision or content warrants one.

[source-016-link-1]: https://github.com/RWTH-EBC/AixLib
[source-016-link-2]: https://build.openmodelica.org/Documentation/AixLib.html

### Material source 017

#### 4.5 Modelica BuildingSystems and its MASEA-derived material package

#### Catalogue fields

1. **Publisher** University of Applied Sciences (HTW) Berlin; VPT group
2. **Release** UNKNOWN
3. **Materials** MASEA building materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; heat capacity
6. **Formats** Modelica; MO
7. **Evidence status** Search-only
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **masea-documentation** [BuildingSystems HAM MASEA package documentation][source-017-link-1]
    1. **Route** publisher
2. **library-repository** [upstream repository — Modelica BuildingSystems and its MASEA-derived material package: source repository or code page][source-017-link-2]
    1. **Route** manual
    2. **Format** Modelica
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** University of Applied Sciences (HTW) Berlin, VPT group.
    1. Package version varies by release.
    2. OpenModelica generated documentation was inspected 2026-12-04.
2. **Direct source:** [BuildingSystems HAM MASEA package documentation][source-017-link-1].
    1. [upstream repository — Modelica BuildingSystems and its MASEA-derived material package: source repository or code page][source-017-link-2].
3. **Families/units:** package advertises thermal property records derived from MASEA.
    1. The property families and record-level conditions are inherited from upstream material entries, not resolved in this pass.
4. **Format/local route:** Modelica records.
    1. retrieve exact repository version, open a record, inspect its comments/source IDs and map the fields.
    2. Treat as a mirror/derivative of MASEA where it identifies MASEA.
    3. do not count as a second independent measurement.
5. **Price/data terms:** public code page, but the data licence for the MASEA-derived values was not inspected.
    1. Software licence does not settle upstream data rights.
    2. Cost and permitted storage/conversion/modification/redistribution are `UNKNOWN`.
6. **Evidence status:** `Search-only` for MASEA data contents.
    1. documentation opened, underlying data records and licence not inspected.

**Proposition for catalogue access and retrieval**

1. Locate the pinned BuildingSystems record and its MASEA provenance.
2. Determine whether the source terms cover the underlying MASEA values.
3. Review record lineage before any extraction or publication.

[source-017-link-1]: https://build.openmodelica.org/Documentation/BuildingSystems.HAM.Data.MaterialProperties.Thermal.Masea.html
[source-017-link-2]: https://github.com/UdK-VPT/BuildingSystems

### Material source 018

#### 4.6 Aalborg University thermal-properties report and companion spreadsheet

#### Catalogue fields

1. **Publisher** Hicham Johra; Aalborg University
2. **Release** UNKNOWN
3. **Materials** building materials
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat
6. **Formats** PDF; Excel
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **report-page** [report/record page — Aalborg University thermal-properties report and companion spreadsheet: linked page][source-018-link-1]
    1. **Route** publisher
2. **report-pdf** [PDF — Aalborg University thermal-properties report and companion spreadsheet: PDF document][source-018-link-2]
    1. **Route** direct
    2. **Filename** Thermal_properties_of_common_building_materials.pdf
    3. **Format** PDF
3. **companion-spreadsheet** [report/record page — Aalborg University thermal-properties report and companion spreadsheet: linked page][source-018-link-1]
    1. **Route** manual
    2. **Format** Excel
    3. **Manual procedure** Open the publication record to locate or request the companion Excel file.
4. **review-and-database** [review and database — Aalborg University thermal-properties report and companion spreadsheet: linked page][source-018-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** Hicham Johra, Aalborg University, Energy and Buildings Research Group.
    1. report `Thermal properties of common building materials` and newer report/database `Thermal properties of building materials: Review and database`.
    2. Accessed 2026-12-04.
2. **Direct sources:** [report/record page — Aalborg University thermal-properties report and companion spreadsheet: linked page][source-018-link-1].
    1. [PDF — Aalborg University thermal-properties report and companion spreadsheet: PDF document][source-018-link-2].
    2. newer record [review and database — Aalborg University thermal-properties report and companion spreadsheet: linked page][source-018-link-3].
3. **Families/units:** common construction and indoor contents/furnishings.
    1. The Aalborg thermal-properties report includes:
        1. Density [kg/m³].
        2. Conductivity [W/(m K)].
        3. Specific heat [J/(kg K)].
        4. Derived volumetric capacity [kJ/(m³ K)].
        5. Diffusivity [mm²/s].
    2. Named examples among the Aalborg report’s thirteen groups:
        1. Insulation.
        2. Wood.
        3. Polymer.
        4. Plaster.
        5. Ceramic.
        6. Structure material.
        7. Natural stone.
        8. Metal.
        9. Carbon structures.
4. **Conditions/method/uncertainty:** report states normal atmospheric pressure and ambient temperature 10–40 °C.
    1. Values are compiled from cited references and Aalborg laboratory measurements.
    2. some materials have multiple estimates, some entries have missing properties, and temperature/humidity can change properties.
    3. Row-level measurement uncertainty is not generally supplied.
    4. The report itself warns of source and estimate variation.
5. **Format/local route:** report page says an Excel file accompanies the report.
    1. PDF openly downloadable.
    2. Obtain the actual companion spreadsheet from the institutional record’s resource list, preserve table source citations and material identifiers, and parse the workbook.
    3. The currently inspected PDF confirms the dataset structure, not the companion spreadsheet bytes.
6. **Price/data terms:** no price or dataset licence was visible in the inspected report record.
    1. Public PDF access does not prove that spreadsheet values can be redistributed or adapted.
    2. These permissions remain `UNKNOWN` pending file-specific licence/terms:
        1. Storage.
        2. Conversion.
        3. Calculation.
        4. Modification.
        5. Redistribution.
7. **Evidence status:** `Inspected` report and official repository record.
    1. companion Excel and its licence not retrieved.

**Proposition for catalogue access and retrieval**

1. Obtain the report and exact companion spreadsheet from the publisher.
2. Pair each row and specimen with the report method, units and conditions.
3. Review spreadsheet data permissions before import.

[source-018-link-1]: https://vbn.aau.dk/en/publications/thermal-properties-of-common-building-materials/
[source-018-link-2]: https://vbn.aau.dk/files/294603722/Thermal_properties_of_common_building_materials.pdf
[source-018-link-3]: https://vbn.aau.dk/en/publications/thermal-properties-of-building-materials-review-and-database/

### Material source 019

#### 4.7 NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81)

#### Catalogue fields

1. **Publisher** U.S. National Institute of Standards and Technology (NIST)
2. **Release** 1.0
3. **Materials** insulating materials; building materials
4. **Grades** UNKNOWN
5. **Properties** heat transmission; thermal resistance; apparent thermal conductivity
6. **Formats** JSON; HTML
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **database-search** [database search — NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81): linked page][source-019-link-1]
    1. **Route** publisher
    2. **Release** 1.0
2. **query-json** [database instructions and JSON download procedure][source-019-link-2]
    1. **Route** manual
    2. **Release** 1.0
    3. **Format** JSON
    4. **Manual procedure** Use the database form and select Download JSON for the query results.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** U.S. National Institute of Standards and Technology (NIST), version 1.0, web database last updated 2000-01-07.
    1. search interface created 2015 and updated 2016.
    2. Catalog record checked 2026-12-04.
2. **Direct sources:** [database search — NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81): linked page][source-019-link-1].
    1. [database instructions and JSON download procedure][source-019-link-2].
    2. [Data.gov catalogue entry — NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81): linked page][source-019-link-3].
    3. [NIST SRD and data licence statement][source-019-link-4].
    4. [DOI — NIST Heat Transmission Properties of Insulating and Building Materials, Standard Reference Database 81 (SRD 81): publication or dataset identifier][source-019-link-5].
3. **Families/units:**
    1. NIST SRD 81 describes 2,000+ measurements across these example material families:
        1. Concrete.
        2. Fiberboard.
        3. Plastics.
        4. Thermal insulation.
        5. Rubber.
        6. Other material families are also included.
    2. NIST SRD 81 reports these quantities:
        1. Bulk density [kg/m³].
        2. Thickness [mm].
        3. Mean temperature [°C].
        4. Conductivity [W/(m K)].
        5. Resistivity [m K/W].
        6. Conductance [W/(m² K)].
        7. Resistance [m² K/W].
    3. NIST SRD 81 records the following where supplied:
        1. Specimen/source/designation.
        2. Test date.
        3. Moisture before/after.
        4. Apparatus.
        5. Pre-test conditions.
        6. Relative expanded uncertainty.
4. **Test conditions/method/uncertainty:** guarded-hot-plate, steady-state, nominally one-dimensional heat transfer.
    1. Database search page defines mean temperature as mid-plane average, includes specimen moisture, thickness and test apparatus.
    2. Data.gov says most results are at 24 °C.
    3. NIST instructions give broad database limits, not a recommended material value.
    4. NIST states typical relative expanded uncertainty 2–3% for heat insulators and 10% for other materials unless a record specifies otherwise.
5. **Format/local route:** query web form by material/specimen/temperature/thickness and choose “Download JSON” for results.
    1. Save the following NIST query evidence:
        1. Query inputs.
        2. Record IDs.
        3. Full JSON.
        4. Source citation.
    2. The route is a public web search/API-style export, not a bulk database download.
6. **Price/data terms:** catalog marks public and links NIST open/license page, but SRD 81 is a Standard Reference Data product.
    1. NIST states that SRD compilations are copyright-protected and licensing details may be separate.
    2. The online search page does not itself settle paid licence access or bulk reuse.
    3. Do not infer free redistribution from the Data.gov metadata link.
    4. Local query use is visible.
    5. systematic bulk retrieval and redistribution terms remain `UNKNOWN` until SRD 81-specific terms are confirmed.
    6. NIST license page itself states: “For SRD that is licensed, licensing information is available at” the NIST SRD portal.
7. **Evidence status:** `Inspected` search, instructions, catalogue and NIST licensing page.
    1. No result row or SRD purchase/licence terms were retrieved.

**Proposition for catalogue access and retrieval**

1. Locate the exact SRD 81 result and publisher-supported export.
2. Capture specimen, test method and temperature.
3. Establish acquisition and reuse terms before recording values in shared storage.

[source-019-link-1]: https://srdata.nist.gov/insulation/Search/DatabaseSearch
[source-019-link-2]: https://srdata.nist.gov/insulation/Home/Instructions
[source-019-link-3]: https://catalog.data.gov/dataset/nist-heat-transmission-properties-of-insulating-and-building-materials-database-srd-81-67637
[source-019-link-4]: https://www.nist.gov/open/license
[source-019-link-5]: https://doi.org/10.18434/T4RC7M

### Material source 020

#### 4.8 MASEA, Material Data Collection for Energy Refurbishment of Existing Buildings

#### Catalogue fields

1. **Publisher** Fraunhofer Institute for Building Physics; TU Dresden; Centre for Environmentally Conscious Building (ZUB)
2. **Release** UNKNOWN
3. **Materials** refurbishment materials
4. **Grades** UNKNOWN
5. **Properties** hygrothermal properties
6. **Formats** HTML
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **material-database** [MASEA database access — MASEA, Material Data Collection for Energy Refurbishment of Existing Buildings: linked page][source-020-link-1]
    1. **Route** manual
    2. **Format** HTML
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publishers/version/date:** joint Fraunhofer Institute for Building Physics, TU Dresden Institute for Building Climatology and Centre for Environmentally Conscious Building (ZUB).
    1. Public research programme record covers 2007 onward.
    2. The TU Hamburg discovery/catalogue record was checked 2026-12-04.
2. **Direct sources:** [MASEA database access — MASEA, Material Data Collection for Energy Refurbishment of Existing Buildings: linked page][source-020-link-1].
    1. [TU Hamburg library catalogue record][source-020-link-2].
3. **Families/units:** historical and common existing-building materials with hygrothermal values and often images.
    1. Precise fields and units vary by record.
    2. Source references and test conditions are record-specific.
    3. MASEA-linked descriptions say it covers thermal/moisture characteristics, but no particular record was retrieved in this pass.
4. **Format/local route:** interactive web material database.
    1. Current landing page must be inspected to determine export format and record IDs.
    2. Preserve material name, upstream measurement source and any MASEA identification in a local normalized record.
5. **Price/data terms:** TU Hamburg catalogue labels access “freely available” and points to the database.
    1. It explicitly directs licence questions to the library.
    2. No data licence text or redistribution rights were found.
    3. Free viewing/download access is not permission to redistribute, convert, or modify.
    4. Current price: no fee shown for access.
    5. Rights `UNKNOWN`.
6. **Evidence status:** `Inspected` institutional catalogue.
    1. direct record data and current access workflow not inspected.

**Proposition for catalogue access and retrieval**

1. Locate the official MASEA dataset, named material and release.
2. Confirm the original format and underlying data rights.
3. Compare related Modelica derivatives and retain original record identity.

[source-020-link-1]: https://www.masea-ensan.com/
[source-020-link-2]: https://dbis.ur.de/TUHH/resources/9834

### Material source 021

#### 4.9 HAMSTAD benchmark materials as represented in HAMFEM/HAMFEM material library

#### Catalogue fields

1. **Publisher** HAMSTAD programme; University of Strathclyde ESRU
2. **Release** UNKNOWN
3. **Materials** concrete; benchmark materials
4. **Grades** UNKNOWN
5. **Properties** hygrothermal properties
6. **Formats** Fortran; F90; Excel
7. **Evidence status** Search-only/blocked
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **material-database-documentation** [HAMFEM material database documentation][source-021-link-1]
    1. **Route** publisher
2. **fortran-material-library** [HAMFEM source/documentation root — HAMSTAD benchmark materials as represented in HAMFEM/HAMFEM material library: linked page][source-021-link-2]
    1. **Route** manual
    2. **Filename** HAM_material_library.f90
    3. **Format** Fortran
    4. **Manual procedure** Follow the documentation and confirm current access to the named Fortran file.
3. **plotting-spreadsheet** [HAMFEM source/documentation root — HAMSTAD benchmark materials as represented in HAMFEM/HAMFEM material library: linked page][source-021-link-2]
    1. **Route** manual
    2. **Format** Excel
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** HAMSTAD is the European heat-air-moisture simulation benchmark programme.
    1. HAMFEM is the University of Strathclyde Energy Systems Research Unit’s implementation/material database.
    2. The live material database page was search-indexed 2026-12-04 but not retrievable by the browser reader.
2. **Direct sources:** [HAMFEM material database documentation][source-021-link-1].
    1. [HAMFEM source/documentation root — HAMSTAD benchmark materials as represented in HAMFEM/HAMFEM material library: linked page][source-021-link-2].
    2. HAMSTAD source publications should be followed from the benchmark references listed per material.
3. **Families/units:**
    1. HAMFEM describes up to 47 heat-and-moisture-transfer model parameters, including:
        1. Bulk density [kg/m³].
        2. Heat capacity [J/(kg K)].
        3. Dry and moisture-dependent conductivity [W/(m K)].
        4. Capillary moisture content [kg/m³].
        5. Short-wave absorptivity [1].
        6. Moisture-storage/sorption function parameters.
        7. Transport-function coefficients.
    2. HAMFEM sample records name these sources:
        1. HAMSTAD benchmarks.
        2. IEA Annex 24.
        3. TU Dresden or KU Leuven.
    3. HAMFEM material examples exposed by the indexed page:
        1. Concrete.
        2. Polystyrene.
        3. Ceramic brick.
        4. Plaster.
        5. Wood fibre board.
        6. Plywood.
4. **Conditions/method/uncertainty:** record methods and sources vary.
    1. The documentation states material data are reference values and need application-specific checks.
    2. Some model function parameters are encoded in database-specific coefficient fields.
    3. retain the original model and function definition.
    4. Measurement uncertainty not summarized in the shown page.
5. **Format/local route:** documented source-code database is `HAM_material_library.f90`, with a companion Excel plotting file.
    1. Obtain repository/source and trace each record to its named benchmark/paper before mapping to the target moisture model.
6. **Price/data terms:** no price or data licence was established.
    1. availability of source code does not establish rights for the underlying material records.
    2. These access and data-use terms remain `UNKNOWN`:
        1. Access.
        2. Storage.
        3. Conversion.
        4. Calculation.
        5. Modification.
        6. Redistribution.
7. **Evidence status:** `Search-only/blocked`.
    1. detailed primary page content was returned in search but direct open failed.
    2. No source file, representative benchmark record, or licence inspected.

#### Primary-page retrieval and licence evidence

1. **Primary page and shell access.** The official [HAMFEM material database page][source-021-link-1] was already indexed in search results and describes 12 example materials, up to 47 parameters, a sample concrete entry, and the source file `HAM_material_library.f90`.
    1. An authorized public shell `curl` attempt on 2026-12-04 failed with TLS certificate verification error `curl: (60) SSL certificate OpenSSL verify result: unable to get local issuer certificate (20)`.
    2. No insecure certificate bypass was used.
    3. The web page reader also returned an internal fetch error.
    4. Thus the primary page, `.f90` file and any exact reuse terms were not independently retrieved in this follow-up.
2. **Candidate fields exposed in search indexing.**
    1. The indexed HAMFEM page describes these concrete fields:
        1. Bulk density [kg/m³].
        2. Thermal capacity [J/(kg K)].
        3. Dry and moisture-dependent thermal conductivity [W/(m K)].
        4. Capillary moisture content [kg/m³].
        5. SW absorptivity [dimensionless].
        6. Parameterized moisture storage/transport functions.
    2. The visible example attributes concrete to “HAMSTAD benchmark 1”.
    3. It labels material data reference-only and directs users to assess applicability.
    4. These details remain `Search-only`, not newly source-verified.
3. **Price and rights.** No database price or data licence was visible in indexed content.
    1. The source code path is named, but code availability does not establish data licensing for its embedded values.
    2. Public access to a page is not evidence that local storage, modification or redistribution is allowed.
    3. Rights remain `UNKNOWN` pending verified primary source access.

**Proposition for catalogue access and retrieval**

1. Locate the HAMSTAD benchmark case, original reference and corresponding HAMFEM library file.
2. Separate benchmark parameters from test measurements.
3. Keep access and rights unresolved until confirmed for the selected file.

[source-021-link-1]: https://appdocs.esru.strath.ac.uk/books/introduction-to-hamfem/page/material-database
[source-021-link-2]: https://appdocs.esru.strath.ac.uk/books/introduction-to-hamfem/

### Material source 022

#### 4.10 NRC Canada legacy HygIRC material properties database

#### Catalogue fields

1. **Publisher** National Research Council Canada; Institute for Research in Construction
2. **Release** UNKNOWN
3. **Materials** building materials
4. **Grades** UNKNOWN
5. **Properties** hygrothermal properties
6. **Formats** relational database
7. **Evidence status** Search-only
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **database-publication** [NRC publications archive item describing HygIRC and its material database][source-022-link-1]
    1. **Route** publisher
2. **records-publication** [NRC archive item describing 80+ records][source-022-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** National Research Council Canada, Institute for Research in Construction (legacy HygIRC/hygIRC-1D).
    1. NRC archive report search record checked 2026-12-04.
    2. Source reports describe a database of approximately 79–80 common construction materials.
2. **Direct sources:** [NRC publications archive item describing HygIRC and its material database][source-022-link-1].
    1. [NRC archive item describing 80+ records][source-022-link-2].
3. **Families/units:**
    1. The legacy NRC HygIRC database describes:
        1. Heat capacity.
        2. Thermal conduction.
        3. Water-vapour permeability.
        4. Liquid diffusivity.
        5. Air permeability.
    2. Record-level units and conditions vary.
    3. NRC publications say values were measured at the Institute for Research in Construction.
4. **Conditions/method/uncertainty:** report and record details need per-material extraction.
    1. The archive summary does not give a common condition/uncertainty.
    2. The older online database availability and current downloadable originals were not confirmed.
5. **Format/local route:** described as a relational database inside legacy HygIRC software.
    1. direct current bulk file/API not located.
    2. Use archive reports for candidate record locators.
    3. obtain actual source file before data import.
6. **Price/data terms:** no current product price or database licence observed.
    1. old software access and data reuse `UNKNOWN`.
    2. Do not infer open data from an NRC publication or an accessible paper.
7. **Evidence status:** `Search-only` primary archive descriptions inspected at snippet level.
    1. underlying material data not inspected.

**Proposition for catalogue access and retrieval**

1. Locate an authorized HygIRC release or archive and identify the original record format.
2. Check material IDs, functions and dataset terms.
3. Compare any overlap with the newer NRC HygDbM before import.

[source-022-link-1]: https://nrc-publications.canada.ca/eng/view/accepted/?id=4265279e-84e3-4f2e-a4d0-9f3f32d6c802
[source-022-link-2]: https://publications-cnrc.canada.ca/eng/view/accepted/?id=0f488b1c-3f23-49c4-8107-998ce3d3d636

### Material source 023

#### 4.11 National Research Council Canada Hygrothermal Database of Building Materials (HygDbM)

#### Catalogue fields

1. **Publisher** National Research Council Canada (NRC)
2. **Release** UNKNOWN
3. **Materials** building materials
4. **Grades** UNKNOWN
5. **Properties** hygrothermal properties
6. **Formats** browser application
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **hygdbm-application** [official HygDbM overview and application link][source-023-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow the application link and review the licence acceptance requirements.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** National Research Council Canada (NRC).
    1. project “Codification of Material Properties for Building Adaptation to Climate Change”.
    2. web page modified 2021-08-12.
    3. inspected 2026-12-04.
2. **Direct sources:** [official HygDbM overview and application link][source-023-link-1].
3. **Families/units:**
    1. NRC HygDbM groups its 34 tested materials as:
        1. Insulation with captive blowing agents.
        2. Other insulation.
        3. Lumber/engineered wood.
        4. Masonry/sheathing.
        5. Membranes/finishes.
    2. Five properties: thermal conductivity.
    3. moisture storage function.
    4. water absorption coefficient.
    5. water-vapour permeability.
    6. Air permeability.
    7. The official page says test temperature range was based on current and projected Canadian climate conditions.
    8. Units and record curves are inside the application.
    9. not visible on the landing page.
4. **Conditions/method/uncertainty:** measured for climate-related conditions.
    1. Exact tests, conditions, uncertainty and material IDs require the per-record application content.
    2. Do not assume one measurement temperature or moisture basis across all records.
5. **Format/local route:** browser application.
    1. The official page says a licence agreement must be read and accepted before application use.
    2. The form does not establish a public bulk file or API.
    3. If terms permit, retain the following before locally mapping to a compatible moisture model:
        1. Individual record name.
        2. Unit.
        3. Functions.
        4. Conditions.
        5. Licence clause.
6. **Price/data terms:** licence acceptance gate.
    1. No price stated on the overview page.
    2. Terms were not accepted and application data were not accessed.
    3. Local use/storage/conversion/calculation/modification/redistribution permissions `UNKNOWN`.
7. **Evidence status:** `Inspected` overview.
    1. `Access-gated` records and terms not opened.

**Proposition for catalogue access and retrieval**

1. Obtain the identified HygDbM release and authorized record export.
2. Preserve scalar values and complete curves with specimen and test metadata.
3. Validate separate moisture and thermal fields before indexing the record.

[source-023-link-1]: https://cnrc.canada.ca/en/research-development/products-services/software-applications/hygrothermal-database-building-materials-hygdbm

### Material source 024

#### 4.12 LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB)

#### Catalogue fields

1. **Publisher** Lawrence Berkeley National Laboratory (LBNL)
2. **Release** 114 (IGDB release); 1.0 (IGSDB API documentation)
3. **Materials** glazing; glass
4. **Grades** UNKNOWN
5. **Properties** spectral transmittance; spectral reflectance; emissivity
6. **Formats** IGDB; API; PDF
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **igdb-releases** [IGDB downloads/release record — LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB): linked page][source-024-link-1]
    1. **Route** manual
    2. **Release** 114
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **igsdb-api** [IGSDB API documentation — LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB): documented data/API endpoint][source-024-link-2]
    1. **Route** manual
    2. **Release** 1.0
    3. **Format** API
    4. **Manual procedure** Follow this source’s access and retrieval procedure below.
3. **data-file-format** [data-file format and field definitions][source-024-link-3]
    1. **Route** direct
    2. **Filename** IGDB Data file format.pdf
    3. **Format** PDF
4. **window-software** [WINDOW software and daylighting tools][source-024-link-4]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** IGDB 114 records and IGSDB API access
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** Lawrence Berkeley National Laboratory Windows and Daylighting Group.
    1. IGDB release version 114, released October 2026 per download page.
    2. API documentation version 1.0.
    3. Checked 2026-12-04.
2. **Direct sources:** [IGDB downloads/release record — LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB): linked page][source-024-link-1].
    1. [IGSDB API documentation — LBNL International Glazing Database (IGDB)/International Glazing and Shading Database API (IGSDB): documented data/API endpoint][source-024-link-2].
    2. [data-file format and field definitions][source-024-link-3].
    3. [WINDOW software and daylighting tools][source-024-link-4].
3. **Families/units:** product glazing records provide basic product properties and spectral data.
    1. IGDB specular-glazing material examples include:
        1. Glass.
        2. Plastics.
        3. Laminates.
        4. Films.
    2. Spectra feed derived visible/solar transmittance, reflectance and thermal emittance.
    3. WINDOW then calculates system U-factor and solar heat-gain coefficient/g-factor for glazing combinations.
    4. The IGSDB API supports:
        1. Product list.
        2. One product including spectra.
        3. Product data file where available.
        4. Change updates.
    5. Incidence-angle spectral data and front/back/side information follow product-file schema.
4. **Conditions/method/uncertainty:** submitted by manufacturers.
    1. LBNL technical review followed by peer review.
    2. Exact test details and data quality must be inspected per record.
    3. Data are spectral observations, not the combined window-system U-factor/SHGC itself.
    4. Record IDs and IGDB version matter.
5. **Format/local route:**
    1. Documented IGSDB API GET endpoints:
        1. `/products/`.
        2. `/products/{productID}`.
        3. `/products/{productID}/datafile/`.
        4. `/updates/`.
    2. downloadable installer also supplies a WINDOW-compatible database file.
    3. API index and individual records are the local route.
    4. If terms permit, save the following IGSDB record data:
        1. Product ID.
        2. Revision/version.
        3. Spectra.
        4. Data file.
    5. Convert/integrate spectra only with stated wavelength standards and surface sides.
6. **Price/data terms:** LBNL provides public database download/API.
    1. some older downloads note that account creation may be required depending on download history.
    2. The inspected LBNL pages did not establish a data licence governing:
        1. Local storage.
        2. Conversion.
        3. Calculation.
        4. Modification or redistribution.
    3. Data are manufacturer-supplied and owner-specific.
    4. do not treat availability or a password-protected database as redistribution permission.
    5. No price for the database was listed.
    6. API/download terms remain `UNKNOWN` until the linked licence/user terms are read.
7. **Evidence status:** `Inspected` LBNL release and API docs, record format and WINDOW relationship.
    1. No API product record or installer acquired.

**Proposition for catalogue access and retrieval**

1. Choose the exact LBNL IGDB or IGSDB release and documented API/export.
2. Keep wavelength units, transmittance and front/back reflectance with coating orientation.
3. Confirm record-level terms and check the indexed fields against the original glazing record.

[source-024-link-1]: https://windows.lbl.gov/index.php/igdb-downloads
[source-024-link-2]: https://igsdb.lbl.gov/openapi/
[source-024-link-3]: https://windows.lbl.gov/sites/default/files/Downloads/IGDB%20Data%20file%20format.pdf
[source-024-link-4]: https://windows.lbl.gov/software-tools

### Material source 025

#### 4.13 LBNL Complex Glazing Database (CGDB)

#### Catalogue fields

1. **Publisher** Lawrence Berkeley National Laboratory (LBNL)
2. **Release** 39
3. **Materials** glazing; shading; blinds; screens
4. **Grades** UNKNOWN
5. **Properties** optical properties; scattering
6. **Formats** MDB; XML; installer
7. **Evidence status** Inspected
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **cgdb-installer** [CGDB downloads and release notes][source-025-link-1]
    1. **Route** manual
    2. **Release** 39
    3. **Format** installer
    4. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **window-software** [LBNL software/tools page explaining CGDB][source-025-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** CGDB version 39 records
    2. **Evidence** Source findings below

#### Source findings

1. **Publisher/version/date:** Lawrence Berkeley National Laboratory Windows and Daylighting Group.
    1. official download page listed CGDB version 39, released 2026-07-01 and updated 2026-07-15.
    2. Checked 2026-12-04.
2. **Direct sources:** [CGDB downloads and release notes][source-025-link-1].
    1. [LBNL software/tools page explaining CGDB][source-025-link-2].
3. **Families/units:**
    1. CGDB covers these optically scattering/complex glazing and shade systems:
        1. Venetian blinds.
        2. Roller shades.
        3. Drapes.
        4. Cellular shades.
        5. Fabrics.
        6. Prismatic films.
        7. Diffuse glass.
        8. Frits.
        9. Decorative glass.
    2. LBNL describes it as optical properties of complex systems.
    3. Material files/data vary by record type.
    4. Inspect these CGDB details at item level:
        1. Solar/visible/IR input coverage.
        2. Angular basis.
        3. Sample.
        4. Record units.
4. **Conditions/method/uncertainty:** source page lists manufacturer and record updates/deletions and Windows database versions.
    1. No common measurement protocol/uncertainty was established from the landing page.
5. **Format/local route:** Windows installers contain version-specific Microsoft Access `.mdb` libraries and XML files.
    1. select full database for chosen WINDOW version.
    2. Save a version-matched file and extract only the exact shade/shading-layer record with manufacturer ID and release note.
6. **Price/data terms:** installer is downloadable publicly.
    1. No price displayed.
    2. Data-specific licence and permissions were not found for:
        1. Storage.
        2. Conversion.
        3. Calculation.
        4. Modification.
        5. Redistribution.
    3. The `WINDOW` software licence does not imply CGDB record reuse rights.
    4. Each record’s supplier rights remain `UNKNOWN` until confirmed.
7. **Evidence status:** `Inspected` current download page and release format/version.
    1. No records/data licence acquired.

**Proposition for catalogue access and retrieval**

1. Choose the CGDB version and optical record with its documented export.
2. Keep the product type, spectral or angular basis and model metadata.
3. Review database terms and distinguish shade records from glazing systems.

[source-025-link-1]: https://windows.lbl.gov/cgdb-downloads
[source-025-link-2]: https://windows.lbl.gov/software-tools

### Material source 026

#### 4.14 EKHI, optical and thermal-radiative property dataset

#### Catalogue fields

1. **Publisher** Thermomat group; University of the Basque Country (UPV/EHU)
2. **Release** 2 (Figshare)
3. **Materials** solid materials; coating
4. **Grades** ACKTAR FRACTAL BLACK
5. **Properties** spectral emissivity; spectral emittance; reflectance; transmittance; absorptance
6. **Formats** ZIP; JSON
7. **Evidence status** Inspected
8. **Original acquisition** No dataset bytes downloaded.

#### Resource routes

1. **live-database** [EKHI web database][source-026-link-1]
    1. **Route** publisher
2. **figshare-dataset** [Figshare 10.6084/m9.figshare.30581240.v2][source-026-link-3]
    1. **Route** manual
    2. **Release** 2
    3. **Filename** ekhi_initial_dataset_20260213-1.zip
    4. **Format** ZIP
    5. **Bytes** 1772391
    6. **Published digest** md5:7c950ee65d519d17d71cd98ffd940367
    7. **Manual procedure** Open the Figshare version 2 record and select its dataset ZIP.
3. **figshare-metadata** [https://api.figshare.com/v2/articles/30581240][source-026-link-4]
    1. **Route** direct
    2. **Format** JSON
4. **curve-json** [EKHI publication record 250, curve 1][source-026-link-5]
    1. **Route** manual
    2. **Format** JSON
    3. **Manual procedure** Select a curve in publication 250 and use its JSON download.

#### Data licence findings

1. **Data licence** Article states CC BY 4.0. Figshare licence field UNKNOWN.
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
2. **Local storage** Permitted under article-stated dataset terms
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
3. **Conversion** Permitted under article-stated dataset terms
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
4. **Calculation** Permitted under article-stated dataset terms
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
5. **Modification** Permitted under article-stated dataset terms
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
6. **Redistribution** Permitted under article-stated dataset terms
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
7. **Obligations and conditions** Attribution and notice for dataset per article. Repository terms UNKNOWN
    1. **Scope** EKHI initial dataset version 2, article-stated data terms
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]
8. **Article licence** CC BY-NC-ND 4.0
    1. **Scope** EKHI research article
    2. **Evidence** [DOI 10.1038/s41597-026-07083-9][source-026-link-2]

#### Source findings

1. **Publisher/version and exact source links.** The Thermomat group at the University of the Basque Country (UPV/EHU) publishes the [EKHI web database][source-026-link-1].
    1. The source paper is Jon Gabirondo-López et al., “EKHI: an open database of optical and thermal radiative properties of solid materials,” *Scientific Data* 13, 740 (2026), published 2026-03-24.
    2. [DOI 10.1038/s41597-026-07083-9][source-026-link-2].
    3. The deposited initial data version is [Figshare 10.6084/m9.figshare.30581240.v2][source-026-link-3].
    4. Figshare public API record: [https://api.figshare.com/v2/articles/30581240][source-026-link-4].
    5. Primary pages and API metadata were inspected 2026-12-04.
2. **Data licence and article licence are different.** The article describes the deposited dataset as released under CC BY 4.0.
    1. The Figshare API metadata’s `license` field is null, so the repository record does not itself encode that licence.
    2. The article text separately states that the article is CC BY-NC-ND 4.0.
    3. The dataset licence claim is therefore author-stated in the source article, while the repository licence field is blank.
    4. preserve this discrepancy.
    5. Under the article’s dataset statement, local storage, calculation/conversion, modification and redistribution of dataset material are permitted subject to CC BY 4.0 attribution and notice conditions.
    6. The article’s prose/figures carry its separate CC BY-NC-ND 4.0 terms.
    7. No fee is listed.
    8. The Figshare record is public, unembargoed and has downloads enabled.
    9. No account is indicated for the live database’s per-curve JSON links.
3. **Dataset version and files.** The live EKHI database displayed 169 publication records and 1,362 curve entries on 2026-12-04.
    1. The EKHI article describes the initial dataset with these counts:
        1. Curves: 1,251.
        2. Numerical values: 18,999.
        3. Primary sources: 167.
    2. These are different snapshots and must not be conflated.
    3. Figshare API identifies dataset version 2, published 2026-02-13, as `ekhi_initial_dataset_20260213-1.zip`, 1,772,391 bytes, MD5 `7c950ee65d519d17d71cd98ffd940367`.
    4. No dataset bytes were downloaded.
    5. EKHI also exposes machine-readable JSON downloads for individual live curves.
4. **Properties, units and source conditions.**
    1. EKHI curates these literature curves for solid materials:
        1. Spectral emittance/emissivity.
        2. Reflectance.
        3. Transmittance.
        4. Absorptance.
    2. The live EKHI site says curve records carry:
        1. Material.
        2. Measured/derived property.
        3. Temperature.
        4. Wavelength range.
        5. Measurement geometry.
        6. Specimen notes.
    3. curve data are displayed with a property-specific unit.
    4. A verified example is [EKHI publication record 250, curve 1][source-026-link-5]: ACKTAR FRACTAL BLACK coating, directional spectral emissivity at 298.15 K (25 °C), θ′=10°, vacuum, 5–20 µm.
    5. The table uses wavenumber [cm⁻¹] and emissivity [dimensionless].
    6. The source is Adibekyan et al., “High-Accuracy Emissivity Data on the Coatings Nextel 811-21, Herberts 1534, Aeroglaze Z306 and Acktar Fractal Black,” *International Journal of Thermophysics* 38, 89 (2017).
    7. [DOI 10.1007/s10765-017-2212-z][source-026-link-6].
    8. EKHI describes measurements at 10°–70°, 4–100 µm and temperatures typical of the respective coating application, under vacuum at PTB's Reduced Background Calibration Facility, with some measurements in air.
    9. The displayed curve entry provides no numerical uncertainty.
    10. use the originating paper for its uncertainty and method details.
5. **How a local route works.** The live web application searches publication records and permits per-curve table inspection and JSON download.
    1. The initial Figshare ZIP is also a machine-readable starting package, but its API metadata has no explicit licence field.
    2. Preserve the following EKHI record information:
        1. Publication/curve identifiers.
        2. Units.
        3. Angle.
        4. Temperature.
        5. Environment.
        6. Original source DOI.
    3. It is an optical/radiative property source, not a bulk thermal conductivity, density or specific heat catalogue.
6. **Access and evidence status.** `Inspected`: official EKHI site and one actual curve/table/source record.
    1. Nature article HTML for its distinct article and dataset licence statements.
    2. The inspected Figshare API metadata cover:
        1. Version.
        2. File.
        3. Size.
        4. Access.
        5. Empty licence field.
    3. Database file not downloaded.
    4. This source is relevant to emissivity and other spectral/directional optical model inputs.
    5. Record applicability is material- and measurement-condition-specific.

**Proposition for catalogue access and retrieval**

1. Resolve the exact EKHI release, original files and data licence.
2. Import optical or thermal-radiative quantities with their measurement basis.
3. Check units, ranges and spectral coverage using an acquired example before indexing any derived quantity.

[source-026-link-1]: https://thermomat.ehu.eus/ekhi
[source-026-link-2]: https://doi.org/10.1038/s41597-026-07083-9
[source-026-link-3]: https://doi.org/10.6084/m9.figshare.30581240.v2
[source-026-link-4]: https://api.figshare.com/v2/articles/30581240
[source-026-link-5]: https://thermomat.ehu.eus/ekhi/publication/250/
[source-026-link-6]: https://doi.org/10.1007/s10765-017-2212-z

### Material source 029

#### 4.15 DOE/ORNL and university building-material tables in published reports

#### Catalogue fields

1. **Publisher** U.S. Department of Energy; Oak Ridge National Laboratory; university publishers
2. **Release** UNKNOWN
3. **Materials** envelope materials; assemblies
4. **Grades** UNKNOWN
5. **Properties** thermal properties
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **ornl-envelope-appendix** [ORNL EnergyPlus/Modelica envelope appendix][source-029-link-1]
    1. **Route** direct
    2. **Filename** Pub157000.pdf
    3. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. Search located academic datasets and published engineering reports with tables of these material properties:
    1. Conductivity.
    2. Density.
    3. Specific heat.
    4. Thickness.
    5. These are source publications rather than reusable catalogue APIs.
    6. Extract the cited named record from the actual report, retaining:
        1. Table row.
        2. Units.
        3. Test conditions.
        4. Rights statement.
    7. Candidate example: [ORNL EnergyPlus/Modelica envelope appendix][source-029-link-1].
    8. The report’s table content/permission was not inspected in this work.
    9. No values imported.

**Proposition for catalogue access and retrieval**

1. Resolve the exact DOE, ORNL or university report and edition before extraction.
2. Cite page, table, row and specimen conditions.
3. Review each report and table's permissions individually.

[source-029-link-1]: https://info.ornl.gov/sites/publications/Files/Pub157000.pdf

### Material source 030

#### 4.16 Thermtest Materials Thermal Properties Database, Thermtest Inc.

#### Catalogue fields

1. **Publisher** Thermtest Inc.
2. **Release** UNKNOWN
3. **Materials** solids; liquids; gases
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; thermal diffusivity; specific heat
6. **Formats** HTML
7. **Evidence status** UNKNOWN
8. **Original acquisition** No values acquired to local files.

#### Resource routes

1. **material-database** [database — Thermtest Materials Thermal Properties Database, Thermtest Inc.: linked page][source-030-link-1]
    1. **Route** manual
    2. **Format** HTML
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **thermal-resources** [Thermtest thermal resources][source-030-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** public web database, observed 2026-12-04.
    1. page says it contains more than 1,000 searchable materials.
    2. No release number or update date was shown.
2. **Entry points and inspected records:** [database — Thermtest Materials Thermal Properties Database, Thermtest Inc.: linked page][source-030-link-1].
    1. [Thermtest thermal resources][source-030-link-2].
    2. The page is directly readable with no registration.
    3. Single inspected Thermtest row: “missouri fireclay brick”.
        1. Thermal conductivity: 1.004 W/(m K).
        2. Thermal diffusivity: 0.67 mm²/s.
        3. Specific heat: 753 J/(kg K).
        4. Volumetric heat capacity: 1.506 MJ/(m³ K).
        5. Effusivity: 1230 Ws^0.5/(m² K).
        6. Density: 2000 kg/m³.
    4. Single inspected Thermtest row: “Spruce wood (across grain)”.
        1. Thermal conductivity: 0.126 W/(m K).
        2. Thermal diffusivity: 0.24 mm²/s.
        3. Specific heat: 1255 J/(kg K).
        4. Volumetric heat capacity: 0.515 MJ/(m³ K).
        5. Effusivity: 254 Ws^0.5/(m² K).
        6. Density: 410 kg/m³.
    5. “spruce wood (with grain)” gives conductivity 0.23 W/(m K) with the other listed values the same.
    6. These are public table values, not independently measured here.
3. **Families/properties:** general materials, fluids and solids.
    1. The Thermtest table directly exposes:
        1. Conductivity.
        2. Thermal diffusivity.
        3. Specific heat.
        4. Volumetric specific heat.
        5. Effusivity.
        6. Density.
    2. Search supports material names.
    3. Thermtest example materials and conditions include:
        1. Fireclay brick.
        2. Concrete.
        3. Wood across/with grain.
        4. Some material entries with temperature qualifiers.
4. **Value status/conditions:** the public page does not identify a source citation or test method alongside each common-table row, nor a uniform temperature/moisture state or uncertainty.
    1. Some record names encode a condition.
    2. Consequently the values are source-reported/reference values of unestablished provenance, not verified product declarations.
    3. Direction distinction on spruce demonstrates that the dataset can represent at least some directional records.
5. **Files/identifiers/local-use route:** browser search/display is documented.
    1. No public CSV/API/download/export was found in the inspected page.
    2. The only observed route is manual inspection of a single HTML record/row.
    3. Identifier is free-text material label.
    4. No bulk acquisition route is known.
6. **Access/price:** public HTML view had no registration prompt or price.
    1. Data licence and extraction rights are `UNKNOWN`.
    2. Visible access is not a data licence.
    3. The page disclaimer supplies “as is” warranty terms, not a data reuse licence.
7. **Data licence, distinct from software:** no separate database-content licence was found on the inspected page.
    1. These data-use rights remain `UNKNOWN`:
        1. Save.
        2. Transform.
        3. Build a local library.
        4. Redistribute values.
    2. No values were acquired to local files.
8. **Limits/uncertainty:** available for broad candidate discovery and candidate generic values, but missing per-record test conditions/source references and moisture/optical fields materially limit traceable building product assignment.
    1. No building insulation classification filters were observed.

**Proposition for catalogue access and retrieval**

1. Locate the exact Thermtest material entry and published method or reference.
2. Preserve temperature and material grade where stated.
3. Require a traceable record and documented reuse permission before importing values.

[source-030-link-1]: https://thermtest.com/thermal-resources/materials-database
[source-030-link-2]: https://thermtest.com/thermal-resources

### Material source 031

#### 4.17 INIES FDES product declarations

#### Catalogue fields

1. **Publisher** INIES
2. **Release** UNKNOWN
3. **Materials** construction products; FDES
4. **Grades** UNKNOWN
5. **Properties** environmental indicators; declared product properties
6. **Formats** FDES
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **fdes-lookup** [FDES description — INIES FDES product declarations: linked page][source-031-link-1]
    1. **Route** manual
    2. **Format** FDES
    3. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **declaration-deposit** [declaration deposit and example import schema][source-031-link-2]
    1. **Route** publisher
3. **configurators** [configurators — INIES FDES product declarations: linked page][source-031-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** French INIES database of Fiches de Déclaration Environnementale et Sanitaire (FDES), observed 2026-12-04.
    1. FDES are French environmental and health product declarations based on life-cycle assessment and programme rules.
2. **Entry points:** [FDES description — INIES FDES product declarations: linked page][source-031-link-1].
    1. [declaration deposit and example import schema][source-031-link-2].
    2. [configurators — INIES FDES product declarations: linked page][source-031-link-3].
3. **Data scope:**
    1. INIES describes:
        1. Product identity/composition.
        2. Functional unit.
        3. Service life.
        4. Environmental profile.
        5. Sanitary/use-comfort information.
    2. The public FDES overview does not establish a uniform table of conductivity, density, heat capacity or moisture functions.
    3. Values may occur in specific records or configurators.
    4. coverage is `UNKNOWN` without checking the record.
    5. FDES environmental impacts are not thermal material constants.
4. **Access/format/price:** public site provides FDES lookup/download pathways and publisher declaration upload files/examples.
    1. Exact end-user export/API and user price for data retrieval were not established here.
    2. Published deposit fees charged to declarants are not an end-user download price and must not be conflated.
5. **Data licence:** no end-user record reuse licence was verified in this search.
    1. These INIES rights remain `UNKNOWN` for the target thermal simulation use:
        1. Local storage.
        2. Conversion.
        3. Derived calculations.
        4. Third-party redistribution.
6. **Limits:** potentially useful for product identity, valid dates and cross-checking manufacturer declarations.
    1. not a substitute for primary thermal test reports or an identified physical-data dataset.

**Proposition for catalogue access and retrieval**

1. Locate the precise INIES FDES and publisher-supported export.
2. Record declaration ID, revision and stated product or declared unit.
3. Review permitted reuse and extract thermal quantities only where explicitly declared.

[source-031-link-1]: https://www.inies.fr/contenu-de-la-base/fdes-produits-de-construction/
[source-031-link-2]: https://www.inies.fr/thematiques_ressources/declarations/
[source-031-link-3]: https://www.inies.fr/en/inies-and-its-data/configurators/

### Material source 032

#### 4.18 DesignBuilder materials and component library

#### Catalogue fields

1. **Publisher** DesignBuilder
2. **Release** 7.0/7.3 (help)
3. **Materials** materials; components
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; specific heat; density; absorptance
6. **Formats** component library export
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **material-documentation** [material property fields — DesignBuilder materials and component library: linked page][source-032-link-1]
    1. **Route** publisher
2. **component-library-export** [component-library export instructions — DesignBuilder materials and component library: linked page][source-032-link-2]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** DesignBuilder help for version 7.0/7.3.
    1. official manuals observed 2026-12-04.
    2. Current software licence/version is not determined.
2. **Entry points:** [material property fields — DesignBuilder materials and component library: linked page][source-032-link-1].
    1. [component-library export instructions — DesignBuilder materials and component library: linked page][source-032-link-2].
    2. [component data format — DesignBuilder materials and component library: linked page][source-032-link-3].
3. **Properties:** help page describes general thermo-physical and moisture-transfer data.
    1. DesignBuilder has separate fields for:
        1. Separate surface properties.
        2. Green-roof.
        3. Embodied-carbon.
        4. Phase-change.
    2. It is a model authoring library, not proof every generic library record has vapour/sorption functions or traceable measured values.
4. **Identifiers and local-use extraction:** project/library components can be exported to `.DDF`.
    1. export can include linked material components.
    2. From the opening screen, whole data tables can also be exported as CSV for viewing in a spreadsheet, and help explicitly says that CSV data cannot be read back into DesignBuilder.
    3. Model component data are imported/exported via DDF.
    4. This provides a concrete export path but does not prove a neutral schema for all library data.
5. **Access/price and rights:** software price/licence terms and any data licence for default library entries were not established.
    1. The documentation explains export mechanics and sharing of user libraries, but no general right to redistribute licensed default material data was found.
    2. Local extraction, modifications and redistribution of default library entries are therefore `UNKNOWN` under the inspected help.
    3. User-owned components are distinguishable from vendor/system data.
6. **Limits:** potentially relevant for thermal and moisture fields, but requires software access and inspection of individual material record metadata.
    1. Exported CSV is view-only.
    2. DDF is product-specific.

**Proposition for catalogue access and retrieval**

1. Identify the DesignBuilder release and licensed material record or construction export.
2. Preserve thickness, layer order and default status.
3. Review the record's data terms before reuse outside the licensed tool.

[source-032-link-1]: https://designbuilder.co.uk/helpv7.0/Content/Materials.htm
[source-032-link-2]: https://designbuilder.co.uk/helpv7.0/Content/Export_Components_Templates1.htm
[source-032-link-3]: https://designbuilder.co.uk/helpv7.0/Content/_Component_data.htm

### Material source 033

#### 4.19 IES VE constructions/materials database

#### Catalogue fields

1. **Publisher** IES
2. **Release** 2026 (help)
3. **Materials** construction materials; glazing
4. **Grades** UNKNOWN
5. **Properties** thermal conductivity; density; specific heat
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **materials-help** [system/library materials — IES VE constructions/materials database: linked page][source-033-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **construction-database-manual** [construction database manual — IES VE constructions/materials database: PDF document][source-033-link-2]
    1. **Route** direct
    2. **Filename** ConstructionsDatabase.pdf
    3. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** IES VE 2026 help and older Constructions Database guides observed 2026-12-04.
2. **Entry points:** [system/library materials — IES VE constructions/materials database: linked page][source-033-link-1].
    1. [construction database manual — IES VE constructions/materials database: PDF document][source-033-link-2].
    2. [materials and construction description][source-033-link-2].
3. **Families/fields:** central store of materials and glazing pane types, with categories including concretes, insulating materials and glass.
    1. construction types include opaque and glazed elements.
    2. Materials are copied into project database.
    3. Exact record values, source citations and moisture fields were not inspected.
4. **Local route:** material database is viewed and copied into projects through the software UI.
    1. construction data can be transferred between projects.
    2. An export format for raw system material records was not verified.
    3. A prior release note documents a link to the International Glazing Database for importing glass materials, but no currently available direct dataset file/API was confirmed.
5. **Access/price/data licence:** software licensing and any data licences for system/library materials were not established.
    1. IES help states users may not modify database materials except glazing and must use imported database entries for user-defined assemblies.
    2. This is an application editing restriction, not a data redistribution licence.
    3. Terms for local extraction/conversion/redistribution are `UNKNOWN`.
6. **Limits:** candidate for construction and pane objects.
    1. Exact fields and traceable provenance require software-instance inspection.
    2. Legacy manuals do not establish current library version or rights.

**Proposition for catalogue access and retrieval**

1. Identify the exact IES VE construction database record and documented export route.
2. Preserve the layer sequence and original material IDs and units.
3. Review the rights for the selected data and software export.

[source-033-link-1]: https://help.iesve.com/ve2026/system_or_library_materials.htm
[source-033-link-2]: https://www.iesve.com/downloads/help/ve64/Thermal/ConstructionsDatabase.pdf

### Material source 034

#### 4.20 STEICOphaltex, STEICO SE, wood-fibre/bituminous insulation board

#### Catalogue fields

1. **Publisher** STEICO SE
2. **Release** 11/2024
3. **Materials** wood fibre; bituminous insulation board
4. **Grades** STEICOphaltex
5. **Properties** thermal conductivity; density; specific heat; vapour resistance
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No local original retained.

#### Resource routes

1. **technical-datasheet** [Direct manufacturer PDF — STEICOphaltex, STEICO SE, wood-fibre/bituminous insulation board: PDF document][source-034-link-1]
    1. **Route** direct
    2. **Release** 11/2024
    3. **Filename** STEICOphaltex_TM_Container_INT_en_i.pdf
    4. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** STEICOphaltex international technical data sheet, state 11/2024.
    1. Public PDF observed 2026-12-04.
    2. [Direct manufacturer PDF — STEICOphaltex, STEICO SE, wood-fibre/bituminous insulation board: PDF document][source-034-link-1].
2. **Record and properties:** STEICOphaltex product record lists declared thermal conductivity 0.050 W/(m K), rated thermal conductivity 0.070 W/(m K).
    1. bulk density about 230 kg/m³ (B10) / 310 kg/m³ (B35).
    2. Other STEICOphaltex sheet values:
        1. Specific heat capacity: 2,100 J/(kg K).
        2. Vapour diffusion resistance factor: μ=5.
        3. Compression strength: 100 kPa.
    3. Thickness-specific thermal resistance and equivalent air-layer thickness are also listed (e.g. 10 mm: R=0.20 m² K/W; s_d=0.05 m).
3. **Value status/conditions:** values are stated as produced/supervised to EN 13986, with declared versus rated conductivity distinct.
    1. Density is tied to board grade B10/B35.
    2. Specific heat is not stated as a measurement in this sheet.
    3. The STEICO sheet leaves the following outside its supplied data:
        1. Temperature/water content curve.
        2. Sorption isotherm.
        3. Liquid transport.
        4. Solar/visible absorptance or spectral data.
4. **Acquisition/local route:** direct PDF download from manufacturer, no account prompt observed in public URL.
    1. stable product name + sheet date are identifiers.
    2. Manual, individual-row transcription from PDF is available.
    3. No machine-readable API/export identified.
5. **Terms:** the PDF does not state a data reuse licence or permission to archive/redistribute.
    1. Local calculation use is common document purpose but exact extraction/transformation permission is not explicit.
    2. Data licence and redistribution rights `UNKNOWN`.
    3. No local original was retained.
6. **Uncertainty/limits:** product technical data sheet, not a raw test report.
    1. Rated λ is not interchangeable with declared λ.
    2. More complete moisture/optical data not present.

**Proposition for catalogue access and retrieval**

1. Locate the exact STEICOphaltex sheet and applicable product revision.
2. Transcribe the declared thermal fields with test conditions and density basis after permission review.
3. Record missing inputs.

[source-034-link-1]: https://www.steico.com/fileadmin/user_upload/Euro_Media/Downloads/8._Product_information_for_export_products__container_shipment/STEICOphaltex_TM_Container_INT_en_i.pdf

### Material source 035

#### 4.21 ROCKWOOL ProRox PS 960 with WR-Tech, stone-wool pipe section

#### Catalogue fields

1. **Publisher** ROCKWOOL Technical Insulation
2. **Release** PDS 017/EN_UK
3. **Materials** stone wool; pipe insulation
4. **Grades** ProRox PS 960; WR-Tech
5. **Properties** thermal conductivity; density
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original retained.

#### Resource routes

1. **product-datasheet** [Direct manufacturer PDF — ROCKWOOL ProRox PS 960 with WR-Tech, stone-wool pipe section: PDF document][source-035-link-1]
    1. **Route** direct
    2. **Release** PDS 017/EN_UK
    3. **Filename** rw-ti-prorox-ps-960_wr-tech_en.pdf
    4. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** ROCKWOOL Technical Insulation product data sheet PDS 017/EN_UK.
    1. Public PDF observed 2026-12-04.
    2. [Direct manufacturer PDF — ROCKWOOL ProRox PS 960 with WR-Tech, stone-wool pipe section: PDF document][source-035-link-1].
2. **Record and properties:**
    1. The ROCKWOOL ProRox PS 960 table reports conductivity in W/(m K) at these mean temperatures:
        1. 50 °C: 0.040 W/(m K).
        2. 100 °C: 0.046 W/(m K).
        3. 150 °C: 0.054 W/(m K).
        4. 200 °C: 0.064 W/(m K).
        5. 250 °C: 0.077 W/(m K).
        6. 300 °C: 0.092 W/(m K).
        7. 350 °C: 0.112 W/(m K).
    2. Other ROCKWOOL ProRox PS 960 declared properties:
        1. Nominal density: ≥100 kg/m³.
        2. Vapour diffusion resistance: μ=1.
        3. Water absorption: ≤0.2 kg/m².
        4. Maximum service temperature: 650 °C.
3. **Value status/conditions:** conductivity is declared against EN ISO 8497 for the pipe-section product.
    1. values explicitly indexed by mean temperature.
    2. Density is nominal minimum, not a measured exact batch value.
    3. Water absorption is product test declaration.
    4. No sorption isotherm/liquid transport function, specific heat, absorptances or optical spectra listed.
4. **Acquisition/local route:** public manufacturer PDF with product identifier.
    1. manual transcription.
    2. No API/export found.
    3. The data are for industrial pipe insulation and not necessarily transfer to a building board/facade product.
5. **Terms:** no data licence or explicit redistribution permission in the data sheet.
    1. Local source-data reuse, conversion and redistribution are `UNKNOWN`.
    2. No original retained.
6. **Uncertainty/limits:** a temperature curve is relevant to temperature-dependent candidate screening but lies above normal building service temperatures, and its product geometry/use is pipe insulation.
    1. Do not substitute values for another ROCKWOOL grade.

**Proposition for catalogue access and retrieval**

1. Locate the ProRox PS 960 with WR-Tech sheet for the exact regional product.
2. Keep conductivity values at their stated temperatures and preserve the pipe-section geometry and conditions.
3. Review permitted scope and keep the pipe-section conditions visible in the catalogue.

[source-035-link-1]: https://rti.rockwool.com/syssiteassets/tools--documentation/documentation/marine--offshore-global/datasheets/rw-ti-prorox-ps-960_wr-tech_en.pdf

### Material source 036

#### 4.22 HempWool natural-fibre batt, Hempitecture, Inc.

#### Catalogue fields

1. **Publisher** Hempitecture, Inc.
2. **Release** 2024 technical data sheet; 2022 technical data sheet
3. **Materials** hemp fibre; insulation batt
4. **Grades** HempWool
5. **Properties** thermal resistance; vapour permeability; density
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original retained.

#### Resource routes

1. **technical-datasheet-2024** [Direct 2024 manufacturer PDF][source-036-link-1]
    1. **Route** direct
    2. **Release** 2024
    3. **Filename** HempWool_Technical-Data-Sheet.pdf
    4. **Format** PDF
2. **technical-datasheet-2022** [2022 manufacturer sheet][source-036-link-2]
    1. **Route** direct
    2. **Release** 2022
    3. **Filename** f5e528_02179504682b44828e4bcb0aed9bea6d.pdf
    4. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** manufacturer technical data sheet, public PDF observed 2026-12-04.
    1. [Direct 2024 manufacturer PDF][source-036-link-1].
2. **2024 record and properties:** “HempWool” is described as 90% hemp fibre and 10% polymer fibre.
    1. Density 45 kg/m³.
    2. Thermal conductivity 0.040 W/(m K), thermal resistance R3.69 per inch.
    3. The 2024 sheet excerpt lists fire-test metrics but no vapour property, specific heat or absorptance.
    4. A separate [2022 manufacturer sheet][source-036-link-2] reported “vapor permeability” as 0.647 US perms / 37 ng/(Pa s m²).
    5. The SI unit is area-normalized vapour permeance.
    6. Material vapour permeability requires a thickness-normalized quantity, so the two terms must not be conflated.
3. **Value status/conditions:** the 2024 sheet associates density with ASTM C209 and conductivity with ASTM C518.
    1. The inspected excerpt leaves these HempWool conditions/properties unstated:
        1. Moisture condition.
        2. Specimen details.
        3. Temperature curve.
        4. Specific heat.
        5. Sorption or moisture-dependent conductivity.
    2. The separate 2022 sheet assigns that reported vapour permeance to ASTM E96 and states that its testing data came from a manufacturing partner.
    3. It also said the Idaho-made product had not yet been independently tested.
    4. Do not merge that older vapour value into the 2024 sheet record without establishing formulation continuity.
4. **Acquisition/local route:** direct public PDF, material product name and sheet date.
    1. manual transcription.
    2. Public product resources link TDS.
    3. No API/export identified.
5. **Terms:** no data reuse licence or explicit permission to reproduce/transmit tabulated data was found in the inspected sheet.
    1. Local conversion/redistribution `UNKNOWN`.
    2. No original retained.
6. **Limits:** natural-fibre example with density, conductivity and vapour transport, but insufficient for required specific heat/optical values or complete HAMT function.

**Proposition for catalogue access and retrieval**

1. Locate the current HempWool manufacturer sheet and exact batt thickness or density.
2. Record whether each thermal value is material-level or product-level.
3. Review data permission before indexing the record.

[source-036-link-1]: https://www.hempitecture.com/wp-content/uploads/2024/11/HempWool_Technical-Data-Sheet.pdf
[source-036-link-2]: https://www.hempitecture.com/wp-content/uploads/2024/02/f5e528_02179504682b44828e4bcb0aed9bea6d.pdf

### Material source 037

#### 4.23 ROCKWOOL stone wool EPDs as supporting product declarations

#### Catalogue fields

1. **Publisher** ROCKWOOL
2. **Release** UNKNOWN
3. **Materials** low-density stone wool
4. **Grades** UNKNOWN
5. **Properties** environmental indicators; declared product properties
6. **Formats** PDF; EPD
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **stone-wool-epd** [ROCKWOOL low-density stone-wool EPD][source-037-link-1]
    1. **Route** direct
    2. **Filename** wu-epd-low-density-rockwool.pdf
    3. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Example source:** [ROCKWOOL low-density stone-wool EPD][source-037-link-1], public PDF observed 2026-12-04.
2. **Inspectably reported values:** product-family bulk density ≤60 kg/m³.
    1. λ range 0.032–0.05 W/(m K) under listed EN product standards.
    2. calculation λ under DIN 4108-4 0.033–0.051 W/(m K).
    3. water-vapour diffusion equivalent air-layer thickness expressed as μ × component thickness.
    4. EPD says particular technical data for certain products require product datasheets.
3. **Value status/conditions:** family ranges/declared product data, not a complete exact-product measured record.
    1. The identified standards condition conductivity.
    2. No specific heat, spectral values or moisture storage/transport curve shown in inspected table.
4. **Licence and local use:** EPD is publicly downloadable, but manufacturer PDF provides no explicit data re-use licence in the inspected passages.
    1. Rights for local material-value extraction/conversion/redistribution `UNKNOWN`.
    2. EPD environmental indicators remain distinct from material physical values.

**Proposition for catalogue access and retrieval**

1. Locate the exact ROCKWOOL declaration and product grade.
2. Retain its declared unit and regional revision.
3. Cross-check any thermal value against the corresponding product sheet and review both sources' terms.

[source-037-link-1]: https://www.rockwool.com/siteassets/rw-d/nachhaltigkeit-und-gebaudezertifizierungen/umwelt-produktdeklarationen-epd/wu-epd-low-density-rockwool.pdf

### Material source 038

#### 4.24 Saint-Gobain Glass product pages and performance calculator

#### Catalogue fields

1. **Publisher** Saint-Gobain Glass
2. **Release** UNKNOWN
3. **Materials** glass; glazing
4. **Grades** SGG Envision; SGG Infinity
5. **Properties** thermal transmittance; solar factor; visible transmittance
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original retained.

#### Resource routes

1. **envision-table** [SGG Envision sample table][source-038-link-1]
    1. **Route** publisher
2. **performance-calculator** [glass performance calculator — Saint-Gobain Glass product pages and performance calculator: linked page][source-038-link-2]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.
3. **infinity-brochure** [SGG Infinity brochure PDF][source-038-link-3]
    1. **Route** direct
    2. **Filename** SGG_Infinity (1)_0.pdf
    3. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** live regional Saint-Gobain Glass product pages and calculator observed 2026-12-04.
    1. [SGG Envision sample table][source-038-link-1].
    2. [glass performance calculator — Saint-Gobain Glass product pages and performance calculator: linked page][source-038-link-2].
    3. [SGG Infinity brochure PDF][source-038-link-3].
2. **Sample values/conditions:**
    1. The SGG Envision page lists these coating-variant properties:
        1. Visual light transmission.
        2. External/internal reflection.
        3. Solar factor (SF/SHGC).
        4. Shading coefficient.
        5. U-value.
        6. Selectivity.
        7. UV data.
    2. Single SGG Envision example: “Iris (SKN 144 II)” has these table values:
        1. Visible light transmission: 41%.
        2. External reflection: 20%.
        3. Internal reflection: 15%.
        4. Solar factor: 0.24.
        5. Shading coefficient: 0.27.
        6. U-value: 1.6 W/(m² K).
        7. Selectivity: 1.71.
        8. Tuv: 17%.
    3. Page says thermal transmittance determined under EN 673.
    4. product page context identifies performance values for glass builds, and exact thickness/build must be selected per record.
3. **Value status/conditions:** manufacturer product/combination values, with luminous/solar characteristics per EN 410 and U-value per EN 673 in brochure.
    1. These aggregate values are appropriate to glazing system inputs only if layer construction matches.
    2. They do not supply pane scalar properties or full angular spectral curves by themselves.
4. **Local route:** product page and calculator expose online selection/calculation.
    1. brochure is public PDF.
    2. A unique product/variant and assembly configuration are the record keys.
    3. No bulk export/API schema or download format was verified.
    4. No registration/account use attempted.
5. **Terms:** no explicit data licence for product table/brochure values inspected.
    1. site/software use and dataset reuse rights are `UNKNOWN`.
    2. No original retained.
6. **Limits:** country/regional pages and product availability may differ.
    1. Retain the following with computed U/SHGC/transmittance:
        1. The exact glass combination.
        2. Pane thickness/coating surface.
        3. Gas.
        4. Framework.

**Proposition for catalogue access and retrieval**

1. Save an authorized Saint-Gobain configuration export or dated output with the glazing makeup, coating, gap, gas and standards.
2. Preserve the meaning of each reported metric when indexing the configuration.

[source-038-link-1]: https://in.saint-gobain-glass.com/product/sggenvision
[source-038-link-2]: https://in.saint-gobain-glass.com/knowledge/glass-performance-calculator
[source-038-link-3]: https://in.saint-gobain-glass.com/sites/in.saint-gobain-glass.com/files/2020-06/SGG_Infinity%20%281%29_0.pdf

### Material source 039

#### 4.25 Vitro Architectural Glass, product data sheets and construct.vitroglazings.com

#### Catalogue fields

1. **Publisher** Vitro Architectural Glass
2. **Release** UNKNOWN
3. **Materials** glass; insulated glazing unit
4. **Grades** Solarban 70
5. **Properties** thermal transmittance; solar heat gain coefficient; visible transmittance
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No originals retained.

#### Resource routes

1. **solarban-70-datasheet** [Vitro Solarban 70 product data sheet][source-039-link-1]
    1. **Route** direct
    2. **Filename** vitro_sb70_datasheet.pdf
    3. **Format** PDF
2. **igu-comparison** [Vitro IGU comparison table][source-039-link-2]
    1. **Route** direct
    2. **Filename** vitro-igu-comparisons.pdf
    3. **Format** PDF
3. **construction-record** [sample construction record with performance fields][source-039-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** manufacturer PDFs and product catalogue pages observed 2026-12-04.
    1. [Vitro Solarban 70 product data sheet][source-039-link-1].
    2. [Vitro IGU comparison table][source-039-link-2].
    3. [sample construction record with performance fields][source-039-link-3].
2. **Sample values/conditions:**
    1. Single Vitro example: Solarban 70 with conventional clear glass in a one-inch IGU reports:
        1. Visible light transmittance: 64%.
        2. SHGC: 0.27.
        3. Light-to-solar-gain ratio: 2.37.
    2. Vitro IGU comparison tables report visible transmission/reflection, NFRC U-value and SHGC.
    3. values are center-of-glass for representative production samples.
    4. The Vitro catalogue exposes:
        1. Thickness.
        2. UV/visible/total solar transmittance.
        3. Exterior solar reflection.
        4. Visible reflection.
        5. Winter-night/summer-day U-values.
        6. SC.
        7. SHGC.
3. **Value status/conditions:** manufacturer says performance values are centre-of-glass and use NFRC methodology/software.
    1. optical transmittance/reflection is spectrophotometric.
    2. Production variation is acknowledged.
    3. Some sheets cite ISO 9050 for solar performance.
    4. These are manufacturer-reported values/calculated system outputs, not complete spectral curves.
4. **Local route:** direct public PDFs, product code/configuration and glazing makeup.
    1. catalogue page has customize/print/download BIM/technical documents controls.
    2. Direct machine-readable CSV/API was not established.
    3. No account access attempted.
5. **Terms:** no data licence/reuse grant was found in inspected PDFs/catalogue pages.
    1. Rights for local extraction/conversion and redistribution `UNKNOWN`.
    2. No originals retained.
6. **Limits:** US NFRC conditions and units differ from EN values.
    1. use correct assembly and test/calculation basis.
    2. SHGC is system-level solar gain, not solar transmittance.

**Proposition for catalogue access and retrieval**

1. Save the exact Vitro calculator output and product sheet with glazing construction, coating and calculation basis.
2. Record glazing-only versus assembly values and check permission to retain and reuse the output.

[source-039-link-1]: https://www.vitroglazings.com/media/0wapqqqk/vitro_sb70_datasheet.pdf
[source-039-link-2]: https://www.vitroglazings.com/media/c4mhpmrz/vitro-igu-comparisons.pdf
[source-039-link-3]: https://construct.vitroglazings.com/details.aspx?id=2399

### Material source 040

#### 4.26 Pilkington Spectrum and product range

#### Catalogue fields

1. **Publisher** Pilkington
2. **Release** UNKNOWN
3. **Materials** glass; glazing
4. **Grades** Optitherm S3
5. **Properties** thermal transmittance; solar factor; visible transmittance
6. **Formats** HTML
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **spectrum** [Spectrum description — Pilkington Spectrum and product range: linked page][source-040-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **optitherm-s3** [Optitherm S3 product page][source-040-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** Pilkington glass system calculator and product pages, observed 2026-12-04.
    1. [Spectrum description — Pilkington Spectrum and product range: linked page][source-040-link-1].
    2. [Optitherm S3 product page][source-040-link-2].
    3. **Named reference S3:** the agreed simulation-plan-and-configuration-format.md specification — defines simulation cases, selected IFC inputs and layers, and case-specific material parameter changes.
2. **Properties:**
    1. The Pilkington Spectrum description includes:
        1. Light/solar transmittance.
        2. Reflectance.
        3. Absorptance.
        4. G-value.
        5. Centre-pane Ug.
        6. UV transmittance.
        7. Colour rendering.
    2. Its page says EN 410 for light/solar and EN 673 for centre-pane Ug.
    3. Product page gives Optitherm S3 Ug 1.1 W/(m² K) in a standard IGU.
    4. **Named reference S3:** the agreed simulation-plan-and-configuration-format.md specification — defines simulation cases, selected IFC inputs and layers, and case-specific material parameter changes.
3. **Value status and local use:** configuration/calculation tool, not a raw material database.
    1. result depends on selected glass assembly, and page warns a generated combination may not be available from supplier.
    2. Tool is Windows/app and says “Request access”.
    3. Access/export form and current prices were not used/verified.
    4. Detailed spectral curve file format and rights `UNKNOWN`.
4. **Terms:** no independent source-data licence was found.
    1. Software/calculator permission does not establish rights to export or redistribute underlying spectral data.

**Proposition for catalogue access and retrieval**

1. Export or capture the exact Pilkington Spectrum configuration under its terms.
2. Preserve configuration and test or calculation basis.
3. Validate visible, solar and U-factor fields against the original glazing output.

[source-040-link-1]: https://www.pilkington.com/en-gb/uk/architects/specification-tools/pilkington-spectrum-combined
[source-040-link-2]: https://www.pilkington.com/en/gbl/architectural-and-technical-glass/product-categories/thermal-insulation/pilkington-optitherm-s3

### Material source 041

#### 4.27 Guardian Glass Analytics

#### Catalogue fields

1. **Publisher** Guardian Glass
2. **Release** 4.1.0.9855 (program); 20261201 (database)
3. **Materials** glass; glazing
4. **Grades** UNKNOWN
5. **Properties** glazing performance
6. **Formats** HTML
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **glass-analytics** [Guardian Glass Analytics terms of use][source-041-link-1]
    1. **Route** manual
    2. **Release** 4.1.0.9855 (program); 20261201 (database)
    3. **Manual procedure** Read the use conditions for access to the calculator. Result and spectrum export availability is UNKNOWN.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** [Guardian Glass Analytics terms of use][source-041-link-1], observed 2026-12-04.
    1. Terms page reports Program Version 4.1.0.9855 and Database Version 20261201.
2. **Properties and value basis:** calculator tools provide glass/glazing performance.
    1. Terms state Guardian product spectral data are nominal values derived from typical production samples or CE Initial Type Testing, subject to production/calculation tolerances.
    2. Non-Guardian spectral data are derived from LBNL International Glazing Database and Guardian says they are not independently verified.
    3. System results depend on user inputs and standards/calculation practice.
3. **Access/export/rights:** terms grant a limited license to use Glass Analytics tools for evaluation/comparison by sales, technical staff and channel partners.
    1. No data-export file format or data licence for independent database extraction was found.
    2. Tool result download and underlying spectra export are `UNKNOWN`.
    3. The research used none of these account or commercial actions:
        1. Tool session.
4. **Limits:** terms make nominal status and source distinction explicit, but no concrete current product numerical record was retrieved.
    1. Guardian recommends checking availability with manufacturers.
    2. value use requires exact configuration.

**Proposition for catalogue access and retrieval**

1. Identify and record the precise Guardian Glass Analytics configured output and calculation basis.
2. Preserve glazing makeup, wavelength or aggregate metric meaning and permission status before import.

[source-041-link-1]: https://performancecalculator.guardian.com/Terms.aspx

### Material source 042

#### 4.28 AGC Glass Europe / Yourglass configurator

#### Catalogue fields

1. **Publisher** AGC Glass Europe
2. **Release** 2025 (product factsheets)
3. **Materials** glass; glazing
4. **Grades** UNKNOWN
5. **Properties** configured glazing performance
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** UNKNOWN

#### Resource routes

1. **configurator** [Specific conditions for use][source-042-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.
2. **product-catalogue** [product catalogue/factsheets — AGC Glass Europe / Yourglass configurator: linked page][source-042-link-2]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** AGC configurator conditions and current 2025 product factsheets observed 2026-12-04.
    1. [Specific conditions for use][source-042-link-1].
    2. [product catalogue/factsheets — AGC Glass Europe / Yourglass configurator: linked page][source-042-link-2].
2. **Properties/conditions:** AGC says Ug is calculated per EN 673 and relates to centre of glazing.
    1. Product sheets report light transmission/reflection under EN 410 and construction-dependent values.
    2. No sample configuration was fully captured in this research pass.
3. **Local route/format:** product factsheets and configurator output are web-accessible.
    1. No neutral export/API details or file schema were confirmed.
    2. Terms for automated extraction, use of output and data redistribution are not established beyond tool-specific conditions.
    3. mark `UNKNOWN` until exact output and terms are inspected.
4. **Limits:** centre-of-glass Ug must not be treated as whole-window U-factor.
    1. When using the AGC output, record:
        1. Glass makeup.
        2. Coating position.
        3. Gas.
        4. Gap.
        5. Standards.

**Proposition for catalogue access and retrieval**

1. Capture the AGC Yourglass configuration and exact glass makeup, coating, gap, gas and calculation standard.
2. Keep centre-of-glass Ug scoped to the glazing configuration.
3. Review tool-output retention and use terms.

[source-042-link-1]: https://www.agc-yourglass.com/configurator/en/specific-conditions-of-use
[source-042-link-2]: https://www.agc-yourglass.com/

### Material source 043

#### 4.29 Phifer SunTex and technical screen properties

#### Catalogue fields

1. **Publisher** Phifer
2. **Release** UNKNOWN
3. **Materials** shading screens
4. **Grades** SunTex 90; Super Solar Screening+
5. **Properties** solar transmittance; solar reflectance; solar absorptance; openness
6. **Formats** HTML
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original downloaded locally.

#### Resource routes

1. **suntex-90-values** [SunTex 90 sample values][source-043-link-1]
    1. **Route** publisher
2. **suntex-90** [SunTex 90 product page][source-043-link-2]
    1. **Route** publisher
3. **super-solar-screening** [Super Solar Screening+ property definitions][source-043-link-3]
    1. **Route** publisher

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** Phifer commercial shading-screen product and technical pages observed 2026-12-04.
    1. [SunTex 90 sample values][source-043-link-1].
    2. [SunTex 90 product page][source-043-link-2].
    3. [Super Solar Screening+ property definitions][source-043-link-3].
2. **Sample properties:** manufacturer page gives solar transmittance at external installation and 30° profile angle: SunTex 90 Black 12%, SunTex 90 Beige 16%.
    1. comparison screen records include visible transmittance 14–40% for selected products.
    2. Super Solar Screening+ page defines TS/RS/AS and TV/RV/AV and reports openness factor approximately 10% for that product.
    3. Not all requested IR/hemispherical properties are provided in the inspected sample.
3. **Value status/conditions:** manufacturer product data.
    1. Specific profile angle and installation position are stated for solar transmission.
    2. No measurement method, uncertainty or longwave-IR transmittance/emissivity value was captured for the sample.
    3. Some values are fabric-only, while SHGC values in product tools are glazing+fabric system calculations.
4. **Local route/rights:** public pages and product data are manually accessible.
    1. No API/file export or data reuse licence found.
    2. Local extraction/conversion and redistribution `UNKNOWN`.
    3. No original downloaded locally.
5. **Limits:**
    1. The fabric family is relevant; a complete shade object requires:
        1. Solar.
        2. Visible and infrared fractions.
        3. Emissivity.
        4. Fabric thickness/conductivity.
        5. Placement.
        6. Opening multipliers.
    2. These product pages do not provide all such fields.

**Proposition for catalogue access and retrieval**

1. Capture the exact Phifer product and colour with installation side and profile angle.
2. Normalize documented fractions and preserve the original percentages.
3. Verify fabric-only quantities and retain any missing shade inputs as unavailable.

[source-043-link-1]: https://www.phifer.com/blog/understanding-window-screen-terms/
[source-043-link-2]: https://screening.phifer.com/products/suntex-90
[source-043-link-3]: https://www.phifer.com/product/super-solar-screening-plus/

### Material source 044

#### 4.30 DANOTHERM EPS board, Danosa

#### Catalogue fields

1. **Publisher** Danosa
2. **Release** UNKNOWN
3. **Materials** expanded polystyrene; EPS
4. **Grades** DANOTHERM EPS
5. **Properties** thermal conductivity; water absorption
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original retained.

#### Resource routes

1. **danotherm-data-sheet** [DANOTHERM EPS manufacturer product page and linked data sheet][source-044-link-1]
    1. **Route** manual
    2. **Format** PDF
    3. **Manual procedure** Open the product page and select its linked manufacturer data sheet.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source/version/date:** [DANOTHERM EPS manufacturer product page and linked data sheet][source-044-link-1], observed 2026-12-04.
    1. Product page selects an 80 mm, 100 cm by 50 cm board, code 715311.
2. **Sample properties:** density 16 kg/m³ ±10% under EN 1602.
    1. long-term water absorption <5% under the cited EN 12086 row.
    2. declared conductivity 0.037 W/(m K) under EN 12667/EN 12939.
    3. vapour diffusion resistance factor μ=30–80 under EN 12086.
    4. Thermal resistance 2.15 m² K/W for the selected 80 mm product record.
    5. Specific heat, solar/visible absorptance and moisture storage functions are not listed on the page.
3. **Value status/conditions:** manufacturer-declared product values and test-standard citations.
    1. Thermal resistance depends on the selected 80 mm product configuration.
    2. Product page says information applies to cited products and applications and may change without notice.
4. **Acquisition/local route:** public product page with downloadable technical assessment.
    1. product code and selected thickness identify record.
    2. No neutral data API/export schema found.
5. **Terms:** no dataset licence or explicit tabular value redistribution permission found.
    1. Local conversion and redistribution rights `UNKNOWN`.
    2. No original retained.
6. **Limits:** EPS example supplies conductivity, density and vapour-resistance values but lacks heat capacity and measured sorption/liquid-transport curves.
    1. It should not be treated as a full HAMT material record.
7. **Source standard attribution:** the source row labels the water-absorption value with EN 12086, a water-vapour-transmission standard.
    1. This is retained as a vendor-page attribution requiring clarification, not verified as the correct water-absorption test standard.

**Proposition for catalogue access and retrieval**

1. Capture Danosa code 715311 and the selected 80 mm product sheet or assessment.
2. Review its conductivity, resistance and density rows and the water-absorption test attribution.
3. Keep unsupported heat capacity and moisture curves unavailable.

[source-044-link-1]: https://www.danosa.com/global/product/danotherm-placa-eps/

### Material source 045

#### 4.31 ClayTec clay plaster and wood-fibre carrier board

#### Catalogue fields

1. **Publisher** ClayTec
2. **Release** 2023/11 (plaster sheet); 2025/11 (board sheet)
3. **Materials** clay plaster; wood fibre
4. **Grades** Mineral Clay Plaster 20; 05.030; HFA maxi; 09.226
5. **Properties** thermal conductivity; density; water vapour resistance
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No original retained.

#### Resource routes

1. **mineral-clay-plaster-20** [ClayTec Mineral Clay Plaster 20, item 05.030, 2023/11 product sheet][source-045-link-1]
    1. **Route** direct
    2. **Release** 2023/11
    3. **Filename** 05-030_Lehmputz-Mineral-20_11-2023_EN.pdf
    4. **Format** PDF
2. **hfa-maxi** [ClayTec HFA maxi, 2025/11 product sheet][source-045-link-2]
    1. **Route** direct
    2. **Release** 2025/11
    3. **Filename** 09.226_PB_ClayTec-HFA-maxi_11_2025_EN.pdf
    4. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Sources:** [ClayTec Mineral Clay Plaster 20, item 05.030, 2023/11 product sheet][source-045-link-1].
    1. [ClayTec HFA maxi, 2025/11 product sheet][source-045-link-2].
    2. Publisher pages/PDFs observed 2026-12-04.
2. **Clay plaster sample:** Mineral 20 is indoor basecoat/topcoat clay plaster mortar, listed as earth-moist.
    1. composition is natural building clay and sand.
    2. Product sheet states gross density class 2.0.
    3. Conductivity 1.1 W/(m K), μ-value 5/10 and vapour adsorption class WS III.
    4. No specific heat or adsorption isotherm values are supplied in the inspected sheet.
    5. The label “vapour adsorption class” is not a sorption function.
3. **HFA maxi sample:** wood-fibre carrier board page gives approximate bulk density 250 kg/m³.
    1. Conductivity 0.05 W/(m K), μ=5 and heat capacity Cp=2.1 kJ/(kg K).
    2. product thickness is 25 mm and a moisture exposure/store condition is stated.
    3. These are manufacturer product-sheet values, not independent measurements.
4. **Acquisition/local route:** direct public PDFs.
    1. item number, product name and sheet revision identify each.
    2. Manual row extraction.
    3. No neutral data export/API identified.
5. **Terms:** the product sheets state dates and supply/use conditions but no dataset licence or explicit data reuse/redistribution permission.
    1. Local storage, conversion and redistribution rights `UNKNOWN`.
    2. No original retained.
6. **Limits:**
    1. The clay/mineral and wood-fibre sheets provide representative product values; neither supplies:
        1. Complete heat-and-moisture transfer function.
        2. Liquid transport curve.
        3. Sorption isotherm.
        4. Temperature-dependent conductivity or radiative/visible/solar optical properties.

**Proposition for catalogue access and retrieval**

1. Register the exact dated ClayTec plaster and HFA maxi PDFs under confirmed permissions.
2. Transcribe each product independently.
3. Preserve product conditions and verify the HFA maxi heat capacity conversion from kJ/(kg K) to J/(kg K).

[source-045-link-1]: https://claytec.de/wp-content/uploads/2022/09/05-030_Lehmputz-Mineral-20_11-2023_EN.pdf
[source-045-link-2]: https://claytec.de/wp-content/uploads/2025/11/09.226_PB_ClayTec-HFA-maxi_11_2025_EN.pdf

### Material source 046

#### 4.32 Mermet E-Screen textile data

#### Catalogue fields

1. **Publisher** Mermet
2. **Release** UNKNOWN
3. **Materials** shading textile
4. **Grades** E-Screen
5. **Properties** solar optical properties
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No local original acquired.

#### Resource routes

1. **e-screen-product** [Mermet E-Screen textile data][source-046-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source link and evidence:** [Mermet E-Screen textile data][source-046-link-1].
    1. Search-only discovery on 2026-12-04.
    2. Manufacturer product-page lead.
    3. Exact current file, test conditions, complete optical/thermal fields and reuse terms were not inspected.
2. **Access, formats and rights:** candidate web/PDF source.
    1. The following source conditions and permissions remain `UNKNOWN`:
        1. Price.
        2. Source-data retention.
        3. Conversion.
        4. Calculation.
        5. Modification.
        6. Redistribution.
    2. No local original acquired.
3. **Local-use procedure:** identify exact product/colour and official dated technical sheet, record source rows and units, then apply the source-specific mapping in material-format-to-ifc-mapping.md — material-format-to-ifc-mapping.md: source fields, IFC destinations and conditional conversions.

**Proposition for catalogue access and retrieval**

1. Resolve the official dated Mermet E-Screen sheet for the exact colour and fabric.
2. Confirm spectral or aggregate optical field definitions and permissions.
3. Keep the entry discoverable while the sheet and rights are unresolved.

[source-046-link-1]: https://mermetusa.com/e-screen/

### Material source 047

#### 4.33 Warema fabric optical-property publications

#### Catalogue fields

1. **Publisher** Warema
2. **Release** UNKNOWN
3. **Materials** shading fabric
4. **Grades** UNKNOWN
5. **Properties** optical properties
6. **Formats** HTML; PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No local original acquired.

#### Resource routes

1. **warema-publication** [Warema fabric optical-property publications][source-047-link-1]
    1. **Route** manual
    2. **Manual procedure** Follow this source’s access and retrieval procedure below.

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source link and evidence:** [Warema fabric optical-property publications][source-047-link-1].
    1. Search-only discovery on 2026-12-04.
    2. Manufacturer technical-publication lead.
    3. Exact fabric record, neutral download format and reuse terms were not inspected.
2. **Access, formats and rights:** candidate web/PDF source.
    1. The following source conditions and permissions remain `UNKNOWN`:
        1. Price.
        2. Source-data retention.
        3. Conversion.
        4. Calculation.
        5. Modification.
        6. Redistribution.
    2. No local original acquired.
3. **Local-use procedure:** identify exact product/colour and official dated technical sheet, record source rows and units, then apply the source-specific mapping in material-format-to-ifc-mapping.md — material-format-to-ifc-mapping.md: source fields, IFC destinations and conditional conversions.

**Proposition for catalogue access and retrieval**

1. Locate the exact Warema fabric and colour sheet behind the publication.
2. Confirm the test basis, neutral file or PDF route and reuse terms before extracting optical fractions.

[source-047-link-1]: https://newsroom.warema.com/en/press-releases/warema-group/presse/a-question-of-visibility.html

### Material source 048

#### 4.34 Sunbrella solar-protection property table

#### Catalogue fields

1. **Publisher** Sunbrella
2. **Release** UNKNOWN
3. **Materials** shading fabrics
4. **Grades** UNKNOWN
5. **Properties** solar protection properties
6. **Formats** PDF
7. **Evidence status** UNKNOWN
8. **Original acquisition** No local original acquired.

#### Resource routes

1. **solar-protection-table** [Sunbrella solar-protection property table][source-048-link-1]
    1. **Route** direct
    2. **Filename** Solar-Protection-Properties.pdf
    3. **Format** PDF

#### Data licence findings

1. **Data licence** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
2. **Local storage** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
3. **Conversion** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
4. **Calculation** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
5. **Modification** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
6. **Redistribution** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below
7. **Obligations and conditions** UNKNOWN
    1. **Scope** Material data reported in this source entry
    2. **Evidence** Source findings below

#### Source findings

1. **Source link and evidence:** [Sunbrella solar-protection property table][source-048-link-1].
    1. Search-only discovery on 2026-12-04.
    2. Third-party-hosted candidate PDF.
    3. Publisher version, test basis, current product applicability and licence were not inspected.
2. **Access, formats and rights:** candidate web/PDF source.
    1. The following source conditions and permissions remain `UNKNOWN`:
        1. Price.
        2. Source-data retention.
        3. Conversion.
        4. Calculation.
        5. Modification.
        6. Redistribution.
    2. No local original acquired.
3. **Local-use procedure:** identify exact product/colour and official dated technical sheet, record source rows and units, then apply the source-specific mapping in material-format-to-ifc-mapping.md — material-format-to-ifc-mapping.md: source fields, IFC destinations and conditional conversions.

**Proposition for catalogue access and retrieval**

1. Locate a manufacturer-issued revision of the Sunbrella table and the exact fabric and colour.
2. Compare with the candidate PDF, confirm the test basis and permissions, then use reviewed transcription if permitted.

[source-048-link-1]: https://static1.squarespace.com/static/5c6c7ddc7eb88c4253e0e351/t/5d9c9d730d4aa22c0145efb9/1570545011236/Solar-Protection-Properties.pdf
