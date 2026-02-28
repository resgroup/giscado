from copy import deepcopy
from datetime import date, datetime
import logging
import re
from typing import Any

from arcgis.gis import GIS, Item
from arcgis.features import FeatureLayer, FeatureLayerCollection, Table

from .definitions import GeometryDefinition

from ._internals.dissolve import dissolve_shared_edges
from ._internals.buffer import buffer
from ._internals.clip import clip_polygons
from ._internals.to_geojson import esri_rings_to_geojson_geometry
from ._internals.from_geojson import (
    geojson_feature_to_esri_polygon,
    geojson_features_to_esri_multipart_polygon,
)


def _check_schema_change_success(result) -> bool:

    if not result:
        return False

    if result.get("success"):
        return True
    else:
        return False


def _check_feature_add_success(result) -> bool:

    if not result or not result.get("addResults"):
        return False

    for layer_res in result["addResults"]:
        if not layer_res.get("success", False):
            logging.error(f"Feature add failed: {_format_error(layer_res.get('error', {}))}")
            return False

    return True


def _check_feature_delete_success(result) -> bool:

    if not result:
        logging.error("No result returned from delete operation.")
        return False

    deleteResults = result.get("deleteResults", None)

    if deleteResults is None:
        logging.error("No deleteResults in result. Available keys: " + ", ".join(result.keys()))
        return False

    for layer_res in result["deleteResults"]:
        if not layer_res.get("success", False):
            logging.error(f"Feature delete failed: {_format_error(layer_res.get('error', {}))}")
            return False

    return True


def _check_feature_update_success(result) -> bool:

    if not result or not result.get("updateResults"):
        return False

    for layer_res in result["updateResults"]:
        if not layer_res.get("success", False):
            logging.error(f"Feature update failed: {_format_error(layer_res.get('error', {}))}")
            return False

    return True


def _format_error(error) -> str:
    if isinstance(error, dict):

        message = error.get("message", None)
        code = error.get("code", None)

        return f"Error code {code}: {message}" if code and message else str(error)

    else:
        return str(error)


def _update_feature(
    layer: FeatureLayer,
    feature: dict[str, Any],
) -> bool:

    if type(feature) is not dict:
        logging.error("Feature must be a dict.")
        return False

    update_result = layer.edit_features(updates=[feature])

    if _check_feature_update_success(update_result):
        return True
    else:
        return False


