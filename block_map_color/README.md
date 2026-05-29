# block_map_color

Adds `minecraft:map_color` to Behavior Pack block files that do not already define it by resolving a matching Resource Pack texture and sampling the dominant visible color.

## Install

```shell
regolith install github.com/XPGAMESLLC/regolith-library/block_map_color
```

## Use in a profile

```json
{
  "filter": "block_map_color"
}
```

This filter automatically uses the `BP` and `RP` folders provided by Regolith. You can optionally pass settings directly in your profile `config.json`, and those values override `data/block_map_color.json`.

## Filter data file

To limit which block files are scanned, pregenerate `data/block_map_color.json` before this filter runs.
If that file is missing, the bundled `data/block_map_color.json` defaults are used.

Example:

```jsonc
{
  "debugLog": false,
  "include": [],
  "exclude": [
    "xp/dl/torch/*",
    "test_block.json",
    "$command.b.json",
    "**/legacy_*.json"
  ]
}
```

### Rules

- paths are relative to `BP/blocks`
- `include` and `exclude` support both files and directories in one list
- empty `include` means "include everything"
- `exclude` always wins
- use directory globs like `xp/dl/torch/*` for folder-style exclusion
- plain file names like `command.b.json` match recursively by basename
- prefix a file pattern with `$` to anchor it to the root of `BP/blocks` (for example `$command.b.json`)
- `debugLog` defaults to `false`; set it to `true` for verbose per-file logging

## Performance

The filter processes blocks in parallel using a thread pool sized to `cpu_count - 1` (minimum 1), leaving one logical core free to avoid saturating the machine.

A shared in-memory color cache maps each resolved texture path to its sampled hex color. If several blocks reference the same texture, the image is opened and sampled only once; all subsequent requests for that texture return the cached value immediately without any I/O. The cache is thread-safe and shared across all worker threads within a single filter run.
