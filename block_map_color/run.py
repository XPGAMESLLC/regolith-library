#!/usr/bin/env python3
"""Regolith filter that adds `minecraft:map_color` to BP blocks from RP textures."""

from __future__ import annotations

import json
import sys
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import commentjson
from PIL import Image

BP_DIRECTORY_NAME = "BP/"
RP_DIRECTORY_NAME = "RP/"
PROJECT_FILTER_DATA_PATHS = (
    Path("data/block_map_color.json"),
)
BUNDLED_FILTER_DATA_PATHS = (
    Path(__file__).resolve().parent / "data" / "block_map_color.json",
    Path(__file__).with_name("block_map_color.json"),
)


class Logger:
    """Small console logger for filter output."""

    def __init__(self, debug_enabled: bool = False) -> None:
        self.debug_enabled = debug_enabled

    def set_debug(self, enabled: bool) -> None:
        """Enable or disable verbose logging.

        @param enabled When true, print detailed filter logs.
        """
        self.debug_enabled = enabled

    def info(self, message: str) -> None:
        if self.debug_enabled:
            print(f"[INFO] {message}")

    def status(self, message: str) -> None:
        if self.debug_enabled:
            print(f"\t[STATUS] {message}")

    def ok(self, message: str) -> None:
        if self.debug_enabled:
            print(f"\t[OK] {message}")

    def warn(self, message: str) -> None:
        if self.debug_enabled:
            print(f"\t[WARN] {message}")

    def error(self, message: str) -> None:
        print(f"\t!! [ERROR] {message}")

    def summary(self, message: str) -> None:
        """Print the final summary line without an extra log prefix.

        @param message Final result message.
        """
        print(message)


log = Logger()


def get_regolith_directories() -> tuple[Path, Path]:
    """Return the Regolith working BP and RP directories.

    @return Absolute BP and RP paths from the current Regolith working directory.
    """
    workspace_root = Path.cwd()
    return (
        (workspace_root / BP_DIRECTORY_NAME).resolve(),
        (workspace_root / RP_DIRECTORY_NAME).resolve(),
    )


def resolve_filter_data_path() -> Path:
    """Resolve the filter data file path.

    @return First existing project-generated data file when present, otherwise the bundled template path.
    """
    workspace_root = Path.cwd()
    candidate_paths: list[Path] = []

    for project_path in PROJECT_FILTER_DATA_PATHS:
        candidate_paths.append((workspace_root / project_path).resolve())

    for bundled_path in BUNDLED_FILTER_DATA_PATHS:
        candidate_paths.append(bundled_path.resolve())

    for candidate_path in candidate_paths:
        if candidate_path.exists():
            return candidate_path

    return candidate_paths[0]


def load_json(file_path: Path) -> dict[str, Any]:
    """Load a JSON-like file that may contain comments.

    @param file_path Path to the JSON file.
    @return Parsed JSON object.
    @throws FileNotFoundError If the file does not exist.
    @throws ValueError If the file content cannot be parsed.
    """
    with file_path.open("r", encoding="utf-8-sig") as file:
        return commentjson.loads(file.read())


def save_json(file_path: Path, data: dict[str, Any]) -> None:
    """Persist JSON data back to disk.

    @param file_path Destination file path.
    @param data JSON payload to write.
    """
    log.status(f"Saving file to: {file_path}")
    with file_path.open("w", encoding="utf-8", newline="\n") as file:
        commentjson.dump(data, file, indent=4)
        file.write("\n")
    log.ok("Saved")


def get_block_id(block_data: dict[str, Any]) -> str:
    """Return the identifier for a block definition.

    @param block_data Parsed block JSON.
    @return Block identifier string.
    """
    return block_data["minecraft:block"]["description"]["identifier"]


def normalize_pattern(path_value: str) -> str:
    """Normalize a file or directory pattern from the data file.

    @param path_value Raw file or directory pattern.
    @return Normalized, case-folded POSIX-like pattern.
    """
    normalized_value = path_value.replace("\\", "/").strip()
    is_root_relative = normalized_value.startswith("$")

    if is_root_relative:
        normalized_value = normalized_value[1:]

    if normalized_value.startswith("./"):
        normalized_value = normalized_value[2:]

    normalized_value = normalized_value.rstrip("/").casefold()
    if is_root_relative:
        return f"${normalized_value}"
    return normalized_value


