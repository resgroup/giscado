import logging

from .gis import ToolboxTable, ToolboxRow


class MessageHandler:

    def __init__(
        self,
        queue_table: ToolboxTable,
        queue_row: ToolboxRow,
        workspace_id: str,
    ) -> None:
        self.queue_table = queue_table
        self.queue_row = queue_row
        self.workspace_id = workspace_id

    def warning(self, message: str) -> None:
        logging.warning(f"[{self.workspace_id}] {message}")

    def error(self, message: str) -> None:

        self.queue_row["message"] = message
        self.queue_table.update_row(self.queue_row)

        logging.error(f"[{self.workspace_id}] {message}")

    def info(self, message: str) -> None:
        logging.info(f"[{self.workspace_id}] {message}")

    def progress(self, message: str) -> None:

        self.queue_row["message"] = message
        self.queue_table.update_row(self.queue_row)

        logging.info(f"[{self.workspace_id}] progress sent: {message}")
