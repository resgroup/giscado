from os import getenv
import logging
from typing import Any
from arcgis.gis import GIS
from arcgis.features import FeatureLayer, Feature


def get_gis():

    portal_url = getenv("TOOLBOX_ARCGIS_PORTAL_URL")
    username = getenv("TOOLBOX_ARCGIS_USERNAME")
    password = getenv("TOOLBOX_ARCGIS_PASSWORD")

    if not portal_url or not username or not password:
        raise ValueError("ArcGIS portal URL, username, or password not set in environment variables.")

    gis = GIS(
        portal_url,
        username,
        password,
        verify_cert=True,
    )

    logging.info(f"Connected to ArcGIS portal: {portal_url} as user: {username}")

    return gis


def check_schema_change_success(result) -> bool:

    if not result:
        return False

    if result.get("success"):
        return True
    else:
        return False


def check_feature_add_success(result) -> bool:

    if not result or not result.get("addResults"):
        return False

    for layer_res in result["addResults"]:
        if not layer_res.get("success"):
            return False

    return True


def check_feature_delete_success(result) -> bool:

    for key in ("deleteResults", "errors"):
        results = (result or {}).get(key) or []
        failures = [r for r in results if not r.get("success")]
        if failures:
            return False

    return True


def check_feature_update_success(result) -> bool:

    if not result or not result.get("updateResults"):
        return False

    for layer_res in result["updateResults"]:
        if not layer_res.get("success"):
            return False

    return True


def get_feature_delete_count(result) -> int:

    return len((result or {}).get("deleteResults", []))


def add_feature(
    layer: FeatureLayer,
    feature: dict[str, Any] | Feature,
) -> bool:

    add_result = layer.edit_features(adds=[feature])

    if check_feature_add_success(add_result):
        return True
    else:
        return False


def update_feature(
    layer: FeatureLayer,
    feature: dict[str, Any] | Feature,
) -> bool:

    update_result = layer.edit_features(updates=[feature])

    if check_feature_update_success(update_result):
        return True
    else:
        return False