class ToolboxFeatureService:
    def __init__(self, gis: "ToolboxGIS", item: Item):

        if not gis:
            raise ValueError("GIS object is required.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")

        if not item:
            raise ValueError("Feature service item is required.")

        self._gis = gis
        self._item = item

        self.id = item.id
        self.url = item.url
        self.name = item.title
        self.description = item.description

        self._flc = FeatureLayerCollection.fromitem(item)

    def update_metadata(
        self,
        description=None,
        tags=None,
    ) -> None:

        item_properties = {}

        if description:
            item_properties["description"] = description

        if tags:
            item_properties["tags"] = ",".join(tags)

        if item_properties:
            self._item.update(item_properties=item_properties)

    def add_table(self, table_definition: dict) -> "ToolboxTable | None":

        if not table_definition:
            logging.error("Table definition is required.")
            return None

        if "name" not in table_definition:
            logging.error("Table definition must include a name.")
            return None

        if "id" in table_definition:
            logging.error("Table definition should not include an id. It will be assigned automatically.")
            return None

        if "geometry" in table_definition:
            logging.error("Table definition should not include geometry. Tables do not have geometry.")
            return None

        table_name = table_definition["name"]

        table_definition_with_id = table_definition.copy()
        table_definition_with_id["id"] = self.next_layer_id()

        res = self._flc.manager.add_to_definition(
            {
                "tables": [
                    table_definition,
                ]
            }
        )

        if _check_schema_change_success(res):
            return self.get_table_by_name(table_name)
        else:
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
            logging.error("Layer definition should not include an id. It will be assigned automatically.")
            return None

        if "geometryType" not in layer_definition:
            logging.error("Layer definition must include geometryType.")
            return None

        layer_name = layer_definition["name"]

        layer_definition_with_id = layer_definition.copy()
        layer_definition_with_id["id"] = self.next_layer_id()

        modification = {
            "layers": [
                layer_definition_with_id,
            ]
        }

        # with open("last_layer_definition.json", "w") as f:
        #     import json
        #     json.dump(modification, f, indent=4)

        add_result = self._flc.manager.add_to_definition(modification)

        if _check_schema_change_success(add_result):
            return self.get_layer_by_name(layer_name)
        else:
            logging.error("Failed to add layer to feature service.")
            return None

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

        res = self._item.share(groups=group_ids)

        return bool(res) and len(group_ids) == len(groups)

    def get_layer_by_name(self, layer_name: str):
        for lyr in self._flc.layers or []:
            # properties can be dict-like or object-like
            prop_name = getattr(lyr.properties, "name", None)
            if prop_name is None and isinstance(lyr.properties, dict):
                prop_name = lyr.properties.get("name")
            if prop_name == layer_name:
                return ToolboxLayer(
                    feature_layer=lyr,
                    gis=self._gis,
                )
        return None

    def get_table_by_name(self, table_name: str, read_only: bool = True) -> "ToolboxTable | None":
        for tbl in self._flc.tables or []:
            # properties can be dict-like or object-like
            prop_name = getattr(tbl.properties, "name", None)
            if prop_name is None and isinstance(tbl.properties, dict):
                prop_name = tbl.properties.get("name")
            if prop_name == table_name:
                return ToolboxTable(
                    gis=self._gis,
                    table=tbl,
                )
        return None

    def next_layer_id(self) -> int:
        ids: list[int] = []
        for lyr in (self._flc.layers or []) + (self._flc.tables or []):
            try:
                ids.append(int(getattr(lyr.properties, "id")))
            except Exception:
                try:
                    if isinstance(lyr.properties, dict) and "id" in lyr.properties:
                        ids.append(int(lyr.properties["id"]))
                except Exception:
                    pass
        return (max(ids) + 1) if ids else 0


class ToolboxRow:

    def __init__(
        self,
        data: dict[str, Any],
    ) -> None:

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


class ToolboxFeatureCentroid:
    def __init__(
        self,
        x: float,
        y: float,
    ) -> None:

        if not isinstance(x, (int, float)):
            raise ValueError("Centroid x coordinate must be a number.")

        if not isinstance(y, (int, float)):
            raise ValueError("Centroid y coordinate must be a number.")

        self.x = float(x)
        self.y = float(y)


class ToolboxFeature:

    def __init__(
        self,
        data: dict[str, Any],
        read_only: bool,
    ) -> None:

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
            logging.error(f"Unsupported geometry type for GeoJSON conversion: " f"{self.geometry_definition}")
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

        data = {
            "geometry": geometry,
            "attributes": attributes,
        }

        return cls(
            data=data,
            read_only=False,
        )

    @classmethod
    def from_geojson(cls, epsg: int, geojson_feature: dict[str, Any]) -> "ToolboxFeature":

        if not geojson_feature:
            raise ValueError("GeoJSON feature dict is required.")

        geometry = geojson_feature.get("geometry", None)
        properties = geojson_feature.get("properties", None)

        if geometry is None:
            raise ValueError("GeoJSON feature must have a geometry.")

        if properties is None:
            raise ValueError("GeoJSON feature must have properties.")

        esri_geometry = geojson_feature_to_esri_polygon(
            feature=geojson_feature,
            wkid=epsg,
            outer_rings_cw=True,
        )

        data = {
            "geometry": esri_geometry,
            "attributes": properties,
        }

        return cls(
            data=data,
            read_only=False,
        )

    @classmethod
    def from_geojson_list(cls, epsg: int, geojson_features: list[dict[str, Any]]) -> "ToolboxFeature":

        if not geojson_features:
            raise ValueError("GeoJSON feature list is required.")

        esri_geometry = geojson_features_to_esri_multipart_polygon(
            features=geojson_features,
            wkid=epsg,
            outer_rings_cw=True,
        )

        data = {
            "geometry": esri_geometry,
            "attributes": {},
        }

        return cls(
            data=data,
            read_only=False,
        )

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        read_only: bool = False,
    ) -> "ToolboxFeature":

        return cls(
            data=data,
            read_only=read_only,
        )

    def to_dict(self) -> dict[str, Any]:

        return {
            "geometry": self._geometry,
            "attributes": self._attributes,
        }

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


