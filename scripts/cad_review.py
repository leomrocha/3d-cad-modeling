"""Read one CAD inspection request and print measurements as JSON."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from assembly_review import pair_changes, sequence
from component_records import purpose_review
from drawing_review import dimensions, ifc_section, projection, section
from joint_review import fit_ends, receiving_cuts, step_comparison
from part_index import parse_json
from sculta_ifc_recipe import fields


OPERATIONS = {
    'projection': projection,
    'section': section,
    'dimensions': dimensions,
    'ifc-section': ifc_section,
    'pairs': pair_changes,
    'sequence': sequence,
    'purpose': purpose_review,
    'cuts': receiving_cuts,
    'fit': fit_ends,
    'step-comparison': step_comparison,
}


def review(request):
    fields(request, 'CAD request', ['operation', 'inputs'])
    op = request['operation']
    if op not in OPERATIONS:
        raise ValueError(f'Expected an operation in {sorted(OPERATIONS)}')
    return dict(operation=op, result=OPERATIONS[op](**request['inputs']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', type=Path)
    args = parser.parse_args()
    try:
        data = args.request.read_bytes()
        reply = review(parse_json(data.decode('utf-8')))
        reply['request_sha256'] = hashlib.sha256(data).hexdigest()
        print(json.dumps(reply, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError, ImportError, ArithmeticError,
            IndexError, AttributeError, RuntimeError) as error:
        print(f'CAD review: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
