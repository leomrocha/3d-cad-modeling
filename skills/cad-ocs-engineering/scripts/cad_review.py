"""Read one CAD inspection request and print measurements as JSON."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from assembly_review import fit_review, motion_review, pair_changes, search_orders, sequence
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
ISOLATED_OPERATIONS = frozenset({'projection', 'purpose'})
PHYSICAL_OPERATIONS = frozenset({'fit', 'clash-list', 'motion', 'check-order', 'find-order'})


def review_physical(operation, inputs):
    """Check the requested physical decision in the project reader."""
    if operation in ('fit', 'clash-list'):
        return fit_review(**inputs, clash_list=operation == 'clash-list')
    if operation == 'motion':
        return motion_review(**inputs)
    if operation == 'check-order':
        if 'order' not in inputs or 'coverage' not in inputs:
            return dict(result='OPEN', reason='supply an order and coverage evidence', full_order_trials=0)
        verdict = sequence(**inputs)
        return dict(verdict, full_order_trials=1)
    if operation == 'find-order':
        return search_orders(**inputs)
    raise ValueError('Unknown physical assembly decision')



def review(request):
    fields(request, 'CAD request', ['operation', 'inputs'])
    op = request['operation']
    inputs = request['inputs']
    if op in PHYSICAL_OPERATIONS and (op != 'fit' or 'occurrences' in inputs):
        return dict(operation=op, result=review_physical(op, inputs))
    if op not in OPERATIONS:
        raise ValueError(f'Expected an operation in {sorted(set(OPERATIONS) | PHYSICAL_OPERATIONS)}')
    return dict(operation=op, result=OPERATIONS[op](**inputs))


def export_assembly_purpose(plan, occurrence_path):
    """Create a purpose request from one occurrence's validated assembly result."""
    matches = [row for row in plan['occurrences'] if row['occurrence_path'] == occurrence_path]
    if len(matches) != 1:
        raise ValueError('Select one occurrence path from the assembly plan result')
    occurrence = matches[0]
    component = occurrence['component']
    identity = component['component']
    review = component['purpose_review']
    purpose = plan['stage']['purpose']
    rows = occurrence['checks']
    revisions = {}
    checks = {}
    for feature, node in rows.items():
        assessment = node['assessment']
        revisions.update(assessment['revisions'])
        if assessment['state'] in ('PASS', 'FAIL') and not node['unresolved_prerequisites']:
            checks[feature] = assessment['check']
    inputs = dict(
        occurrence=review['occurrence'], domain=review['domain'], placement=review['placement'],
        representation=review['representation'], inventory=component['feature_inventory'],
        revisions=revisions, purpose=purpose, checks={purpose: checks},
        component_identity=dict(
            part_id=identity['part_id'], configuration=component['configuration'],
            models=sorted({model['sha256'] for model in identity['models']}),
        ),
        prerequisite_ids=sorted(rows), allow_empty=True,
    )
    if purpose == 'interface' and rows:
        inputs['feature_ids'] = sorted(rows)
    return dict(operation='purpose', inputs=inputs)


def isolated_purpose(inputs):
    """Assess supplied observations without starting the external scalar assessor."""
    inventory = inputs.get('inventory')
    requirements = inputs.get('requirements') or {}
    checks = {}
    deferred = set()
    for purpose, rows in inputs['checks'].items():
        checks[purpose] = {}
        features = inventory if inventory is not None else requirements.get(purpose, {})
        for feature, check in rows.items():
            spec = features.get(feature, {})
            if spec.get('tolerance_record') is not None and 'assessor' in check:
                # The project reader verifies this receipt against the configured
                # assessor. An isolated worker receives data and runs no subprocess.
                checks[purpose][feature] = {key: value for key, value in check.items()
                                            if key != 'assessor'}
                deferred.add((purpose, feature))
            else:
                checks[purpose][feature] = check
    result = purpose_review(**dict(inputs, checks=checks))
    for purpose, feature in deferred:
        row = result['purposes'].get(purpose, {}).get('features', {}).get(feature)
        if row and row.get('comparison') == 'OPEN':
            row['reason'] = 'scalar receipt requires the project Feature Tolerances assessor'
    return result


def run_isolated(expected_operation, request_path):
    """Run the one data-only reader selected by a staged entry point."""
    if expected_operation not in ISOLATED_OPERATIONS:
        raise ValueError('This CAD reader requires the project runner')
    data = Path(request_path).read_bytes()
    request = parse_json(data.decode('utf-8'))
    fields(request, 'CAD request', ['operation', 'inputs'])
    if request['operation'] != expected_operation:
        raise ValueError('Request operation differs from the staged CAD reader')
    inputs = request['inputs']
    result = isolated_purpose(inputs) if expected_operation == 'purpose' else projection(**inputs)
    return dict(operation=expected_operation, result=result,
                request_sha256=hashlib.sha256(data).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--isolated-operation', choices=sorted(ISOLATED_OPERATIONS))
    mode.add_argument('--assembly-occurrence', metavar='PATH',
                      help='Export a purpose request for this slash-separated occurrence path')
    args = parser.parse_args()
    try:
        if args.isolated_operation:
            reply = run_isolated(args.isolated_operation, args.request)
        elif args.assembly_occurrence:
            plan = parse_json(args.request.read_text(encoding='utf-8'))
            reply = export_assembly_purpose(plan, args.assembly_occurrence.split('/'))
        else:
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