class ToolboxTable:

    def __init__(
        self,
        gis: "ToolboxGIS",
        table: Table,
        read_only: bool = True,
    ) -> None:

        if not gis:
            raise ValueError("GIS object is required.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")

        if not table:
            raise ValueError("Table URL is required.")

        if not isinstance(table, Table):
            raise ValueError("Table must be an instance of arcgis.features.Table.")

        self.read_only = read_only
        self.url = table.url

        self._gis = gis
        self._table = table

    def add_row(
        self,
        **kwargs: Any,
    ) -> bool:

        if not kwargs:
            logging.error("kwargs is required.")
            return False

        for key, value in kwargs.items():

            if key.lower() in ("geometry", "objectid", "objectId"):
                logging.error(f"Attribute {key} is not allowed in table attributes.")
                return False

            if not ToolboxGIS.verify_attribute_name(key):
                logging.error(f"Attribute name {key} is invalid.")
                return False

            if not ToolboxGIS.verify_attribute_value(value):
                logging.error(f"Attribute {key} has invalid value: {value}.")
                return False

        add_result = self._table.edit_features(
            adds=[{"attributes": kwargs}],
        )

        if _check_feature_add_success(add_result):
            return True
        else:
            logging.error("Failed to add row to table.")
            return False

    def query(
        self,
        where: str,
        out_fields: list[str] = ["*"],
    ) -> list[ToolboxRow] | None:

        result = self._table.query(
            where=where,
            out_fields=out_fields,
            return_geometry=False,
        )

        if result is None:
            logging.error("Failed to query table.")
            return None

        return [ToolboxRow(feature.attributes) for feature in result.features]

    def update_row(
        self,
        toolbox_row: ToolboxRow,
    ) -> bool:

        if toolbox_row is None:
            logging.error("ToolboxRow is required.")
            return False

        update_result = self._table.edit_features(
            updates=[{"attributes": toolbox_row.to_dict()}],
        )

        if _check_feature_update_success(update_result):
            return True
        else:
            logging.error("Failed to update row in table.")
            return False


