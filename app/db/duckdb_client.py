from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb


class DuckDBClient:
    """Small DuckDB wrapper for dissertation demo queries."""

    def __init__(
        self,
        db_path: str = ":memory:",
        dataset_csv_path: Optional[str] = None,
        spaces_dim_csv_path: Optional[str] = None,
    ) -> None:
        self.db_path = db_path
        self.dataset_csv_path = dataset_csv_path
        self.spaces_dim_csv_path = spaces_dim_csv_path
        self.conn = duckdb.connect(database=db_path)

    def register_prepared_dataset(self, dataset_csv_path: Optional[str] = None) -> None:
        csv_path = Path(dataset_csv_path or self.dataset_csv_path or "")
        if not csv_path.exists():
            raise FileNotFoundError(f"Prepared dataset not found: {csv_path}")

        # Load once into a physical DuckDB table for repeated querying.
        self.conn.execute(
            """
            CREATE OR REPLACE TABLE demo_metrics AS
            SELECT
              frequency,
              CAST(start_time_utc AS TIMESTAMP WITH TIME ZONE) AS start_time_utc,
              CAST(end_time_utc AS TIMESTAMP WITH TIME ZONE) AS end_time_utc,
              metric_name,
              aggregation,
              CAST(value AS DOUBLE) AS value,
              CAST(geometry_id AS BIGINT) AS geometry_id,
              CAST(is_holiday AS BOOLEAN) AS is_holiday,
              CAST(is_valid AS BOOLEAN) AS is_valid,
              CAST(is_working AS BOOLEAN) AS is_working,
              CAST(portfolio_id AS BIGINT) AS portfolio_id,
              CAST(data_source_id AS BIGINT) AS data_source_id,
              space_name,
              space_slug,
              hierarchy_type,
              parent_name,
              portfolio_name
            FROM read_csv_auto(?, header=true)
            """,
            [str(csv_path)],
        )

    def register_spaces_dim(self, spaces_dim_csv_path: Optional[str] = None) -> None:
        """Load spaces dimension CSV (building / floor / room metadata) for hierarchy joins."""
        csv_path = Path(spaces_dim_csv_path or self.spaces_dim_csv_path or "")
        if not csv_path.exists():
            raise FileNotFoundError(f"spaces_dim CSV not found: {csv_path}")

        self.conn.execute(
            """
            CREATE OR REPLACE TABLE spaces_dim AS
            SELECT
              CAST(geometry_id AS BIGINT) AS geometry_id,
              space_name,
              space_slug,
              parent_name,
              hierarchy_type,
              is_mapped_to_hierarchy,
              floor,
              building,
              portfolio_name
            FROM read_csv_auto(?, header=true)
            """,
            [str(csv_path)],
        )

    def query(self, sql: str, params: Optional[List[Any]] = None) -> List[Dict[str, Any]]:
        result = self.conn.execute(sql, params or [])
        cols = [desc[0] for desc in result.description]
        rows = result.fetchall()
        return [dict(zip(cols, row)) for row in rows]

    def close(self) -> None:
        self.conn.close()