def load_string_patterns(raw_value: Any, field_name: str, data_file_path: Path) -> set[str]:
    """Convert a JSON array of strings into a normalized pattern set.

    @param raw_value Raw JSON field value.
    @param field_name Field name used for validation errors.
    @param data_file_path Path to the loaded data file.
    @return Normalized include/exclude patterns.
    @throws ValueError If the field is not an array of strings.
    """
    if raw_value is None:
        return set()

    if not isinstance(raw_value, list):
        raise ValueError(f"`{field_name}` must be an array of strings in {data_file_path}")

    result: set[str] = set()
    for entry in raw_value:
        if not isinstance(entry, str):
            raise ValueError(f"`{field_name}` must only contain strings in {data_file_path}")

        normalized_entry = normalize_pattern(entry)
        if normalized_entry:
            result.add(normalized_entry)

    return result


def load_boolean_setting(
    raw_value: Any,
    field_name: str,
    data_file_path: Path,
    *,
    default: bool,
) -> bool:
    """Load a boolean setting from the filter data file.

    @param raw_value Raw JSON field value.
    @param field_name Field name used for validation errors.
    @param data_file_path Path to the loaded data file.
    @param default Default value when the setting is missing.
    @return Parsed boolean setting.
    @throws ValueError If the field is present but not a boolean.
    """
    if raw_value is None:
        return default

    if not isinstance(raw_value, bool):
        raise ValueError(f"`{field_name}` must be a boolean in {data_file_path}")

    return raw_value


def load_regolith_settings() -> dict[str, Any]:
    """Load settings passed to the filter by Regolith through `sys.argv`.

    @return Settings object from `config.json`, or an empty mapping when unavailable.
    """
    if len(sys.argv) < 2:
        return {}

    try:
        raw_settings = json.loads(sys.argv[1])
    except json.JSONDecodeError:
        return {}

    return raw_settings if isinstance(raw_settings, dict) else {}


def load_filter_data(data_file_path: Path) -> dict[str, set[str] | bool]:
    """Load unified include/exclude pattern rules for the filter.

    Settings passed from Regolith `config.json` override values loaded from the
    optional `data/block_map_color.json` file.

    `include` and `exclude` support both file patterns and directory-like globs
    relative to `BP/blocks`, such as `command.b.json` or `xp/dl/torch/*`.

    @param data_file_path Path to the JSON data file.
    @return Normalized filter rule sets and runtime options.
    @throws ValueError If the data file structure is invalid.
    """
    file_data: dict[str, Any] = {}
    if data_file_path.exists():
        log.status(f"Loading filter data from {data_file_path}")
        loaded_file_data = load_json(data_file_path)
        if not isinstance(loaded_file_data, dict):
            raise ValueError(f"Expected an object in filter data file: {data_file_path}")
        file_data = loaded_file_data

    regolith_settings = load_regolith_settings()
    if regolith_settings:
        log.status("Merging Regolith filter settings from config.json")

    data = {**file_data, **regolith_settings}
    include_patterns = load_string_patterns(data.get("include"), "include", data_file_path)
    exclude_patterns = load_string_patterns(data.get("exclude"), "exclude", data_file_path)

    include_patterns.update(
        load_string_patterns(
            data.get("include_directories", data.get("includeDirectories")),
            "include",
            data_file_path,
        )
    )
    include_patterns.update(
        load_string_patterns(
            data.get("include_files", data.get("includeFiles")),
            "include",
            data_file_path,
        )
    )
    exclude_patterns.update(
        load_string_patterns(
            data.get("exclude_directories", data.get("excludeDirectories")),
            "exclude",
            data_file_path,
        )
    )
    exclude_patterns.update(
        load_string_patterns(
            data.get("exclude_files", data.get("excludeFiles")),
            "exclude",
            data_file_path,
        )
    )

    return {
        "debugLog": load_boolean_setting(
            data.get("debugLog", data.get("debug_log")),
            "debugLog",
            data_file_path,
            default=False,
        ),
        "include": include_patterns,
        "exclude": exclude_patterns,
    }


