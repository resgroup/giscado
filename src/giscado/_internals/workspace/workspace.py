import logging
from arcgis.gis import GIS
from arcgis.features import FeatureLayer, Feature
from ..gis.geodesy import Geodesy


class Workspace:
    def __init__(
        self,
        gis: GIS,
        geodesy: Geodesy,
        feature_layer_url: str,
    ):

        if not gis:
            raise ValueError("GIS object is required.")

        if not geodesy:
            raise ValueError("Geodesy object is required.")

        if not feature_layer_url:
            raise ValueError("Feature layer URL is required.")

        self._gis = gis
        self._geodesy = geodesy
        self._feature_layer_url = feature_layer_url

        self._layer = FeatureLayer(feature_layer_url, gis)

        self._source_epsg_valid, self._source_epsg = self._geodesy.get_layer_epsg(
            self._layer,
        )

    def get_workspace_feature(
        self,
        workspace_id: str,
        required_epsg: int,
    ) -> Feature | None:

        if required_epsg is not None and not isinstance(required_epsg, int):
            logging.error("Required EPSG code must be an integer.")
            return None

        if not self._source_epsg_valid or self._source_epsg is None:
            logging.error("Workspace feature layer does not have a valid EPSG code.")
            return None

        if self._source_epsg == required_epsg:

            result = self._layer.query(
                where=f"globalid = '{workspace_id}'",
                out_fields="name",
                return_geometry=True,
                return_centroid=True,
            )

        else:

            if self._geodesy.use_geodesy_service_transformations:
                datum_transformation_epsg = self._geodesy.get_datum_transformation_epsg(
                    source_epsg=self._source_epsg,
                    target_epsg=required_epsg,
                )

                if datum_transformation_epsg is None:
                    logging.error("Failed to get datum transformation for development area geometry projection.")
                    return None

                logging.info(f"Transformation EPSG code: {datum_transformation_epsg}")

            else:
                logging.warning("Geodesy service transformations are disabled. Proceeding with default transformation.")
                datum_transformation_epsg = None

            result = self._layer.query(
                where=f"globalid = '{workspace_id}'",
                out_fields="name",
                return_geometry=True,
                return_centroid=True,
                in_sr=self._source_epsg,
                out_sr=required_epsg,
                datum_transformation=datum_transformation_epsg,
            )

        if result is None:
            logging.error("Failed to query workspace feature layer.")
            return None

        workspace_features = result.features

        if not workspace_features:
            logging.error(f"No workspace feature found with ID: {workspace_id}")
            return None

        if len(workspace_features) > 1:
            logging.error(f"Multiple workspace features found with ID: {workspace_id}")
            return None

        return workspace_features[0]
