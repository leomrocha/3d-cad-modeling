# GitHub Pages source

1. Publishing source: **Deploy from a branch**.
2. Branch: **master**. Folder: **/docs**.
3. Edit `docs/index.md` for page text, `docs/_layouts/default.html` for layout and `docs/assets/style.css` for styling. The initial page text comes from the current README.
4. GitHub runs Jekyll directly on `docs/`. Commit Markdown, Liquid templates, configuration, styles and selected images. Jekyll output and caches are ignored by Git.

Local build with an existing Jekyll installation:

```sh
jekyll build --source docs --destination _site
```

## Materials Catalogue

Edit the [canonical material source register](../skills/material-catalogue/references/materials-catalogue-sources.md) and regenerate the site page from the repository root.

```sh
bash docs/generate-materials-catalogue.sh
bash docs/generate-materials-catalogue.sh --check
jekyll build --source docs --destination _site
```

The generator writes [materials-catalogue.md](materials-catalogue.md) from the register's edition, schema, observation date, source index and source entries. Commit that generated Markdown when its contents change so the branch build can render it. The site build produces `materials-catalogue.html` and the [local material catalogue guide](material-catalogue.md).