class ToolboxLayer:

    def __init__(
        self,
        gis: "ToolboxGIS",
        feature_layer: FeatureLayer,
        read_only: bool = True,
    ) -> None:

        if not gis:
            raise ValueError("GIS object is required.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS object must be an instance of ToolboxGIS.")

        if not feature_layer:
            raise ValueError("Feature layer is required.")

        self._gis = gis
        self._feature_layer = feature_layer
        self.url = feature_layer.url

        self.geometry_definition: GeometryDefinition = GeometryDefinition.from_esri_type(
            feature_layer.properties.geometryType,
        )

        self.epsg_valid, self.epsg = self._gis.get_layer_epsg(
            self._feature_layer,
        )

        self._read_only = read_only

    @property
    def read_only(self) -> bool:
        return self._read_only

    def delete_features(self, where: str) -> bool:

        if self.read_only:
            logging.error("Cannot delete features from a read-only layer.")
            return False

        if not where:
            logging.error("Where clause is required to delete features.")
            return False

        if where.lower() in ("1=1", "objectid > 0", "objectid >= 0"):
            logging.error("Refusing to delete all features in the layer. Please provide a more restrictive where clause.")
            return False

        logging.info(f"Deleting features from layer {self.url} with where clause: {where}")

        delete_result = self._feature_layer.delete_features(where=where)

        if _check_feature_delete_success(delete_result):
            return True
        else:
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
            logging.error("Workspace feature layer does not have a valid EPSG code.")
            return None

        if self.epsg == required_epsg:
            result = self._feature_layer.query(
                where=where,
                out_fields=out_fields,
                return_geometry=return_geometry,
                return_centroid=return_centroid,
            )
        else:

            datum_transformation_epsg = self._gis.get_datum_transformation_epsg(
                source_epsg=self.epsg,
                target_epsg=required_epsg,
            )

            result = self._feature_layer.query(
                where=where,
                out_fields=out_fields,
                in_sr=self.epsg,
                out_sr=str(required_epsg),  # ESRI type hint is wrong, it should accept int or str
                datum_transformation=datum_transformation_epsg,
                return_geometry=return_geometry,
                return_centroid=return_centroid,
            )

        if result is None:
            logging.error("Failed to query layer.")
            return None

        if not result.features:
            return []

        return [ToolboxFeature(data=feature.as_dict, read_only=read_only) for feature in result.features]

    def get_features_within(
        self,
        required_epsg: int,
        feature: ToolboxFeature,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> list[ToolboxFeature] | None:

        if not feature:
            logging.error("Input feature is required to query for nearby features.")
            return None

        if feature.geometry_definition.geometry_type != "polygon":
            logging.error(
                f"Input feature must be polygon geometry to query for nearby features. geometry='{feature.geometry_definition}'."
            )
            return None

        feature_dict = feature.to_dict()

        if "geometry" not in feature_dict or feature_dict["geometry"] is None:
            logging.error("Input feature must have valid geometry to query for nearby features.")
            return None

        geometry = feature_dict["geometry"]
        geometry_type = feature.geometry_definition.to_esri_type()

        if self.epsg is None or required_epsg is None or feature.epsg is None:
            logging.error("EPSG code is required for both input feature, workspace layer and required_epsg.")
            return None

        if self.epsg != required_epsg or feature.epsg != required_epsg:

            # review this this situation is need and/or can be supported.

            raise Exception(
                "Querying features within a distance with on-the-fly reprojection is not currently supported. "
                "Please ensure the workspace layer and query use the same EPSG code."
                f"Layer EPSG: {self.epsg}, Feature EPSG: {feature.epsg}, Required EPSG: {required_epsg}"
            )

        # print(geometry)
        # print(geometry_type)

        # result = self._feature_layer.query(
        #     geometry=geometry,
        #     geometry_type=geometry_type,
        #     spatial_rel="esriSpatialRelIntersects",
        #     return_geometry=return_geometry,
        #     return_centroid=return_centroid,
        #     out_fields=out_fields,
        # )

        extent = self._polygon_extent(geometry)

        logging.info(f"Querying for features within geometry from layer {self.url} bounding box: {extent}.")

        data = self._query_bbox(
            envelope=extent,
            layer_url=self.url,
            out_fields=out_fields,
            return_geometry=return_geometry,
            return_centroid=return_centroid,
            use_tile_mode=False,
            quantization_tolerance=None,  # adjust as needed for performance/accuracy
        )

        output_features = data.get("features")

        if output_features is None:
            logging.error("No features found in query result.")
            return None

        for f in output_features:
            if "geometry" in f and f["geometry"] is not None:
                f["geometry"]["spatialReference"] = {
                    "wkid": required_epsg,
                }

        return [ToolboxFeature(data=f, read_only=read_only) for f in output_features]

        # result = self._feature_layer.query(
        #     where="1=1",
        #     geometry=extent,
        #     geometry_type="esriGeometryEnvelope",
        #     spatial_rel="esriSpatialRelIntersects",
        #     out_fields="OBJECTID",
        # )

        if result is None:
            logging.error("Failed to query layer.")
            return None

        if not result.features:
            return []

        return [ToolboxFeature(data=feature.as_dict, read_only=read_only) for feature in result.features]

    def _query_bbox(
        self,
        envelope: dict,
        layer_url: str,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = True,
        use_tile_mode: bool = False,
        quantization_tolerance: float | None = None,
    ):
        """
        Fast bbox query against ArcGIS FeatureServer using GIS connection.

        Parameters
        ----------
        gis : arcgis.gis.GIS
            Authenticated GIS object (token handled automatically)

        envelope : dict
            {
                "xmin": ...,
                "ymin": ...,
                "xmax": ...,
                "ymax": ...,
                "spatialReference": {"wkid": 5071}
            }

        layer_url : str
            Feature layer query endpoint (must end with /query)

        out_fields : str
            Comma-separated fields

        return_geometry : bool
            Whether to return polygon geometry

        return_centroid : bool
            Whether to return centroid

        use_tile_mode : bool
            Enables web-map tile optimization

        quantization_tolerance : float | None
            If set, enables geometry simplification for speed
        """

        sr = envelope.get("spatialReference", {}).get("wkid", 5071)

        params = {
            "f": "json",
            "where": "1=1",
            "geometryType": "esriGeometryEnvelope",
            "geometry": envelope,
            "spatialRel": "esriSpatialRelIntersects",
            "inSR": sr,
            "outSR": sr,
            "returnGeometry": return_geometry,
            "returnCentroid": return_centroid,
            "outFields": out_fields,
        }

        # optional speed mode (web-map style)
        if use_tile_mode:
            params["resultType"] = "tile"
            params["returnExceededLimitFeatures"] = "false"

        # optional geometry simplification
        if quantization_tolerance is not None:
            params["quantizationParameters"] = {
                "extent": envelope,
                "mode": "view",
                "originPosition": "upperLeft",
                "tolerance": quantization_tolerance,
            }

        return self._gis._gis._con.get(
            layer_url + "/query",
            params=params,
        )

    def _polygon_extent(self, geom: dict) -> dict:
        # geom is your {"rings": ..., "spatialReference": ...}
        xs, ys = [], []
        for ring in geom["rings"]:
            for x, y in ring:
                xs.append(x)
                ys.append(y)
        sr = geom.get("spatialReference", {})
        return {
            "xmin": min(xs),
            "ymin": min(ys),
            "xmax": max(xs),
            "ymax": max(ys),
            "spatialReference": sr,
        }

    def get_single_feature(
        self,
        required_epsg: int,
        where: str,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> ToolboxFeature | None:

        logging.info(f"Querying for single feature from layer {self._feature_layer.url} with where clause: {where}")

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

    def add_feature(
        self,
        feature: ToolboxFeature,
    ) -> bool:

        return self.add_features([feature])

    def add_features(
        self,
        features: list[ToolboxFeature],
    ) -> bool:

        if self.read_only:
            logging.error("Cannot add features to read-only layer.")
            return False

        if not features:
            logging.error("Features list cannot be empty.")
            return False

        features_dicts = [feature.to_dict() for feature in features]

        add_result = self._feature_layer.edit_features(
            adds=features_dicts,
        )

        if _check_feature_add_success(add_result):
            return True
        else:
            return False

    def update_feature(
        self,
        feature: ToolboxFeature,
    ) -> bool:

        if self.read_only:
            logging.error("Cannot update feature on read-only layer.")
            return False

        if feature is None:
            logging.error("Feature cannot be None.")
            return False

        return _update_feature(
            layer=self._feature_layer,
            feature=feature.to_dict(),
        )


class Geodesy:

    def __init__(
        self,
        gis: GIS,
        datum_transformation_lookup_table_url: str | None = None,
        use_datum_transformation_lookup_table: bool = True,
    ):

        if use_datum_transformation_lookup_table and not datum_transformation_lookup_table_url:
            raise ValueError("Datum transformation feature table URL is required when using datum transformation lookup.")

        self.gis = gis

        self.use_datum_transformation_lookup_table = use_datum_transformation_lookup_table
        self.datum_transformation_lookup_table_url = datum_transformation_lookup_table_url

        self.datum_transformation_epsg_cache: dict[tuple[int, int], int] = {}

    def get_epsg(self, spatial_ref) -> tuple[bool, int | None]:

        if spatial_ref is None:
            return False, None

        epsg = getattr(spatial_ref, "factoryCode", None)
        authority = getattr(spatial_ref, "authority", None)

        if isinstance(epsg, int) and epsg > 0 and authority == "EPSG":
            return True, epsg

        if isinstance(epsg, int) and epsg > 0 and authority is None:
            return True, epsg

        wkid = getattr(spatial_ref, "wkid", None)

        if isinstance(wkid, int) and wkid > 0:
            return True, wkid

        return False, None

    def get_layer_epsg(self, layer: FeatureLayer) -> tuple[bool, int | None]:

        if layer is None:
            return False, None

        spatial_ref = layer.properties.spatialReference

        return self.get_epsg(spatial_ref)

    def get_datum_transformation_epsg(self, source_epsg: int, target_epsg: int) -> int | None:

        if not self.use_datum_transformation_lookup_table:
            logging.warning("Datum transformation lookup table is disabled. Proceeding with default transformation.")
            return None

        key = (source_epsg, target_epsg)

        if key in self.datum_transformation_epsg_cache:
            return self.datum_transformation_epsg_cache[key]

        datum_transformation_epsg = self._query_datum_transformation(
            source_epsg=source_epsg,
            target_epsg=target_epsg,
        )

        if datum_transformation_epsg is None:

            logging.warning(f"Failed to get datum transformation from EPSG:{source_epsg} to EPSG:{target_epsg}.")

            logging.warning(f"Trying to retrieve transformation from EPSG:{target_epsg} to EPSG:{source_epsg}.")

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

        datum_transformation_table = FeatureLayer(
            self.datum_transformation_lookup_table_url,
            self.gis,
        )

        where = f"from_epsg = {source_epsg} AND to_epsg = {target_epsg}"

        result = datum_transformation_table.query(
            where=where,
            out_fields="datum_transformation_epsg",
            return_geometry=False,
        )

        if result is None:
            logging.error("Failed to query datum transformation feature table.")
            return None

        datum_transformations = result.features

        if not datum_transformations:
            logging.warning(f"No datum transformation found for source EPSG {source_epsg} and target EPSG {target_epsg}")
            return None

        if len(datum_transformations) > 1:
            return None

        datum_transformation_epsg = datum_transformations[0].attributes.get("datum_transformation_epsg", None)

        if datum_transformation_epsg is None:
            logging.error("Datum transformation feature does not have a valid datum_transformation_epsg attribute.")
            return None

        return datum_transformation_epsg


class ToolboxGIS:

    def __init__(
        self,
        arcgis_portal_url: str,
        arcgis_username: str,
        arcgis_password: str,
        datum_transformation_lookup_table_url: str | None = None,
        use_datum_transformation_lookup_table: bool = True,
    ) -> None:

        if not arcgis_portal_url or not arcgis_username or not arcgis_password:
            raise ValueError("ArcGIS portal URL, username, or password not set in environment variables.")

        self._gis = GIS(
            arcgis_portal_url,
            arcgis_username,
            arcgis_password,
            verify_cert=True,
        )

        logging.info(f"Connected to ArcGIS portal: {arcgis_portal_url} as user: {arcgis_username}")

        self._geodesy = Geodesy(
            gis=self._gis,
            datum_transformation_lookup_table_url=datum_transformation_lookup_table_url,
            use_datum_transformation_lookup_table=use_datum_transformation_lookup_table,
        )

    def buffer(
        self,
        features: list[ToolboxFeature],
        distance: float,
        unit: str = "meters",
        keep_attributes: bool = True,
    ) -> list[ToolboxFeature] | None:

        epsgs = set(feature.epsg for feature in features)

        if len(epsgs) > 1:
            logging.error("All features must have the same EPSG code to perform buffer operation.")
            return None

        results = buffer(
            features=[feature.to_dict() for feature in features],
            gis=self._gis,
            epsg=epsgs.pop(),
            distance=distance,
            unit=unit,
            keep_attributes=keep_attributes,
        )

        return [ToolboxFeature(data=feature_dict, read_only=False) for feature_dict in results]

    def dissolve_shared_edges(
        self,
        features: list[ToolboxFeature],
        min_shared_edge_length: float = 0.0,
        keep_attributes: bool = True,
    ) -> list[ToolboxFeature] | None:

        epsgs = set(feature.epsg for feature in features)

        if len(epsgs) > 1:
            logging.error("All features must have the same EPSG code to perform dissolve shared edges operation.")
            return None

        logging.info(
            f"Dissolving shared edges for {len(features)} features "
            f"with min_shared_edge_length={min_shared_edge_length} and keep_attributes={keep_attributes}."
        )

        results = dissolve_shared_edges(
            features=[feature.to_dict() for feature in features],
            gis=self._gis,
            epsg=epsgs.pop(),
            min_shared_edge_length=min_shared_edge_length,
            keep_attributes=keep_attributes,
        )

        logging.info(f"Dissolve shared edges resulted in {len(results)} features.")

        return [ToolboxFeature(data=feature_dict, read_only=False) for feature_dict in results]

    def clip_polygons(
        self,
        features_to_clip: list[ToolboxFeature],
        clip_mask: list[ToolboxFeature],
        keep_attributes: bool = True,
    ) -> list[ToolboxFeature] | None:

        epsgs = set(feature.epsg for feature in features_to_clip + clip_mask)

        if len(epsgs) > 1:
            logging.error("All features must have the same EPSG code to perform clip operation.")
            return None

        results = clip_polygons(
            features_to_clip=[feature.to_dict() for feature in features_to_clip],
            clip_mask=[feature.to_dict() for feature in clip_mask],
            gis=self._gis,
            epsg=epsgs.pop(),
            keep_attributes=keep_attributes,
        )

        return [ToolboxFeature(data=feature_dict, read_only=False) for feature_dict in results]

    @staticmethod
    def verify_attribute_value(
        value: Any,
        allow_none: bool = True,
    ) -> bool:

        if value is None:
            return allow_none

        if not isinstance(value, (str, int, float, datetime, date, bool)):

            logging.error(
                f"Attribute has invalid value type: {type(value)}. "
                f"Only complex types like dict or list are allowed for table attributes."
            )
            return False

        return True

    @staticmethod
    def verify_attribute_name(
        name: str,
    ) -> bool:

        if isinstance(name, str) and re.search(r"[^a-zA-Z0-9_]", name):
            logging.error(
                f"Attribute has invalid value: {name}. Only letters, numbers, "
                f"and underscores are allowed in table attribute names."
            )
            return False
        return True

    def get_layer_epsg(self, layer: FeatureLayer) -> tuple[bool, int | None]:

        return self._geodesy.get_layer_epsg(layer)

    def get_datum_transformation_epsg(self, source_epsg: int, target_epsg: int) -> int | None:
        return self._geodesy.get_datum_transformation_epsg(source_epsg, target_epsg)

    def get_table(self, url: str, read_only=True) -> "ToolboxTable":

        if not url:
            raise ValueError("Table URL is required.")

        table = Table(url, self._gis)

        return ToolboxTable(
            gis=self,
            table=table,
            read_only=read_only,
        )

    def get_layer(self, url: str, read_only=True) -> "ToolboxLayer":

        if not url:
            raise ValueError("Layer URL is required.")

        feature_layer = FeatureLayer(url, self._gis)

        return ToolboxLayer(
            gis=self,
            feature_layer=feature_layer,
            read_only=read_only,
        )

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

        item = self._gis.content.create_service(
            name=name,
            create_params=create_params,
            service_type="featureService",
            folder="",
        )

        if item is None:
            logging.error("Failed to create feature service.")
            return None

        flc = FeatureLayerCollection.fromitem(item)

        flc.manager.update_definition(
            {
                "editorTrackingInfo": {
                    "enableEditorTracking": True,
                    "enableOwnershipAccessControl": False,
                    "allowOthersToUpdate": True,
                    "allowOthersToDelete": True,
                }
            }
        )

        return ToolboxFeatureService(
            gis=self,
            item=item,
        )

    def find_feature_service(self, name: str) -> ToolboxFeatureService | None:

        results = self._gis.content.search(
            query=f'title:"{name}"',
            item_type="Feature Layer",
        )

        for item in results or []:
            is_match = item.title.lower().strip() == name.lower().strip()
            logging.info(f"Checking for feature service match: {item.title} == {name} -> {is_match}. {item.url}")
            if is_match:
                return ToolboxFeatureService(
                    gis=self,
                    item=item,
                )

        return None

    def find_group(self, name: str) -> str | None:

        matches = self._gis.groups.search(query=name)

        if not matches:
            raise ValueError(f"No group found for: {name}")

        if len(matches) > 1:
            exact = [g for g in matches if g.title == name]
            group = exact[0] if exact else matches[0]
        else:
            group = matches[0]

        return group.id