def read_debug_log_setting(data_file_path: Path) -> bool:
    """Read `debugLog` before full filter initialization.

    Regolith `config.json` settings take precedence over the data file.

    @param data_file_path Path to the JSON data file.
    @return True when verbose logging is enabled.
    """
    regolith_settings = load_regolith_settings()
    debug_log = regolith_settings.get("debugLog", regolith_settings.get("debug_log"))
    if isinstance(debug_log, bool):
        return debug_log

    try:
        data = load_json(data_file_path)
    except Exception:  # noqa: BLE001
        return False

    if not isinstance(data, dict):
        return False

    debug_log = data.get("debugLog", data.get("debug_log"))
    return debug_log if isinstance(debug_log, bool) else False


def matches_any_pattern(path_value: str, patterns: set[str]) -> bool:
    """Check whether a normalized relative path matches any configured pattern.

    A leading `$` makes the pattern root-relative to `BP/blocks`, so `$foo.json`
    only matches `BP/blocks/foo.json` and not nested copies.

    @param path_value Normalized relative file path.
    @param patterns Patterns loaded from the data file.
    @return True when at least one pattern matches.
    """
    file_name = path_value.rsplit("/", 1)[-1]

    for pattern in patterns:
        is_root_relative = pattern.startswith("$")
        normalized_pattern = pattern[1:] if is_root_relative else pattern
        if not normalized_pattern:
            continue

        if fnmatch(path_value, normalized_pattern):
            return True

        if not is_root_relative and fnmatch(file_name, normalized_pattern):
            return True

    return False


def should_process_file(file_path: Path, blocks_dir: Path, filter_data: dict[str, set[str] | bool]) -> bool:
    """Determine whether a block file should be processed.

    @param file_path Candidate block JSON path.
    @param blocks_dir Root `BP/blocks` directory.
    @param filter_data Loaded include/exclude rules.
    @return True when the file should be scanned.
    """
    relative_path = file_path.relative_to(blocks_dir).as_posix().casefold()

    include_patterns = filter_data["include"]
    exclude_patterns = filter_data["exclude"]

    if include_patterns and not matches_any_pattern(relative_path, include_patterns):
        return False

    if exclude_patterns and matches_any_pattern(relative_path, exclude_patterns):
        return False

    return True


def get_json_files(directory: Path) -> list[Path]:
    """Recursively find JSON files inside a directory.

    @param directory Root directory to scan.
    @return Sorted list of JSON file paths.
    """
    return sorted(directory.rglob("*.json"))


def has_missing_map_color_targets(block_data: dict[str, Any]) -> bool:
    """Check whether a block root or any permutation still needs `minecraft:map_color`.

    @param block_data Parsed block JSON.
    @return True when at least one component set is still missing a map color.
    """
    block_root = block_data.get("minecraft:block", {})
    components = block_root.get("components", {})
    if isinstance(components, dict) and "minecraft:map_color" not in components:
        return True

    for permutation in block_root.get("permutations", []):
        if not isinstance(permutation, dict):
            continue

        permutation_components = permutation.get("components", {})
        if not isinstance(permutation_components, dict):
            continue

        if (
            "minecraft:material_instances" in permutation_components
            and "minecraft:map_color" not in permutation_components
        ):
            return True

    return False


def get_blocks_without_map_color(
    bp_dir: Path,
    filter_data: dict[str, set[str]],
) -> list[tuple[Path, dict[str, Any]]]:
    """Find all BP block files still missing one or more `minecraft:map_color` components.

    @param bp_dir Behavior pack root path.
    @param filter_data File and directory include/exclude rules.
    @return Matching block file paths and parsed JSON payloads.
    @throws FileNotFoundError If the blocks directory is missing.
    """
    blocks_dir = bp_dir / "blocks"
    if not blocks_dir.exists():
        raise FileNotFoundError(f"Could not find BP blocks directory: {blocks_dir}")

    result: list[tuple[Path, dict[str, Any]]] = []
    for file_path in get_json_files(blocks_dir):
        if not should_process_file(file_path, blocks_dir, filter_data):
            continue

        try:
            block_data = load_json(file_path)
        except Exception as error:  # noqa: BLE001
            log.error(f"Skipping unreadable JSON file {file_path}: {error}")
            continue

        if "minecraft:block" not in block_data:
            continue

        if not has_missing_map_color_targets(block_data):
            continue

        block_id = get_block_id(block_data)
        log.status(f"Found block with missing map color target: {block_id}")
        result.append((file_path, block_data))

    return result


