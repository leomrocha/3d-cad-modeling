#!/usr/bin/env bash
set -euo pipefail

docs_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
catalogue="$docs_dir/../skills/material-catalogue/references/materials-catalogue-sources.md"
page="$docs_dir/materials-catalogue.md"
index_heading='^## Index of [0-9]+ named material sources$'

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --check ) ]]; then
    printf 'Usage: bash docs/generate-materials-catalogue.sh [--check]\n' >&2
    exit 2
fi

if ! grep -Eq "$index_heading" "$catalogue"; then
    printf 'Cannot find the source index in %s\n' "$catalogue" >&2
    exit 1
fi

generated=$(mktemp "$docs_dir/.materials-catalogue.XXXXXXXX")
trap 'rm -f -- "$generated"' EXIT

{
    cat <<'PAGE'
---
layout: default
title: Materials Catalogue
permalink: /materials-catalogue.html
render_with_liquid: false
---
<!-- Generated from the material-catalogue skill source register. See docs/PAGES.md. -->

# Materials Catalogue

Find material data by source, publisher, material, grade or physical property. Each source entry records the publisher routes, release, evidence and data licence findings.

The [local material catalogue guide](material-catalogue.html) covers source lookup, the catalogue directory, standalone download and local file registration.

Source research and register by Leo for [Energy Sim 3D](https://github.com/leomrocha/energy-sim-3d/blob/269cec7e524bcee7ab6ea483f8fc948bdee82325/web/catalogue_data/materials-catalogue-sources.md).

PAGE
    sed -n -E '/^\*\*(Catalogue edition|Catalogue schema|Source observation date)\*\* /{G;p;}' "$catalogue"
    sed -n -E "/$index_heading/,\$p" "$catalogue"
} > "$generated"

if [[ ${1:-} == --check ]]; then
    if ! cmp -s -- "$generated" "$page"; then
        printf 'Regenerate %s with bash docs/generate-materials-catalogue.sh\n' "$page" >&2
        exit 1
    fi
else
    chmod 644 "$generated"
    mv -f -- "$generated" "$page"
fi
