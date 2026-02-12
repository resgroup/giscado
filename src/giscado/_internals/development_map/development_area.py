import logging
from arcgis.gis import GIS
from arcgis.features import FeatureLayer, Feature
from ..gis.geodesy import Geodesy


class DevelopmentArea:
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

        self.gis = gis
        self.geodesy = geodesy
        self.feature_layer_url = feature_layer_url

        self.layer = FeatureLayer(feature_layer_url, gis)

        self.source_epsg_valid, self.source_epsg = self.geodesy.get_layer_epsg(
            self.layer,
        )

    def get_development_area(
        self,
        development_area_id: str,
        required_epsg: int,
    ) -> Feature | None:

        if required_epsg is not None and not isinstance(required_epsg, int):
            logging.error("Required EPSG code must be an integer.")
            return None

        if not self.source_epsg_valid or self.source_epsg is None:
            logging.error("Development area feature layer does not have a valid EPSG code.")
            return None

        if self.source_epsg == required_epsg:

            result = self.layer.query(
                where=f"globalid = '{development_area_id}'",
                out_fields="name",
                return_geometry=True,
                return_centroid=True,
            )

        else:

            if self.geodesy.use_geodesy_service_transformations:
                datum_transformation_epsg = self.geodesy.get_datum_transformation_epsg(
                    source_epsg=self.source_epsg,
                    target_epsg=required_epsg,
                )

                if datum_transformation_epsg is None:
                    logging.error("Failed to get datum transformation for development area geometry projection.")
                    return None

                logging.info(f"Transformation EPSG code: {datum_transformation_epsg}")

            else:
                logging.warning("Geodesy service transformations are disabled. Proceeding with default transformation.")
                datum_transformation_epsg = None

            result = self.layer.query(
                where=f"globalid = '{development_area_id}'",
                out_fields="name",
                return_geometry=True,
                return_centroid=True,
                in_sr=self.source_epsg,
                out_sr=required_epsg,
                datum_transformation=datum_transformation_epsg,
            )

        if result is None:
            logging.error("Failed to query development area feature layer.")
            return None

        development_areas = result.features

        if not development_areas:
            logging.error(f"No development area found with ID: {development_area_id}")
            return None

        if len(development_areas) > 1:
            logging.error(f"Multiple development areas found with ID: {development_area_id}")
            return None

        return development_areas[0]
