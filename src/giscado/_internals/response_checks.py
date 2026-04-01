"""
Pure helpers for interpreting ArcGIS REST API response dicts.

None of these functions make network calls or depend on a session; they only
inspect the JSON payload already returned by the API.
"""

from __future__ import annotations

import logging


def format_esri_error(error: object) -> str:
    """Return a human-readable string from an ESRI error dict or any value."""
    if isinstance(error, dict):
        message = error.get("message")
        code = error.get("code")
        return f"Error code {code}: {message}" if code and message else str(error)
    return str(error)


def check_schema_change_success(result: dict | None) -> bool:
    """Return True when an addToDefinition / updateDefinition call succeeded."""
    if not result:
        return False
    return bool(result.get("success"))


def check_feature_add_success(result: dict | None) -> bool:
    """Return True when every record in an applyEdits (adds) result succeeded."""
    if not result or not result.get("addResults"):
        return False
    for layer_res in result["addResults"]:
        if not layer_res.get("success", False):
            logging.error(f"Feature add failed: {format_esri_error(layer_res.get('error', {}))}")
            return False
    return True


def check_feature_delete_success(result: dict | None) -> bool:
    """Return True when every record in a deleteFeatures result succeeded."""
    if not result:
        logging.error("No result returned from delete operation.")
        return False
    delete_results = result.get("deleteResults")
    if delete_results is None:
        logging.error("No deleteResults in result. Available keys: " + ", ".join(result.keys()))
        return False
    for layer_res in delete_results:
        if not layer_res.get("success", False):
            logging.error(f"Feature delete failed: {format_esri_error(layer_res.get('error', {}))}")
            return False
    return True


def check_feature_update_success(result: dict | None) -> bool:
    """Return True when every record in an applyEdits (updates) result succeeded."""
    if not result or not result.get("updateResults"):
        return False
    for layer_res in result["updateResults"]:
        if not layer_res.get("success", False):
            logging.error(f"Feature update failed: {format_esri_error(layer_res.get('error', {}))}")
            return False
    return True
