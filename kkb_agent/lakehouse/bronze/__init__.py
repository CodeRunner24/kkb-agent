"""Bronze layer: source-faithful tables built from data/raw.

BUILDERS lists every bronze table in build order. Each builder reads data/raw only
and returns a BronzeTable; writing is done by kkb_agent.lakehouse.writer.
"""
from kkb_agent.lakehouse.bronze import bddk_documents, bddk_finturk, bddk_monthly, bddk_weekly, evds

BUILDERS = {
    "bronze.evds_datagroups": evds.build_datagroups,
    "bronze.evds_series": evds.build_series,
    "bronze.evds_observations": evds.build_observations,
    "bronze.bddk_monthly_cells": bddk_monthly.build_cells,
    "bronze.bddk_weekly_items": bddk_weekly.build_items,
    "bronze.bddk_weekly_cells": bddk_weekly.build_cells,
    "bronze.bddk_finturk_cells": bddk_finturk.build_cells,
    "bronze.bddk_documents": bddk_documents.build_documents,
}