def extract_first_texture_string(value: Any) -> str | None:
    """Resolve the first texture string from nested texture declarations.

    @param value Raw texture value from blocks.json or terrain_texture.json.
    @return Texture string when found.
    """
    if isinstance(value, str):
        return value

    if isinstance(value, list):
        for item in value:
            result = extract_first_texture_string(item)
            if result is not None:
                return result
        return None

    if isinstance(value, dict):
        for key in ["*", "all", "side", "up", "down", "north", "south", "east", "west", "default"]:
            if key in value:
                result = extract_first_texture_string(value[key])
                if result is not None:
                    return result

        for nested_value in value.values():
            result = extract_first_texture_string(nested_value)
            if result is not None:
                return result

    return None


def get_blocks_json(rp_dir: Path) -> dict[str, Any]:
    """Load `blocks.json` if present.

    @param rp_dir Resource pack root path.
    @return Parsed blocks.json object or an empty mapping.
    """
    blocks_json_path = rp_dir / "blocks.json"
    if not blocks_json_path.exists():
        return {}
    return load_json(blocks_json_path)


def get_terrain_texture(rp_dir: Path) -> dict[str, Any]:
    """Load `textures/terrain_texture.json`.

    @param rp_dir Resource pack root path.
    @return `texture_data` section from the terrain texture file.
    @throws FileNotFoundError If the terrain texture file is missing.
    """
    terrain_texture_path = rp_dir / "textures" / "terrain_texture.json"
    if not terrain_texture_path.exists():
        raise FileNotFoundError(f"Could not find terrain_texture.json at: {terrain_texture_path}")

    terrain_texture = load_json(terrain_texture_path)
    return terrain_texture.get("texture_data", {})


def get_texture_ids_from_components(components: dict[str, Any]) -> list[str]:
    """Resolve all unique texture identifiers from `minecraft:material_instances`.

    @param components Block or permutation component dictionary.
    @return Ordered texture identifier list.
    """
    material_instances = components.get("minecraft:material_instances")
    if not isinstance(material_instances, dict) or not material_instances:
        return []

    texture_ids: list[str] = []
    seen_texture_ids: set[str] = set()
    preferred_keys = ["*", "all", "side", "up", "down", "north", "south", "east", "west", "default"]

    def add_texture_id(material: Any) -> None:
        if not isinstance(material, dict):
            return

        texture_id = material.get("texture")
        if not isinstance(texture_id, str):
            return

        normalized_texture_id = texture_id.strip()
        if not normalized_texture_id or normalized_texture_id in seen_texture_ids:
            return

        seen_texture_ids.add(normalized_texture_id)
        texture_ids.append(normalized_texture_id)

    for key in preferred_keys:
        add_texture_id(material_instances.get(key))

    for material in material_instances.values():
        add_texture_id(material)

    return texture_ids


def get_texture_ids(
    block_data: dict[str, Any],
    components: dict[str, Any],
    blocks_json: dict[str, Any],
    *,
    allow_block_fallback: bool,
) -> list[str]:
    """Resolve the texture identifiers for a component set.

    @param block_data Parsed block JSON.
    @param components Block or permutation component dictionary.
    @param blocks_json Parsed RP blocks.json content.
    @param allow_block_fallback When true, fall back to `blocks.json` if no material instances exist.
    @return Ordered texture identifier list.
    @throws KeyError If no texture mapping can be resolved.
    """
    texture_ids = get_texture_ids_from_components(components)
    if texture_ids:
        return texture_ids

    if not allow_block_fallback:
        raise KeyError("No material_instances texture found in this permutation")

    block_id = get_block_id(block_data)
    mapping = blocks_json.get(block_id)
    if mapping is None and ":" in block_id:
        mapping = blocks_json.get(block_id.split(":", 1)[1])

    if isinstance(mapping, str):
        return [mapping]

    if isinstance(mapping, dict):
        texture_id = extract_first_texture_string(mapping.get("textures"))
        if texture_id is not None:
            return [texture_id]

    raise KeyError(f"Could not resolve a texture id for block: {block_id}")


