from os import getenv
import logging
from typing import Any
import json
from arcgis.geometry import project, Geometry
from arcgis.gis import GIS
from arcgis.features import FeatureLayer


class Geodesy:

    _instance = None

    def __init__(self, gis: GIS):
        self.gis = gis

        self.datum_transformation_table_url = getenv("TOOLBOX_DATUM_TRANSFORMATION_FEATURE_TABLE_URL")

        if not self.datum_transformation_table_url:
            raise ValueError("Datum transformation feature table URL not set in environment variables.")

        self.datum_transformation_epsg_cache: dict[tuple[int, int], int] = {}

        use_geodesy_service_transformations_var = getenv("TOOLBOX_USE_GEODESY_SERVICE_TRANSFORMATIONS", "true").lower()

        if use_geodesy_service_transformations_var in ("1", "true", "yes"):
            self.use_geodesy_service_transformations = True
        else:
            self.use_geodesy_service_transformations = False

        # geomery_server_url = getenv("GEOMETRY_SERVER_URL")

        # if not geomery_server_url:
        #     self.geometry_server_url = self.gis.properties.helperServices.geometry.url
        # else:
        #     self.geometry_server_url = geomery_server_url

    # def convert_geometry(
    #     self,
    #     geometry: Geometry,
    #     source_epsg: int,
    #     target_epsg: int,
    # ) -> tuple[bool, Geometry | None]:

    #     if source_epsg is None or target_epsg is None:
    #         logging.error("Source or target EPSG code is None; cannot project geometry.")
    #         return False, None

    #     success, geometries = self.convert_geometries(
    #         geometries=[geometry],
    #         source_epsg=source_epsg,
    #         target_epsg=target_epsg,
    #     )

    #     if not success or geometries is None or len(geometries) == 0:
    #         return False, None

    #     return True, geometries[0]

    # def convert_geometries(
    #     self,
    #     geometries: list[Geometry],
    #     source_epsg: int,
    #     target_epsg: int,
    # ) -> tuple[bool, list[Geometry] | None]:

    #     if source_epsg is None or target_epsg is None:
    #         logging.error("Source or target EPSG code is None; cannot project geometries.")
    #         return False, None

    #     if source_epsg == target_epsg:
    #         return True, geometries

    #     success_forward, forward_transformation = self.get_datum_transformation_epsg(
    #         source_epsg=source_epsg,
    #         target_epsg=target_epsg,
    #     )

    #     if success_forward and forward_transformation is not None:

    #         success = success_forward
    #         transformation = forward_transformation
    #         transform_forward = True

    #     else:

    #         logging.warning("No forward datum transformation available; attempting backward transformation.")

    #         success_backward, backward_transformation = self.get_datum_transformation_epsg(
    #             source_epsg=target_epsg,
    #             target_epsg=source_epsg,
    #         )

    #         if not success_backward or backward_transformation is None:
    #             logging.error("No datum transformation available for the given source and target EPSG codes.")
    #             return False, None

    #         success = success_backward
    #         transformation = backward_transformation
    #         transform_forward = False

    #     if not success or transformation is None:
    #         logging.error("Failed to get datum transformation for geometry projection.")
    #         return False, None

    #     try:

    #         if self.geometry_server_url != self.gis.properties.helperServices.geometry.url:

    #             logging.info(f"Using explicit GeometryServer URL {self.geometry_server_url} for projection.")

    #             conversion_success, converted_geometries = self._project_via_explicit_geometryserver(
    #                 gis=self.gis,
    #                 geometryserver_url=self.geometry_server_url,
    #                 geometries=geometries,
    #                 in_sr=source_epsg,
    #                 out_sr=target_epsg,
    #                 transformation=transformation,
    #                 transform_forward=transform_forward,
    #             )
    #         else:

    #             logging.info(
    #                 f"Using default GeometryServer URL ({self.gis.properties.helperServices.geometry.url}) for projection."
    #             )

    #             conversion_success, converted_geometries = self._project_via_default_geometryserver(
    #                 gis=self.gis,
    #                 geometries=geometries,
    #                 in_sr=source_epsg,
    #                 out_sr=target_epsg,
    #                 transformation=transformation,
    #                 transform_forward=transform_forward,
    #             )

    #         if not conversion_success or converted_geometries is None:
    #             logging.error("Geometry projection via GeometryServer failed.")
    #             return False, None
    #         else:
    #             return True, converted_geometries

    #     except Exception as e:
    #         logging.error(f"Geometry projection failed: {e}")
    #         return False, None

    # def _project_via_default_geometryserver(
    #     self,
    #     gis,
    #     geometries: list[Geometry],
    #     in_sr: int,
    #     out_sr: int,
    #     transformation: str | None = None,
    #     transform_forward: bool = True,
    # ) -> tuple[bool, list[Geometry] | None]:

    #     try:
    #         projected_geometries = project(
    #             geometries=geometries,
    #             in_sr=in_sr,
    #             out_sr=out_sr,
    #             transformation=transformation,
    #             gis=self.gis,
    #             transform_forward=transform_forward,
    #         )

    #         return True, projected_geometries

    #     except Exception as e:
    #         logging.error(f"Geometry projection via helperServices.geometry failed: {e}")
    #         return False, None

    # def _project_via_explicit_geometryserver(
    #     self,
    #     gis,
    #     geometryserver_url: str,
    #     geometries: list[Geometry],
    #     in_sr: int,
    #     out_sr: int,
    #     transformation: str | None = None,
    #     transform_forward: bool = True,
    # ) -> tuple[bool, list[Geometry] | None]:
    #     """
    #     Calls <GeometryServer>/project directly, bypassing helperServices.geometry.

    #     geometryserver_url example:
    #     https://<your-server>/arcgis/rest/services/Utilities/Geometry/GeometryServer
    #     """

    #     geometry_json = [geom.asjson for geom in geometries]

    #     geometry_types = {geom.geometry_type for geom in geometries}

    #     if len(geometry_types) != 1:
    #         logging.error("All geometries must be of the same type for projection.")
    #         return False, None

    #     geometry_type = geometry_types.pop()

    #     url = geometryserver_url.rstrip("/") + "/project"

    #     params: dict[str, Any] = {
    #         "f": "json",
    #         "inSR": in_sr,
    #         "outSR": out_sr,
    #         "geometries": json.dumps(
    #             {
    #                 "geometryType": geometry_type,
    #                 "geometries": geometry_json,
    #             }
    #         ),
    #     }

    #     if transformation:

    #         params["transformation"] = transformation

    #         if transform_forward:
    #             params["transformForward"] = "true"
    #         else:
    #             params["transformForward"] = "false"

    #     # Use the GIS connection to POST (handles token/cookies/etc.)
    #     res = gis._con.post(url, params)

    #     # GeometryServer returns {"geometries": [...]} on success
    #     if isinstance(res, dict) and "error" in res:
    #         raise RuntimeError(f"GeometryServer error: {res['error']}")

    #     if not isinstance(res, dict) or "geometries" not in res:
    #         raise RuntimeError(f"Unexpected response: {res}")

    #     if res is None or "geometries" not in res or not res["geometries"]:
    #         logging.error("No geometries returned from GeometryServer projection.")
    #         return False, None

    #     return True, res["geometries"]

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
                logging.error("Failed to get datum transformation for development area geometry projection.")
                return None

        logging.info(f"Transformation EPSG code: {datum_transformation_epsg}")

        self.datum_transformation_epsg_cache[key] = datum_transformation_epsg

        return datum_transformation_epsg

    def _query_datum_transformation(self, source_epsg: int, target_epsg: int) -> int | None:

        datum_transformation_table = FeatureLayer(
            self.datum_transformation_table_url,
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
