"""Name IFC objects and assign their representations to layers by storey."""

import argparse
from collections import defaultdict
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory


_STOREY_LAYER_PREFIX = "3dmodeling:ifc-storey:"


def _owning_storeys(product):
    """Follow all explicit containment and decomposition paths to a storey."""
    pending = [product]
    visited = set()
    storeys = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        if current.is_a("IfcBuildingStorey"):
            storeys.add(current)
            continue
        pending.extend(rel.RelatingStructure for rel in getattr(current, "ContainedInStructure", ()))
        for attribute in ("Decomposes", "Nests"):
            pending.extend(rel.RelatingObject for rel in getattr(current, attribute, ()))
    return storeys


def _individual_representations(model, product):
    """Yield each representation wrapper and whether it is occurrence-owned."""
    shape = product.Representation
    if shape is None:
        return
    owners = {entity for entity in model.get_inverse(shape) if entity.is_a("IfcProduct")}
    for representation in shape.Representations:
        representations_owners = {
            entity for entity in model.get_inverse(representation)
            if entity.is_a("IfcProductRepresentation") or entity.is_a("IfcRepresentationMap")
        }
        # A wrapper can be local to this object even when it uses a shared mapped item.
        yield representation, owners == {product} and representations_owners == {shape}


def _identity(entity):
    return entity.GlobalId or f"#{entity.id()}"


def _fill_name(product):
    if product.Name and product.Name.strip():
        return
    native_type = product.is_a()[3:]
    readable_type = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", native_type)
    product.Name = f"{readable_type} {_identity(product)}"


def classify(model):
    """Apply storey layers to an open IFC model and return unresolved assignments."""
    from ifcopenshell.api.layer import add_layer, assign_layer

    products = model.by_type("IfcProduct")
    layers = defaultdict(list)
    for layer in model.by_type("IfcPresentationLayerAssignment"):
        if layer.Identifier and layer.Identifier.startswith(_STOREY_LAYER_PREFIX):
            layers[layer.Identifier].append(layer)

    by_storey = defaultdict(list)
    unresolved = []
    for product in products:
        _fill_name(product)
        identity = _identity(product)
        storeys = _owning_storeys(product)
        if len(storeys) != 1:
            if not storeys and product.is_a("IfcSpatialStructureElement") and not product.is_a("IfcSpace"):
                continue
            choices = ", ".join(sorted(map(_identity, storeys)))
            reason = f"ambiguous owning storeys: {choices}" if choices else "no owning storey"
            unresolved.append((identity, reason))
            continue
        storey, = storeys
        identifier = _STOREY_LAYER_PREFIX + _identity(storey)
        if len(layers[identifier]) > 1:
            unresolved.append((identity, f"multiple layers already identify storey {_identity(storey)}"))
            continue
        if product.Representation is None or not product.Representation.Representations:
            if not product.is_a("IfcBuildingStorey"):
                unresolved.append((identity, "no representation to assign to a presentation layer"))
            continue
        for representation, individual in _individual_representations(model, product):
            if not representation.Items:
                unresolved.append((identity, f"representation #{representation.id()} has no items"))
                continue
            if not individual:
                unresolved.append((identity, f"representation #{representation.id()} is shared"))
                continue
            conflicting = any(
                layer.Identifier and layer.Identifier.startswith(_STOREY_LAYER_PREFIX)
                and layer.Identifier != identifier
                for layer in representation.LayerAssignments
            )
            if conflicting:
                unresolved.append((identity, f"representation #{representation.id()} already uses another storey layer"))
                continue
            by_storey[storey].append(representation)

    for storey, representations in by_storey.items():
        identifier = _STOREY_LAYER_PREFIX + _identity(storey)
        if layers[identifier]:
            layer, = layers[identifier]
        else:
            layer = add_layer(model, name=f"{storey.Name} ({_identity(storey)})")
            layer.Identifier = identifier
        assign_layer(model, representations, layer)
    for storey in model.by_type("IfcBuildingStorey"):
        if not by_storey.get(storey):
            unresolved.append((_identity(storey), "storey has no assignable representation for a floor layer"))
    return unresolved


def classify_file(source, target):
    """Read an IFC and write its classified derivative without replacing a file."""
    import ifcopenshell

    source, target = Path(source), Path(target)
    if target.suffix.lower() != ".ifc" or not target.parent.is_dir():
        raise ValueError("Provide an IFC output path in an existing directory")
    if target.exists() or target.is_symlink() or source.resolve() == target.resolve():
        raise ValueError("Provide a new, distinct IFC output path")
    try:
        model = ifcopenshell.open(str(source))
    except ifcopenshell.Error as error:
        read_error = str(error)
    else:
        unresolved = classify(model)
        with TemporaryDirectory(prefix=".ifc-storeys-", dir=target.parent) as stage:
            derivative = Path(stage) / "classified.ifc"
            model.write(str(derivative))
            os.link(derivative, target)
        return unresolved
    raise ValueError(f"Cannot read IFC: {read_error}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    options = parser.parse_args(argv)
    try:
        unresolved = classify_file(options.source, options.target)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"{error}\n")
    print(f"Classified IFC: {options.target}")
    for identity, reason in unresolved:
        print(f"{identity}: {reason}")


if __name__ == "__main__":
    main()