def build_texture_file_path(rp_dir: Path, texture_path: str) -> Path:
    """Turn a terrain texture reference into a PNG file path.

    @param rp_dir Resource pack root path.
    @param texture_path Texture reference from RP metadata.
    @return Absolute texture file path.
    """
    normalized_path = texture_path.replace("\\", "/")
    if not normalized_path.endswith(".png"):
        normalized_path = f"{normalized_path}.png"
    return rp_dir / normalized_path


def get_texture_file_path(
    rp_dir: Path,
    texture_id: str,
    terrain_texture: dict[str, Any],
) -> Path:
    """Resolve a texture identifier into an existing PNG file path.

    @param rp_dir Resource pack root path.
    @param texture_id Texture identifier from materials or `blocks.json`.
    @param terrain_texture Parsed terrain texture mapping.
    @return Resolved texture PNG path.
    @throws FileNotFoundError If the texture file does not exist.
    @throws KeyError If the texture metadata cannot be resolved.
    """
    if texture_id in terrain_texture:
        terrain_entry = terrain_texture[texture_id]
        resolved_texture_path = extract_first_texture_string(terrain_entry.get("textures"))
        if resolved_texture_path is None:
            raise KeyError(f"Could not resolve texture path in terrain_texture.json for: {texture_id}")
    else:
        resolved_texture_path = texture_id

    file_path = build_texture_file_path(rp_dir, resolved_texture_path)
    if not file_path.exists():
        raise FileNotFoundError(f"Could not find texture file: {file_path}")

    return file_path


def get_target_color(texture: Image.Image) -> str:
    """Return the dominant non-transparent texture color as `#RRGGBB`.

    @param texture Opened Pillow image.
    @return Hex color string.
    @throws ValueError If the texture is fully transparent.
    """
    rgba_texture = texture.convert("RGBA")
    visible_pixels: list[tuple[int, int, int, int]] = []

    for y_index in range(rgba_texture.height):
        for x_index in range(rgba_texture.width):
            pixel = rgba_texture.getpixel((x_index, y_index))
            if pixel[3] > 0:
                visible_pixels.append(pixel)

    if not visible_pixels:
        raise ValueError("Texture is fully transparent")

    rgba_value = Counter(visible_pixels).most_common(1)[0][0]
    red, green, blue, _alpha = rgba_value
    return f"#{red:02X}{green:02X}{blue:02X}"


def resolve_map_color_from_components(
    rp_dir: Path,
    block_data: dict[str, Any],
    components: dict[str, Any],
    terrain_texture: dict[str, Any],
    blocks_json: dict[str, Any],
    *,
    allow_block_fallback: bool,
) -> str:
    """Resolve a viable map color from a block root or permutation component set.

    @param rp_dir Resource pack root path.
    @param block_data Parsed block JSON.
    @param components Block or permutation component dictionary.
    @param terrain_texture Parsed terrain texture mapping.
    @param blocks_json Parsed RP blocks.json content.
    @param allow_block_fallback When true, fall back to `blocks.json` if no material instances exist.
    @return Hex color value derived from the first viable texture.
    @throws ValueError If no viable texture color can be resolved.
    """
    texture_ids = get_texture_ids(
        block_data,
        components,
        blocks_json,
        allow_block_fallback=allow_block_fallback,
    )
    attempted_texture_ids = ", ".join(texture_ids)
    last_error: FileNotFoundError | KeyError | ValueError | None = None

    for texture_id in texture_ids:
        try:
            texture_path = get_texture_file_path(rp_dir, texture_id, terrain_texture)
            log.status(f"Opening texture {texture_path}")

            with Image.open(texture_path) as texture:
                return get_target_color(texture)
        except (FileNotFoundError, KeyError, ValueError) as error:
            last_error = error

    if last_error is not None:
        raise ValueError(f"No viable map color from textures [{attempted_texture_ids}]: {last_error}")

    raise ValueError("No viable texture id found for map color resolution")


