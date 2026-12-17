from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime
import json
import logging
import math
import re
import time
from typing import Any

import requests

from .definitions import GeometryDefinition

from ._internals.to_geojson import esri_rings_to_geojson_geometry

from ._internals.from_geojson import (
    geojson_feature_to_esri_polygon,
    geojson_features_to_esri_multipart_polygon,
    geojson_feature_to_esri_point,
    geojson_feature_to_esri_polyline,
)

from ._internals.response_checks import (
    check_schema_change_success as _check_schema_change_success,
    check_feature_add_success as _check_feature_add_success,
    check_feature_delete_success as _check_feature_delete_success,
    check_feature_update_success as _check_feature_update_success,
)

# ---------------------------------------------------------------------------
# _EsriSession — authentication and raw HTTP
# ---------------------------------------------------------------------------


class _EsriSession:
    """
    Handles token-based authentication against an ArcGIS Portal and exposes
    thin get/post helpers that attach the token automatically.

    Tokens are refreshed automatically when they are within
    _TOKEN_REFRESH_MARGIN_MS milliseconds of expiry.
    """

    _TOKEN_REFRESH_MARGIN_MS = 60_000  # re-authenticate 1 minute before expiry

    def __init__(
        self,
        portal_url: str,
        username: str,
        password: str,
    ) -> None:
        self._portal_url = portal_url.rstrip("/")
        self._username = username
        self._password = password

        self._token: str | None = None
        self._token_expires_ms: int = 0

        self._http = requests.Session()
        # The Referer header must match the value used during token generation.
        # Federated ArcGIS Enterprise servers validate portal tokens by checking
        # this header against the referer the token was issued for.
        self._http.headers.update({"Referer": self._portal_url})

    # ------------------------------------------------------------------
    # Token management
    # ------------------------------------------------------------------

    def _token_is_valid(self) -> bool:
        if self._token is None:
            return False
        now_ms = int(time.time() * 1000)
        return now_ms < (self._token_expires_ms - self._TOKEN_REFRESH_MARGIN_MS)

    def _refresh_token(self) -> None:
        url = f"{self._portal_url}/sharing/rest/generateToken"
        resp = self._http.post(
            url,
            data={
                "username": self._username,
                "password": self._password,
                "client": "referer",
                "referer": self._portal_url,
                "expiration": 60,
                "f": "json",
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"ArcGIS token generation failed: {data['error']}")
        self._token = data["token"]
        self._token_expires_ms = int(data["expires"])
        logging.debug("ArcGIS token refreshed.")

    def _ensure_token(self) -> None:
        if not self._token_is_valid():
            self._refresh_token()

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    @property
    def username(self) -> str:
        return self._username

    @property
    def portal_url(self) -> str:
        return self._portal_url

    def get(self, url: str, params: dict | None = None) -> dict:
        self._ensure_token()
        all_params: dict = {"f": "json", "token": self._token}
        if params:
            all_params.update(params)
        resp = self._http.get(url, params=all_params, timeout=60)
        resp.raise_for_status()
        result = resp.json()
        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(f"ArcGIS REST error from GET {url}: {result['error']}")
        return result

    def post(self, url: str, data: dict | None = None) -> dict:
        self._ensure_token()
        all_data: dict = {"f": "json", "token": self._token}
        if data:
            all_data.update(data)
        resp = self._http.post(url, data=all_data, timeout=60)
        resp.raise_for_status()
        result = resp.json()
        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(f"ArcGIS REST error from POST {url}: {result['error']}")
        return result


# ---------------------------------------------------------------------------
# Internal data classes
# ---------------------------------------------------------------------------


@dataclass
class _PortalItem:
    """Lightweight representation of a portal content item."""

    item_id: str
    url: str
    title: str
    description: str | None
    owner: str
    tags: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# ToolboxFeatureService
# ---------------------------------------------------------------------------


class ToolboxFeatureService:

    def __init__(self, gis: "ToolboxGIS", item: _PortalItem) -> None:

        if not gis:
            raise ValueError("GIS object is required.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")

        if not item:
            raise ValueError("Feature service item is required.")

        self._gis = gis
        self._item = item

        self.id = item.item_id
        self.url = item.url
        self.name = item.title
        self.description = item.description
        self.tags = item.tags

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    def update_metadata(
        self,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> None:
        item_properties: dict = {}
        if description:
            item_properties["description"] = description
        if tags:
            item_properties["tags"] = ",".join(tags)
        if not item_properties:
            return
        url = (
            f"{self._gis._session.portal_url}/sharing/rest/content"
            f"/users/{self._item.owner}/items/{self._item.item_id}/update"
        )
        self._gis._session.post(url, data=item_properties)

    # ------------------------------------------------------------------
    # Schema changes
    # ------------------------------------------------------------------

    @property
    def _admin_url(self) -> str:
        """Return the admin variant of the feature service URL.

        ArcGIS Enterprise requires schema-change operations (addToDefinition,
        updateDefinition) to be sent to the admin endpoint, which inserts
        'admin/' after '/rest/' in the service URL.

        e.g. …/server/rest/services/Hosted/svc/FeatureServer
          -> …/server/rest/admin/services/Hosted/svc/FeatureServer
        """
        import re

        return re.sub(r"(/rest/)", r"/rest/admin/", self.url, count=1)

    def add_table(self, table_definition: dict) -> "ToolboxTable | None":

        if not table_definition:
            logging.error("Table definition is required.")
            return None
        if "name" not in table_definition:
            logging.error("Table definition must include a name.")
            return None
        if "id" in table_definition:
            logging.error("Table definition should not include an id.")
            return None
        if "geometry" in table_definition:
            logging.error("Table definition should not include geometry.")
            return None

        table_name = table_definition["name"]
        res = self._gis._session.post(
            f"{self._admin_url}/addToDefinition",
            data={
                "addToDefinition": json.dumps({"tables": [table_definition]}),
                "async": "false",
            },
        )
        if _check_schema_change_success(res):
            return self.get_table_by_name(table_name)
        logging.error("Failed to add table to feature service.")
        return None

    def add_layer(self, layer_definition: dict) -> "ToolboxLayer | None":

        if not layer_definition:
            logging.error("Layer definition is required.")
            return None
        if "name" not in layer_definition:
            logging.error("Layer definition must include a name.")
            return None
        if "id" in layer_definition:
            logging.error("Layer definition should not include an id.")
            return None
        if "geometryType" not in layer_definition:
            logging.error("Layer definition must include geometryType.")
            return None

        layer_name = layer_definition["name"]
        layer_def_with_id = layer_definition.copy()
        layer_def_with_id["id"] = self.next_layer_id()

        add_result = self._gis._session.post(
            f"{self._admin_url}/addToDefinition",
            data={
                "addToDefinition": json.dumps({"layers": [layer_def_with_id]}),
                "async": "false",
            },
        )
        if _check_schema_change_success(add_result):
            return self.get_layer_by_name(layer_name)
        logging.error("Failed to add layer to feature service.")
        return None

    def get_schema(self) -> dict[str, list[dict]]:
        """
        Return the service's layers and tables with their full definitions
        (id, name, geometryType, fields), as {"layers": [...], "tables": [...]}.
        """

        info = self._service_info()
        schema: dict[str, list[dict]] = {"layers": [], "tables": []}

        for kind in ("layers", "tables"):
            for entry in info.get(kind) or []:
                definition = self._gis._session.get(f"{self.url}/{entry['id']}")
                schema[kind].append(
                    {
                        "id": entry["id"],
                        "name": definition.get("name", entry.get("name")),
                        "geometryType": definition.get("geometryType"),
                        "fields": definition.get("fields") or [],
                        "editFieldsInfo": definition.get("editFieldsInfo") or {},
                    }
                )

        return schema

    def get_layer_fields(self, layer_id: int) -> list[dict]:
        """Return the field definitions of one layer or table in the service."""
        return self._gis._session.get(f"{self.url}/{layer_id}").get("fields") or []

    def add_fields(self, layer_id: int, fields: list[dict]) -> bool:
        """Add fields to an existing layer or table."""

        res = self._gis._session.post(
            f"{self._admin_url}/{layer_id}/addToDefinition",
            data={
                "addToDefinition": json.dumps({"fields": fields}),
                "async": "false",
            },
        )
        return _check_schema_change_success(res)

    def update_fields(self, layer_id: int, fields: list[dict]) -> bool:
        """Update the definitions of existing fields on a layer or table."""

        res = self._gis._session.post(
            f"{self._admin_url}/{layer_id}/updateDefinition",
            data={
                "updateDefinition": json.dumps({"fields": fields}),
                "async": "false",
            },
        )
        return _check_schema_change_success(res)

    def update_definition(self, definition: dict) -> bool:
        res = self._gis._session.post(
            f"{self._admin_url}/updateDefinition",
            data={
                "updateDefinition": json.dumps(definition),
                "async": "false",
            },
        )
        return _check_schema_change_success(res)

    # ------------------------------------------------------------------
    # Sharing
    # ------------------------------------------------------------------

    def share(self, groups: list[str]) -> bool:
        if not groups:
            return True
        group_ids: list[str] = []
        for gname in groups:
            group_id = self._gis.find_group(gname)
            if group_id is None:
                logging.error(f"Failed to find group: {gname}")
            else:
                group_ids.append(group_id)

        url = (
            f"{self._gis._session.portal_url}/sharing/rest/content"
            f"/users/{self._item.owner}/items/{self._item.item_id}/share"
        )
        self._gis._session.post(
            url,
            data={
                "everyone": "false",
                "org": "false",
                "groups": ",".join(group_ids),
            },
        )
        return len(group_ids) == len(groups)

    # ------------------------------------------------------------------
    # Layer / table access
    # ------------------------------------------------------------------

    def _service_info(self) -> dict:
        return self._gis._session.get(self.url)

    def get_layer_by_name(self, layer_name: str) -> "ToolboxLayer | None":
        info = self._service_info()
        for lyr in info.get("layers") or []:
            if lyr.get("name") == layer_name:
                layer_url = f"{self.url}/{lyr['id']}"
                return self._gis.get_layer(layer_url, read_only=False)
        return None

    def get_table_by_name(self, table_name: str) -> "ToolboxTable | None":
        info = self._service_info()
        for tbl in info.get("tables") or []:
            if tbl.get("name") == table_name:
                table_url = f"{self.url}/{tbl['id']}"
                return self._gis.get_table(table_url, read_only=False)
        return None

    def next_layer_id(self) -> int:
        info = self._service_info()
        ids: list[int] = []
        for entry in (info.get("layers") or []) + (info.get("tables") or []):
            try:
                ids.append(int(entry["id"]))
            except (KeyError, TypeError, ValueError):
                pass
        return (max(ids) + 1) if ids else 0


# ---------------------------------------------------------------------------
# ToolboxRow
# ---------------------------------------------------------------------------


class ToolboxRow:

    def __init__(self, data: dict[str, Any]) -> None:
        if data is None:
            raise Exception("Row data cannot be None.")
        self._data = data

    def __getitem__(self, key):
        return self._data[key]

    def __setitem__(self, key, value):
        if not ToolboxGIS.verify_attribute_value(value):
            raise ValueError(f"Attribute value {value} is invalid.")
        self._data[key] = value

    def to_dict(self) -> dict[str, Any]:
        return self._data


# ---------------------------------------------------------------------------
# ToolboxFeatureCentroid / ToolboxBoundingBox / ToolboxFeature
# ---------------------------------------------------------------------------


class ToolboxFeatureCentroid:
    def __init__(self, x: float, y: float) -> None:
        if not isinstance(x, (int, float)):
            raise ValueError("Centroid x coordinate must be a number.")
        if not isinstance(y, (int, float)):
            raise ValueError("Centroid y coordinate must be a number.")
        self.x = float(x)
        self.y = float(y)


class ToolboxBoundingBox:
    def __init__(self, xmin: float, ymin: float, xmax: float, ymax: float, epsg: int) -> None:
        if not all(isinstance(v, (int, float)) for v in (xmin, ymin, xmax, ymax)):
            raise ValueError("Bounding box coordinates must be numbers.")
        if xmax < xmin or ymax < ymin:
            raise ValueError(
                "Invalid bounding box coordinates: xmax must be >= xmin and ymax must be >= ymin."
            )
        if not isinstance(epsg, int):
            raise ValueError(
                "Invalid epsg, must be an integer."
            )
        self.xmin = float(xmin)
        self.ymin = float(ymin)
        self.xmax = float(xmax)
        self.ymax = float(ymax)
        self.epsg = epsg


class ToolboxFeature:

    def __init__(self, data: dict[str, Any], read_only: bool) -> None:

        geometry = data.get("geometry", None)
        attributes = data.get("attributes", None)

        if geometry is None:
            raise Exception("Geometry cannot be None.")
        if "spatialReference" not in geometry:
            raise Exception("Geometry does not have a spatial reference.")
        if "wkid" not in geometry["spatialReference"]:
            raise Exception("Geometry spatial reference does not have a wkid.")
        if attributes is None:
            raise Exception("Attributes cannot be None.")

        self.epsg = geometry["spatialReference"]["wkid"]
        self._read_only = read_only
        self._attributes = attributes
        self._geometry = geometry

        centroid_dict = attributes.get("centroid", None)
        self.centroid: ToolboxFeatureCentroid | None = None
        if centroid_dict is not None and isinstance(centroid_dict, dict) and "x" in centroid_dict and "y" in centroid_dict:
            self.centroid = ToolboxFeatureCentroid(
                x=centroid_dict["x"],
                y=centroid_dict["y"],
            )

        self.geometry_definition = GeometryDefinition.infer(geometry)

    def get_bounding_box(self) -> ToolboxBoundingBox | None:

        xs = []
        ys = []

        if self.geometry_definition == "point":

            x = self._geometry.get("x", None)
            y = self._geometry.get("y", None)

            if x is None or y is None:
                logging.error("Point geometry is missing x or y coordinate.")
                return None

            xs.append(x)
            ys.append(y)

        elif self.geometry_definition == "polygon":

            rings = self._geometry.get("rings", None)

            if rings is None:
                logging.error("Polygon geometry does not have 'rings' property.")
                return None

            for ring in rings:
                for point in ring:
                    if len(point) < 2:
                        logging.error("Invalid point in polygon geometry: " + str(point))
                        return None
                    xs.append(point[0])
                    ys.append(point[1])

        elif self.geometry_definition == "polyline":

            paths = self._geometry.get("paths", None)

            if paths is None:
                logging.error("Polyline geometry does not have 'paths' property.")
                return None

            for path in paths:
                for point in path:
                    if len(point) < 2:
                        logging.error("Invalid point in polyline geometry: " + str(point))
                        return None
                    xs.append(point[0])
                    ys.append(point[1])

        else:

            logging.error(f"Unsupported geometry type for bounding box calculation: {self.geometry_definition}")
            return None

        return self._calculate_bbox(xs, ys, self.epsg)

    @staticmethod
    def _calculate_bbox(xs: list[float], ys: list[float], epsg: int) -> ToolboxBoundingBox | None:

        if not xs or not ys:
            logging.error("No valid points to calculate bounding box.")
            return None

        min_x = min(xs)
        min_y = min(ys)
        max_x = max(xs)
        max_y = max(ys)

        if not all(isinstance(v, (int, float)) for v in (min_x, min_y, max_x, max_y)):
            logging.error("Calculated bounding box has non-numeric coordinates.")
            return None

        if not all(float(v) == v for v in (min_x, min_y, max_x, max_y)):
            logging.error("Calculated bounding box has non-finite coordinates.")
            return None

        return ToolboxBoundingBox(xmin=min_x, ymin=min_y, xmax=max_x, ymax=max_y, epsg=epsg)

    @staticmethod
    def get_bounding_box_for_features(features: list["ToolboxFeature"]) -> ToolboxBoundingBox | None:

        if not features:
            logging.error("Feature list is empty. Cannot calculate bounding box.")
            return None

        epsgs = set(f.epsg for f in features)

        if len(epsgs) > 1:
            logging.error("Features have mixed spatial references. Cannot calculate bounding box.")
            return None

        epsg = list(epsgs)[0]

        xs: list[float] = []
        ys: list[float] = []

        for f in features:

            feature_bbox = f.get_bounding_box()

            if not feature_bbox:
                logging.error("Feature geometry is missing. Cannot calculate bounding box.")
                return None

            xs.append(feature_bbox.xmin)
            ys.append(feature_bbox.ymin)

            xs.append(feature_bbox.xmax)
            ys.append(feature_bbox.ymax)

        return ToolboxFeature._calculate_bbox(xs, ys, epsg)

    @property
    def read_only(self) -> bool:
        return self._read_only

    def to_geojson(self) -> dict[str, Any] | None:
        if not self._geometry:
            logging.error("Feature geometry is not defined.")
            return None
        if not self._attributes:
            logging.error("Feature attributes are not defined.")
            return None
        if self.geometry_definition != "polygon":
            logging.error(f"Unsupported geometry type for GeoJSON conversion: {self.geometry_definition}")
            return None
        esri_geometry = self._geometry
        rings = esri_geometry.get("rings", None)
        if rings is None:
            logging.error("Polygon geometry does not have 'rings' property.")
            return None
        geojson_geometry = esri_rings_to_geojson_geometry(esri_geometry)
        return {
            "type": "Feature",
            "geometry": geojson_geometry,
            "properties": self._attributes,
        }

    def clone_with_attributes(self) -> "ToolboxFeature":
        return ToolboxFeature(
            data={
                "geometry": deepcopy(self._geometry),
                "attributes": deepcopy(self._attributes),
            },
            read_only=False,
        )

    def clone_without_attributes(self) -> "ToolboxFeature":
        return ToolboxFeature(
            data={
                "geometry": deepcopy(self._geometry),
                "attributes": {},
            },
            read_only=False,
        )

    @classmethod
    def from_component_dicts(
        cls,
        geometry: dict[str, Any],
        attributes: dict[str, Any] = {},
    ) -> "ToolboxFeature":
        return cls(
            data={"geometry": geometry, "attributes": attributes},
            read_only=False,
        )

    @classmethod
    def from_geojson(cls, epsg: int, geojson_feature: dict[str, Any]) -> "ToolboxFeature | None":
        if not geojson_feature:
            raise ValueError("GeoJSON feature dict is required.")
        geometry = geojson_feature.get("geometry", None)
        properties = geojson_feature.get("properties", {})
        if geometry is None:
            logging.error("GeoJSON feature must have a geometry.")
            return None
        geom_type = geometry.get("type", None)
        if geom_type not in ("Point", "MultiPoint", "Polygon", "MultiPolygon", "LineString", "MultiLineString"):
            logging.error(
                f"Unsupported geometry type: {geom_type}. "
                f"Only Point, MultiPoint, Polygon, MultiPolygon, LineString, "
                f"and MultiLineString are supported."
            )
            return None
        logging.info(f"Converting GeoJSON {geom_type} to ESRI geometry.")
        if geom_type in ("Point", "MultiPoint"):
            esri_geometry = geojson_feature_to_esri_point(feature=geojson_feature, wkid=epsg)
        elif geom_type in ("Polygon", "MultiPolygon"):
            esri_geometry = geojson_feature_to_esri_polygon(feature=geojson_feature, wkid=epsg, outer_rings_cw=True)
        elif geom_type in ("LineString", "MultiLineString"):
            esri_geometry = geojson_feature_to_esri_polyline(feature=geojson_feature, wkid=epsg)
        else:
            raise ValueError(f"Unsupported geometry type: {geom_type}.")
        return cls(
            data={"geometry": esri_geometry, "attributes": properties},
            read_only=False,
        )

    @classmethod
    def from_geojson_list(cls, epsg: int, geojson_features: list[dict[str, Any]]) -> "ToolboxFeature":
        if not geojson_features:
            raise ValueError("GeoJSON feature list is required.")
        esri_geometry = geojson_features_to_esri_multipart_polygon(features=geojson_features, wkid=epsg, outer_rings_cw=True)
        return cls(
            data={"geometry": esri_geometry, "attributes": {}},
            read_only=False,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any], read_only: bool = False) -> "ToolboxFeature":
        return cls(data=data, read_only=read_only)

    def to_dict(self) -> dict[str, Any]:
        return {"geometry": self._geometry, "attributes": self._attributes}

    def contains(self, key: str) -> bool:
        return key in self._attributes

    def __getitem__(self, key):
        return self._attributes[key]

    def __setitem__(self, key, value):
        if self.read_only:
            raise ValueError("Cannot set attribute on read-only feature.")
        if not ToolboxGIS.verify_attribute_value(value):
            raise ValueError(f"Attribute value {value} is invalid.")
        self._attributes[key] = value


# ---------------------------------------------------------------------------
# ToolboxTable
# ---------------------------------------------------------------------------


class ToolboxTable:

    def __init__(
        self,
        gis: "ToolboxGIS",
        url: str,
        read_only: bool = True,
    ) -> None:

        if not gis:
            raise ValueError("GIS object is required.")
        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")
        if not url:
            raise ValueError("Table URL is required.")

        self.read_only = read_only
        self.url = url
        self._gis = gis

    def get_field_length(self, field_name: str) -> int | None:
        """Return the declared length of a field, or None if unavailable."""

        try:
            info = self._gis._session.get(self.url)
        except Exception as e:
            logging.warning(f"Failed to read table definition from {self.url}: {e}")
            return None

        for field in info.get("fields") or []:
            if str(field.get("name", "")).lower() == field_name.lower():
                length = field.get("length")
                return int(length) if length is not None else None

        return None

    def add_row(self, **kwargs: Any) -> bool:

        if not kwargs:
            logging.error("kwargs is required.")
            return False

        for key, value in kwargs.items():
            if key.lower() in ("geometry", "objectid", "objectid"):
                logging.error(f"Attribute {key} is not allowed in table attributes.")
                return False
            if not ToolboxGIS.verify_attribute_name(key):
                logging.error(f"Attribute name {key} is invalid.")
                return False
            if not ToolboxGIS.verify_attribute_value(value):
                logging.error(f"Attribute {key} has invalid value: {value}.")
                return False

        add_result = self._gis._session.post(
            f"{self.url}/applyEdits",
            data={"adds": json.dumps([{"attributes": kwargs}])},
        )
        if _check_feature_add_success(add_result):
            return True
        logging.error("Failed to add row to table.")
        return False

    def query(
        self,
        where: str,
        out_fields: list[str] = ["*"],
    ) -> list[ToolboxRow] | None:

        out_fields_str = ",".join(out_fields) if isinstance(out_fields, list) else out_fields
        result = self._gis._session.post(
            f"{self.url}/query",
            data={
                "where": where,
                "outFields": out_fields_str,
                "returnGeometry": "false",
            },
        )
        if result is None:
            logging.error("Failed to query table.")
            return None
        features = result.get("features", [])
        return [ToolboxRow(f["attributes"]) for f in features]

    def update_row(self, toolbox_row: ToolboxRow) -> bool:

        if toolbox_row is None:
            logging.error("ToolboxRow is required.")
            return False

        update_result = self._gis._session.post(
            f"{self.url}/applyEdits",
            data={"updates": json.dumps([{"attributes": toolbox_row.to_dict()}])},
        )
        if _check_feature_update_success(update_result):
            return True
        logging.error("Failed to update row in table.")
        return False


# ---------------------------------------------------------------------------
# ToolboxLayer
# ---------------------------------------------------------------------------


class ToolboxLayer:

    _MAX_ADD_FEATURE_BATCH_SIZE = 1500

    def __init__(
        self,
        gis: "ToolboxGIS",
        url: str,
        geometry_type_esri: str,
        spatial_reference: dict,
        read_only: bool = True,
    ) -> None:

        if not gis:
            raise ValueError("GIS object is required.")
        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")
        if not url:
            raise ValueError("Feature layer URL is required.")

        self._gis = gis
        self.url = url
        self._read_only = read_only

        self.geometry_definition = GeometryDefinition.from_esri_type(geometry_type_esri)

        wkid = spatial_reference.get("wkid") if spatial_reference else None
        if wkid is not None:
            self.epsg_valid = True
            self.epsg: int | None = int(wkid)
        else:
            self.epsg_valid = False
            self.epsg = None

    @property
    def read_only(self) -> bool:
        return self._read_only

    def get_field_names(self) -> list[str] | None:
        """Return the names of the layer's fields, or None if unavailable."""

        try:
            info = self._gis._session.get(self.url)
        except Exception as e:
            logging.warning(f"Failed to read layer definition from {self.url}: {e}")
            return None

        return [str(field.get("name", "")) for field in info.get("fields") or []]

    def delete_features(self, where: str) -> bool:

        if self.read_only:
            logging.error("Cannot delete features from a read-only layer.")
            return False
        if not where:
            logging.error("Where clause is required to delete features.")
            return False
        if where.lower() in ("1=1", "objectid > 0", "objectid >= 0"):
            logging.error("Refusing to delete all features in the layer. " "Please provide a more restrictive where clause.")
            return False

        logging.info(f"Deleting features from layer {self.url} with where clause: {where}")
        delete_result = self._gis._session.post(
            f"{self.url}/deleteFeatures",
            data={"where": where},
        )
        if _check_feature_delete_success(delete_result):
            return True
        logging.error("Failed to delete features from layer.")
        return False

    def get_features(
        self,
        required_epsg: int,
        where: str,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> list[ToolboxFeature] | None:

        if required_epsg is not None and not isinstance(required_epsg, int):
            logging.error("Required EPSG code must be an integer.")
            return None
        if not self.epsg_valid or self.epsg is None:
            logging.error("Feature layer does not have a valid EPSG code.")
            return None

        out_fields_str = ",".join(out_fields) if isinstance(out_fields, list) else out_fields

        query_data: dict = {
            "where": where,
            "outFields": out_fields_str,
            "returnGeometry": str(return_geometry).lower(),
            "returnCentroid": str(return_centroid).lower(),
            "outSR": str(required_epsg),
        }

        if self.epsg != required_epsg:
            datum_transformation_required = self._gis.is_datum_transformation_required(
                source_epsg=self.epsg,
                target_epsg=required_epsg,
            )

            if datum_transformation_required is None:
                logging.error("Cannot determine if a datum transformation is required.")
                return None

            if datum_transformation_required:
                datum_transformation_epsg = self._gis.get_datum_transformation_epsg(
                    source_epsg=self.epsg,
                    target_epsg=required_epsg,
                )

                if datum_transformation_epsg is None:
                    logging.error("Cannot determine required datum transformation.")
                    return None

                query_data["datumTransformation"] = str(datum_transformation_epsg)

        result = self._gis._session.post(f"{self.url}/query", data=query_data)

        if result is None:
            logging.error("Failed to query layer.")
            return None

        features = result.get("features", [])

        if not features:
            return []

        response_sr = result.get("spatialReference")

        if response_sr is None:
            logging.error("Query response did not include a top-level spatialReference.")
            return None

        toolbox_features: list[ToolboxFeature] = []

        for f in features:

            if "attributes" not in f or f["attributes"] is None:
                logging.error("Feature is missing attributes in query result.")
                return None

            attributes = f["attributes"]

            if return_centroid:

                if "centroid" not in f or f["centroid"] is None:
                    logging.error("Feature is missing centroid in query result.")
                    return None

                centroid = dict(f["centroid"])

                centroid["spatialReference"] = response_sr

                attributes["centroid"] = centroid

            if return_geometry:

                if "geometry" not in f or f["geometry"] is None:
                    logging.error("Feature is missing geometry in query result.")
                    return None

                geometry = dict(f["geometry"])

                geometry["spatialReference"] = response_sr

            toolbox_feature = ToolboxFeature(
                data={
                    "geometry": geometry,
                    "attributes": attributes,
                },
                read_only=read_only,
            )

            toolbox_features.append(toolbox_feature)

        return toolbox_features

    def get_features_within_bounding_box(
        self,
        required_epsg: int,
        bounding_box: ToolboxBoundingBox,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> list[ToolboxFeature] | None:

        if self.epsg is None:
            logging.error("EPSG code is required for the workspace layer.")
            return None

        if required_epsg is None:
            logging.error("Required epsg cannot be None.")
            return None

        if bounding_box.epsg is None:
            logging.error("EPSG code is required for the bounding box.")
            return None

        datum_transformation_to_required_epsg: int | None = None
        if self.epsg != required_epsg:
            needs_datum_transformation_to_required_epsg = self._gis.is_datum_transformation_required(self.epsg, required_epsg)

            if needs_datum_transformation_to_required_epsg is None:
                logging.error("Cannot determine if a datum transformation is required.")
                return None

            if needs_datum_transformation_to_required_epsg:
                datum_transformation_to_required_epsg = self._gis.get_datum_transformation_epsg(
                    source_epsg=self.epsg,
                    target_epsg=required_epsg,
                )

                if datum_transformation_to_required_epsg is None:
                    logging.error("Cannot determine required datum transformation.")
                    return None

        if self.epsg != bounding_box.epsg:
            needs_bounding_box_datum_transformation = self._gis.is_datum_transformation_required(self.epsg, bounding_box.epsg)
            if needs_bounding_box_datum_transformation is None:
                logging.warning("Cannot determine if the conversion from layer coordinate system to bounding box coordinate system requires a datum transformation "
                                "(ESRI will use the default transformation in any case).")

            if needs_bounding_box_datum_transformation:
                # ESRI API does not support specifying a datum transformation for the conversion from the bb coordinate system to the layer coordinate
                # system and will use it's default transformation, i.e., it cannot use the one specified in the datum transformation look up table.
                if self._gis._geodesy.use_datum_transformation_lookup_table:
                    logging.warning(f"The conversion from layer coordinate system ({self.epsg}) to bounding box coordinate system ({bounding_box.epsg}) involves a "
                                    f"datum transformation, it will use the ESRI default transformation not the transformation from the datum transformation look up table.")

        extent = {
            "xmin": bounding_box.xmin,
            "ymin": bounding_box.ymin,
            "xmax": bounding_box.xmax,
            "ymax": bounding_box.ymax,
        }

        logging.info(f"Querying for features within geometry from layer {self.url} " f"bounding box: {extent}.")

        output_features = self._query_bbox(
            envelope=extent,
            in_sr=bounding_box.epsg,  # envelope coord system
            out_sr=required_epsg,   # coord system of returned geometry
            datum_transformation_to_out_sr=datum_transformation_to_required_epsg,
            out_fields=out_fields,
            return_geometry=return_geometry,
            return_centroid=return_centroid,
        )

        if output_features is None:
            logging.error("No features found in query result.")
            return None

        for f in output_features:
            if "geometry" in f and f["geometry"] is not None:
                f["geometry"]["spatialReference"] = {"wkid": required_epsg}

        return [ToolboxFeature(data=f, read_only=read_only) for f in output_features]

    def _query_bbox(
        self,
        envelope: dict,
        in_sr: int,
        out_sr: int,
        datum_transformation_to_out_sr: int | None,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = True,
    ) -> list[dict] | None:

        out_fields_str = ",".join(out_fields) if isinstance(out_fields, list) else out_fields

        params: dict = {
            "where": "1=1",
            "geometryType": "esriGeometryEnvelope",
            "geometry": json.dumps(envelope),
            "spatialRel": "esriSpatialRelIntersects",
            "inSR": str(in_sr),   # envelope coord system
            "outSR": str(out_sr),    # coord system of returned geometry
            "returnGeometry": str(return_geometry).lower(),
            "returnCentroid": str(return_centroid).lower(),
            "outFields": out_fields_str,
        }

        if datum_transformation_to_out_sr:
            params["datumTransformation"] = datum_transformation_to_out_sr

        data = self._gis._session.get(f"{self.url}/query", params=params)

        if type(data) is not dict:
            logging.error("Unexpected response type from query: " + str(type(data)))
            return None
        if "features" not in data:
            logging.error("No 'features' key in query response. Response keys: " + ", ".join(data.keys()))
            return None
        features = data["features"]
        if type(features) is not list:
            logging.error("Unexpected 'features' type in query response: " + str(type(features)))
            return None
        return features

    def get_single_feature(
        self,
        required_epsg: int,
        where: str,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> ToolboxFeature | None:

        logging.info(f"Querying for single feature from layer {self.url} with where clause: {where}")
        features = self.get_features(
            required_epsg=required_epsg,
            out_fields=out_fields,
            where=where,
            return_geometry=return_geometry,
            return_centroid=return_centroid,
            read_only=read_only,
        )
        if not features or len(features) == 0:
            logging.error("No features found.")
            return None
        if len(features) > 1:
            logging.error("Multiple features found.")
            return None
        return features[0]

    def add_feature(self, feature: ToolboxFeature) -> bool:
        return self.add_features([feature])

    def add_features(self, features: list[ToolboxFeature]) -> bool:

        if self.read_only:
            logging.error("Cannot add features to read-only layer.")
            return False
        if not features:
            logging.error("Features list cannot be empty.")
            return False

        features_dicts = [feature.to_dict() for feature in features]
        total_batches = math.ceil(len(features_dicts)/self._MAX_ADD_FEATURE_BATCH_SIZE)

        for i in range(0, len(features_dicts), self._MAX_ADD_FEATURE_BATCH_SIZE):
            logging.info(f"Adding feature batch {(i//self._MAX_ADD_FEATURE_BATCH_SIZE) + 1} of {total_batches}")
            add_result = self._gis._session.post(
                f"{self.url}/applyEdits",
                data={"adds": json.dumps(features_dicts[i : i + self._MAX_ADD_FEATURE_BATCH_SIZE])},
            )
            if not _check_feature_add_success(add_result):
                return False

        return True

    def update_feature(self, feature: ToolboxFeature) -> bool:

        if self.read_only:
            logging.error("Cannot update feature on read-only layer.")
            return False
        if feature is None:
            logging.error("Feature cannot be None.")
            return False

        update_result = self._gis._session.post(
            f"{self.url}/applyEdits",
            data={"updates": json.dumps([feature.to_dict()])},
        )
        if _check_feature_update_success(update_result):
            return True
        return False


# ---------------------------------------------------------------------------
# Geodesy — datum transformation lookup
# ---------------------------------------------------------------------------


class Geodesy:

    def __init__(
        self,
        session: _EsriSession,
        datum_transformation_lookup_table_url: str | None = None,
        crs_table_url: str | None = None,
        use_datum_transformation_lookup_table: bool = True,
    ) -> None:

        if use_datum_transformation_lookup_table:
            if not datum_transformation_lookup_table_url:
                raise ValueError("Datum transformation feature table URL is required " "when using datum transformation lookup.")

            if not crs_table_url:
                raise ValueError("CRS table URL is required " "when using datum transformation lookup.")

        self._session = session
        self.use_datum_transformation_lookup_table = use_datum_transformation_lookup_table
        self.datum_transformation_lookup_table_url = datum_transformation_lookup_table_url
        self.crs_table_url = crs_table_url
        self.datum_transformation_epsg_cache: dict[tuple[int, int], int] = {}

    def get_epsg_from_spatial_ref(self, spatial_ref: dict | None) -> tuple[bool, int | None]:
        if spatial_ref is None:
            return False, None
        wkid = spatial_ref.get("wkid") or spatial_ref.get("latestWkid")
        if wkid is None:
            return False, None
        return True, int(wkid)

    def get_layer_epsg(self, layer_url: str) -> tuple[bool, int | None]:
        try:
            info = self._session.get(layer_url)
        except Exception as e:
            logging.error(f"Failed to retrieve layer info from {layer_url}: {e}")
            return False, None
        spatial_ref = info.get("spatialReference")
        return self.get_epsg_from_spatial_ref(spatial_ref)

    def is_datum_transformation_required(self, source_epsg: int, target_epsg: int) -> bool | None:
        if not self.use_datum_transformation_lookup_table:
            logging.warning("Datum transformation lookup table is disabled. Proceeding with default transformation.")
            return False

        source_epsg_datum = self._query_crs_datum(source_epsg)
        target_epsg_datum = self._query_crs_datum(target_epsg)

        if not source_epsg_datum:
            logging.error("Cannot determine source datum")
            return None

        if not target_epsg_datum:
            logging.error("Cannot determine target datum")
            return None

        return source_epsg_datum != target_epsg_datum

    def get_datum_transformation_epsg(self, source_epsg: int, target_epsg: int) -> int | None:

        if not self.use_datum_transformation_lookup_table:
            logging.warning("Datum transformation lookup table is disabled. " "Proceeding with default transformation.")
            return None

        key = (source_epsg, target_epsg)
        if key in self.datum_transformation_epsg_cache:
            return self.datum_transformation_epsg_cache[key]

        datum_transformation_epsg = self._query_datum_transformation(
            source_epsg=source_epsg,
            target_epsg=target_epsg,
        )

        if datum_transformation_epsg is None:
            logging.warning(f"Failed to get datum transformation from EPSG:{source_epsg} " f"to EPSG:{target_epsg}.")
            logging.warning(f"Trying to retrieve transformation from EPSG:{target_epsg} " f"to EPSG:{source_epsg}.")
            datum_transformation_epsg = self._query_datum_transformation(
                source_epsg=target_epsg,
                target_epsg=source_epsg,
            )
            if datum_transformation_epsg is None:
                logging.error("Failed to get datum transformation for workspace geometry projection.")
                return None

        logging.info(f"Transformation EPSG code: {datum_transformation_epsg}")
        self.datum_transformation_epsg_cache[key] = datum_transformation_epsg
        return datum_transformation_epsg

    def _query_datum_transformation(self, source_epsg: int, target_epsg: int) -> int | None:

        where = f"from_epsg = {source_epsg} AND to_epsg = {target_epsg}"
        try:
            result = self._session.post(
                f"{self.datum_transformation_lookup_table_url}/query",
                data={
                    "where": where,
                    "outFields": "datum_transformation_epsg",
                    "returnGeometry": "false",
                },
            )
        except Exception as e:
            logging.error(f"Failed to query datum transformation feature table: {e}")
            return None

        datum_transformations = result.get("features", [])

        if not datum_transformations:
            logging.warning(f"No datum transformation found for source EPSG {source_epsg} " f"and target EPSG {target_epsg}")
            return None

        if len(datum_transformations) > 1:
            return None

        epsg_val = datum_transformations[0].get("attributes", {}).get("datum_transformation_epsg", None)

        if epsg_val is None:
            logging.error("Datum transformation feature does not have a valid " "datum_transformation_epsg attribute.")
            return None

        return epsg_val

    def _query_crs_datum(self, epsg: int) -> int | None:

        where = f"epsg = {epsg}"
        try:
            result = self._session.post(
                f"{self.crs_table_url}/query",
                data={
                    "where": where,
                    "outFields": "datum_epsg",
                    "returnGeometry": "false",
                },
            )
        except Exception as e:
            logging.error(f"Failed to query CRS feature table: {e}")
            return None

        crs_features = result.get("features", [])

        if not crs_features:
            logging.warning(f"No CRS found for the given EPSG {epsg} ")
            return None

        if len(crs_features) > 1:
            return None

        epsg_val = crs_features[0].get("attributes", {}).get("datum_epsg", None)

        if epsg_val is None:
            logging.error("CRS feature does not have a valid datum_epsg attribute.")
            return None

        return epsg_val


# ---------------------------------------------------------------------------
# ToolboxGIS — main entry point
# ---------------------------------------------------------------------------


class ToolboxGIS:

    def __init__(
        self,
        arcgis_portal_url: str,
        arcgis_username: str,
        arcgis_password: str,
        datum_transformation_lookup_table_url: str | None = None,
        crs_table_url: str | None = None,
        use_datum_transformation_lookup_table: bool = True,
    ) -> None:

        if not arcgis_portal_url or not arcgis_username or not arcgis_password:
            raise ValueError("ArcGIS portal URL, username, or password not set in environment variables.")

        self._session = _EsriSession(
            portal_url=arcgis_portal_url,
            username=arcgis_username,
            password=arcgis_password,
        )

        logging.info(f"Connected to ArcGIS portal: {arcgis_portal_url} as user: {arcgis_username}")

        self._geodesy = Geodesy(
            session=self._session,
            datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
            crs_table_url=crs_table_url,
            use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
        )

    # ------------------------------------------------------------------
    # Static validation helpers (unchanged — used by other modules)
    # ------------------------------------------------------------------

    @staticmethod
    def verify_attribute_value(value: Any, allow_none: bool = True) -> bool:
        if value is None:
            return allow_none
        if not isinstance(value, (str, int, float, datetime, date, bool)):
            logging.error(
                f"Attribute has invalid value type: {type(value)}. " f"Only primitive types are allowed for table attributes."
            )
            return False
        return True

    @staticmethod
    def verify_attribute_name(name: str) -> bool:
        if isinstance(name, str) and re.search(r"[^a-zA-Z0-9_]", name):
            logging.error(
                f"Attribute has invalid value: {name}. Only letters, numbers, "
                f"and underscores are allowed in table attribute names."
            )
            return False
        return True

    # ------------------------------------------------------------------
    # Layer / EPSG helpers
    # ------------------------------------------------------------------

    def get_layer_epsg(self, layer_url: str) -> tuple[bool, int | None]:
        return self._geodesy.get_layer_epsg(layer_url)

    def get_datum_transformation_epsg(self, source_epsg: int, target_epsg: int) -> int | None:
        return self._geodesy.get_datum_transformation_epsg(source_epsg, target_epsg)

    def is_datum_transformation_required(self, source_epsg: int, target_epsg: int) -> bool | None:
        return self._geodesy.is_datum_transformation_required(source_epsg, target_epsg)

    # ------------------------------------------------------------------
    # Layer / table access by URL
    # ------------------------------------------------------------------

    def get_table(self, url: str, read_only: bool = True) -> ToolboxTable:
        if not url:
            raise ValueError("Table URL is required.")
        return ToolboxTable(gis=self, url=url, read_only=read_only)

    def get_layer(self, url: str, read_only: bool = True) -> ToolboxLayer:
        if not url:
            raise ValueError("Layer URL is required.")
        try:
            info = self._session.get(url)
        except Exception as e:
            raise RuntimeError(f"Failed to retrieve layer info from {url}: {e}") from e

        geometry_type = info.get("geometryType")
        spatial_reference = info.get("spatialReference", {})

        if not geometry_type:
            raise RuntimeError(f"Layer at {url} did not return a geometryType.")

        return ToolboxLayer(
            gis=self,
            url=url,
            geometry_type_esri=geometry_type,
            spatial_reference=spatial_reference,
            read_only=read_only,
        )

    # ------------------------------------------------------------------
    # Feature service management
    # ------------------------------------------------------------------

    def create_feature_service(
        self,
        name: str,
        description: str,
        epsg_code: int,
        tags: list[str],
    ) -> ToolboxFeatureService | None:

        create_params = {
            "name": name,
            "serviceDescription": description,
            "hasStaticData": False,
            "maxRecordCount": 2000,
            "supportedQueryFormats": "JSON",
            "capabilities": "Query,Create,Update,Delete,Editing",
            "description": description,
            "spatialReference": {"wkid": epsg_code},
            "allowGeometryUpdates": True,
            "units": "esriDecimalDegrees",
            "tags": ",".join(tags),
        }

        url = f"{self._session.portal_url}/sharing/rest/content/users/{self._session.username}/createService"

        result = self._session.post(
            url,
            data={
                "createParameters": json.dumps(create_params),
                "outputType": "featureService",
            },
        )

        if not result.get("success"):
            logging.error("Failed to create feature service.")
            return None

        item_id = result.get("itemId")
        service_url = result.get("serviceurl") or result.get("encodedServiceURL")

        if not item_id or not service_url:
            logging.error("Create service response missing itemId or serviceurl.")
            return None

        item = _PortalItem(
            item_id=item_id,
            url=service_url,
            title=name,
            description=description,
            owner=self._session.username,
        )

        service = ToolboxFeatureService(gis=self, item=item)

        # enable editor tracking
        service.update_definition(
            {
                "editorTrackingInfo": {
                    "enableEditorTracking": True,
                    "enableOwnershipAccessControl": False,
                    "allowOthersToUpdate": True,
                    "allowOthersToDelete": True,
                }
            }
        )

        return service

    def find_feature_service(self, name: str) -> ToolboxFeatureService | None:

        url = f"{self._session.portal_url}/sharing/rest/search"
        result = self._session.get(
            url,
            params={
                "q": f'title:"{name}" AND type:"Feature Service"',
                "num": 10,
            },
        )

        for item in result.get("results") or []:
            is_match = item.get("title", "").lower().strip() == name.lower().strip()
            logging.info(
                f"Checking for feature service match: {item.get('title')} == {name} " f"-> {is_match}. {item.get('url')}"
            )
            if is_match:
                portal_item = _PortalItem(
                    item_id=item["id"],
                    url=item["url"],
                    title=item["title"],
                    description=item.get("description"),
                    owner=item.get("owner", self._session.username),
                    tags=list(item.get("tags") or []),
                )
                return ToolboxFeatureService(gis=self, item=portal_item)

        return None

    def find_group(self, name: str) -> str | None:

        url = f"{self._session.portal_url}/sharing/rest/community/groups"
        result = self._session.get(url, params={"q": name, "num": 10})
        matches = result.get("results") or []

        if not matches:
            raise ValueError(f"No group found for: {name}")

        if len(matches) > 1:
            exact = [g for g in matches if g.get("title") == name]
            group = exact[0] if exact else matches[0]
        else:
            group = matches[0]

        return group.get("id")
