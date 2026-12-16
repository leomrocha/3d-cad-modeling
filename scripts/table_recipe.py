"""Compile a reviewed comparison table to a recipe and feature evidence."""

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path

from part_index import parse_json, read_json
from sculta_ifc_recipe import label, number, recipe_rows
from source_variant_table import select_cell

# Length scales relative to millimetres. Other quantities retain their units.
LENGTH = {
    "mm": Decimal(1),
    "cm": Decimal(10),
    "m": Decimal(1000),
    "in": Decimal("25.4"),
}


def compile_table(mapping):
    spec = read_json(mapping)
    source = Path(spec["source"])
    if source.is_absolute():
        raise ValueError("Use a relative table path")
    raw = (mapping.parent / source).read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec["source_sha256"]:
        raise ValueError("Table revision changed")
    table = parse_json(raw.decode())
    recipe = dict(schema_version=1, family=label(spec["family"]), sizes={})
    features, unresolved = {}, {}
    if not spec["parameters"]:
        raise ValueError("Supply parameter mappings")
    for size, checks in spec["checks"].items():
        params, evidence, features[size] = {}, [], []
        for name, binding in spec["parameters"].items():
            cell = select_cell(table, size, binding["row"], allow_missing=True)
            unit, target = label(binding["source_unit"]), label(binding["unit"])
            if unit != target and (unit not in LENGTH or target not in LENGTH):
                raise ValueError("Incompatible units for " + name)
            scale = Decimal(1) if unit == target else LENGTH[unit] / LENGTH[target]
            location = f"{cell['source_location']} / {cell['table_id']} / {size} / {binding['row']}"
            group = dict(
                source=str(source),
                source_sha256=spec["source_sha256"],
                unit=target,
                source_location=location,
                evidence_status=label(binding["evidence_status"]),
            )
            feature = dict(
                group,
                name=name,
                required=True,
                source_unit=unit,
                scale=str(scale),
                source_value=cell["value"],
                value=None,
            )
            features[size].append(feature)
            try:
                value = number(float(Decimal(cell["value"]) * scale))
            except (InvalidOperation, ValueError, OverflowError):
                feature["question"] = f"Provide {name} for {size} in {unit}"
                unresolved.setdefault(size, []).append(feature["question"])
                continue
            feature["value"] = params[name] = value
            evidence.append(dict(group, parameters=[name]))
        if size not in unresolved:
            recipe["sizes"][size] = dict(
                parameters=params,
                checks=checks,
                source=table["table_id"],
                provenance=evidence,
            )
    if recipe["sizes"]:
        recipe_rows(json.dumps(recipe, allow_nan=False).encode())
    return dict(recipe=recipe, features=features, unresolved=unresolved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapping", type=Path)
    try:
        print(
            json.dumps(
                compile_table(parser.parse_args().mapping), indent=2, allow_nan=False
            )
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
