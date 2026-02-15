import logging

from arcgis.features import FeatureLayer, Feature


class MessageHandler:
    def __init__(
        self,
        queue_table: FeatureLayer,
        queue_row: Feature,
        workspace_id: str,
    ) -> None:
        self.queue_table = queue_table
        self.queue_row = queue_row
        self.workspace_id = workspace_id

    def warning(self, message: str) -> None:
        logging.warning(f"[{self.workspace_id}] {message}")

    def error(self, message: str) -> None:
        logging.error(f"[{self.workspace_id}] {message}")

    def info(self, message: str) -> None:
        logging.info(f"[{self.workspace_id}] {message}")

    def progress(self, message: str) -> None:

        if self.queue_row.attributes is None:
            self.warning(f"Queue row has no attributes; cannot send progress message: {message}")
            return

        self.queue_row.attributes["message"] = message
        self.queue_table.edit_features(updates=[self.queue_row])

        logging.info(f"[{self.workspace_id}] progress sent: {message}")
