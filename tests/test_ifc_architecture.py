"""Verify storey classification using controlled native IFC fixtures."""

from contextlib import redirect_stderr, redirect_stdout
from functools import partial
import importlib.util
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from format_translation.ifc_architecture import (
    assign_catalogue_material, assign_model_catalogue_material, assign_model_element_thermal_zone,
    assign_model_room_zones, assign_model_storey,
    classify, classify_file,
    classify_model_object, create_default_room_zones, edit_model_user_tags, edit_object_group, edit_object_tags, main,
    move_object_layer, read_model_construction, read_model_material_scalars, read_object_classification,
    read_model_zone_assignment, read_object_tags, regroup_model_rooms, regroup_rooms, related_room_features,
    rename_object, room_zone_memberships, search, SelectedEditSession,
)


@unittest.skipUnless(importlib.util.find_spec("ifcopenshell"), "requires local IfcOpenShell")
class IFCArchitectureTests(unittest.TestCase):
    def building(self, schema="IFC4"):
        import ifcopenshell
        from ifcopenshell.api import run

        model = ifcopenshell.file(schema=schema)
        if schema == "IFC2X3":
            person = run("owner.add_person", model)
            organisation = run("owner.add_organisation", model)
            run("owner.add_person_and_organisation", model, person=person, organisation=organisation)
            run("owner.add_application", model, application_developer=organisation)
        project = run("root.create_entity", model, ifc_class="IfcProject", name="Fixture building")
        metre = run("unit.add_si_unit", model, unit_type="LENGTHUNIT")
        run("unit.assign_unit", model, units=[metre])
        context = run("context.add_context", model, context_type="Model")
        body = run("context.add_context", model, context_type="Model", context_identifier="Body",
                   target_view="MODEL_VIEW", parent=context)
        building = run("root.create_entity", model, ifc_class="IfcBuilding", name="Building")
        run("aggregate.assign_object", model, products=[building], relating_object=project)
        levels = []
        rooms = []
        for room_name in ("Room A", "Room B"):
            level = run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Floor")
            run("aggregate.assign_object", model, products=[level], relating_object=building)
            room = run("root.create_entity", model, ifc_class="IfcSpace", name=room_name)
            if schema == "IFC2X3":
                room.InteriorOrExteriorSpace = "INTERNAL"
            run("aggregate.assign_object", model, products=[room], relating_object=level)
            levels.append(level)
            rooms.append(room)
        return model, body, building, levels, rooms

    def product(self, model, body, container=None, ifc_class="IfcWall", name=None):
        import numpy as np
        from ifcopenshell.api import run

        product = run("root.create_entity", model, ifc_class=ifc_class, name=name)
        if container is not None:
            run("spatial.assign_container", model, products=[product], relating_structure=container)
        representation = run("geometry.add_wall_representation", model, context=body,
                             length=3.0, height=2.0, thickness=0.15)
        run("geometry.assign_representation", model, product=product, representation=representation)
        transform = np.identity(4)
        transform[:3, 3] = [4.0, -3.0, 0.25]
        run("geometry.edit_object_placement", model, product=product, matrix=transform)
        return product, representation

    def test_model_storey_assignment_preserves_construction_and_manual_layers(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_pset
        from ifcopenshell.util.placement import get_local_placement
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, (lower, upper), (room, _) = self.building(schema)
                for level, height in ((lower, 0.0), (upper, 3.2)):
                    matrix = np.identity(4)
                    matrix[2, 3] = height
                    run("geometry.edit_object_placement", model, product=level, matrix=matrix)
                run("geometry.edit_object_placement", model, product=room, matrix=np.identity(4))
                room.PredefinedType = "INTERNAL"
                occupancy = run("pset.add_pset", model, product=room, name="Pset_SpaceOccupancyRequirements")
                run("pset.edit_pset", model, pset=occupancy, properties={"OccupancyType": "Office"})
                area = run("root.create_entity", model, ifc_class="IfcSpace", predefined_type="GFA", name=room.Name)
                exterior = run("root.create_entity", model, ifc_class="IfcSpace", predefined_type="EXTERNAL",
                               name=room.Name)
                run("aggregate.assign_object", model, products=[area, exterior], relating_object=lower)
                wall, representation = self.product(model, body, lower, name="Panel")
                sibling, sibling_rep = self.product(model, body, lower, name="Panel")
                furnishing, furnishing_rep = self.product(model, body, room, ifc_class="IfcFurnishingElement")
                new_wall, _ = self.product(model, body, name="New wall")
                crossing = model.create_entity("IfcRelReferencedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                                               RelatedElements=[wall], RelatingStructure=upper)
                authored = run("layer.add_layer", model, name="Drafting")
                detail = run("layer.add_layer", model, name="Detail")
                run("layer.assign_layer", model, items=[representation, sibling_rep], layer=authored)
                run("layer.assign_layer", model, items=[sibling_rep], layer=detail)
                classified = assign_model_storey(model, wall.GlobalId, lower.GlobalId)
                former_layer = model.by_id(classified["floor_layer_id"])
                self.assertEqual(assign_model_storey(model, sibling.GlobalId, lower.GlobalId)["floor_layer_id"],
                                 former_layer.id())
                world = get_local_placement(wall.ObjectPlacement)
                sibling_geometry = sibling.Representation.to_string()
                sibling_frame = sibling.ObjectPlacement.to_string()
                original = model.to_string()

                self.assertEqual(lower.Name, upper.Name)
                report = assign_model_storey(model, wall.GlobalId, upper.GlobalId)
                self.assertEqual(report["storey_global_id"], upper.GlobalId)
                self.assertEqual(report["storey_name"], upper.Name)
                self.assertNotEqual(report["floor_layer_id"], former_layer.id())
                self.assertEqual(wall.ContainedInStructure[0].RelatingStructure, upper)
                self.assertEqual(len(wall.ContainedInStructure), 1)
                self.assertEqual(wall.ReferencedInStructures, (crossing,))
                self.assertEqual(crossing.RelatingStructure, upper)
                self.assertEqual(set(representation.LayerAssignments), {authored, model.by_id(report["floor_layer_id"])})
                self.assertEqual(former_layer.AssignedItems, (sibling_rep,))
                self.assertEqual(sibling.Representation.to_string(), sibling_geometry)
                self.assertEqual(sibling.ObjectPlacement.to_string(), sibling_frame)
                np.testing.assert_array_equal(get_local_placement(wall.ObjectPlacement), world)
                self.assertEqual(wall.ObjectPlacement.PlacementRelTo, upper.ObjectPlacement)
                self.assertEqual(search(model, query='IfcWall, Name="Panel"', storey=upper.GlobalId), [wall])

                revised = model.to_string()
                self.assertEqual(assign_model_storey(model, wall.GlobalId, upper.GlobalId), report)
                self.assertEqual(model.to_string(), revised)
                model.undo()
                self.assertEqual(model.to_string(), original)
                model.redo()
                self.assertEqual(model.to_string(), revised)

                move_object_layer(model, wall.GlobalId, authored.id(), detail.id())
                self.assertEqual(read_object_classification(model, wall.GlobalId)["storey_global_id"], upper.GlobalId)
                self.assertEqual(report["floor_layer_id"], assign_model_storey(model, new_wall.GlobalId,
                                                                               upper.GlobalId)["floor_layer_id"])
                same = assign_model_storey(model, furnishing.GlobalId, lower.GlobalId)
                self.assertEqual(same["storey_global_id"], lower.GlobalId)
                self.assertEqual(furnishing.ContainedInStructure[0].RelatingStructure, room)
                furnishing_world = get_local_placement(furnishing.ObjectPlacement)
                assigned_room = assign_model_storey(model, room.GlobalId, upper.GlobalId)
                self.assertEqual(assigned_room["storey_global_id"], upper.GlobalId)
                self.assertEqual(room.Decomposes[0].RelatingObject, upper)
                self.assertEqual(furnishing.ContainedInStructure[0].RelatingStructure, room)
                self.assertEqual(furnishing_rep.LayerAssignments, (model.by_id(report["floor_layer_id"]),))
                np.testing.assert_array_equal(get_local_placement(furnishing.ObjectPlacement), furnishing_world)
                self.assertEqual(area.Decomposes[0].RelatingObject, lower)
                self.assertEqual(exterior.Decomposes[0].RelatingObject, lower)

                path = Path(directory) / "authored-storeys.ifc"
                model.write(str(path))
                reopened = ifcopenshell.open(str(path))
                reopened_room = reopened.by_guid(room.GlobalId)
                self.assertEqual(reopened_room.PredefinedType, "INTERNAL")
                self.assertEqual(get_pset(reopened_room, "Pset_SpaceOccupancyRequirements", "OccupancyType"), "Office")
                self.assertEqual(reopened.by_guid(area.GlobalId).PredefinedType, "GFA")
                self.assertEqual(reopened.by_guid(exterior.GlobalId).PredefinedType, "EXTERNAL")
                reopened_wall = reopened.by_guid(wall.GlobalId)
                np.testing.assert_array_equal(get_local_placement(reopened_wall.ObjectPlacement), world)
                self.assertEqual(reopened_wall.ContainedInStructure[0].RelatingStructure.GlobalId, upper.GlobalId)
                self.assertEqual(reopened_wall.ReferencedInStructures[0].GlobalId, crossing.GlobalId)
                logger = json_logger()
                validate(reopened, logger)
                self.assertEqual(logger.statements, [])

    def test_model_storey_assignment_isolates_shared_representations_and_authored_overrides(self):
        from ifcopenshell.api import run

        model, body, _, (lower, upper), _ = self.building()
        shared, shared_rep = self.product(model, body, lower)
        sibling, _ = self.product(model, body, lower)
        sibling.Representation = shared.Representation
        manual = run("layer.add_layer", model, name="Manual display")
        run("layer.assign_layer", model, items=[shared_rep], layer=manual)
        report = assign_model_storey(model, shared.GlobalId, upper.GlobalId)
        self.assertIn("shared", report["unresolved"][0])
        self.assertIsNone(report["floor_layer_id"])
        self.assertEqual(sibling.ContainedInStructure[0].RelatingStructure, lower)
        self.assertEqual(shared_rep.LayerAssignments, (manual,))

        overridden, rep = self.product(model, body, lower)
        layout = run("layer.add_layer", model, name="Independent floor display")
        layout.Identifier = f"3dmodeling:ifc-storey:{upper.GlobalId}"
        run("layer.assign_layer", model, items=[rep], layer=layout)
        before = model.to_string()
        history = tuple(model.history)
        result = assign_model_storey(model, overridden.GlobalId, lower.GlobalId)
        self.assertIn("independent floor layer", result["unresolved"][0])
        self.assertIsNone(result["floor_layer_id"])
        self.assertEqual(model.to_string(), before)
        self.assertEqual(tuple(model.history), history)

    def test_model_storey_assignment_preserves_projection_and_adherence_hosts(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.api import run
        from ifcopenshell.util.placement import get_local_placement

        for schema, relation_type in (
            ("IFC4", "IfcRelProjectsElement"),
            ("IFC4X3_ADD2", "IfcRelProjectsElement"),
            ("IFC4X3_ADD2", "IfcRelAdheresToElement"),
        ):
            with self.subTest(schema=schema, relation=relation_type):
                model, body, _, (lower, upper), _ = self.building(schema)
                for level, height in ((lower, 0.0), (upper, 3.2)):
                    matrix = np.identity(4)
                    matrix[2, 3] = height
                    run("geometry.edit_object_placement", model, product=level, matrix=matrix)
                host, _ = self.product(model, body, lower, name="Host")
                sibling, sibling_rep = self.product(model, body, lower, name="Sibling")
                projection = relation_type == "IfcRelProjectsElement"
                feature, feature_rep = self.product(model, body, ifc_class=(
                    "IfcProjectionElement" if projection else "IfcSurfaceFeature"
                ))
                related = {"RelatedFeatureElement": feature} if projection else {"RelatedSurfaceFeatures": [feature]}
                relation = model.create_entity(relation_type, GlobalId=ifcopenshell.guid.new(),
                                               RelatingElement=host, **related)
                frame = get_local_placement(feature.ObjectPlacement)
                run("geometry.edit_object_placement", model, product=feature, matrix=frame)
                self.assertEqual(feature.ObjectPlacement.PlacementRelTo, host.ObjectPlacement)

                original = model.to_string()
                history = tuple(model.history)
                future = tuple(model.future)
                with self.assertRaisesRegex(ValueError, "follows its existing host"):
                    assign_model_storey(model, feature.GlobalId, upper.GlobalId)
                self.assertEqual(model.to_string(), original)
                self.assertEqual(tuple(model.history), history)
                self.assertEqual(tuple(model.future), future)

                classify(model)
                feature_type = "Projection Element" if projection else "Surface Feature"
                self.assertEqual(feature.Name, f"{feature_type} {feature.GlobalId}")
                self.assertEqual(host.Name, "Host")
                self.assertEqual(len(feature_rep.LayerAssignments), 1)
                floor_layer, = feature_rep.LayerAssignments
                self.assertEqual(floor_layer.Identifier, f"3dmodeling:ifc-storey:{lower.GlobalId}")
                feature_floor = assign_model_storey(model, feature.GlobalId, lower.GlobalId)
                self.assertEqual(feature_floor["floor_layer_id"], floor_layer.id())
                self.assertEqual(feature.ContainedInStructure, ())
                self.assertIn(model.by_id(feature_floor["floor_layer_id"]), feature_rep.LayerAssignments)
                sibling_floor = assign_model_storey(model, sibling.GlobalId, lower.GlobalId)
                self.assertEqual(sibling_floor["floor_layer_id"], feature_floor["floor_layer_id"])
                before_move = model.to_string()
                relation_text = relation.to_string()
                sibling_geometry = sibling.Representation.to_string()
                sibling_placement = sibling.ObjectPlacement.to_string()
                assigned = assign_model_storey(model, host.GlobalId, upper.GlobalId)
                self.assertEqual(feature_rep.LayerAssignments, (model.by_id(assigned["floor_layer_id"]),))
                self.assertEqual(feature.ObjectPlacement.PlacementRelTo, host.ObjectPlacement)
                self.assertEqual(feature.ContainedInStructure, ())
                np.testing.assert_array_equal(get_local_placement(feature.ObjectPlacement), frame)
                self.assertEqual(relation.to_string(), relation_text)
                self.assertEqual(sibling.ContainedInStructure[0].RelatingStructure, lower)
                self.assertEqual(sibling_rep.LayerAssignments, (model.by_id(sibling_floor["floor_layer_id"]),))
                self.assertEqual(sibling.Representation.to_string(), sibling_geometry)
                self.assertEqual(sibling.ObjectPlacement.to_string(), sibling_placement)
                after_move = model.to_string()
                model.undo()
                self.assertEqual(model.to_string(), before_move)
                model.redo()
                self.assertEqual(model.to_string(), after_move)

    def test_selected_model_classification_preserves_native_owners_and_history(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_type
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, _ = self.building(schema)
                target, shape = self.product(model, body, levels[0], name="Panel")
                sibling, _ = self.product(model, body, levels[0], name="Panel")
                unnamed, _ = self.product(model, body, ifc_class="IfcBuildingElementProxy")
                opening, _ = self.product(model, body, ifc_class="IfcOpeningElement", name="Service opening")
                wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Partition")
                typed = model.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(),
                                            RelatedObjects=[target, sibling], RelatingType=wall_type)
                void = model.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(),
                                           RelatingBuildingElement=target, RelatedOpeningElement=opening)
                material = model.create_entity("IfcMaterial", Name="Source concrete")
                layers = model.create_entity("IfcMaterialLayerSet", MaterialLayers=[
                    model.create_entity("IfcMaterialLayer", Material=material, LayerThickness=0.15)
                ])
                usage = model.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=layers,
                                            LayerSetDirection="AXIS2", DirectionSense="POSITIVE",
                                            OffsetFromReferenceLine=0.0)
                association = model.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(),
                                                  RelatedObjects=[target], RelatingMaterial=usage)
                data = run("pset.add_pset", model, product=target, name="SourceData")
                run("pset.edit_pset", model, pset=data,
                    properties={"Finish": "Painted", "Shape": "Straight", "AssetReference": "A-7"})
                user_properties = data.HasProperties
                colour = model.create_entity("IfcColourRgb", Name="Source blue", Red=0., Green=0., Blue=1.)
                shading = model.create_entity("IfcSurfaceStyleShading", SurfaceColour=colour)
                style = model.create_entity("IfcSurfaceStyle", Name="Source finish", Side="BOTH", Styles=[shading])
                styled_item = model.create_entity("IfcStyledItem", Item=shape.Items[0], Styles=[style])
                ids = {key: item.GlobalId for key, item in
                       {"target": target, "sibling": sibling, "unnamed": unnamed}.items()}
                original_id = target.id()
                original_subtype = target.PredefinedType
                placement = target.ObjectPlacement
                query = (
                    'IfcWall, Name="Panel", SourceData.Finish="Painted", '
                    'SourceData.Shape="Straight", SourceData.AssetReference="A-7"'
                )
                self.assertEqual({item.GlobalId for item in search(model, query='IfcWall, Name="Panel"')},
                                 {ids["target"], ids["sibling"]})
                self.assertEqual([item.GlobalId for item in search(model, query=query)], [ids["target"]])
                original = model.to_string()
                with self.assertRaisesRegex(ValueError, "cannot retain.*assigned type"):
                    classify_model_object(model, ids["target"], ifc_class="IfcBeam")
                self.assertEqual(model.to_string(), original)
                self.assertFalse(model.history)

                result = classify_model_object(model, ids["target"], ifc_class="IfcWallStandardCase")
                self.assertEqual(result["ifc_class"], "IfcWallStandardCase")
                self.assertEqual(result["name"], "Panel")
                self.assertEqual(result["storey_global_id"], levels[0].GlobalId)
                target = model.by_guid(ids["target"])
                self.assertEqual(target.id(), original_id)
                self.assertEqual(target.PredefinedType, original_subtype)
                self.assertEqual(target.ObjectPlacement, placement)
                self.assertEqual(target.Representation.Representations, (shape,))
                self.assertEqual(get_type(target), wall_type)
                self.assertEqual(typed.RelatedObjects, (target, sibling))
                self.assertEqual(void.RelatingBuildingElement, target)
                self.assertEqual(void.RelatedOpeningElement, opening)
                self.assertEqual(association.RelatedObjects, (target,))
                self.assertEqual(association.RelatingMaterial, usage)
                self.assertEqual(styled_item.Item, shape.Items[0])
                self.assertEqual(data.HasProperties, user_properties)
                self.assertEqual(sibling.is_a(), "IfcWall")
                self.assertEqual([item.GlobalId for item in search(model, query=query)], [ids["target"]])
                revised = model.to_string()
                history = tuple(model.history)
                future = tuple(model.future)
                with self.assertRaisesRegex(ValueError, "requires exactly one direct IfcMaterialLayerSetUsage"):
                    classify_model_object(model, ids["sibling"], ifc_class="IfcWallStandardCase")
                self.assertEqual(model.to_string(), revised)
                self.assertEqual(tuple(model.history), history)
                self.assertEqual(tuple(model.future), future)
                self.assertEqual(model.by_guid(ids["sibling"]).HasAssociations, ())
                self.assertEqual(classify_model_object(model, ids["target"]), result)
                self.assertEqual(len(model.history), 1)
                model.undo()
                self.assertEqual(model.to_string(), original)
                model.redo()
                self.assertEqual(model.to_string(), revised)

                result = classify_model_object(model, ids["target"], ifc_class="IfcWall", name="Service wall")
                self.assertEqual((result["name"], result["ifc_class"]), ("Service wall", "IfcWall"))
                self.assertEqual(len(model.history), 2)
                self.assertEqual((sibling.Name, sibling.is_a()), ("Panel", "IfcWall"))
                self.assertEqual(data.HasProperties, user_properties)
                redirected = model.to_string()
                model.undo()
                self.assertEqual(model.to_string(), revised)
                model.redo()
                self.assertEqual(model.to_string(), redirected)
                model.undo()
                self.assertEqual(model.to_string(), revised)

                result = classify_model_object(model, ids["unnamed"], ifc_class="IfcWall")
                self.assertEqual(result["name"], f"Wall {ids['unnamed']}")
                self.assertIn("no owning storey", result["unresolved"])
                self.assertIn("no native thermal zone association", result["unresolved"])
                file_path = Path(directory) / "edited.ifc"
                model.write(str(file_path))
                reopened = ifcopenshell.open(file_path)
                self.assertEqual(reopened.by_guid(ids["target"]).is_a(), "IfcWallStandardCase")
                self.assertEqual([item.GlobalId for item in search(reopened, query=query)], [ids["target"]])
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_native_construction_survives_model_edit_and_reopen(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.api import run
        from ifcopenshell.util.placement import get_local_placement
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, _ = self.building(schema)
                project, = model.by_type("IfcProject")
                length, = project.UnitsInContext.Units
                length.Prefix = "MILLI"
                wall, _ = self.product(model, body, levels[0], name="Source wall")
                reversed_wall, _ = self.product(model, body, levels[0], name="Opposite usage")
                reversed_frame = np.diag([-1.0, -1.0, 1.0, 1.0])
                reversed_frame[:3, 3] = [-4.0, 3.0, 0.25]
                run("geometry.edit_object_placement", model, product=reversed_wall, matrix=reversed_frame)
                inherited_wall, _ = self.product(model, body, levels[0], name="Type only")
                sibling, _ = self.product(model, body, levels[0], name="Untouched wall")
                wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Source type")
                model.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(),
                                    RelatedObjects=[wall, reversed_wall, inherited_wall], RelatingType=wall_type)

                core = model.create_entity("IfcMaterial", Name="Source material")
                finish = model.create_entity("IfcMaterial", Name="Comparison layer material")
                density = model.create_entity("IfcPropertySingleValue", Name="MassDensity",
                                              NominalValue=model.create_entity("IfcMassDensityMeasure", 2250.0))
                properties = model.create_entity("IfcMaterialProperties", Name="Pset_MaterialCommon",
                                                 Material=core, Properties=[density])
                reference = model.create_entity("IfcLibraryReference", Identification="source-core")
                source_link = model.create_entity("IfcExternalReferenceRelationship", RelatingReference=reference,
                                                  RelatedResourceObjects=[core])
                core_layer = model.create_entity("IfcMaterialLayer", Material=core, LayerThickness=150.0)
                finish_layer = model.create_entity("IfcMaterialLayerWithOffsets", Material=finish,
                                                   LayerThickness=50.0, OffsetDirection="AXIS3",
                                                   OffsetValues=[-5.0, 10.0])
                stack = model.create_entity("IfcMaterialLayerSet", MaterialLayers=[core_layer, finish_layer])
                usage = model.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=stack,
                                            LayerSetDirection="AXIS2", DirectionSense="POSITIVE",
                                            OffsetFromReferenceLine=-25.0, ReferenceExtent=3000.0)
                reverse = model.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=stack,
                                              LayerSetDirection="AXIS2", DirectionSense="NEGATIVE",
                                              OffsetFromReferenceLine=25.0, ReferenceExtent=3000.0)

                def assign(owner, material):
                    return model.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(),
                                               RelatedObjects=[owner], RelatingMaterial=material)

                type_relation = assign(wall_type, stack)
                relations = [(wall, wall, assign(wall, usage)),
                             (reversed_wall, reversed_wall, assign(reversed_wall, reverse)),
                             (inherited_wall, wall_type, type_relation),
                             (wall_type, wall_type, type_relation),
                             (sibling, sibling, assign(sibling, core))]

                constituent_object, _ = self.product(model, body, levels[0], name="Constituent object")
                constituents = [model.create_entity("IfcMaterialConstituent", Material=material, Fraction=fraction)
                                for material, fraction in ((core, 0.75), (finish, 0.25))]
                constituent_set = model.create_entity("IfcMaterialConstituentSet",
                                                      MaterialConstituents=constituents)
                relations.append((constituent_object, constituent_object, assign(constituent_object, constituent_set)))

                profile_object, _ = self.product(model, body, levels[0], "IfcColumn", "Profile object")
                profile = model.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=150.0, YDim=200.0)
                material_profile = model.create_entity("IfcMaterialProfile", Material=core, Profile=profile)
                profile_set = model.create_entity("IfcMaterialProfileSet", MaterialProfiles=[material_profile])
                profile_usage = model.create_entity("IfcMaterialProfileSetUsage", ForProfileSet=profile_set,
                                                    CardinalPoint=5, ReferenceExtent=2000.0)
                relations.append((profile_object, profile_object, assign(profile_object, profile_usage)))

                assembly = run("root.create_entity", model, ifc_class="IfcElementAssembly", name="Assembly")
                part = run("root.create_entity", model, ifc_class="IfcBuildingElementPart", name="Independent part")
                decomposition = run("aggregate.assign_object", model, products=[part], relating_object=assembly)
                relations.append((part, part, assign(part, finish)))
                expected_entities = [length, core, finish, density, properties, reference, source_link,
                                     core_layer, finish_layer, stack, usage, reverse,
                                     *constituents, constituent_set, profile, material_profile, profile_set,
                                     profile_usage, assembly, part, decomposition, sibling]
                expected_text = {entity.id(): str(entity) for entity in expected_entities}
                frames = {element.GlobalId: get_local_placement(element.ObjectPlacement)
                          for element in (wall, reversed_wall, inherited_wall, sibling)}
                source = Path(directory) / "authored.ifc"
                model.write(str(source))
                original = source.read_bytes()
                before = model.to_string()
                self.assertEqual(read_model_construction(model, assembly.GlobalId), (None, None))
                for target, owner, relation in relations:
                    self.assertEqual(read_model_construction(model, target.GlobalId), (owner, relation))
                self.assertEqual(model.to_string(), before)
                self.assertFalse(model.history)

                rename_object(model, wall.GlobalId, "Edited wall")
                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                classify(model)
                saved = Path(directory) / "model-edit.ifc"
                model.write(str(saved))
                reopened = ifcopenshell.open(str(saved))
                self.assertEqual(reopened.by_guid(wall.GlobalId).Name, "Edited wall")
                self.assertEqual(source.read_bytes(), original)
                for target, owner, relation in relations:
                    resolved_owner, resolved_relation = read_model_construction(reopened, target.GlobalId)
                    self.assertEqual(resolved_owner.GlobalId, owner.GlobalId)
                    self.assertEqual(str(resolved_relation), str(relation))
                _, reopened_relation = read_model_construction(reopened, wall.GlobalId)
                reopened_usage = reopened_relation.RelatingMaterial
                self.assertEqual([(layer.Material.Name, layer.LayerThickness)
                                  for layer in reopened_usage.ForLayerSet.MaterialLayers],
                                 [("Source material", 150.0), ("Comparison layer material", 50.0)])
                self.assertEqual((reopened_usage.LayerSetDirection, reopened_usage.DirectionSense,
                                  reopened_usage.OffsetFromReferenceLine), ("AXIS2", "POSITIVE", -25.0))
                self.assertEqual({entity_id: str(reopened.by_id(entity_id)) for entity_id in expected_text},
                                 expected_text)
                for global_id, expected in frames.items():
                    np.testing.assert_array_equal(get_local_placement(reopened.by_guid(global_id).ObjectPlacement),
                                                  expected)
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_read_model_construction_rejects_competing_assignments_without_editing(self):
        import ifcopenshell

        model, body, _, levels, _ = self.building()
        wall, _ = self.product(model, body, levels[0])
        for name in ("First assignment", "Second assignment"):
            material = model.create_entity("IfcMaterial", Name=name)
            model.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(),
                                RelatedObjects=[wall], RelatingMaterial=material)
        before = model.to_string()
        with self.assertRaisesRegex(ValueError, "multiple material assignments"):
            read_model_construction(model, wall.GlobalId)
        self.assertEqual(model.to_string(), before)
        self.assertFalse(model.history)

    def test_model_material_reference_preserves_scope_and_resolves_exact_reviewed_revision(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_material
        from ifcopenshell.validate import json_logger, validate

        root = Path(__file__).resolve().parents[1]
        dependencies = [root / "scripts", root / "skills/material-catalogue/scripts"]
        with patch.object(sys, "path", [*map(str, dependencies), *sys.path]), TemporaryDirectory() as directory:
            from material_catalogue import load_catalogue
            from material_catalogue_store import read_record_index, review_candidate, stage_manual_candidate

            directory = Path(directory)
            catalogue = load_catalogue()
            destination = directory / "catalogue"
            source = catalogue.get_source("002")
            resource = catalogue.get_resource("002", "soil")
            identity = {"source_id": "002", "release": "15.0.0", "resource_id": "soil",
                        "source_record_id": "Soil.Concrete"}
            manual = directory / "concrete.json"
            revisions = {}
            for revision, density in ((1, "2250"), (2, "2260")):
                manual.write_text(json.dumps({
                    "identity": {**identity, "revision": 1}, "material": "Concrete", "grade": "Fixture grade",
                    "values": [{"property_id": "density", "property_name": "Mass density",
                                "original_value": density, "original_unit": "kg/m3",
                                "evidence_status": "library-default",
                                "source_locator": {"location": f"Fixture table, row {revision}",
                                                   "publication_title": "Reviewed fixture publication"}}],
                }), encoding="utf-8")
                staged = stage_manual_candidate(destination, source.id, manual, catalogue=catalogue)
                reviewed, = review_candidate(catalogue, destination, staged.sha256, "Review fixture material")
                self.assertEqual(reviewed.identity.revision, revision)
                revisions[revision] = reviewed

            for schema in ("IFC4", "IFC4X3_ADD2"):
                with self.subTest(schema=schema):
                    model, body, _, levels, _ = self.building(schema)
                    occurrence, _ = self.product(model, body, levels[0])
                    inherited, _ = self.product(model, body, levels[0])
                    override, _ = self.product(model, body, levels[0])
                    reviewed_override, _ = self.product(model, body, levels[0])
                    wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Concrete type")
                    run("type.assign_type", model, related_objects=[inherited, override, reviewed_override],
                        relating_type=wall_type)
                    reviewed_direct = assign_catalogue_material(
                        model, reviewed_override.GlobalId, catalogue_directory=destination, **identity, revision=1,
                    )
                    authored = run("material.add_material", model, name="Authored finish")
                    run("material.assign_material", model, products=[override], material=authored)
                    taxonomy = model.create_entity("IfcClassification", Name="Fixture taxonomy", Edition="2020")
                    code = model.create_entity("IfcClassificationReference", Identification="F1",
                                               ReferencedSource=taxonomy)
                    model.create_entity("IfcExternalReferenceRelationship", RelatingReference=code,
                                        RelatedResourceObjects=[authored])
                    assign = partial(assign_model_catalogue_material, model, catalogue_directory=destination,
                                     **identity)
                    baseline = model.to_string()
                    with self.assertRaisesRegex(ValueError, "Specify the exact reviewed catalogue revision"):
                        assign(occurrence.GlobalId)
                    with self.assertRaisesRegex(ValueError, "positive reviewed catalogue revision"):
                        assign(occurrence.GlobalId, revision="")
                    self.assertEqual(model.to_string(), baseline)

                    legacy_owner, _ = self.product(model, body, levels[0])
                    legacy_sibling, _ = self.product(model, body, levels[0])
                    legacy_material = assign_catalogue_material(model, legacy_owner.GlobalId,
                                                                catalogue_directory=destination,
                                                                **identity, revision=1)
                    legacy_rel, = legacy_owner.HasAssociations
                    legacy_rel.RelatedObjects = [legacy_owner, legacy_sibling]
                    shared = model.to_string()
                    with self.assertRaisesRegex(ValueError, "shares a material"):
                        assign(legacy_owner.GlobalId, revision=1)
                    self.assertEqual(model.to_string(), shared)
                    legacy_rel.RelatedObjects = [legacy_owner]
                    self.assertEqual(legacy_material.HasExternalReferences, ())
                    unrelated_library = model.create_entity("IfcLibraryInformation", Name="Other catalogue")
                    unrelated_reference = model.create_entity("IfcLibraryReference", Identification="Soil.Concrete",
                                                             ReferencedLibrary=unrelated_library)
                    model.create_entity("IfcExternalReferenceRelationship", RelatingReference=unrelated_reference,
                                        RelatedResourceObjects=[legacy_material])
                    unlinked = model.to_string()
                    self.assertEqual(assign(legacy_owner.GlobalId, revision=1), legacy_material)
                    model.undo()
                    self.assertEqual(model.to_string(), unlinked)
                    model.redo()
                    selected, = (link.RelatingReference for link in legacy_material.HasExternalReferences
                                 if link.RelatingReference.is_a("IfcLibraryReference")
                                 and link.RelatingReference.Location == resource.url)
                    selected.Identification = "Soil.OtherConcrete"
                    competing = model.to_string()
                    with self.assertRaisesRegex(ValueError, "conflicting catalogue source reference"):
                        assign(legacy_owner.GlobalId, revision=1)
                    self.assertEqual(model.to_string(), competing)
                    selected.Identification = identity["source_record_id"]
                    baseline = model.to_string()
                    self.assertEqual(assign(legacy_owner.GlobalId, revision=1), get_material(legacy_owner))
                    self.assertEqual(model.to_string(), baseline)

                    first = assign(occurrence.GlobalId, revision=1)
                    model.undo()
                    self.assertEqual(model.to_string(), baseline)
                    model.redo()
                    first = get_material(occurrence)
                    second = assign(wall_type.GlobalId, revision=2)
                    self.assertEqual(get_material(inherited), second)
                    self.assertIsNone(get_material(inherited, should_inherit=False))
                    self.assertEqual(get_material(override), authored)
                    self.assertEqual(get_material(reviewed_override), reviewed_direct)
                    self.assertEqual(reviewed_direct.HasExternalReferences, ())
                    inherited_reference_ids = tuple(ref.id() for ref in second.HasExternalReferences)
                    self.assertEqual(assign(reviewed_override.GlobalId, revision=1), reviewed_direct)
                    original_library, = (link for link in reviewed_direct.HasExternalReferences
                                         if link.RelatingReference.is_a("IfcLibraryReference"))
                    publication, = (link for link in reviewed_direct.HasExternalReferences
                                    if link.RelatingReference.is_a("IfcDocumentReference"))
                    model.remove(publication)
                    override_relation, = reviewed_override.HasAssociations
                    override_relation.RelatedObjects = [reviewed_override, legacy_sibling]
                    shared_partial = model.to_string()
                    with self.assertRaisesRegex(ValueError, "shares a material"):
                        assign(reviewed_override.GlobalId, revision=1)
                    self.assertEqual(model.to_string(), shared_partial)
                    override_relation.RelatedObjects = [reviewed_override]
                    partial_model = model.to_string()
                    self.assertEqual(assign(reviewed_override.GlobalId, revision=1), reviewed_direct)
                    model.undo()
                    self.assertEqual(model.to_string(), partial_model)
                    model.redo()
                    repaired, = (link for link in reviewed_direct.HasExternalReferences
                                 if link.RelatingReference.is_a("IfcDocumentReference"))
                    self.assertIn(original_library, reviewed_direct.HasExternalReferences)
                    self.assertEqual(repaired.RelatingReference.Identification, "Fixture table, row 1")
                    publication_document = repaired.RelatingReference.ReferencedDocument
                    publication_document.Name = "Different authored title"
                    conflicting_publication = model.to_string()
                    with self.assertRaisesRegex(ValueError, "conflicting publication reference"):
                        assign(reviewed_override.GlobalId, revision=1)
                    self.assertEqual(model.to_string(), conflicting_publication)
                    publication_document.Name = "Reviewed fixture publication"
                    self.assertEqual(tuple(ref.id() for ref in second.HasExternalReferences), inherited_reference_ids)
                    self.assertEqual(get_material(inherited), second)
                    self.assertEqual(get_material(override), authored)
                    before_conflict = model.to_string()
                    self.assertEqual(assign(reviewed_override.GlobalId, revision=1), reviewed_direct)
                    self.assertEqual(assign(occurrence.GlobalId, revision=1), first)
                    with self.assertRaisesRegex(ValueError, "differs from the reviewed catalogue material"):
                        assign(occurrence.GlobalId, revision=2)
                    with self.assertRaisesRegex(ValueError, "inherits a material"):
                        assign(inherited.GlobalId, revision=1)
                    self.assertEqual(model.to_string(), before_conflict)

                    path = directory / f"authored-material-{schema}.ifc"
                    model.write(str(path))
                    reopened = ifcopenshell.open(str(path))
                    reopened_override = get_material(reopened.by_guid(override.GlobalId))
                    preserved, = reopened_override.HasExternalReferences
                    self.assertEqual(preserved.RelatingReference.Identification, "F1")
                    authored_model_associations = ((legacy_owner, 1, None), (occurrence, 1, None),
                                                   (reviewed_override, 1, None), (wall_type, 2, inherited))
                    for owner, revision, inheritor in authored_model_associations:
                        with self.subTest(owner=owner.is_a(), revision=revision):
                            reopened_owner = reopened.by_guid(owner.GlobalId)
                            association, = reopened_owner.HasAssociations
                            self.assertEqual(association.RelatedObjects, (reopened_owner,))
                            material = association.RelatingMaterial
                            self.assertEqual(get_material(reopened_owner), material)
                            if inheritor:
                                self.assertEqual(get_material(reopened.by_guid(inheritor.GlobalId)), material)
                            external = {link.RelatingReference.is_a(): link for link in material.HasExternalReferences}
                            library_link, = (link for link in material.HasExternalReferences
                                             if link.RelatingReference.is_a("IfcLibraryReference")
                                             and link.RelatingReference.Location == resource.url)
                            if owner == legacy_owner:
                                unrelated, = (link.RelatingReference for link in material.HasExternalReferences
                                              if link.RelatingReference.is_a("IfcLibraryReference")
                                              and link.RelatingReference.ReferencedLibrary.Name == "Other catalogue")
                                self.assertEqual(unrelated.Identification, identity["source_record_id"])
                            entry = library_link.RelatingReference
                            self.assertEqual(library_link.RelatedResourceObjects, (material,))
                            self.assertEqual(entry.Identification, identity["source_record_id"])
                            self.assertEqual(entry.Location, resource.url)
                            self.assertEqual(entry.ReferencedLibrary.Name, source.title)
                            self.assertEqual(entry.ReferencedLibrary.Version, identity["release"])
                            self.assertEqual(entry.ReferencedLibrary.Publisher.Name, source.publisher)
                            citation = external["IfcDocumentReference"].RelatingReference
                            self.assertEqual(citation.Identification, f"Fixture table, row {revision}")
                            self.assertEqual(citation.ReferencedDocument.Name, "Reviewed fixture publication")
                            self.assertIsNone(citation.ReferencedDocument.Revision)
                            values = {prop.Name: prop.NominalValue.wrappedValue for group in material.HasProperties
                                      for prop in group.Properties if prop.is_a("IfcPropertySingleValue")}
                            restored, = read_record_index(destination, source_id=values["source_id"],
                                                          release=entry.ReferencedLibrary.Version,
                                                          resource_id=values["resource_id"],
                                                          record_id=entry.Identification,
                                                          revision=values["revision"]).records
                            self.assertEqual(restored, revisions[revision])
                            self.assertEqual(values["grade"], restored.grade)
                            self.assertEqual(values["MassDensity"], float(restored.values[0].original_value))
                    logger = json_logger()
                    validate(reopened, logger, express_rules=True)
                    self.assertEqual(logger.statements, [])

    def test_model_material_retains_typed_source_observations(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_material
        from ifcopenshell.validate import json_logger, validate

        root = Path(__file__).resolve().parents[1]
        dependencies = [root / "scripts", root / "skills/material-catalogue/scripts"]
        with patch.object(sys, "path", [*map(str, dependencies), *sys.path]), TemporaryDirectory() as directory:
            from material_catalogue import load_catalogue
            from material_catalogue_download import register_original
            from material_catalogue_store import review_candidate, stage_manual_candidate

            directory = Path(directory)
            destination = directory / "catalogue"
            catalogue = load_catalogue()
            resource = catalogue.get_resource("002", "soil")
            identity = {"source_id": "002", "release": resource.release, "resource_id": "soil",
                        "source_record_id": "Fixture.observations", "revision": 1}
            original = directory / "Fixture.mo"
            original.write_text('// Wavelength samples: ["1.20",null,"0.75"]\n', encoding="utf-8")
            loaded = register_original(source_id="002", resource=resource, release=resource.release,
                                       destination=destination, file=original)
            spectrum = original.read_text(encoding="utf-8").split(": ", 1)[1].strip()

            def observation(property_id, original_value, original_unit, row, **fields):
                defaults = {"property_id": property_id, "property_name": f"Fixture {property_id}",
                            "original_value": original_value, "original_unit": original_unit,
                            "evidence_status": "measured", "source_locator": {
                                "location": row, "publication_title": f"Fixture source: {row}",
                            }}
                return {**defaults, **fields}

            values = [
                observation("density", "2250.0", "kg/m3", "Table A | row=4", normalized_value=2250,
                            normalized_unit="kg/m³", conditions=[
                                ["Measurement date", "2025-01-03"], ["Fixture | name=", "A | B=C"],
                                ["Fixture | name=", "second reported condition"],
                            ]),
                observation("density", "2250.0", "kg/m3", "Table B = row | 7", normalized_value=2250,
                            normalized_unit="kg/m³", conditions=[["Measurement date", "2025-02-14"]]),
                observation("other", None, None, "Missing", evidence_status="unavailable"),
                observation("other", "", "", "Empty", evidence_status="unavailable"),
                observation("operating_interval", "280 to 310", "K", "Temperature endpoints"),
                observation("brdf_spectral", spectrum, "sr⁻¹", "CSV row 1", evidence_status="measured (partial)",
                            source_locator={"location": "Fixture source, line 1", "filename": original.name,
                                            "artifact_sha256": loaded.sha256, "url": resource.url},
                            conditions=[["Wavelength axis (nm)", "[450,550,650]"], ["theta_in (°)", "25"],
                                        ["phi_in (°)", "90"], ["theta_out (°)", "35"], ["phi_out (°)", "180"]]),
            ]
            source = directory / "observations.json"
            source.write_text(json.dumps({"identity": identity, "material": "Reviewed fixture", "values": values}),
                              encoding="utf-8")
            staged = stage_manual_candidate(destination, identity["source_id"], source, catalogue=catalogue)
            record, = review_candidate(catalogue, destination, staged.sha256, "Review fixture observations")

            for schema in ("IFC4", "IFC4X3_ADD2"):
                with self.subTest(schema=schema):
                    model, body, _, levels, _ = self.building(schema)
                    product, _ = self.product(model, body, levels[0])
                    global_id = product.GlobalId
                    baseline = model.to_string()
                    material = assign_model_catalogue_material(model, global_id, catalogue_directory=destination,
                                                               **identity)
                    model.undo()
                    self.assertEqual(model.to_string(), baseline)
                    model.redo()
                    path = directory / f"authored-observations-{schema}.ifc"
                    model.write(str(path))
                    reopened = ifcopenshell.open(str(path))
                    material = get_material(reopened.by_guid(global_id))
                    before_repeat = reopened.to_string()
                    self.assertEqual(assign_model_catalogue_material(reopened, global_id,
                                                                     catalogue_directory=destination, **identity),
                                     material)
                    self.assertEqual(reopened.to_string(), before_repeat)
                    properties = {group.Name: group.Properties for group in material.HasProperties}
                    self.assertFalse(any(prop.Name.startswith("SourceEvidence") for group in properties.values()
                                         for prop in group))
                    standard_density, = [prop for group in properties.values() for prop in group
                                         if prop.Name == "MassDensity"]
                    self.assertEqual(standard_density.NominalValue.wrappedValue, 2250)

                    observations = {item.Name: item for item in properties["Catalogue source observations"]}
                    self.assertEqual(len(observations), len(record.values))
                    for index, value in enumerate(record.values, start=1):
                        item = observations[f"Observation {index}"]
                        fields = {prop.Name: prop for prop in item.HasProperties}
                        locator = value.source_locator
                        expected = {"Property identifier": value.property_id, "Property name": value.property_name,
                                    "Evidence status": value.evidence_status, "Original value": value.original_value,
                                    "Original unit": value.original_unit, "Normalized value": value.normalized_value,
                                    "Normalized unit": value.normalized_unit, "Source location": locator.location,
                                    "Source filename": locator.filename, "Source SHA-256": locator.artifact_sha256,
                                    "Publication title": locator.publication_title, "Source URL": locator.url}
                        for key, literal in expected.items():
                            if literal is None:
                                self.assertNotIn(key, fields)
                            else:
                                self.assertEqual(fields[key].NominalValue.wrappedValue, literal)
                        for number, (name, literal) in enumerate(value.conditions, start=1):
                            condition = {prop.Name: prop.NominalValue for prop in fields[f"Condition {number}"].HasProperties}
                            self.assertEqual(condition["Name"].wrappedValue, name)
                            self.assertEqual(condition["Value"].wrappedValue, literal)
                            if name == "Measurement date":
                                self.assertTrue(condition["Date"].is_a("IfcDate"))
                                self.assertEqual(condition["Date"].wrappedValue, literal)
                        relation, = item.HasExternalReferences
                        self.assertEqual(relation.RelatedResourceObjects, (item,))
                        reference = relation.RelatingReference
                        if locator.publication_title or locator.filename:
                            self.assertTrue(reference.is_a("IfcDocumentReference"))
                            self.assertEqual(reference.Identification, locator.location)
                            self.assertEqual(reference.ReferencedDocument.Location, locator.url)
                        else:
                            self.assertTrue(reference.is_a("IfcLibraryReference"))
                            self.assertEqual(reference.Identification, identity["source_record_id"])

                    interval, = (prop for prop in observations["Observation 5"].HasProperties
                                 if prop.is_a("IfcPropertyBoundedValue"))
                    self.assertEqual((interval.LowerBoundValue.wrappedValue, interval.UpperBoundValue.wrappedValue),
                                     (280.0, 310.0))
                    self.assertEqual(interval.Unit.Name, "KELVIN")
                    spectral = {prop.Name: prop for prop in observations["Observation 6"].HasProperties}
                    pairs = spectral["Measured wavelength pairs"]
                    self.assertEqual([item.wrappedValue for item in pairs.DefiningValues], [450.0, 650.0])
                    self.assertEqual([item.wrappedValue for item in pairs.DefinedValues], [1.2, 0.75])
                    self.assertEqual(pairs.DefiningUnit.Prefix, "NANO")
                    self.assertEqual(pairs.DefinedUnit.Elements[0].Exponent, -1)
                    self.assertEqual([item.wrappedValue for item in spectral["Unavailable wavelengths"].ListValues],
                                     [550.0])

                    first = observations["Observation 1"]
                    original_relation, = first.HasExternalReferences
                    original_reference = original_relation.RelatingReference
                    competing = reopened.create_entity("IfcDocumentReference", Identification="Wrong row",
                                                       ReferencedDocument=original_reference.ReferencedDocument)
                    competing_relation = reopened.create_entity("IfcExternalReferenceRelationship",
                                                               RelatingReference=competing,
                                                               RelatedResourceObjects=[first])
                    for has_exact_reference in (True, False):
                        with self.subTest(has_exact_reference=has_exact_reference):
                            if not has_exact_reference:
                                reopened.remove(original_relation)
                            with_conflict = reopened.to_string()
                            with self.assertRaisesRegex(ValueError, "competing source reference"):
                                assign_model_catalogue_material(reopened, global_id,
                                                                catalogue_directory=destination, **identity)
                            self.assertEqual(reopened.to_string(), with_conflict)
                    reopened.remove(competing_relation)
                    reopened.remove(competing)
                    unrelated = reopened.create_entity("IfcDocumentReference", Identification="Additional source",
                                                       Name="Separate publication")
                    unrelated_relation = reopened.create_entity("IfcExternalReferenceRelationship",
                                                               RelatingReference=unrelated,
                                                               RelatedResourceObjects=[first])
                    assign_model_catalogue_material(reopened, global_id, catalogue_directory=destination, **identity)
                    self.assertIn(unrelated_relation, first.HasExternalReferences)
                    self.assertEqual({relation.RelatingReference for relation in first.HasExternalReferences},
                                     {original_reference, unrelated})
                    logger = json_logger()
                    validate(reopened, logger, express_rules=True)
                    self.assertEqual(logger.statements, [])

                    legacy_owner = reopened.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(),
                                                          Name="Existing legacy assignment")
                    legacy_material = assign_catalogue_material(reopened, legacy_owner.GlobalId,
                                                                catalogue_directory=destination, **identity)
                    for _ in range(2):
                        duplicate = reopened.create_entity("IfcDocumentReference",
                                                           Identification=original_reference.Identification,
                                                           ReferencedDocument=original_reference.ReferencedDocument)
                        reopened.create_entity("IfcExternalReferenceRelationship", RelatingReference=duplicate,
                                               RelatedResourceObjects=[legacy_material])
                    before_caller_edit = reopened.to_string()
                    reopened.begin_transaction()
                    caller_transaction = reopened.transaction
                    legacy_owner.Name = "Caller owns this edit"
                    before_assignment = reopened.to_string()
                    with self.assertRaisesRegex(ValueError, "ambiguous"):
                        assign_model_catalogue_material(reopened, legacy_owner.GlobalId,
                                                        catalogue_directory=destination, **identity)
                    self.assertIs(reopened.transaction, caller_transaction)
                    self.assertEqual(reopened.to_string(), before_assignment)
                    reopened.end_transaction()
                    reopened.undo()
                    self.assertEqual(reopened.to_string(), before_caller_edit)

    def test_model_material_scalars_resolve_dimensions_units_and_source_status(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_material
        from ifcopenshell.validate import json_logger, validate

        root = Path(__file__).resolve().parents[1]
        dependencies = [root / "scripts", root / "skills/material-catalogue/scripts"]
        with patch.object(sys, "path", [*map(str, dependencies), *sys.path]), TemporaryDirectory() as directory:
            from material_catalogue import load_catalogue
            from material_catalogue_store import review_candidate, stage_manual_candidate

            directory = Path(directory)
            catalogue = load_catalogue()
            release = catalogue.get_resource("002", "soil").release

            def observation(property_id, value, unit, status, row):
                return {"property_id": property_id, "property_name": property_id, "original_value": value,
                        "original_unit": unit, "evidence_status": status, "source_locator": {
                            "publication_title": "Fixture material measurements", "location": f"row {row}",
                        }}

            def review(record_id, values):
                identity = {"source_id": "002", "release": release, "resource_id": "soil",
                            "source_record_id": record_id, "revision": 1}
                source = directory / f"{record_id}.json"
                source.write_text(json.dumps({"identity": identity, "material": record_id, "values": values}),
                                  encoding="utf-8")
                staged = stage_manual_candidate(directory, identity["source_id"], source, catalogue=catalogue)
                record, = review_candidate(catalogue, directory, staged.sha256, "Review authored scalar fixture")
                return identity, record

            identity, record = review("Fixture.thermal-scalar", [
                observation("thermal_conductivity", "0.3", "W/(m·K)", "measured", 1),
                observation("thermal_conductivity", "1.2", "W/K", "measured", 2),
                observation("specific_heat_capacity", "0.9", "kJ/(kg·K)", "library-default", 3),
                observation("density", "1200.0", "kg/m³", "measured", 4),
                observation("density", "1200", "kg/m3", "measured", 5),
            ])
            unresolved_identity, unresolved_record = review("Fixture.thermal-evidence", [
                observation("thermal_conductivity", "0.4", "W/(m·K)", "measured (source conflict)", 6),
                observation("specific_heat_capacity", None, None, "unavailable", 7),
                observation("density", "1200", "kg/m³", "measured", 8),
                observation("density", "1400", "kg/m³", "measured", 9),
            ])

            for schema in ("IFC4", "IFC4X3_ADD2"):
                with self.subTest(schema=schema):
                    model, body, _, levels, _ = self.building(schema)
                    product, _ = self.product(model, body, levels[0])
                    second, _ = self.product(model, body, levels[0])
                    global_id = product.GlobalId
                    second_id = second.GlobalId
                    material = assign_model_catalogue_material(model, global_id, catalogue_directory=directory,
                                                               **identity)
                    assign_model_catalogue_material(model, second_id, catalogue_directory=directory,
                                                    **unresolved_identity)
                    properties = {(group.Name, prop.Name): prop for group in material.HasProperties
                                  for prop in group.Properties}
                    conductivity = properties["Pset_MaterialThermal", "ThermalConductivity"]
                    heat = properties["Pset_MaterialThermal", "SpecificHeatCapacity"]
                    density = properties["Pset_MaterialCommon", "MassDensity"]
                    self.assertTrue(conductivity.NominalValue.is_a("IfcThermalConductivityMeasure"))
                    self.assertTrue(heat.NominalValue.is_a("IfcSpecificHeatCapacityMeasure"))
                    self.assertTrue(density.NominalValue.is_a("IfcMassDensityMeasure"))
                    expected = {"thermal_conductivity": 0.3, "specific_heat_capacity": 900.0, "density": 1200.0}
                    self.assertEqual(read_model_material_scalars(material), expected)

                    project_units = model.by_type("IfcProject")[0].UnitsInContext
                    kilojoule = model.create_entity("IfcSIUnit", UnitType="ENERGYUNIT", Prefix="KILO", Name="JOULE")
                    kilograms, = (part.Unit for part in density.Unit.Elements if part.Unit.UnitType == "MASSUNIT")
                    basis = [model.create_entity("IfcDerivedUnitElement", Unit=kilojoule, Exponent=1),
                             model.create_entity("IfcDerivedUnitElement", Unit=kilograms, Exponent=-1)]
                    basis.extend(part for part in heat.Unit.Elements
                                 if part.Unit.UnitType == "THERMODYNAMICTEMPERATUREUNIT")
                    project_heat = model.create_entity("IfcDerivedUnit", UnitType="SPECIFICHEATCAPACITYUNIT",
                                                       Elements=basis)
                    project_units.Units = [*project_units.Units, project_heat, conductivity.Unit]
                    self.assertEqual(read_model_material_scalars(material), expected)  # Explicit J unit takes precedence.
                    heat.Unit = None
                    heat.NominalValue = model.create_entity("IfcSpecificHeatCapacityMeasure", 0.9)
                    self.assertEqual(read_model_material_scalars(material), expected)   # Project kJ fallback.

                    valid_unit = conductivity.Unit
                    parts = [model.create_entity("IfcDerivedUnitElement", Unit=part.Unit,
                                                 Exponent=2 if part.Unit.UnitType == "LENGTHUNIT" else part.Exponent)
                             for part in valid_unit.Elements]
                    wrong_unit = model.create_entity("IfcDerivedUnit", UnitType="THERMALCONDUCTANCEUNIT",
                                                     Elements=parts)
                    conductivity.Unit = wrong_unit
                    with self.assertRaisesRegex(ValueError, "ThermalConductivity.*unit dimension"):
                        read_model_material_scalars(material)  # W/K cannot use the valid project fallback.
                    conductivity.Unit = valid_unit
                    model.remove(wrong_unit)
                    for part in parts:
                        model.remove(part)

                    path = directory / f"authored-material-scalars-{schema}.ifc"
                    model.write(str(path))
                    reopened = ifcopenshell.open(str(path))
                    for object_id, expected_record, expected_scalars in (
                        (global_id, record, expected), (second_id, unresolved_record, {}),
                    ):
                        assigned = get_material(reopened.by_guid(object_id))
                        self.assertEqual(read_model_material_scalars(assigned), expected_scalars)
                        observation_group, = [group for group in assigned.HasProperties
                                              if group.Name == "Catalogue source observations"]
                        self.assertEqual(len(observation_group.Properties), len(expected_record.values))
                        for item, value in zip(observation_group.Properties, expected_record.values, strict=True):
                            literals = {prop.Name: prop.NominalValue.wrappedValue for prop in item.HasProperties
                                        if prop.is_a("IfcPropertySingleValue")}
                            self.assertEqual(literals["Evidence status"], value.evidence_status)
                            self.assertEqual(literals.get("Original value"), value.original_value)
                            self.assertEqual(literals.get("Original unit"), value.original_unit)
                        before = reopened.to_string()
                        self.assertEqual(assign_model_catalogue_material(
                            reopened, object_id, catalogue_directory=directory, **vars(expected_record.identity),
                        ), assigned)
                        self.assertEqual(reopened.to_string(), before)
                    logger = json_logger()
                    validate(reopened, logger, express_rules=True)
                    self.assertEqual(logger.statements, [])

    def test_model_material_retains_modelica_conflict_without_promoting_scalar(self):
        from dataclasses import replace

        import ifcopenshell
        from ifcopenshell.util.element import get_material

        root = Path(__file__).resolve().parents[1]
        dependencies = [root / "scripts", root / "skills/material-catalogue/scripts"]
        with patch.object(sys, "path", [*map(str, dependencies), *sys.path]), TemporaryDirectory() as directory:
            from material_catalogue import load_catalogue
            from material_catalogue_download import register_original
            from material_catalogue_store import extract_candidate, review_candidate

            directory = Path(directory)
            destination = directory / "catalogue"
            catalogue = load_catalogue()
            namespace = "Buildings.HeatTransfer.Data"
            base_classes = f"""within {namespace};
package BaseClasses
  record ThermalProperties
    parameter Modelica.Units.SI.ThermalConductivity k;
    parameter Modelica.Units.SI.Density d;
    parameter Modelica.Units.SI.SpecificHeatCapacity c;
  end ThermalProperties;
end BaseClasses;
"""
            soil = f"""within {namespace};
package Soil
  record Generic
    extends {namespace}.BaseClasses.ThermalProperties;
  end Generic;
  record ConflictBoard = {namespace}.Soil.Generic (k=0.25, d=700, c=840) "Board (k=0.40)";
end Soil;
"""
            manifests = {}
            for resource_id, source in (("base-classes", base_classes), ("soil", soil)):
                resource = catalogue.get_resource("002", resource_id)
                path = directory / resource.filename
                path.write_text(source, encoding="utf-8")
                resource = replace(resource, size_bytes=path.stat().st_size)
                manifests[resource_id] = register_original(
                    source_id="002", resource=resource, release=resource.release, destination=destination, file=path,
                )
            candidate = extract_candidate(catalogue, destination, source_id="002", resource_id="soil",
                                          artifact_sha256=manifests["soil"].sha256,
                                          dependency_sha256=manifests["base-classes"].sha256)
            record, = review_candidate(catalogue, destination, candidate.sha256, "Review synthetic Modelica conflict")
            conductivity, = (value for value in record.values if value.property_id == "thermal_conductivity")
            conflict = "record description gives k=0.40 and parameter binding gives k=0.25"
            self.assertEqual(conductivity.evidence_status, "library-default")
            self.assertIn(("Modelica source conflict", conflict), conductivity.conditions)

            for schema in ("IFC4", "IFC4X3_ADD2"):
                with self.subTest(schema=schema):
                    model, body, _, levels, _ = self.building(schema)
                    product, _ = self.product(model, body, levels[0])
                    global_id = product.GlobalId
                    assign_model_catalogue_material(model, global_id, catalogue_directory=destination,
                                                    **vars(record.identity))
                    path = directory / f"authored-modelica-conflict-{schema}.ifc"
                    model.write(str(path))
                    reopened = ifcopenshell.open(str(path))
                    material = get_material(reopened.by_guid(global_id))
                    self.assertEqual(read_model_material_scalars(material),
                                     {"density": 700.0, "specific_heat_capacity": 840.0})
                    group, = (group for group in material.HasProperties if group.Name == "Catalogue source observations")
                    fields = [{prop.Name: prop for prop in observation.HasProperties} for observation in group.Properties]
                    source_value, = (item for item in fields
                                     if item["Property identifier"].NominalValue.wrappedValue == "thermal_conductivity")
                    self.assertEqual(source_value["Original value"].NominalValue.wrappedValue, "0.25")
                    self.assertEqual(source_value["Evidence status"].NominalValue.wrappedValue, "library-default")
                    conditions = {name.NominalValue.wrappedValue: value.NominalValue.wrappedValue
                                  for prop in source_value.values() if prop.is_a("IfcComplexProperty")
                                  for name, value in [prop.HasProperties[:2]]}
                    self.assertEqual(conditions["Modelica source conflict"], conflict)

    def test_native_roundtrip_keeps_geometry_names_materials_and_spatial_links(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_container, get_layers, get_material
        from ifcopenshell.util.placement import get_local_placement
        from ifcopenshell.util.unit import calculate_unit_scale
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, rooms = self.building(schema)
                named, named_rep = self.product(model, body, levels[0], name="Original wall")
                room_wall, _ = self.product(model, body, rooms[1])
                slab, _ = self.product(model, body, levels[0], ifc_class="IfcSlab", name="   ")
                model.create_entity("IfcRelReferencedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                                    RelatedElements=[named], RelatingStructure=levels[1])
                original_layer = run("layer.add_layer", model, name="Existing author layer")
                run("layer.assign_layer", model, items=[named_rep.Items[0]], layer=original_layer)
                material = run("material.add_material", model, name="Reviewed concrete")
                run("material.assign_material", model, products=[named], type="IfcMaterial", material=material)
                source = Path(directory) / "original.ifc"
                output = Path(directory) / "classified.ifc"
                model.write(str(source))
                source_bytes = source.read_bytes()
                classify_file(source, output)
                result = ifcopenshell.open(str(output))
                logger = json_logger()
                validate(result, logger)
                self.assertEqual(logger.statements, [])
                self.assertEqual(source.read_bytes(), source_bytes)
                self.assertEqual(result.schema_identifier, model.schema_identifier)
                self.assertEqual(calculate_unit_scale(result), calculate_unit_scale(model))
                walls = [result.by_guid(item.GlobalId) for item in (named, room_wall, slab)]
                self.assertEqual(walls[0].Name, "Original wall")
                self.assertIn("Wall", walls[1].Name)
                self.assertIn("Slab", walls[2].Name)
                for actual, expected, storey in zip(walls, (named, room_wall, slab),
                                                    (levels[0], levels[1], levels[0]), strict=True):
                    self.assertEqual(get_container(actual).GlobalId, get_container(expected).GlobalId)
                    self.assertEqual(get_local_placement(actual.ObjectPlacement).tolist(),
                                     get_local_placement(expected.ObjectPlacement).tolist())
                    self.assertEqual([str(item) for item in result.traverse(actual.Representation)],
                                     [str(item) for item in model.traverse(expected.Representation)])
                    self.assertIn("3dmodeling:ifc-storey:" + storey.GlobalId,
                                  {layer.Identifier for layer in get_layers(result, actual)})
                self.assertEqual(get_material(walls[0]).Name, "Reviewed concrete")
                self.assertIn("Existing author layer", {layer.Name for layer in get_layers(result, walls[0])})
                references = result.by_type("IfcRelReferencedInSpatialStructure")
                self.assertEqual(references[0].RelatingStructure.GlobalId, levels[1].GlobalId)
                floor_layers = [layer for layer in result.by_type("IfcPresentationLayerAssignment")
                                if layer.Identifier]
                self.assertEqual(len(floor_layers), 2)
                self.assertEqual(len({layer.Name for layer in floor_layers}), 2)
                classify(result)
                self.assertEqual(len(result.by_type("IfcPresentationLayerAssignment")), 3)
                self.assertEqual(len({item for layer in floor_layers for item in layer.AssignedItems}), 3)

    def test_open_classification_undo_and_redo_preserve_other_model_data(self):
        from ifcopenshell.api import run

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (first, second), _ = self.building(schema)
                named, named_rep = self.product(model, body, first, name="Authored wall")
                layer = run("layer.add_layer", model, name="First floor")
                layer.Identifier = "3dmodeling:ifc-storey:" + first.GlobalId
                run("layer.assign_layer", model, items=[named_rep], layer=layer)
                authored = run("layer.add_layer", model, name="Authored layer")
                run("layer.assign_layer", model, items=[named_rep.Items[0]], layer=authored)
                material = run("material.add_material", model, name="Fixture concrete")
                run("material.assign_material", model, products=[named], type="IfcMaterial", material=material)
                unnamed, unnamed_rep = self.product(model, body, first)
                blank, blank_rep = self.product(model, body, second, name="   ")
                before = model.to_string()

                classify(model)
                after = model.to_string()
                new_layer, = blank_rep.LayerAssignments
                new_layer_id = new_layer.id()
                self.assertEqual(set(layer.AssignedItems), {named_rep, unnamed_rep})
                self.assertEqual(new_layer.Identifier, "3dmodeling:ifc-storey:" + second.GlobalId)
                self.assertEqual(unnamed.Name, f"Wall {unnamed.GlobalId}")
                self.assertEqual(blank.Name, f"Wall {blank.GlobalId}")
                self.assertEqual(len(model.history), 1)

                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                self.assertEqual(model.to_string(), after)
                self.assertEqual(tuple(item.id() for item in blank_rep.LayerAssignments), (new_layer_id,))

                rename_object(model, named.GlobalId, "Revised wall")
                model.undo()
                classify(model)
                self.assertEqual(model.to_string(), after)
                self.assertEqual(len(model.history), 1)
                model.redo()
                self.assertEqual(named.Name, "Revised wall")

    def test_open_classification_joins_caller_transaction(self):
        model, body, building, levels, _ = self.building()
        wall, _ = self.product(model, body, levels[0])
        before = model.to_string()
        for discard in (True, False):
            with self.subTest(discard=discard):
                model.begin_transaction()
                transaction = model.transaction
                building.Name = "Revised building"
                classify(model)
                self.assertIs(model.transaction, transaction)
                self.assertFalse(model.history)
                after = model.to_string()
                if discard:
                    model.discard_transaction()
                    self.assertEqual(model.to_string(), before)
                else:
                    model.end_transaction()
                    model.undo()
                    self.assertEqual(model.to_string(), before)
                    model.redo()
                    self.assertEqual(model.to_string(), after)
                    self.assertEqual(wall.Name, f"Wall {wall.GlobalId}")

    def test_native_classification_reads_relationships_and_preserves_user_properties(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_pset
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (first, second), (room, other_room) = self.building(schema)
                wall, _ = self.product(model, body, room, name="Panel")
                wall.Tag = "Original occurrence ID"
                shared, _ = self.product(model, body, first)
                other, _ = self.product(model, body, second, name="Panel")
                zone = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                other_zone = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                run("spatial.reference_structure", model, products=[room], relating_structure=zone)
                run("spatial.reference_structure", model, products=[other_room], relating_structure=other_zone)
                boundaries = []
                for bounded_room in (room, other_room):
                    boundary = run("root.create_entity", model, ifc_class="IfcRelSpaceBoundary")
                    boundary.RelatingSpace = bounded_room
                    boundary.RelatedBuildingElement = shared
                    boundary.PhysicalOrVirtualBoundary = "PHYSICAL"
                    boundary.InternalOrExternalBoundary = "INTERNAL"
                    boundaries.append(boundary)
                original_relationships = [boundary.to_string() for boundary in boundaries]
                original_shape = [item.to_string() for item in model.traverse(wall.Representation)]
                original_pset = run("pset.add_pset", model, product=wall, name="Pset_WallCommon")
                run("pset.edit_pset", model, pset=original_pset, properties={"IsExternal": False})
                previous = {"type": "Lining panel", "level": second.GlobalId,
                            "thermal-zone": other_zone.GlobalId, "finish": "Brick"}
                previous_set = run("pset.add_pset", model, product=wall, name="CADToolsObjectTags")
                run("pset.edit_pset", model, pset=previous_set, properties=previous)
                previous_entities = [entry.to_string() for entry in model.traverse(previous_set)]

                issues = classify(model)
                expected = {"ifc_class": "IfcWall", "storey_global_id": first.GlobalId,
                            "thermal_zone_global_id": zone.GlobalId, "unresolved": ()}
                self.assertEqual(read_object_classification(model, wall.GlobalId), expected)
                self.assertEqual(read_object_classification(model, room.GlobalId),
                                 {**expected, "ifc_class": "IfcSpace"})
                self.assertIsNone(read_object_classification(model, shared.GlobalId)["thermal_zone_global_id"])
                self.assertTrue(any(identity == shared.GlobalId and "multiple native thermal zones" in reason
                                    for identity, reason in issues))
                self.assertEqual(read_object_classification(model, other.GlobalId), {
                    **expected, "storey_global_id": second.GlobalId, "thermal_zone_global_id": None,
                    "unresolved": ("no native thermal zone association",),
                })
                self.assertEqual(search(model, query="IfcWall", storey=first.GlobalId),
                                 sorted((wall, shared), key=lambda product: product.GlobalId))
                self.assertEqual(room_zone_memberships(model, (room.GlobalId,)), {room: (zone,)})
                self.assertIn((shared, boundaries[0]), related_room_features(model, room_ids=[room.GlobalId])[room])
                self.assertEqual(get_pset(wall, previous_set.Name, "finish"), "Brick")
                self.assertEqual([entry for entry in model.by_type("IfcPropertySet") if entry.Name == previous_set.Name],
                                 [previous_set])
                before_read = model.to_string()
                read_object_classification(model, wall.GlobalId)
                self.assertEqual(model.to_string(), before_read)

                with TemporaryDirectory() as directory:
                    path = Path(directory) / "authored-model.ifc"
                    model.write(str(path))
                    reopened = ifcopenshell.open(str(path))
                reopened_wall = reopened.by_guid(wall.GlobalId)
                self.assertEqual(read_object_classification(reopened, wall.GlobalId), expected)
                self.assertEqual([entry.to_string() for entry in reopened.traverse(
                    reopened.by_guid(previous_set.GlobalId))], previous_entities)
                self.assertEqual(read_object_classification(reopened, other.GlobalId)["storey_global_id"],
                                 second.GlobalId)
                self.assertEqual(reopened_wall.Tag, "Original occurrence ID")
                self.assertEqual([item.to_string() for item in reopened.traverse(reopened_wall.Representation)],
                                 original_shape)
                self.assertEqual([reopened.by_guid(item.GlobalId).to_string() for item in boundaries],
                                 original_relationships)
                self.assertEqual(reopened.by_guid(original_pset.GlobalId).HasProperties[0].NominalValue.wrappedValue,
                                 False)
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_ifc_thermal_reference_supplies_native_zone(self):
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (first, _), (room, other_room) = self.building(schema)
                wall, _ = self.product(model, body, first)
                classify(model)
                self.assertIsNone(read_object_classification(model, wall.GlobalId)["thermal_zone_global_id"])
                zone = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                reference = run("spatial.reference_structure", model, products=[wall, room], relating_structure=zone)
                occupancy_zone = run("root.create_entity", model, ifc_class="IfcSpatialZone",
                                     predefined_type="OCCUPANCY")
                run("spatial.reference_structure", model, products=[other_room], relating_structure=occupancy_zone)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                classify(model)
                self.assertEqual(read_object_classification(model, wall.GlobalId)["thermal_zone_global_id"],
                                 zone.GlobalId)
                self.assertEqual(read_object_classification(model, room.GlobalId)["thermal_zone_global_id"],
                                 zone.GlobalId)
                self.assertIn(reference, wall.ReferencedInStructures)
                self.assertEqual(wall.ContainedInStructure[0].RelatingStructure, first)
                self.assertEqual(room_zone_memberships(model, (room.GlobalId, other_room.GlobalId)),
                                 {room: (zone,), other_room: ()})
                before_default_zoning = model.to_string()
                self.assertEqual(create_default_room_zones(model, (room.GlobalId,)), {})
                self.assertEqual(model.to_string(), before_default_zoning)
                created = create_default_room_zones(model, (room.GlobalId, other_room.GlobalId))
                self.assertEqual(set(created), {other_room})
                self.assertEqual(room_zone_memberships(model, (room.GlobalId, other_room.GlobalId)),
                                 {room: (zone,), other_room: (created[other_room],)})

    def test_native_host_relationships_supply_unique_storey(self):
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (first, second), _ = self.building(schema)
                wall, _ = self.product(model, body, first)
                opening, _ = self.product(model, body, ifc_class="IfcOpeningElement")
                door, _ = self.product(model, body, ifc_class="IfcDoor")
                voids = run("feature.add_feature", model, feature=opening, element=wall)
                fills = run("feature.add_filling", model, opening=opening, element=door)
                other_opening, _ = self.product(model, body, ifc_class="IfcOpeningElement")
                conflicting, _ = self.product(model, body, ifc_class="IfcDoor")
                run("feature.add_feature", model, feature=other_opening, element=wall)
                conflicting_fills = run("feature.add_filling", model, opening=other_opening, element=conflicting)
                if schema == "IFC2X3":
                    for relationship in (fills, conflicting_fills):
                        relationship.OwnerHistory = run("owner.create_owner_history", model)
                direct = run("spatial.assign_container", model, products=[conflicting], relating_structure=second)
                original_relationships = [item.to_string() for item in (voids, fills, direct)]
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

                issues = classify(model)
                for product in (wall, opening, door, other_opening):
                    self.assertEqual(read_object_classification(model, product.GlobalId)["storey_global_id"],
                                     first.GlobalId)
                self.assertEqual(search(model, query="IfcDoor", storey=first.GlobalId), [door])
                self.assertIsNone(read_object_classification(model, conflicting.GlobalId)["storey_global_id"])
                self.assertTrue(any(identity == conflicting.GlobalId and "ambiguous owning storeys" in reason
                                    for identity, reason in issues))
                self.assertEqual(conflicting.ContainedInStructure, (direct,))
                self.assertEqual(direct.RelatingStructure, second)
                self.assertEqual([item.to_string() for item in (voids, fills, direct)], original_relationships)

    def test_legacy_exporter_tag_helper_localizes_shared_occurrence_values(self):
        from ifcopenshell.api import run

        model, body, _, (first, _), _ = self.building()
        wall, _ = self.product(model, body, first, name="One")
        sibling, _ = self.product(model, body, first, name="Two")
        pset = run("pset.add_pset", model, product=wall, name="CADToolsObjectTags")
        value = model.create_entity("IfcPropertySingleValue", Name="finish",
                                    NominalValue=model.create_entity("IfcLabel", "Existing"))
        pset.HasProperties = [value]
        relation = run("pset.assign_pset", model, products=[sibling], pset=pset)
        before = model.to_string()
        edit_object_tags(model, wall.GlobalId, {"finish": "Timber"})
        self.assertEqual(read_object_tags(model, wall.GlobalId)["finish"], "Timber")
        self.assertEqual(read_object_tags(model, sibling.GlobalId), {"finish": "Existing"})
        self.assertEqual(relation.RelatedObjects, (sibling,))
        self.assertEqual(relation.RelatingPropertyDefinition, pset)
        self.assertEqual(value.NominalValue.wrappedValue, "Existing")
        model.undo()
        self.assertEqual(model.to_string(), before)

    def test_authoring_edits_standard_classification_and_shared_user_tags(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (first, second), (room, other_room) = self.building(schema)
                target, _ = self.product(model, body, first, name="Selected")
                sibling, _ = self.product(model, body, first, name="Sibling")
                target_id, sibling_id = target.GlobalId, sibling.GlobalId
                zones = []
                boundaries = []
                for bounded_room in (room, other_room):
                    zone = run("root.create_entity", model, ifc_class="IfcSpatialZone",
                               predefined_type="THERMAL")
                    run("spatial.reference_structure", model, products=[bounded_room], relating_structure=zone)
                    zones.append(zone)
                    boundary = run("root.create_entity", model, ifc_class="IfcRelSpaceBoundary")
                    boundary.RelatingSpace = bounded_room
                    boundary.RelatedBuildingElement = target
                    boundary.PhysicalOrVirtualBoundary = "PHYSICAL"
                    boundary.InternalOrExternalBoundary = "INTERNAL"
                    boundaries.append(boundary)
                side_info = read_model_zone_assignment(model, target_id)["sides"]
                self.assertIsNone(read_object_classification(model, target_id)["thermal_zone_global_id"])

                pset = run("pset.add_pset", model, product=target, name="CADToolsObjectTags")
                original_tags = {"finish": "painted", "condition": "Existing", "asset": "A-01"}
                nominal_types = {"finish": "IfcText", "condition": "IfcLabel", "asset": "IfcIdentifier"}
                pset.HasProperties = [
                    model.create_entity("IfcPropertySingleValue", Name=name,
                                        NominalValue=model.create_entity(nominal_types[name], value))
                    for name, value in original_tags.items()
                ]
                run("pset.assign_pset", model, products=[sibling], pset=pset)
                self.assertEqual(read_object_tags(model, target_id), original_tags)
                with self.assertRaisesRegex(ValueError, "IFC label property"):
                    edit_object_tags(model, target_id, {"finish": "timber"})
                with self.assertRaisesRegex(ValueError, "native IFC"):
                    edit_model_user_tags(model, target_id, {"level": "Other", "finish": "Unexpected"})
                expected_tags = {"finish": "timber", "condition": "Revised", "asset": "A-02", "access": ""}
                edit_model_user_tags(model, target_id, expected_tags)
                self.assertEqual(read_object_tags(model, target_id), expected_tags)
                self.assertEqual(read_object_tags(model, sibling_id), original_tags)

                selected_zone_id = zones[1].GlobalId
                assign_model_element_thermal_zone(model, target_id, zones[0].GlobalId)
                old_ref = run("spatial.reference_structure", model, products=[sibling], relating_structure=zones[0])
                state = model.to_string()
                assign_model_element_thermal_zone(model, target_id, selected_zone_id)
                self.assertEqual(set(old_ref.RelatedElements), {room, sibling})
                model.undo()
                self.assertEqual(model.to_string(), state)
                model.redo()
                self.assertEqual(read_model_zone_assignment(model, target_id)["sides"], side_info)

                # Associate a material and source reference before changing the storey/layer.
                material = model.create_entity("IfcMaterial", Name="Concrete")
                reference = model.create_entity("IfcLibraryReference", Identification="Soil.Concrete")
                external = model.create_entity("IfcExternalReferenceRelationship", RelatingReference=reference,
                                               RelatedResourceObjects=(material,))
                material_relation = run("material.assign_material", model, products=[target], material=material)
                material_state = (material_relation.to_string(), external.to_string())
                assign_model_storey(model, target_id, second.GlobalId)
                source_layer = run("layer.add_layer", model, name="Original display layer")
                destination_layer = run("layer.add_layer", model, name="Edited display layer")
                target_rep, = target.Representation.Representations
                sibling_rep, = sibling.Representation.Representations
                run("layer.assign_layer", model, items=[target_rep, sibling_rep], layer=source_layer)
                move_object_layer(model, target_id, source_layer.id(), destination_layer.id())
                classify(model)
                state = model.to_string()
                moved_side_info = read_model_zone_assignment(model, target_id)["sides"]
                classify(model)
                self.assertEqual(model.to_string(), state)
                reopened = ifcopenshell.file.from_string(state)
                self.assertEqual(read_object_tags(reopened, target_id), expected_tags)
                self.assertEqual(read_object_tags(reopened, sibling_id), original_tags)
                for guid, expected_types in ((target_id, {**nominal_types, "access": "IfcLabel"}),
                                             (sibling_id, nominal_types)):
                    relation, = reopened.by_guid(guid).IsDefinedBy
                    types = {prop.Name: prop.NominalValue.is_a()
                             for prop in relation.RelatingPropertyDefinition.HasProperties}
                    self.assertEqual(types, expected_types)
                self.assertEqual(read_model_zone_assignment(reopened, target_id)["sides"], moved_side_info)
                self.assertEqual(read_object_classification(reopened, target_id), {
                    "ifc_class": "IfcWall", "storey_global_id": second.GlobalId,
                    "thermal_zone_global_id": selected_zone_id, "unresolved": (),
                })
                self.assertEqual((reopened.by_id(material_relation.id()).to_string(),
                                  reopened.by_id(external.id()).to_string()), material_state)
                self.assertEqual(reopened.by_id(source_layer.id()).AssignedItems[0].id(), sibling_rep.id())
                self.assertEqual(reopened.by_id(destination_layer.id()).AssignedItems[0].id(), target_rep.id())
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_open_classification_rolls_back_after_assignment_failure(self):
        model, body, _, levels, _ = self.building()
        self.product(model, body, levels[0])
        before = model.to_string()
        with patch("ifcopenshell.api.layer.assign_layer", side_effect=RuntimeError("fixture failure")):
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                classify(model)
        self.assertEqual(model.to_string(), before)
        self.assertIsNone(model.transaction)
        self.assertFalse(model.history)

    def test_interrupted_classification_preserves_transaction_ownership_and_redo(self):
        for caller_owns_transaction in (False, True):
            with self.subTest(caller_owns_transaction=caller_owns_transaction):
                model, body, building, levels, _ = self.building()
                wall, _ = self.product(model, body, levels[0])
                rename_object(model, building.GlobalId, "Revised building")
                model.undo()
                before = model.to_string()
                if caller_owns_transaction:
                    model.begin_transaction()
                transaction = model.transaction

                with patch("ifcopenshell.api.layer.assign_layer", side_effect=KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        classify(model)

                self.assertIs(model.transaction, transaction)
                if caller_owns_transaction:
                    self.assertEqual(wall.Name, f"Wall {wall.GlobalId}")
                    model.discard_transaction()
                self.assertEqual(model.to_string(), before)
                self.assertFalse(model.history)
                model.redo()
                self.assertEqual(building.Name, "Revised building")

    def test_open_classification_respects_disabled_history(self):
        model, body, _, levels, _ = self.building()
        wall, representation = self.product(model, body, levels[0])
        model.set_history_size(0)
        classify(model)
        self.assertEqual(wall.Name, f"Wall {wall.GlobalId}")
        self.assertTrue(representation.LayerAssignments)
        self.assertIsNone(model.transaction)
        self.assertFalse(model.history)

    def test_unresolved_relationships_are_not_guessed(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_layers

        model, body, _, levels, _ = self.building()
        missing, _ = self.product(model, body)
        ambiguous, _ = self.product(model, body, levels[0])
        model.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                            RelatedElements=[ambiguous], RelatingStructure=levels[1])
        first, _ = self.product(model, body, levels[0])
        second, _ = self.product(model, body, levels[1])
        second.Representation = first.Representation
        issues = dict(classify(model))
        self.assertIn("no owning storey", issues[missing.GlobalId])
        self.assertIn("ambiguous owning storeys", issues[ambiguous.GlobalId])
        for product in (first, second):
            self.assertIn("is shared", issues[product.GlobalId])
            self.assertEqual(get_layers(model, product), [])
        for storey in levels:
            self.assertIn("no assignable representation", issues[storey.GlobalId])
        self.assertEqual(model.by_type("IfcPresentationLayerAssignment"), [])

    def test_mapped_occurrence_wrappers_get_layers_without_changing_shared_map(self):
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_layers
        from ifcopenshell.validate import json_logger, validate

        model, body, _, levels, _ = self.building()
        shared = run("geometry.add_wall_representation", model, context=body,
                     length=3.0, height=2.0, thickness=0.15)
        wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Wall type")
        run("geometry.assign_representation", model, product=wall_type, representation=shared)
        walls = []
        for level in levels:
            wall = run("root.create_entity", model, ifc_class="IfcWall")
            run("spatial.assign_container", model, products=[wall], relating_structure=level)
            run("type.assign_type", model, related_objects=[wall], relating_type=wall_type)
            run("geometry.edit_object_placement", model, product=wall)
            walls.append(wall)
        classify(model)
        logger = json_logger()
        validate(model, logger, express_rules=True)
        self.assertEqual(logger.statements, [])
        self.assertFalse(shared.LayerAssignments)
        for wall, level in zip(walls, levels, strict=True):
            layer, = get_layers(model, wall)
            self.assertEqual(layer.Identifier, "3dmodeling:ifc-storey:" + level.GlobalId)
            self.assertEqual(search(model, query="IfcWall", layer=layer.Identifier), [wall])

    def test_search_combines_native_properties_with_layer_and_storey(self):
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_layers

        model, body, _, levels, rooms = self.building()
        first, _ = self.product(model, body, rooms[0], name="Panel")
        second, _ = self.product(model, body, rooms[1], name="Panel")
        self.product(model, body, rooms[0], ifc_class="IfcSlab", name="Panel")
        wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Partition")
        run("type.assign_type", model, related_objects=[first, second], relating_type=wall_type)
        group = run("group.add_group", model, name="Review group")
        run("group.assign_group", model, products=[first, second], group=group)
        pset = run("pset.add_pset", model, product=first, name="SourceData")
        run("pset.edit_pset", model, pset=pset, properties={"Finish": "Painted"})
        classify(model)
        layer, = get_layers(model, first)
        query = 'IfcWall, Name="Panel", type="Partition", group="Review group"'
        self.assertEqual(set(search(model, query=query)), {first, second})
        self.assertEqual(set(search(model, query=query, storey=levels[0].Name)), {first, second})
        self.assertEqual(search(model, query=query, storey=levels[1].GlobalId), [second])
        self.assertEqual(search(model, query=query + ', SourceData.Finish="Painted"', layer=layer.Name), [first])
        self.assertEqual(search(model, query=query, layer=layer.Identifier, storey=levels[1].GlobalId), [])
        self.assertEqual(search(model, query=query, layer="Unknown layer"), [])
        self.assertEqual(search(model, query='IfcWall, location="Room B"'), [second])
        initial = model.to_string()
        ids = [result.GlobalId for result in search(model, query=query)]
        representation_type = first.Representation.Representations[0].RepresentationType
        self.assertEqual(search(model, query=query, within=ids, layer=layer.Identifier,
                                representation_type=representation_type), [first])
        self.assertEqual(search(model, query=query, within=[second.GlobalId], layer=layer.Identifier), [])
        self.assertEqual(search(model, query=query, within=[]), [])
        self.assertEqual(search(model, within=[first.GlobalId, first.GlobalId]), [first])
        self.assertEqual(search(model, within=[group.GlobalId]), [group])
        self.assertEqual(search(model, within=[group.GlobalId], representation_type=representation_type), [])
        with self.assertRaisesRegex(ValueError, "No IfcProduct"):
            search(model, within=["unknown"])
        self.assertEqual(model.to_string(), initial)

    def test_search_refinement_preserves_native_selector_semantics(self):
        from ifcopenshell.api import run

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, levels, rooms = self.building(schema)
                wall, _ = self.product(model, body, rooms[0], name="Panel")
                slab, _ = self.product(model, body, rooms[1], ifc_class="IfcSlab", name="Panel")
                group = run("group.add_group", model, name="Panel")
                run("group.assign_group", model, products=[slab], group=group)
                classify(model)
                requests = (
                    ('IfcElement, Name="Panel", group="Panel", location="Room B"',
                     [wall.GlobalId, slab.GlobalId], {"layer": "3dmodeling:ifc-storey:" + levels[1].GlobalId},
                     [slab]),
                    ('IfcWall + Name="Panel"', [slab.GlobalId], {}, [slab]),
                    ('Name="Panel"', [slab.GlobalId, group.GlobalId], {}, [slab]),
                    ('IfcGroup, Name="Panel"', [slab.GlobalId, group.GlobalId], {}, [group]),
                    ('IfcWall, IfcSlab, !IfcWall', [wall.GlobalId, slab.GlobalId], {}, [slab]),
                )
                for query, scope, clues, expected in requests:
                    with self.subTest(query=query):
                        full = search(model, query=query, **clues)
                        self.assertEqual([obj for obj in full if obj.GlobalId in scope], expected)
                        self.assertEqual(search(model, query=query, within=scope, **clues), expected)
                with self.assertRaisesRegex(ValueError, "Invalid IFC selector"):
                    search(model, query="Name=", within=[])

    def test_search_cli_returns_identity_without_writing_the_ifc(self):
        model, body, _, levels, _ = self.building()
        wall, _ = self.product(model, body, levels[0])
        other, _ = self.product(model, body, levels[1], name="Elsewhere")
        with TemporaryDirectory() as directory:
            source = Path(directory) / "original.ifc"
            model.write(str(source))
            original = source.read_bytes()
            stdout = StringIO()
            with redirect_stdout(stdout):
                main(["search", str(source), "--query", wall.GlobalId])
            self.assertEqual(stdout.getvalue().split("\t")[:2], [wall.GlobalId, "IfcWall"])
            self.assertNotIn(other.GlobalId, stdout.getvalue())
            stdout = StringIO()
            with redirect_stdout(stdout):
                main(["search", str(source), "--query", "IfcWall", "--within", other.GlobalId,
                      "--representation-type", other.Representation.Representations[0].RepresentationType])
            self.assertEqual(stdout.getvalue().split("\t")[:2], [other.GlobalId, "IfcWall"])
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(list(source.parent.iterdir()), [source])

            stdout = StringIO()
            with redirect_stdout(stdout):
                main(["search", str(source), "--storey", "Unknown"])
            self.assertEqual(stdout.getvalue(), "")
            for arguments, diagnostic in (
                (["--query", "  "], "Provide an IFC selector"),
                (["--query", "Name="], "Invalid IFC selector"),
            ):
                stderr = StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as result:
                    main(["search", str(source), *arguments])
                self.assertEqual(result.exception.code, 2)
                self.assertIn(diagnostic, stderr.getvalue())

    def test_search_finds_native_room_zones_and_preserves_product_filters(self):
        from ifcopenshell.api import run

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, (first, second) = self.building(schema)
                wall, representation = self.product(model, body, first, name="Panel")
                layer = run("layer.add_layer", model, name="Review layer")
                run("layer.assign_layer", model, items=[representation], layer=layer)
                zones = create_default_room_zones(model, [first.GlobalId, second.GlobalId])
                group = run("group.add_group", model, name=first.Name)
                run("group.assign_group", model, products=[wall], group=group)
                zone = zones[first]
                snapshot = model.to_string()
                history = tuple(model.history)

                self.assertEqual(set(search(model, query="IfcZone")), set(zones.values()))
                self.assertEqual(search(model, query='IfcZone, Name="Room A"'), [zone])
                self.assertEqual(search(model, query=zone.GlobalId), [zone])
                self.assertEqual(search(model, query='Name="Room A"'), [first])
                mixed = f"{zone.GlobalId}, {group.GlobalId}, {wall.GlobalId}"
                self.assertEqual(set(search(model, query=mixed)), {zone, group, wall})
                self.assertEqual(search(model, query=mixed, storey=levels[0].GlobalId), [wall])
                self.assertEqual(search(model, query=mixed, layer=layer.Name), [wall])
                self.assertNotIn(zone, search(model, storey=levels[0].GlobalId))
                self.assertEqual(search(model, layer=layer.Name), [wall])
                self.assertEqual(model.to_string(), snapshot)
                self.assertEqual(tuple(model.history), history)

                source = Path(directory) / "original.ifc"
                model.write(str(source))
                original = source.read_bytes()
                output = StringIO()
                with redirect_stdout(output):
                    main(["search", str(source), "--query", 'IfcZone, Name="Room A"'])
                self.assertEqual(output.getvalue().split("\t"), [zone.GlobalId, "IfcZone", "'Room A'\n"])
                selected_id = output.getvalue().split("\t")[0]
                self.assertEqual(related_room_features(model, zone_ids=[selected_id]), {
                    first: ((wall, wall.ContainedInStructure[0]),),
                })
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(source.parent.iterdir()), [source])

                rename_object(model, selected_id, "Renamed room zone")
                self.assertEqual(search(model, query=selected_id), [zone])
                self.assertEqual(zone.Name, "Renamed room zone")
                model.undo()
                self.assertEqual(model.to_string(), snapshot)

    def test_search_cli_finds_a_layer_on_a_nested_clipping_operand(self):
        from ifcopenshell.api import run
        from ifcopenshell.util.element import get_layers
        from ifcopenshell.validate import json_logger, validate

        model, body, _, levels, _ = self.building()
        wall = run("root.create_entity", model, ifc_class="IfcWall", name="Clipped wall")
        run("spatial.assign_container", model, products=[wall], relating_structure=levels[0])
        representation = run("geometry.add_wall_representation", model, context=body,
                             length=3.0, height=2.0, thickness=0.15,
                             clippings=[{"location": (0.0, 0.0, 1.0), "normal": (0.0, 0.0, 1.0)}])
        run("geometry.assign_representation", model, product=wall, representation=representation)
        run("geometry.edit_object_placement", model, product=wall)
        other, _ = self.product(model, body, levels[1], name="Other wall")
        clipped, = representation.Items
        self.assertTrue(clipped.is_a("IfcBooleanClippingResult"))
        operand = clipped.FirstOperand
        self.assertTrue(operand.is_a("IfcExtrudedAreaSolid"))
        layer = run("layer.add_layer", model, name="Clipping layer")
        layer.Identifier = "clipping-fixture-layer"
        run("layer.assign_layer", model, items=[operand], layer=layer)
        self.assertEqual(get_layers(model, wall), [layer])
        self.assertEqual(get_layers(model, other), [])
        logger = json_logger()
        validate(model, logger, express_rules=True)
        self.assertEqual(logger.statements, [])

        with TemporaryDirectory() as directory:
            path = Path(directory) / "clipped.ifc"
            model.write(str(path))
            original = path.read_bytes()
            for clue in (layer.Name, layer.Identifier):
                with self.subTest(clue=clue):
                    stdout = StringIO()
                    with redirect_stdout(stdout):
                        main(["search", str(path), "--query", "IfcWall", "--layer", clue,
                              "--storey", levels[0].GlobalId])
                    self.assertEqual(stdout.getvalue().splitlines(),
                                     [f"{wall.GlobalId}\tIfcWall\t'Clipped wall'"])
            self.assertEqual(path.read_bytes(), original)

    def test_selected_history_follows_native_cursor_and_eviction(self):
        model, body, _, (floor, _), _ = self.building()
        wall, _ = self.product(model, body, floor, name="Panel")
        sibling, _ = self.product(model, body, floor, name="Sibling")
        model.set_history_size(2)
        session = SelectedEditSession(model)
        both = wall.GlobalId, sibling.GlobalId
        session.select(both)
        session.edit(rename_object, "Test")
        session.select([sibling.GlobalId])
        model.undo()
        self.assertEqual(session.selection, both)
        model.redo()
        session.edit(rename_object, "Redirected")
        self.assertEqual((wall.Name, sibling.Name), ("Test", "Redirected"))
        model.undo()
        model.undo()
        self.assertEqual(session.selection, both)
        session.edit(rename_object, "New")
        self.assertEqual((wall.Name, sibling.Name), ("New", "New"))
        self.assertFalse(model.future)
        session.undo()
        session.select([wall.GlobalId])
        session.edit(rename_object, "Only wall")
        self.assertEqual((wall.Name, sibling.Name), ("Only wall", "Test"))
        rename_object(model, wall.GlobalId, "Foreign step 1")
        rename_object(model, wall.GlobalId, "Foreign step 2")
        self.assertEqual(session.selection, ())
        with self.assertRaises(ValueError):
            session.edit(rename_object, "Evicted")
        self.assertEqual((wall.Name, sibling.Name), ("Foreign step 2", "Test"))

    def test_selected_history_rollback_branch_and_foreign_transaction(self):
        from ifcopenshell.guid import new

        model, body, _, (floor, _), _ = self.building()
        wall, _ = self.product(model, body, floor, name="Panel")
        wall_id = wall.GlobalId
        group = model.create_entity("IfcGroup", GlobalId=new())
        session = SelectedEditSession(model)
        targets = wall_id, group.GlobalId
        session.select(targets)
        initial = model.to_string()
        with self.assertRaises(ValueError):
            session.edit(rename_object, "Rejected batch")
        self.assertEqual(model.to_string(), initial)
        self.assertEqual(session.selection, targets)
        session.select([wall_id])
        session.edit(rename_object, "Edited")
        self.assertEqual(session.undo(), (wall_id,))
        session.edit(rename_object, "Panel")  # unchanged name preserves redo
        session.redo()
        self.assertEqual(model.by_guid(wall_id).Name, "Edited")
        session.undo()
        session.select([])
        with self.assertRaises(ValueError):
            session.redo()
        with self.assertRaises(ValueError):
            session.edit(rename_object, "Empty selection")
        rename_object(model, wall_id, "Other editor")
        with self.assertRaises(ValueError):
            session.undo()
        self.assertEqual(model.by_guid(wall_id).Name, "Other editor")

    def test_rename_uses_native_undo_redo_and_redirect_in_one_model(self):
        import ifcopenshell
        from ifcopenshell.api import run

        model, body, _, levels, _ = self.building()
        wall, representation = self.product(model, body, levels[0])
        sibling, _ = self.product(model, body, levels[0], name="Adjacent wall")
        layer = run("layer.add_layer", model, name="Existing wall layer")
        run("layer.assign_layer", model, items=[representation], layer=layer)
        material = run("material.add_material", model, name="Reviewed concrete")
        run("material.assign_material", model, products=[wall], type="IfcMaterial", material=material)
        global_id, sibling_id = wall.GlobalId, sibling.GlobalId

        with TemporaryDirectory() as directory:
            source = Path(directory) / "original.ifc"
            model.write(str(source))
            original = source.read_bytes()
            opened = ifcopenshell.open(str(source))
            target = opened.by_guid(global_id)
            before = opened.to_string().splitlines()
            original_attributes = target.get_info()

            def observed(name):
                self.assertEqual(opened.by_guid(global_id).Name, name)
                self.assertEqual(target.get_info(), {**original_attributes, "Name": name})
                self.assertEqual(opened.by_guid(sibling_id).Name, "Adjacent wall")
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(source.parent.iterdir()), [source])

            self.assertEqual(rename_object(opened, global_id, "North wall — revised"), target)
            observed("North wall — revised")
            self.assertEqual(len(opened.history), 1)
            opened.undo()
            observed(None)
            self.assertEqual(opened.to_string().splitlines(), before)
            rename_object(opened, global_id, None)
            opened.redo()
            observed("North wall — revised")
            opened.undo()
            rename_object(opened, global_id, "West wall")
            opened.redo()
            observed("West wall")
            before_line, = (line for line in before if line.startswith(f"#{target.id()}="))
            expected = [target.to_string() + ";" if line == before_line else line for line in before]
            self.assertEqual(opened.to_string().splitlines(), expected)

    def test_rename_preserves_caller_transaction_and_rejects_nonproducts(self):
        import ifcopenshell

        model, body, _, _, _ = self.building()
        project, = model.by_type("IfcProject")
        wall, _ = self.product(model, body, name="Original")
        for invalid_id in (project.GlobalId, ifcopenshell.guid.new()):
            with self.subTest(invalid_id=invalid_id), self.assertRaisesRegex(ValueError, "IFC product"):
                rename_object(model, invalid_id, "Other")
        with self.assertRaisesRegex(TypeError, "GlobalId"):
            rename_object(model, wall.id(), "Other")
        self.assertEqual(model.history, [])
        self.assertEqual(wall.Name, "Original")

        model.begin_transaction()
        transaction = model.transaction
        with self.assertRaisesRegex(TypeError, "name"):
            rename_object(model, wall.GlobalId, 42)
        self.assertIs(model.transaction, transaction)
        rename_object(model, wall.GlobalId, "Inside current edit")
        self.assertIs(model.transaction, transaction)
        self.assertEqual(model.history, [])
        model.end_transaction()
        model.undo()
        self.assertEqual(wall.Name, "Original")

    def test_rename_room_zone_changes_only_name_and_records_native_history(self):
        import ifcopenshell
        from ifcopenshell.api import run

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                source, _, _, _, rooms = self.building(schema)
                room_ids = [room.GlobalId for room in rooms]
                zones = create_default_room_zones(source, room_ids)
                selected, sibling = (zones[room] for room in rooms)
                sibling.Name = selected.Name
                if hasattr(selected, "LongName"):
                    selected.LongName = "Independent zone description"
                group = run("root.create_entity", source, ifc_class="IfcGroup", name=selected.Name)
                project, = source.by_type("IfcProject")
                model = ifcopenshell.file.from_string(source.to_string())
                zone = model.by_guid(selected.GlobalId)
                membership = room_zone_memberships(model, room_ids)
                before = model.to_string().splitlines()
                before_line = zone.to_string() + ";"
                original_attributes = zone.get_info()
                original_name = original_attributes["Name"]

                for unrelated in (group, project):
                    with self.assertRaisesRegex(ValueError, "expected an IFC product or room zone"):
                        rename_object(model, unrelated.GlobalId, "Unrelated")
                self.assertEqual(model.history, [])
                self.assertEqual(model.to_string().splitlines(), before)

                def check_name(name):
                    self.assertEqual(zone.get_info(), {**original_attributes, "Name": name})
                    self.assertEqual(room_zone_memberships(model, room_ids), membership)
                    expected = [zone.to_string() + ";" if line == before_line else line for line in before]
                    self.assertEqual(model.to_string().splitlines(), expected)

                self.assertEqual(rename_object(model, zone.GlobalId, "Heating zone — east"), zone)
                check_name("Heating zone — east")
                self.assertEqual(len(model.history), 1)
                model.undo()
                check_name(original_name)
                rename_object(model, zone.GlobalId, original_name)
                model.redo()
                check_name("Heating zone — east")
                model.undo()
                rename_object(model, zone.GlobalId, "Heating zone — west")
                model.redo()
                check_name("Heating zone — west")

    def test_interrupted_rename_restores_owned_edit_and_preserves_caller_history(self):
        from ifcopenshell import entity_instance

        for caller_owns_transaction in (False, True):
            with self.subTest(caller_owns_transaction=caller_owns_transaction):
                model, _, building, _, (room, _) = self.building()
                zone = create_default_room_zones(model, [room.GlobalId])[room]
                rename_object(model, zone.GlobalId, "Previous redo name")
                model.undo()
                before = model.to_string()
                history = list(model.history)
                future = list(model.future)
                interrupted_name = "Interrupted name"
                set_attribute = entity_instance.__setattr__

                def interrupt_name_assignment(entity, key, value):
                    set_attribute(entity, key, value)
                    if entity == zone and key == "Name" and value == interrupted_name:
                        raise KeyboardInterrupt

                if caller_owns_transaction:
                    model.begin_transaction()
                    building.Name = "Caller edit"
                transaction = model.transaction
                with patch.object(entity_instance, "__setattr__", interrupt_name_assignment):
                    with self.assertRaises(KeyboardInterrupt):
                        rename_object(model, zone.GlobalId, interrupted_name)

                self.assertIs(model.transaction, transaction)
                if caller_owns_transaction:
                    self.assertEqual(building.Name, "Caller edit")
                    self.assertEqual(zone.Name, interrupted_name)
                    model.discard_transaction()
                self.assertEqual(model.to_string(), before)
                self.assertEqual(model.history, history)
                self.assertEqual(model.future, future)
                model.redo()
                self.assertEqual(zone.Name, "Previous redo name")
                model.undo()
                rename_object(model, zone.GlobalId, "Retried rename")
                self.assertEqual(zone.Name, "Retried rename")
                self.assertEqual(len(model.history), len(history) + 1)
                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                self.assertEqual(zone.Name, "Retried rename")

    def test_rename_leaves_model_and_redo_intact_when_history_is_disabled(self):
        model, body, _, _, _ = self.building()
        wall, _ = self.product(model, body, name="Original")
        rename_object(model, wall.GlobalId, "Previous edit")
        model.undo()
        model.set_history_size(0)
        previous_redo = list(model.future)
        before = model.to_string()
        with self.assertRaisesRegex(ValueError, "undo history"):
            rename_object(model, wall.GlobalId, "Unrecorded edit")
        self.assertEqual(rename_object(model, wall.GlobalId, "Original"), wall)
        self.assertEqual(model.history_size, 0)
        self.assertEqual(model.future, previous_redo)
        self.assertEqual(model.to_string(), before)
        model.set_history_size(64)
        model.redo()
        self.assertEqual(wall.Name, "Previous edit")

    def test_rename_rejects_unrepresentable_names_before_recording_an_edit(self):
        import ifcopenshell

        model, body, _, _, _ = self.building()
        wall, _ = self.product(model, body, name="Original")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "original.ifc"
            model.write(str(path))
            original = path.read_bytes()
            opened = ifcopenshell.open(str(path))
            target = opened.by_guid(wall.GlobalId)
            opened.begin_transaction()
            transaction = opened.transaction
            for name in ("Truncated\x00 name", "Unencodable \ud800"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "name"):
                    rename_object(opened, target.GlobalId, name)
                self.assertIs(opened.transaction, transaction)
                self.assertEqual(target.Name, "Original")
            rename_object(opened, target.GlobalId, "Mur — façade")
            opened.end_transaction()
            opened.undo()
            self.assertEqual(target.Name, "Original")
            opened.redo()
            self.assertEqual(target.Name, "Mur — façade")
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_move_layer_preserves_shared_types_and_survives_undo_and_save(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        model, body, _, levels, _ = self.building()
        wall_type = run("root.create_entity", model, ifc_class="IfcWallType", name="Mapped wall type")
        shared = run("geometry.add_wall_representation", model, context=body,
                     length=3.0, height=2.0, thickness=0.15)
        run("geometry.assign_representation", model, product=wall_type, representation=shared)
        walls = []
        for level in levels:
            wall = run("root.create_entity", model, ifc_class="IfcWall")
            run("spatial.assign_container", model, products=[wall], relating_structure=level)
            run("type.assign_type", model, related_objects=[wall], relating_type=wall_type)
            run("geometry.edit_object_placement", model, product=wall)
            walls.append(wall)
        wall, sibling = walls
        first, = wall.Representation.Representations
        second, = sibling.Representation.Representations
        source = run("layer.add_layer", model, name="Review")
        destination = run("layer.add_layer", model, name="Review")
        other = run("layer.add_layer", model, name="Alternative")
        run("layer.assign_layer", model, items=[first, second], layer=source)
        run("layer.assign_layer", model, items=[second], layer=destination)
        run("layer.assign_layer", model, items=[shared], layer=other)
        material = run("material.add_material", model, name="Reviewed material")
        run("material.assign_material", model, products=[wall], type="IfcMaterial", material=material)
        classify(model)
        history_before_move = len(model.history)
        before = {item.id(): item.to_string() for item in model}

        self.assertEqual(move_object_layer(model, wall.GlobalId, source.id(), destination.id()), (first,))
        self.assertEqual({item.id() for item in model if item.to_string() != before[item.id()]},
                         {source.id(), destination.id()})
        self.assertEqual(source.AssignedItems, (second,))
        self.assertEqual(search(model, layer="Review", storey=levels[0].GlobalId), [wall])
        self.assertEqual(set(destination.AssignedItems), {first, second})
        self.assertEqual(other.AssignedItems, (shared,))
        self.assertEqual(len(model.history), history_before_move + 1)
        model.undo()
        self.assertEqual({item.id(): item.to_string() for item in model}, before)
        model.redo()
        self.assertEqual(set(destination.AssignedItems), {first, second})
        model.undo()
        move_object_layer(model, wall.GlobalId, source.id(), other.id())
        self.assertFalse(model.future)
        classify(model)
        self.assertEqual(set(other.AssignedItems), {first, shared})
        self.assertEqual(destination.AssignedItems, (second,))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "layer-edit.ifc"
            model.write(str(path))
            reopened = ifcopenshell.open(str(path))
            self.assertEqual(set(reopened.by_id(other.id()).AssignedItems),
                             {reopened.by_id(first.id()), reopened.by_id(shared.id())})
            logger = json_logger()
            validate(reopened, logger, express_rules=True)
            self.assertEqual(logger.statements, [])

    def test_move_layer_rejects_last_item_or_mismatched_selection_without_edit(self):
        from ifcopenshell.api import run

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, levels, _ = self.building(schema)
                wall, first = self.product(model, body, levels[0])
                sibling, second = self.product(model, body, levels[0])
                source = run("layer.add_layer", model, name="Source")
                destination = run("layer.add_layer", model, name="Destination")
                run("layer.assign_layer", model, items=[first], layer=source)
                run("layer.assign_layer", model, items=[second], layer=destination)
                before = model.to_string()
                with self.assertRaisesRegex(ValueError, "at least one assigned item"):
                    move_object_layer(model, wall.GlobalId, source.id(), destination.id())
                with self.assertRaisesRegex(ValueError, "no occurrence-owned"):
                    move_object_layer(model, sibling.GlobalId, source.id(), destination.id())
                self.assertEqual(move_object_layer(model, wall.GlobalId, source.id(), source.id()), ())
                self.assertEqual(model.to_string(), before)
                self.assertFalse(model.history)

    def test_move_layer_preserves_caller_transaction_and_rejects_unsupported_style(self):
        from ifcopenshell.api import run

        model, body, _, _, _ = self.building()
        wall, first = self.product(model, body)
        _, second = self.product(model, body)
        source = run("layer.add_layer", model, name="Source")
        destination = run("layer.add_layer", model, name="Destination")
        styled = model.create_entity("IfcPresentationLayerWithStyle", Name="Styled",
                                     AssignedItems=[second.Items[0]], LayerOn=True, LayerFrozen=False,
                                     LayerBlocked=False, LayerStyles=[])
        run("layer.assign_layer", model, items=[first, second], layer=source)
        run("layer.assign_layer", model, items=[first], layer=destination)
        model.begin_transaction()
        transaction = model.transaction
        before = model.to_string()
        with self.assertRaisesRegex(ValueError, "accepts only geometric representation items"):
            move_object_layer(model, wall.GlobalId, source.id(), styled.id())
        self.assertEqual(model.to_string(), before)
        move_object_layer(model, wall.GlobalId, source.id(), destination.id())
        self.assertIs(model.transaction, transaction)
        self.assertEqual(destination.AssignedItems, (first,))
        model.end_transaction()
        model.undo()
        self.assertEqual(model.to_string(), before)
        model.redo()
        self.assertEqual(source.AssignedItems, (second,))

    def test_move_layer_uses_schema_support_for_styled_destination(self):
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, levels, _ = self.building(schema)
                wall, first = self.product(model, body, levels[0])
                _, second = self.product(model, body, levels[0])
                source = run("layer.add_layer", model, name="Source")
                styled = model.create_entity("IfcPresentationLayerWithStyle", Name="Styled",
                                             AssignedItems=[second.Items[0]], LayerOn=True, LayerFrozen=False,
                                             LayerBlocked=False, LayerStyles=[])
                run("layer.assign_layer", model, items=[first, second], layer=source)
                before = model.to_string()
                with patch("format_translation.ifc_architecture.import_module",
                           side_effect=ModuleNotFoundError("schema rules unavailable")):
                    with self.assertRaisesRegex(ValueError, f"could not load {schema} rules"):
                        move_object_layer(model, wall.GlobalId, source.id(), styled.id())
                self.assertEqual(model.to_string(), before)
                self.assertFalse(model.history)

                if schema == "IFC2X3":
                    move_object_layer(model, wall.GlobalId, source.id(), styled.id())
                    self.assertEqual(set(styled.AssignedItems), {first, second.Items[0]})
                    logger = json_logger()
                    validate(model, logger, express_rules=True)
                    self.assertEqual(logger.statements, [])
                    model.undo()
                else:
                    with self.assertRaisesRegex(ValueError, "accepts only geometric representation items"):
                        move_object_layer(model, wall.GlobalId, source.id(), styled.id())
                    self.assertFalse(model.history)
                self.assertEqual(model.to_string(), before)

    def test_default_room_zones_roundtrip_and_native_undo(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, rooms = self.building(schema)
                wall, _ = self.product(model, body, levels[0], name="Wall")
                material = run("material.add_material", model, name="Reviewed concrete")
                run("material.assign_material", model, products=[wall], type="IfcMaterial", material=material)
                model.create_entity("IfcRelSpaceBoundary", GlobalId=ifcopenshell.guid.new(),
                                    OwnerHistory=rooms[0].OwnerHistory, RelatingSpace=rooms[0],
                                    RelatedBuildingElement=wall, PhysicalOrVirtualBoundary="PHYSICAL",
                                    InternalOrExternalBoundary="INTERNAL")
                authored = run("root.create_entity", model, ifc_class="IfcZone", name="Existing heating group",
                               predefined_type="Thermal")
                inner = run("root.create_entity", model, ifc_class="IfcZone", name="Existing room group")
                run("group.assign_group", model, products=[inner], group=authored)
                run("group.assign_group", model, products=[rooms[0]], group=inner)
                other = run("group.add_group", model, name="Review group")
                run("group.assign_group", model, products=[rooms[1]], group=other)
                source = Path(directory) / "original.ifc"
                model.write(str(source))
                source_bytes = source.read_bytes()
                opened = ifcopenshell.open(str(source))
                original_entities = {item.id(): item.to_string() for item in opened}
                room_ids = [room.GlobalId for room in rooms]

                created = create_default_room_zones(opened, room_ids)
                room, = created
                zone = created[room]
                zone_id = zone.GlobalId
                self.assertEqual(room.GlobalId, room_ids[1])
                self.assertEqual(zone.Name, rooms[1].Name)
                self.assertEqual(zone.ObjectType, "Thermal zone")
                self.assertEqual(room_zone_memberships(opened, room_ids)[room], (zone,))
                self.assertEqual({group.GlobalId for group in room_zone_memberships(opened, room_ids)[
                    opened.by_guid(room_ids[0])]}, {authored.GlobalId, inner.GlobalId})
                self.assertEqual({key: opened.by_id(key).to_string() for key in original_entities}, original_entities)
                self.assertEqual(create_default_room_zones(opened, room_ids), {})
                self.assertEqual(len(opened.history), 1)
                opened.undo()
                self.assertEqual({item.id(): item.to_string() for item in opened}, original_entities)
                opened.redo()
                self.assertEqual(len(opened.by_type("IfcZone")), 3)
                self.assertEqual(create_default_room_zones(opened, room_ids), {})

                output = Path(directory) / "reviewed.ifc"
                opened.write(str(output))
                result = ifcopenshell.open(str(output))
                logger = json_logger()
                validate(result, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                self.assertEqual(source.read_bytes(), source_bytes)
                self.assertEqual(room_zone_memberships(result, room_ids)[result.by_guid(room_ids[1])],
                                 (result.by_guid(zone_id),))
                self.assertEqual({key: result.by_id(key).to_string() for key in original_entities}, original_entities)

    def test_default_zones_respect_room_selection_and_explicit_thermal_groups(self):
        import ifcopenshell
        from ifcopenshell.api import run

        model, body, _, levels, rooms = self.building()
        wall, _ = self.product(model, body, levels[0])
        unknown = run("root.create_entity", model, ifc_class="IfcZone", name="Authored zone")
        run("group.assign_group", model, products=[rooms[0]], group=unknown)
        before = model.to_string()
        self.assertEqual(room_zone_memberships(model, ()), {})
        self.assertEqual(create_default_room_zones(model, ()), {})
        self.assertEqual(create_default_room_zones(model, [rooms[0].GlobalId],
                                                   thermal_zone_ids=[unknown.GlobalId]), {})
        with self.assertRaisesRegex(ValueError, "expected IfcSpace"):
            create_default_room_zones(model, [rooms[1].GlobalId, wall.GlobalId])
        self.assertEqual(model.to_string(), before)
        self.assertFalse(model.history)
        # A plain IfcZone with a name alone does not establish a thermal purpose.
        model.begin_transaction()
        transaction = model.transaction
        created = create_default_room_zones(model, [rooms[0].GlobalId, rooms[0].GlobalId])
        self.assertIs(model.transaction, transaction)
        self.assertEqual(set(created), {rooms[0]})
        memberships = room_zone_memberships(model, [room.GlobalId for room in rooms])
        self.assertEqual(set(memberships[rooms[0]]), {unknown, created[rooms[0]]})
        self.assertEqual(memberships[rooms[1]], ())
        model.end_transaction()
        model.undo()
        self.assertEqual(model.to_string(), before)

        empty = ifcopenshell.file()
        self.assertEqual(create_default_room_zones(empty, ()), {})
        self.assertFalse(empty.history)

    def test_select_source_defined_rooms_and_create_defaults_in_one_batch(self):
        from ifcopenshell.api import run

        model, _, _, levels, rooms = self.building()
        for room in rooms:
            room.ObjectType = "Room"
        # This source declares its rooms through ObjectType and also includes an area.
        area = run("root.create_entity", model, ifc_class="IfcSpace", predefined_type="GFA", name="Floor area")
        run("aggregate.assign_object", model, products=[area], relating_object=levels[0])
        selected = search(model, query='IfcSpace, ObjectType="Room"')
        zones = create_default_room_zones(model, (room.GlobalId for room in selected))
        self.assertEqual(set(zones), set(rooms))
        self.assertEqual(room_zone_memberships(model, [area.GlobalId]), {area: ()})
        self.assertEqual(len(model.history), 1)

    def test_default_zones_keep_authored_names_and_leave_missing_names_unset(self):
        import ifcopenshell
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, _, _, _, rooms = self.building(schema)
                unnamed, named = rooms
                unnamed.Name = None
                named.LongName = "Authored long label"
                room_ids = [room.GlobalId for room in rooms]
                zones = create_default_room_zones(model, room_ids)
                self.assertIsNone(zones[unnamed].Name)
                self.assertEqual(zones[named].Name, named.Name)
                path = Path(directory) / "room-zones.ifc"
                model.write(str(path))
                reopened = ifcopenshell.open(str(path))
                memberships = room_zone_memberships(reopened, room_ids)
                self.assertIsNone(memberships[reopened.by_guid(unnamed.GlobalId)][0].Name)
                self.assertEqual(memberships[reopened.by_guid(named.GlobalId)][0].Name, named.Name)
                self.assertIsNone(reopened.by_guid(unnamed.GlobalId).Name)
                self.assertEqual(reopened.by_guid(named.GlobalId).LongName, named.LongName)
                logger = json_logger()
                validate(reopened, logger)
                self.assertEqual(logger.statements, [])

        model, _, _, _, (room, _) = self.building()
        room.Name = None
        room.LongName = "Authored label only"
        self.assertEqual(create_default_room_zones(model, [room.GlobalId])[room].Name, room.LongName)

    def test_group_and_split_rooms_in_open_model(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, (first, second) = self.building(schema)
                wall, _ = self.product(model, body, levels[0], name="Boundary wall")
                material = run("material.add_material", model, name="Wall material")
                run("material.assign_material", model, products=[wall], type="IfcMaterial", material=material)
                model.create_entity("IfcRelSpaceBoundary", GlobalId=ifcopenshell.guid.new(),
                                    OwnerHistory=first.OwnerHistory, RelatingSpace=first,
                                    RelatedBuildingElement=wall, PhysicalOrVirtualBoundary="PHYSICAL",
                                    InternalOrExternalBoundary="INTERNAL")
                zones = create_default_room_zones(model, [first.GlobalId, second.GlobalId])
                origin, destination = zones[first], zones[second]
                origin_rel, = origin.IsGroupedBy
                third = run("root.create_entity", model, ifc_class="IfcSpace", name="Another room")
                if schema == "IFC2X3":
                    third.InteriorOrExteriorSpace = "INTERNAL"
                run("aggregate.assign_object", model, products=[third], relating_object=levels[0])
                run("group.assign_group", model, products=[third], group=origin)
                origin_id = origin.GlobalId
                origin_rel_id = origin_rel.GlobalId
                room_id = first.GlobalId
                history_ids = {rel.OwnerHistory.id() for rel in (origin_rel, *destination.IsGroupedBy)
                               if rel.OwnerHistory}
                unrelated = {item.id(): item.to_string() for item in model
                             if not item.is_a("IfcRelAssignsToGroup") and item.id() not in history_ids}

                self.assertEqual(regroup_rooms(model, [(room_id, origin_rel_id)],
                                               destination_zone_id=destination.GlobalId), destination)
                self.assertEqual(origin_rel.RelatedObjects, (third,))
                self.assertEqual(set(destination.IsGroupedBy[0].RelatedObjects), {first, second})
                self.assertEqual({key: model.by_id(key).to_string() for key in unrelated}, unrelated)
                model.undo()
                self.assertEqual(set(model.by_guid(origin_rel_id).RelatedObjects), {first, third})
                model.redo()
                self.assertEqual(model.by_guid(origin_rel_id).RelatedObjects, (third,))
                self.assertEqual(set(destination.IsGroupedBy[0].RelatedObjects), {first, second})
                split = regroup_rooms(model, [(room_id, destination.IsGroupedBy[0].GlobalId)],
                                      name="Selected room zone")
                split_id = split.GlobalId
                self.assertEqual(split.Name, "Selected room zone")
                self.assertEqual(destination.IsGroupedBy[0].RelatedObjects, (second,))
                self.assertEqual(room_zone_memberships(model, [room_id])[first], (split,))

                move_last = [(third.GlobalId, origin_rel_id)]
                if schema == "IFC2X3":
                    before = model.to_string()
                    with self.assertRaisesRegex(ValueError, "IFC2X3 requires a membership relationship"):
                        regroup_rooms(model, move_last, destination_zone_id=split_id)
                    self.assertEqual(model.to_string(), before)
                else:
                    regroup_rooms(model, move_last, destination_zone_id=split_id)
                    self.assertEqual(origin.IsGroupedBy, ())

                path = Path(directory) / "regrouped.ifc"
                model.write(str(path))
                reopened = ifcopenshell.open(str(path))
                self.assertEqual(bool(reopened.by_guid(origin_id).IsGroupedBy), schema == "IFC2X3")
                actual = room_zone_memberships(reopened, [room_id])[reopened.by_guid(room_id)]
                self.assertEqual(actual, (reopened.by_guid(split_id),))
                self.assertEqual({key: reopened.by_id(key).to_string() for key in unrelated}, unrelated)
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_regroup_preserves_other_memberships_and_validates_entire_selection(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        model, _, _, _, (first, second) = self.building()
        origin = run("root.create_entity", model, ifc_class="IfcZone", name="Original")
        destination = run("root.create_entity", model, ifc_class="IfcZone", name="Destination")
        alongside = run("root.create_entity", model, ifc_class="IfcZone", name="Nested zone")
        original_relation = run("group.assign_group", model, products=[alongside], group=origin)
        chosen = model.create_entity(
            "IfcRelAssignsToGroup", GlobalId=ifcopenshell.guid.new(),
            RelatedObjects=[first, second], RelatingGroup=origin,
        )
        separate_group = run("group.add_group", model, name="Unrelated group")
        separate = run("group.assign_group", model, products=[first], group=separate_group)
        existing = model.create_entity(
            "IfcRelAssignsToGroupByFactor", GlobalId=ifcopenshell.guid.new(),
            RelatedObjects=[second], RelatingGroup=destination, Factor=0.5,
        )
        before = model.to_string()
        with self.assertRaisesRegex(ValueError, "is not a member of zone relationship"):
            regroup_rooms(model, [(first.GlobalId, chosen.GlobalId), (second.GlobalId, separate.GlobalId)],
                          destination_zone_id=destination.GlobalId)
        self.assertEqual(model.to_string(), before)
        self.assertFalse(model.history)

        model.begin_transaction()
        transaction = model.transaction
        self.assertEqual(regroup_rooms(model, [(first.GlobalId, chosen.GlobalId)],
                                       destination_zone_id=destination.GlobalId), destination)
        self.assertIs(model.transaction, transaction)
        self.assertEqual(original_relation.RelatedObjects, (alongside,))
        self.assertEqual(chosen.RelatedObjects, (second,))
        self.assertEqual(separate.RelatedObjects, (first,))
        self.assertEqual(existing.RelatedObjects, (second,))
        self.assertEqual(existing.Factor, 0.5)
        self.assertEqual([rel.RelatedObjects for rel in destination.IsGroupedBy
                          if rel.is_a() == "IfcRelAssignsToGroup"], [(first,)])
        model.end_transaction()
        logger = json_logger()
        validate(model, logger, express_rules=True)
        self.assertEqual(logger.statements, [])
        model.undo()
        self.assertEqual(model.to_string(), before)

    def test_regroup_noop_and_adding_without_removal(self):
        import ifcopenshell
        from ifcopenshell.api import run

        model, _, _, _, (first, second) = self.building()
        group = run("root.create_entity", model, ifc_class="IfcZone", name="Original")
        membership = run("group.assign_group", model, products=[first], group=group)
        before = model.to_string()
        self.assertIsNone(regroup_rooms(model, []))
        self.assertEqual(regroup_rooms(model, [(first.GlobalId, membership.GlobalId)],
                                       destination_zone_id=group.GlobalId), group)
        self.assertEqual(model.to_string(), before)
        self.assertFalse(model.history)
        created = regroup_rooms(model, [(first.GlobalId, None), (second.GlobalId, None)])
        self.assertIsNone(created.Name)
        self.assertEqual(set(created.IsGroupedBy[0].RelatedObjects), {first, second})
        self.assertEqual(membership.RelatedObjects, (first,))

        explicitly_unnamed = regroup_rooms(model, [(first.GlobalId, None)], name="")
        reopened = ifcopenshell.file.from_string(model.to_string())
        self.assertEqual(reopened.by_guid(explicitly_unnamed.GlobalId).Name, "")

    def test_regroup_adds_room_to_zone_with_group_only_membership(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, _, _, _, (first, second) = self.building(schema)
                outer = run("root.create_entity", model, ifc_class="IfcZone", name="Outer zone")
                inner = run("root.create_entity", model, ifc_class="IfcZone", name="Nested zone")
                run("group.assign_group", model, products=[second], group=inner)
                relationship = run("group.assign_group", model, products=[inner], group=outer)
                relationship.Name = "Existing membership"
                relationship.Description = "Authored relation description"
                if schema != "IFC4X3_ADD2":
                    relationship.RelatedObjectsType = "GROUP"
                before = model.to_string()
                before_relation = relationship.to_string()
                self.assertEqual(regroup_rooms(model, [(first.GlobalId, None)],
                                               destination_zone_id=outer.GlobalId), outer)
                if schema == "IFC2X3":
                    self.assertEqual(outer.IsGroupedBy, (relationship,))
                    self.assertEqual(set(relationship.RelatedObjects), {first, inner})
                    self.assertEqual(relationship.RelatedObjectsType, "NOTDEFINED")
                    self.assertEqual(relationship.Name, "Existing membership")
                    self.assertEqual(relationship.Description, "Authored relation description")
                elif schema == "IFC4":
                    self.assertEqual(relationship.to_string(), before_relation)
                    added_relation, = set(outer.IsGroupedBy) - {relationship}
                    self.assertEqual(added_relation.RelatedObjects, (first,))
                    # A second direct addition uses the existing compatible relationship.
                    regroup_rooms(model, [(second.GlobalId, None)], destination_zone_id=outer.GlobalId)
                    self.assertEqual(len(outer.IsGroupedBy), 2)
                    self.assertEqual(set(added_relation.RelatedObjects), {first, second})
                    model.undo()
                else:
                    self.assertEqual(outer.IsGroupedBy, (relationship,))
                    self.assertEqual(set(relationship.RelatedObjects), {first, inner})

                self.assertEqual(inner.IsGroupedBy[0].RelatedObjects, (second,))
                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                result = ifcopenshell.file.from_string(model.to_string())
                logger = json_logger()
                validate(result, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                self.assertEqual(room_zone_memberships(result, [first.GlobalId])[result.by_guid(first.GlobalId)],
                                 (result.by_guid(outer.GlobalId),))

    def test_edit_object_group_changes_only_selected_membership(self):
        from ifcopenshell.api import run
        from ifcopenshell.guid import new
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, (room, _) = self.building(schema)
                existing, representation = self.product(model, body, levels[0], name="Existing")
                added, _ = self.product(model, body, levels[1], name="Added")
                existing.Tag = "Object reference"
                material = run("material.add_material", model, name="Existing material")
                run("material.assign_material", model, products=[existing], type="IfcMaterial", material=material)
                layer = run("layer.add_layer", model, name="Existing layer")
                run("layer.assign_layer", model, items=[representation.Items[0]], layer=layer)
                zone = run("root.create_entity", model, ifc_class="IfcZone", name="Room zone")
                run("group.assign_group", model, products=[room], group=zone)
                group = run("group.add_group", model, name="Objects")
                unrelated = run("group.add_group", model, name=group.Name)
                run("group.assign_group", model, products=[existing], group=unrelated)
                system = run("root.create_entity", model, ifc_class="IfcSystem", name=group.Name)
                run("group.assign_group", model, products=[added], group=system)
                if schema != "IFC2X3":
                    model.create_entity(
                        "IfcRelAssignsToGroupByFactor", GlobalId=new(),
                        RelatedObjects=[existing, added], RelatingGroup=group, Factor=0.5,
                    )
                    for _ in range(2):
                        model.create_entity(
                            "IfcRelAssignsToGroup", GlobalId=new(), RelatedObjects=[existing], RelatingGroup=group,
                        )
                    selected = next(relation for relation in group.IsGroupedBy[1:]
                                    if relation.is_a() == "IfcRelAssignsToGroup")
                else:
                    selected = run("group.assign_group", model, products=[existing], group=group)
                selected.Name = "Selected membership"
                selected.Description = "Existing notes"
                if schema != "IFC4X3_ADD2":
                    selected.RelatedObjectsType = "PRODUCT"
                classify(model)
                before = model.to_string()
                history = tuple(model.history)
                future = tuple(model.future)
                query = 'IfcGroup, Name="Objects"'
                self.assertEqual(set(search(model, query=query)), {group, unrelated})
                self.assertEqual(search(model, query=system.GlobalId), [])
                expected_products = {existing} if schema == "IFC2X3" else {existing, added}
                self.assertEqual(set(search(model, query=f'group="{group.GlobalId}"')), expected_products)
                source = Path(directory) / "original.ifc"
                model.write(str(source))
                original = source.read_bytes()
                output = StringIO()
                with redirect_stdout(output):
                    main(["search", str(source), "--query", group.GlobalId])
                group_id, ifc_class, name = output.getvalue().split("\t")
                self.assertEqual((group_id, ifc_class, name), (group.GlobalId, "IfcGroup", "'Objects'\n"))
                discovered_group, = search(model, query=group_id)
                relations_by_id = {rel.GlobalId: rel for rel in discovered_group.IsGroupedBy}
                if schema != "IFC2X3":
                    matching_relations = {rel.GlobalId for rel in relations_by_id.values()
                                          if rel.RelatedObjects == selected.RelatedObjects}
                    self.assertEqual(len(matching_relations), 2)
                    self.assertIn(selected.GlobalId, matching_relations)
                relationship_id = relations_by_id[selected.GlobalId].GlobalId
                self.assertEqual(model.to_string(), before)
                self.assertEqual(tuple(model.history), history)
                self.assertEqual(tuple(model.future), future)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(source.parent.iterdir()), [source])

                previous_entities = {item.id(): item.to_string() for item in model
                                     if item != selected and not item.is_a("IfcOwnerHistory")}
                edit = dict(add_product_ids=[added.GlobalId, added.GlobalId],
                            remove_product_ids=[existing.GlobalId])
                with self.assertRaisesRegex(ValueError, "does not belong"):
                    edit_object_group(model, unrelated.GlobalId, selected.GlobalId, **edit)
                with self.assertRaisesRegex(ValueError, "expected IfcGroup"):
                    edit_object_group(model, zone.GlobalId, selected.GlobalId, **edit)
                with self.assertRaisesRegex(ValueError, "cannot be added and removed"):
                    edit_object_group(model, group.GlobalId, selected.GlobalId,
                                      add_product_ids=[added.GlobalId], remove_product_ids=[added.GlobalId])
                self.assertEqual(model.to_string(), before)

                self.assertEqual(edit_object_group(model, group_id, relationship_id, **edit), group)
                self.assertEqual(selected.RelatedObjects, (added,))
                self.assertEqual(selected.Name, "Selected membership")
                self.assertEqual(selected.Description, "Existing notes")
                if schema != "IFC4X3_ADD2":
                    self.assertEqual(selected.RelatedObjectsType, "PRODUCT")
                self.assertEqual({key: model.by_id(key).to_string() for key in previous_entities}, previous_entities)
                after = model.to_string()
                classify(model)
                self.assertEqual(model.to_string(), after)
                model.undo()
                self.assertEqual(model.to_string(), before)
                redo = list(model.future)
                edit_object_group(model, group.GlobalId, selected.GlobalId,
                                  add_product_ids=[existing.GlobalId], remove_product_ids=[added.GlobalId])
                self.assertEqual(model.future, redo)
                model.redo()
                self.assertEqual(model.to_string(), after)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_edit_object_group_removes_empty_relationship_only_when_schema_permits(self):
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, _, _, _, (room, _) = self.building(schema)
                group = run("group.add_group", model, name="Objects")
                relation = run("group.assign_group", model, products=[room], group=group)
                relation_id = relation.GlobalId
                before = model.to_string()
                arguments = (model, group.GlobalId, relation_id)
                if schema == "IFC2X3":
                    with self.assertRaisesRegex(ValueError, "requires a membership relationship"):
                        edit_object_group(*arguments, remove_product_ids=[room.GlobalId])
                    self.assertEqual(model.to_string(), before)
                    self.assertFalse(model.history)
                    continue
                self.assertEqual(edit_object_group(*arguments, remove_product_ids=[room.GlobalId]), group)
                self.assertEqual(group.IsGroupedBy, ())
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                model.undo()
                self.assertEqual(model.to_string(), before)
                self.assertEqual(model.by_guid(relation_id).RelatedObjects, (room,))
                model.redo()
                self.assertEqual(group.IsGroupedBy, ())

    def test_edit_object_group_rolls_back_own_transaction_and_preserves_caller_history(self):
        from ifcopenshell.api import run
        from ifcopenshell.api.owner import update_owner_history

        for failure in (RuntimeError, KeyboardInterrupt):
            for caller_owns in (False, True):
                with self.subTest(failure=failure.__name__, caller_owns=caller_owns):
                    model, _, _, _, (first, second) = self.building()
                    group = run("group.add_group", model, name="Objects")
                    relation = run("group.assign_group", model, products=[first], group=group)
                    argument_ids = (group.GlobalId, relation.GlobalId)
                    add_second = dict(add_product_ids=[second.GlobalId])
                    before = model.to_string()
                    edit_object_group(model, *argument_ids, **add_second)
                    previous_edit = model.to_string()
                    model.undo()
                    redo = list(model.future)
                    if caller_owns:
                        model.begin_transaction()
                        group.Name = "Caller edit"
                    previous_transaction = model.transaction

                    def interrupt_after_assignment(file, element):
                        self.assertEqual(element.RelatedObjects, (first, second))
                        update_owner_history(file, element=element)
                        raise failure("Interrupted membership edit")

                    with patch("ifcopenshell.api.owner.update_owner_history", side_effect=interrupt_after_assignment):
                        with self.assertRaisesRegex(failure, "Interrupted membership edit"):
                            edit_object_group(model, *argument_ids, **add_second)
                    self.assertIs(model.transaction, previous_transaction)
                    self.assertEqual(model.future, redo)
                    if caller_owns:
                        self.assertEqual(group.Name, "Caller edit")
                        model.discard_transaction()
                    self.assertEqual(model.to_string(), before)
                    model.redo()
                    self.assertEqual(model.to_string(), previous_edit)
                    model.undo()
                    edit_object_group(model, *argument_ids, **add_second)
                    self.assertEqual(len(model.history), 1)
                    model.undo()
                    self.assertEqual(model.to_string(), before)
                    model.redo()
                    self.assertEqual(model.to_string(), previous_edit)

    def assert_interrupted_edit_recovers(self, model, edit, mutation_path, native_mutation):
        project, = model.by_type("IfcProject")
        before = model.to_string()
        model.begin_transaction()
        project.Name = "Previous edit"
        model.end_transaction()
        redo_state = model.to_string()
        model.undo()
        redo = list(model.future)

        for caller_owns in (False, True):
            with self.subTest(caller_owns=caller_owns):
                if caller_owns:
                    model.begin_transaction()
                    project.Name = "Caller edit"
                transaction = model.transaction
                before_mutation = model.to_string()

                def interrupt_after_write(*args, **kwargs):
                    native_mutation(*args, **kwargs)
                    self.assertNotEqual(model.to_string(), before_mutation)
                    raise KeyboardInterrupt("Interrupted IFC edit")

                try:
                    with patch(mutation_path, side_effect=interrupt_after_write):
                        with self.assertRaisesRegex(KeyboardInterrupt, "Interrupted IFC edit"):
                            edit()
                    self.assertIs(model.transaction, transaction)
                    self.assertEqual(model.future, redo)
                    self.assertFalse(model.history)
                    if caller_owns:
                        self.assertEqual(project.Name, "Caller edit")
                finally:
                    if model.transaction is not None:
                        model.discard_transaction()
                self.assertEqual(model.to_string(), before)

        model.redo()
        self.assertEqual(model.to_string(), redo_state)
        model.undo()
        edit()
        after = model.to_string()
        self.assertNotEqual(after, before)
        self.assertEqual(len(model.history), 1)
        model.undo()
        self.assertEqual(model.to_string(), before)
        model.redo()
        self.assertEqual(model.to_string(), after)

    def test_interrupted_layer_move_recovers_native_history(self):
        from ifcopenshell.api import run
        from ifcopenshell.api.layer import assign_layer

        model, body, _, _, _ = self.building()
        wall, first = self.product(model, body)
        _, second = self.product(model, body)
        source = run("layer.add_layer", model, name="Source")
        destination = run("layer.add_layer", model, name="Destination")
        assign_layer(model, items=[first, second], layer=source)
        assign_layer(model, items=[second], layer=destination)
        edit = partial(move_object_layer, model, wall.GlobalId, source.id(), destination.id())
        self.assert_interrupted_edit_recovers(model, edit, "ifcopenshell.api.layer.assign_layer", assign_layer)

    def test_interrupted_default_zone_creation_recovers_native_history(self):
        from ifcopenshell.api.group import assign_group

        model, _, _, _, (room, _) = self.building()
        edit = partial(create_default_room_zones, model, [room.GlobalId])
        self.assert_interrupted_edit_recovers(model, edit, "ifcopenshell.api.group.assign_group", assign_group)

    def test_interrupted_room_regroup_recovers_native_history(self):
        from ifcopenshell.api import run
        from ifcopenshell.api.group import assign_group

        model, _, _, _, (first, second) = self.building()
        source = run("root.create_entity", model, ifc_class="IfcZone", name="Source zone")
        destination = run("root.create_entity", model, ifc_class="IfcZone", name="Destination zone")
        relation = assign_group(model, products=[first], group=source)
        assign_group(model, products=[second], group=destination)
        edit = partial(regroup_rooms, model, [(first.GlobalId, relation.GlobalId)],
                       destination_zone_id=destination.GlobalId)
        self.assert_interrupted_edit_recovers(model, edit, "ifcopenshell.api.group.assign_group", assign_group)

    def test_model_thermal_zones_keep_exact_room_sides_and_other_assignments(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.guid import new
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, (storey, _), (first, second) = self.building(schema)
                wall, _ = self.product(model, body, storey, name="Shared wall")
                opening, _ = self.product(model, body, ifc_class="IfcOpeningElement", name="Opening")
                run("feature.add_feature", model, feature=opening, element=wall)
                legacy_room = run("root.create_entity", model, ifc_class="IfcSpace", name="Manual room")
                run("aggregate.assign_object", model, products=[legacy_room], relating_object=storey)
                legacy = run("root.create_entity", model, ifc_class="IfcZone", name="Manual zone")
                legacy.ObjectType = "Thermal zone"
                legacy_link = run("group.assign_group", model, products=[legacy_room], group=legacy)
                ordinary = run("root.create_entity", model, ifc_class="IfcGroup", name="Inspection group")
                factored = model.create_entity("IfcRelAssignsToGroupByFactor", GlobalId=new(),
                                              RelatedObjects=[first, wall], RelatingGroup=ordinary, Factor=0.5)
                assembly = run("root.create_entity", model, ifc_class="IfcElementAssembly")
                parts = [run("root.create_entity", model, ifc_class="IfcBuildingElementPart") for _ in range(2)]
                nested = model.create_entity("IfcRelNests", GlobalId=new(),
                                             RelatingObject=assembly, RelatedObjects=parts)
                daylight = run("root.create_entity", model, ifc_class="IfcSpatialZone",
                               predefined_type="DAYLIGHTING")
                daylight_link = run("spatial.reference_structure", model, products=[first, second],
                                    relating_structure=daylight)
                props = run("pset.add_pset", model, product=wall, name="User wall information")
                run("pset.edit_pset", model, pset=props, properties={"Finish": "Brick"})

                for room in (first, second):
                    run("geometry.edit_object_placement", model, product=room)

                def boundary(room, feature):
                    point = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
                    frame = model.create_entity("IfcAxis2Placement3D", Location=point)
                    face = model.create_entity("IfcPlane", Position=frame)
                    connection = model.create_entity("IfcConnectionSurfaceGeometry",
                                                     SurfaceOnRelatingElement=face)
                    return model.create_entity(
                        "IfcRelSpaceBoundary2ndLevel", GlobalId=new(), RelatingSpace=room,
                        RelatedBuildingElement=feature, ConnectionGeometry=connection,
                        PhysicalOrVirtualBoundary="PHYSICAL", InternalOrExternalBoundary="INTERNAL",
                    )

                first_side, second_side = (boundary(room, wall) for room in (first, second))
                first_side.CorrespondingBoundary = second_side
                second_side.CorrespondingBoundary = first_side
                opening_side = boundary(first, opening)
                opening_side.ParentBoundary = first_side
                unaffected = (first_side, second_side, opening_side, legacy_link, factored,
                              nested, daylight_link, props)
                untouched = {item.GlobalId: item.to_string() for item in unaffected}

                for space_type in ("GFA", "EXTERNAL"):
                    other_space = run("root.create_entity", model, ifc_class="IfcSpace", name=first.Name)
                    other_space.PredefinedType = space_type
                    run("aggregate.assign_object", model, products=[other_space], relating_object=storey)
                    snapshot = model.to_string()
                    with self.assertRaisesRegex(ValueError, "expected a room"):
                        assign_model_room_zones(model, [first.GlobalId, other_space.GlobalId])
                    self.assertEqual(model.to_string(), snapshot)
                    self.assertFalse(model.history)

                before = model.to_string()
                report = assign_model_room_zones(model, [first.GlobalId, second.GlobalId, legacy_room.GlobalId])
                first_zone, = report[first.GlobalId]["thermal_zone_global_ids"]
                second_zone, = report[second.GlobalId]["thermal_zone_global_ids"]
                self.assertNotEqual(first_zone, second_zone)
                self.assertTrue(report[first.GlobalId]["created"])
                self.assertTrue(report[second.GlobalId]["created"])
                self.assertEqual(report[legacy_room.GlobalId], {
                    "thermal_zone_global_ids": (legacy.GlobalId,), "created": False, "issue": None,
                })
                after = model.to_string()
                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                self.assertEqual(model.to_string(), after)
                self.assertFalse(assign_model_room_zones(model, [first.GlobalId])[first.GlobalId]["created"])
                self.assertEqual(model.to_string(), after)

                wall_info = read_model_zone_assignment(model, wall.GlobalId)
                self.assertEqual(wall_info["ifc_class"], "IfcWall")
                self.assertEqual(wall_info["storey_global_id"], storey.GlobalId)
                self.assertIsNone(wall_info["thermal_zone_global_id"])
                sides = {side["room_global_id"]: side for side in wall_info["sides"]}
                for entity, opposite, zone in ((first_side, second_side, first_zone),
                                               (second_side, first_side, second_zone)):
                    side = sides[entity.RelatingSpace.GlobalId]
                    self.assertEqual(side["boundary_global_id"], entity.GlobalId)
                    self.assertEqual(side["thermal_zone_global_ids"], (zone,))
                    self.assertEqual(side["connection_geometry_id"], entity.ConnectionGeometry.id())
                    self.assertEqual(side["object_placement_id"], wall.ObjectPlacement.id())
                    self.assertEqual(side["room_placement_id"], entity.RelatingSpace.ObjectPlacement.id())
                    self.assertEqual(side["physical_or_virtual"], "PHYSICAL")
                    self.assertEqual(side["internal_or_external"], "INTERNAL")
                    self.assertEqual(side["opposite_boundary_global_id"], opposite.GlobalId)
                    self.assertIn((wall, entity), related_room_features(
                        model, zone_ids=[zone])[entity.RelatingSpace])
                self.assertEqual(read_model_zone_assignment(model, opening.GlobalId)["sides"][0][
                    "parent_boundary_global_id"], first_side.GlobalId)

                old_first, = model.by_guid(first_zone).ReferencesElements
                competing = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                competing_link = run("spatial.reference_structure", model, products=[first],
                                     relating_structure=competing)
                before_merge = model.to_string()
                history_size = len(model.history)
                issue = assign_model_room_zones(model, [first.GlobalId])[first.GlobalId]
                self.assertEqual(issue["issue"], "multiple native thermal zones")
                self.assertEqual(set(issue["thermal_zone_global_ids"]), {first_zone, competing.GlobalId})
                with self.assertRaisesRegex(ValueError, "another thermal membership"):
                    regroup_model_rooms(model, [(first.GlobalId, old_first.GlobalId)],
                                        destination_zone_id=second_zone)
                self.assertEqual(model.to_string(), before_merge)
                self.assertEqual(len(model.history), history_size)
                regroup_model_rooms(model, [(first.GlobalId, link.GlobalId)
                                           for link in (old_first, competing_link)], destination_zone_id=second_zone)
                common = read_model_zone_assignment(model, wall.GlobalId)
                self.assertEqual(common["thermal_zone_global_id"], second_zone)
                self.assertEqual(len(common["sides"]), 2)
                self.assertTrue(all(side["thermal_zone_global_ids"] == (second_zone,) for side in common["sides"]))
                merged = model.to_string()
                model.undo()
                self.assertEqual(model.to_string(), before_merge)
                model.redo()
                self.assertEqual(model.to_string(), merged)

                move = next(rel for rel in model.by_guid(second_zone).ReferencesElements
                            if first in rel.RelatedElements)
                split = regroup_model_rooms(model, [(first.GlobalId, move.GlobalId)], name="Separate room zone")
                self.assertEqual(split.PredefinedType, "THERMAL")
                self.assertEqual(split.ReferencesElements[0].RelatedElements, (first,))
                path = Path(directory) / "authored-model.ifc"
                model.write(str(path))
                reopened = ifcopenshell.open(str(path))
                self.assertEqual([reopened.by_guid(key).to_string() for key in untouched], list(untouched.values()))
                reopened_sides = read_model_zone_assignment(reopened, wall.GlobalId)["sides"]
                self.assertEqual({side["room_global_id"]: side["thermal_zone_global_ids"]
                                  for side in reopened_sides},
                                 {first.GlobalId: (split.GlobalId,), second.GlobalId: (second_zone,)})
                logger = json_logger()
                validate(reopened, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_model_thermal_report_retains_authored_exterior_boundary(self):
        from ifcopenshell.api import run
        from ifcopenshell.guid import new
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema):
                model, body, _, (storey, _), (room, _) = self.building(schema)
                wall, _ = self.product(model, body, storey, name="Envelope wall")
                exterior = run("root.create_entity", model, ifc_class="IfcExternalSpatialElement",
                               name="Exterior")
                for spatial_element in (room, exterior):
                    origin = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
                    frame = model.create_entity("IfcAxis2Placement3D", Location=origin)
                    spatial_element.ObjectPlacement = model.create_entity("IfcLocalPlacement",
                                                                          RelativePlacement=frame)
                plane = model.create_entity("IfcPlane", Position=exterior.ObjectPlacement.RelativePlacement)
                connection = model.create_entity("IfcConnectionSurfaceGeometry", SurfaceOnRelatingElement=plane)
                inside = model.create_entity(
                    "IfcRelSpaceBoundary", GlobalId=new(), RelatingSpace=room, RelatedBuildingElement=wall,
                    PhysicalOrVirtualBoundary="PHYSICAL", InternalOrExternalBoundary="EXTERNAL",
                )
                outside = model.create_entity(
                    "IfcRelSpaceBoundary", GlobalId=new(), RelatingSpace=exterior, RelatedBuildingElement=wall,
                    ConnectionGeometry=connection, PhysicalOrVirtualBoundary="PHYSICAL",
                    InternalOrExternalBoundary="EXTERNAL",
                )
                zone, = assign_model_room_zones(model, [room.GlobalId])[room.GlobalId]["thermal_zone_global_ids"]
                authored = model.to_string()
                history = list(model.history)
                report = read_model_zone_assignment(model, wall.GlobalId)
                sides = {side["boundary_global_id"]: side for side in report["sides"]}
                self.assertEqual(set(sides), {inside.GlobalId, outside.GlobalId})
                self.assertEqual(report["thermal_zone_global_id"], zone)
                self.assertEqual(sides[inside.GlobalId]["room_global_id"], room.GlobalId)
                self.assertEqual(sides[inside.GlobalId]["thermal_zone_global_ids"], (zone,))
                self.assertEqual(sides[outside.GlobalId], {
                    "boundary_global_id": outside.GlobalId,
                    "room_global_id": None,
                    "thermal_zone_global_ids": (),
                    "connection_geometry_id": connection.id(),
                    "room_placement_id": None,
                    "object_placement_id": wall.ObjectPlacement.id(),
                    "physical_or_virtual": "PHYSICAL",
                    "internal_or_external": "EXTERNAL",
                    "opposite_boundary_global_id": None,
                    "parent_boundary_global_id": None,
                    "exterior_spatial_element_global_id": exterior.GlobalId,
                    "exterior_placement_id": exterior.ObjectPlacement.id(),
                })
                self.assertEqual(model.to_string(), authored)
                self.assertEqual(model.history, history)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])

    def test_model_thermal_zone_cancellation_recovers_native_history(self):
        from ifcopenshell.api import run
        from format_translation.ifc_architecture import _add_model_zone_reference

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema, operation="default"):
                model, _, _, _, (room, _) = self.building(schema)
                edit = partial(assign_model_room_zones, model, [room.GlobalId])
                self.assert_interrupted_edit_recovers(
                    model, edit, "format_translation.ifc_architecture._add_model_zone_reference",
                    _add_model_zone_reference,
                )
            with self.subTest(schema=schema, operation="split"):
                model, _, _, _, (room, other) = self.building(schema)
                zone = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                reference = run("spatial.reference_structure", model, products=[room, other], relating_structure=zone)
                edit = partial(regroup_model_rooms, model, [(room.GlobalId, reference.GlobalId)],
                               name="Separate room zone")
                self.assert_interrupted_edit_recovers(
                    model, edit, "format_translation.ifc_architecture._add_model_zone_reference",
                    _add_model_zone_reference,
                )

    def test_related_zone_features_keep_room_and_relationship_identity(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC2X3", "IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, (first, second) = self.building(schema)
                wall, _ = self.product(model, body, levels[0], name="Shared wall")
                furnishing, _ = self.product(model, body, first, "IfcFurnishingElement", "Room fixture")
                column, _ = self.product(model, body, levels[1], "IfcColumn", "Referenced column")
                unrelated, _ = self.product(model, body, levels[0], name="Unrelated wall")
                reference = run("spatial.reference_structure", model, products=[column], relating_structure=first)
                boundaries = [model.create_entity(
                    "IfcRelSpaceBoundary", GlobalId=ifcopenshell.guid.new(), OwnerHistory=room.OwnerHistory,
                    RelatingSpace=room, RelatedBuildingElement=wall, PhysicalOrVirtualBoundary="PHYSICAL",
                    InternalOrExternalBoundary="INTERNAL",
                ) for room in (first, second)]
                outer = run("root.create_entity", model, ifc_class="IfcZone", name="Selected zone")
                inner = run("root.create_entity", model, ifc_class="IfcZone", name="Nested zone")
                run("group.assign_group", model, products=[first, inner], group=outer)
                run("group.assign_group", model, products=[second], group=inner)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                source = Path(directory) / "original.ifc"
                model.write(str(source))
                original = source.read_bytes()
                reopened = ifcopenshell.open(str(source))
                snapshot = reopened.to_string()
                selected = related_room_features(reopened, room_ids=[first.GlobalId], zone_ids=[outer.GlobalId])
                rows = {(room.GlobalId, feature.GlobalId, relation.is_a(), relation.GlobalId)
                        for room, features in selected.items() for feature, relation in features}
                self.assertEqual(rows, {
                    (first.GlobalId, wall.GlobalId, "IfcRelSpaceBoundary", boundaries[0].GlobalId),
                    (second.GlobalId, wall.GlobalId, "IfcRelSpaceBoundary", boundaries[1].GlobalId),
                    (first.GlobalId, furnishing.GlobalId, "IfcRelContainedInSpatialStructure",
                     furnishing.ContainedInStructure[0].GlobalId),
                    (first.GlobalId, column.GlobalId, "IfcRelReferencedInSpatialStructure", reference.GlobalId),
                })
                self.assertEqual(len(selected), 2)
                self.assertEqual(reopened.to_string(), snapshot)
                self.assertFalse(reopened.history)
                output = StringIO()
                with redirect_stdout(output):
                    main(["related", str(source), "--zone", outer.GlobalId])
                printed = [line.split("\t") for line in output.getvalue().splitlines()]
                self.assertEqual(len(printed), len(rows))
                self.assertEqual({(room, feature, relation_type, relation_id)
                                  for room, feature, _, _, relation_type, relation_id in printed}, rows)
                self.assertNotIn(unrelated.GlobalId, output.getvalue())
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(source.parent.iterdir()), [source])

    def test_related_rooms_without_features_and_cyclic_zone_memberships(self):
        from ifcopenshell.api import run

        model, _, _, _, (room, _) = self.building()
        outer = run("root.create_entity", model, ifc_class="IfcZone", name="Outer zone")
        inner = run("root.create_entity", model, ifc_class="IfcZone", name="Nested zone")
        run("group.assign_group", model, products=[inner, room], group=outer)
        run("group.assign_group", model, products=[outer], group=inner)
        before = model.to_string()
        self.assertEqual(related_room_features(model, zone_ids=[outer.GlobalId]), {room: ()})
        self.assertEqual(related_room_features(model, room_ids=[room.GlobalId]), {room: ()})
        self.assertEqual(model.to_string(), before)

    def test_related_spatial_zone_keeps_native_links_and_room_boundaries(self):
        import ifcopenshell
        from ifcopenshell.api import run
        from ifcopenshell.validate import json_logger, validate

        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                model, body, _, levels, (room, _) = self.building(schema)
                zone = run("root.create_entity", model, ifc_class="IfcSpatialZone", predefined_type="THERMAL")
                group = run("root.create_entity", model, ifc_class="IfcZone", name="Outer zone")
                run("group.assign_group", model, products=[zone], group=group)
                column, _ = self.product(model, body, levels[0], "IfcColumn", "Referenced column")
                fixture, _ = self.product(model, body, zone, "IfcFurnishingElement", "Contained fixture")
                wall, _ = self.product(model, body, levels[0], name="Room boundary")
                reference = run("spatial.reference_structure", model, products=[room, column],
                                relating_structure=zone)
                boundary = model.create_entity(
                    "IfcRelSpaceBoundary", GlobalId=ifcopenshell.guid.new(), RelatingSpace=room,
                    RelatedBuildingElement=wall, PhysicalOrVirtualBoundary="PHYSICAL",
                    InternalOrExternalBoundary="INTERNAL",
                )
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                source = Path(directory) / "original.ifc"
                model.write(str(source))
                original = source.read_bytes()
                reopened = ifcopenshell.open(str(source))
                snapshot = reopened.to_string()
                expected = {
                    (zone.GlobalId, room.GlobalId, reference.GlobalId),
                    (zone.GlobalId, column.GlobalId, reference.GlobalId),
                    (zone.GlobalId, fixture.GlobalId, fixture.ContainedInStructure[0].GlobalId),
                    (room.GlobalId, wall.GlobalId, boundary.GlobalId),
                }
                for selected_id in (zone.GlobalId, group.GlobalId):
                    matches = related_room_features(reopened, zone_ids=[selected_id])
                    rows = {(item.GlobalId, feature.GlobalId, relation.GlobalId)
                            for item, features in matches.items() for feature, relation in features}
                    self.assertEqual(rows, expected)
                    output = StringIO()
                    with redirect_stdout(output):
                        main(["related", str(source), "--zone", selected_id])
                    printed = [line.split("\t") for line in output.getvalue().splitlines()]
                    self.assertEqual(len(printed), len(expected))
                    self.assertEqual({(item, feature, relation_id)
                                      for item, feature, _, _, _, relation_id in printed}, expected)
                self.assertEqual(reopened.to_string(), snapshot)
                self.assertFalse(reopened.history)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(source.parent.iterdir()), [source])

    def test_existing_destination_and_source_are_not_replaced(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.ifc"
            target = Path(directory) / "target.ifc"
            source.write_text("source")
            target.write_text("existing output")
            for path in (source, target):
                with self.assertRaisesRegex(ValueError, "new, distinct IFC output path"):
                    classify_file(source, path)
            self.assertEqual(source.read_text(), "source")
            self.assertEqual(target.read_text(), "existing output")

    def test_cli_reports_provider_open_errors_without_an_output(self):
        model, _, _, _, _ = self.building()
        bad_inputs = ("not IFC", model.to_string().replace("FILE_SCHEMA(('IFC4'))", "FILE_SCHEMA(('IFCUNKNOWN'))"))
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.ifc"
            target = Path(directory) / "classified.ifc"
            for content in bad_inputs:
                with self.subTest(header=content[:100]):
                    source.write_text(content)
                    stderr = StringIO()
                    with redirect_stderr(stderr), self.assertRaises(SystemExit) as result:
                        main([str(source), str(target)])
                    self.assertEqual(result.exception.code, 2)
                    self.assertTrue(stderr.getvalue().splitlines()[-1].startswith("Cannot read IFC:"))
                    self.assertNotIn("ifc_architecture.py", stderr.getvalue())
                    self.assertFalse(target.exists())
                    self.assertEqual(source.read_text(), content)


if __name__ == "__main__":
    unittest.main()
