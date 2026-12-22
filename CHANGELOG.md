# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Hosted input layers: `InputLayerDefinition(hosted=True)` provisions an input layer inside the toolbox Feature Service during `set_up()`, with a `globalid` GlobalID field, a `workspace_id` field and optional extra fields. Hosted input layer URLs are recorded in the manifest like external ones.
- A warning when an existing queue table's `input_feature_ids` field is shorter than the current default.
- `ToolboxBase.upgrade(dry_run=True)` brings a deployed toolbox up to date with its definition using only non-destructive changes: it adds missing tables, layers, fields and manifest tools, updates changed manifest rows and service metadata, and reports anything else without changing it, including string fields shorter than their definition. Returns an `UpgradeReport`. Added fields are re-read straight after being applied, and reported as failed if they are not there. Fields are never lengthened: ArcGIS Enterprise 11.5 reports success for field length changes but does not make them.
- A warning when `set_up()` finds an existing output or hosted input layer that is missing fields from its definition. This only runs when `set_up()` completes a partly set-up service; use `upgrade()` for toolboxes that are already set up.

### Changed

- The queue table's `input_feature_ids` field is now 32,768 characters long (was 2,048), allowing roughly 780 input features per queue item. Applies to newly created queue tables only.
- Input feature lookups on hosted input layers are also filtered by the queue item's `workspace_id`.
- A queue item now fails if any of its input feature IDs are not found. Previously the tool ran on whichever features were found.
- Toolboxes now check their tools when created: every single- or multi-feature tool's `input_layer_key` must name a declared input layer, an external input layer must have a URL in `input_layer_urls`, and `input_layer_globalid_field_name` must be a valid field name. Previously a mistyped key was only caught part-way through `set_up()` or `upgrade()`, after some schema changes had been written.
- Queue items are validated before processing: `workspace_id` and every input feature ID must be a GUID (braces optional), and malformed `input_feature_ids` JSON fails the item instead of stopping queue processing.

## [0.1.0] - 2026-04-01

Initial public release.