def add_map_color_component(components: dict[str, Any], color_hex: str) -> None:
    """Insert `minecraft:map_color` into a component dictionary.

    @param components Block root or permutation components.
    @param color_hex Color value to write.
    """
    components["minecraft:map_color"] = color_hex


def apply_map_color(
    rp_dir: Path,
    file_path: Path,
    block_data: dict[str, Any],
    terrain_texture: dict[str, Any],
    blocks_json: dict[str, Any],
) -> None:
    """Resolve texture colors and apply them to a block root and its permutations.

    @param rp_dir Resource pack root path.
    @param file_path Path to the block JSON file.
    @param block_data Parsed block JSON.
    @param terrain_texture Parsed terrain texture mapping.
    @param blocks_json Parsed blocks.json mapping.
    @throws ValueError If no viable map color can be resolved for any target.
    """
    block_id = get_block_id(block_data)
    block_root = block_data.setdefault("minecraft:block", {})
    components = block_root.setdefault("components", {})
    update_count = 0

    if "minecraft:map_color" not in components:
        try:
            root_map_color = resolve_map_color_from_components(
                rp_dir,
                block_data,
                components,
                terrain_texture,
                blocks_json,
                allow_block_fallback=True,
            )
            add_map_color_component(components, root_map_color)
            update_count += 1
            log.ok(f"Added root map color {root_map_color} to {block_id}")
        except (FileNotFoundError, KeyError, ValueError) as error:
            log.warn(f"Root map color not added for {block_id}: {error}")

    for index, permutation in enumerate(block_root.get("permutations", [])):
        if not isinstance(permutation, dict):
            continue

        permutation_components = permutation.get("components")
        if not isinstance(permutation_components, dict):
            continue

        if "minecraft:map_color" in permutation_components:
            continue

        if "minecraft:material_instances" not in permutation_components:
            continue

        try:
            permutation_map_color = resolve_map_color_from_components(
                rp_dir,
                block_data,
                permutation_components,
                terrain_texture,
                blocks_json,
                allow_block_fallback=False,
            )
            add_map_color_component(permutation_components, permutation_map_color)
            update_count += 1
            log.ok(f"Added permutation map color {permutation_map_color} to {block_id} [index={index}]")
        except (FileNotFoundError, KeyError, ValueError) as error:
            log.warn(f"Permutation {index} map color not added for {block_id}: {error}")

    if update_count == 0:
        raise ValueError(f"No viable map color source found for {block_id}")

    save_json(file_path, block_data)
    log.ok(f"Updated {block_id}: targets={update_count}")


def main() -> int:
    """Run the filter.

    @return Exit code for the process.
    """
    bp_dir, rp_dir = get_regolith_directories()
    data_file_path = resolve_filter_data_path()
    log.set_debug(read_debug_log_setting(data_file_path))

    log.info(f"Behavior Pack: {bp_dir}")
    log.info(f"Resource Pack: {rp_dir}")
    log.info(f"Filter data file: {data_file_path}")

    try:
        filter_data = load_filter_data(data_file_path)
        log.set_debug(bool(filter_data["debugLog"]))
        terrain_texture = get_terrain_texture(rp_dir)
        blocks_json = get_blocks_json(rp_dir)
        blocks_without_map_color = get_blocks_without_map_color(bp_dir, filter_data)
    except (FileNotFoundError, ValueError) as error:
        log.error(str(error))
        return 1

    include_summary = len(filter_data["include"])
    exclude_summary = len(filter_data["exclude"])
    log.info(
        "Filter summary: "
        f"include={include_summary}, "
        f"exclude={exclude_summary}"
    )

    if not blocks_without_map_color:
        log.summary("Finished: updated=0, skipped=0")
        return 0

    skipped_count = 0
    for file_path, block_data in blocks_without_map_color:
        try:
            block_id = get_block_id(block_data)
            log.info(f"Working with: {block_id}")
            apply_map_color(rp_dir, file_path, block_data, terrain_texture, blocks_json)
        except (FileNotFoundError, KeyError, ValueError) as error:
            skipped_count += 1
            log.warn(f"Skipping {get_block_id(block_data)}: {error}")

    success_count = len(blocks_without_map_color) - skipped_count
    log.summary(f"Finished: updated={success_count}, skipped={skipped_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
