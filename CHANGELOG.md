# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Hosted input layers: `InputLayerDefinition(hosted=True)` provisions an input layer inside the toolbox Feature Service during `set_up()`, with a `globalid` GlobalID field, a `workspace_id` field and optional extra fields. Hosted input layer URLs are recorded in the manifest like external ones.
- A warning when an existing queue table's `input_feature_ids` field is shorter than the current default.

### Changed

- The queue table's `input_feature_ids` field is now 32,768 characters long (was 2,048), allowing roughly 780 input features per queue item. Applies to newly created queue tables only.
- Input feature lookups on hosted input layers are also filtered by the queue item's `workspace_id`.
- A queue item now fails if any of its input feature IDs are not found. Previously the tool ran on whichever features were found.

## [0.1.0] - 2026-04-01

Initial public release.