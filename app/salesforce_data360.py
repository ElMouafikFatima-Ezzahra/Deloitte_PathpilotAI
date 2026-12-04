import asyncio
import re
from urllib.parse import quote, unquote

from pydantic import ValidationError

from app.config import Settings
from app.contracts import MarketingMetric
from app.salesforce_rest import SalesforceRESTClient, SalesforceUnavailable, record_id

FIELDS = ("campaign", "name", "baseline", "observed", "observed_at", "start", "end")
OPTIONAL = ("segment", "step", "sample_size", "landing_url", "record_id")


class Data360Client:
    def __init__(self, settings: Settings, rest: SalesforceRESTClient):
        self.rest = rest
        self.mapping = settings.salesforce_data360_mapping
        self.dataspace = settings.salesforce_data360_dataspace
        self.status = "awaiting_query" if self.mapping else "not_configured"
        self.message: str | None = None

    @property
    def configured(self):
        return bool(self.mapping)

    async def get_metric_history(self, campaign_id: str, metric_name: str) -> list[MarketingMetric]:
        try:
            rows = await self.get_campaign_metrics(campaign_id, metric_name)
        except SalesforceUnavailable as error:
            self.status, self.message = "unavailable", str(error)
            raise
        self.status, self.message = "connected", None
        return rows

    async def get_campaign_metrics(self, campaign_id: str, metric_name: str | None = None) -> list[MarketingMetric]:
        required = {"object", *FIELDS}
        if (not required <= self.mapping.keys() or not self.mapping.keys() <= required.union(OPTIONAL)
                or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) for value in self.mapping.values())
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.dataspace)):
            raise SalesforceUnavailable("Configure actual Data 360 object, dataspace and column API names.")
        keys = [key for key in (*FIELDS[1:], *OPTIONAL) if key in self.mapping]
        projection = ", ".join(f'"{self.mapping[key]}" AS "{key}"' for key in keys)
        filter_name = ""
        if metric_name is not None:
            quoted = metric_name.replace("'", "''")
            filter_name = f' AND "{self.mapping["name"]}" = \'{quoted}\''
        sql = (f'SELECT {projection} FROM "{self.mapping["object"]}" '
               f'WHERE "{self.mapping["campaign"]}" = \'{record_id(campaign_id)}\'{filter_name} '
               f'ORDER BY "{self.mapping["observed_at"]}" DESC LIMIT 20')
        try:
            async with asyncio.timeout(18):
                rows = await self.query(sql)
            metrics = []
            for row in rows:
                if isinstance(row, dict):
                    row = {key: row[key] for key in keys if key in row}
                elif isinstance(row, list) and len(row) == len(keys):
                    row = dict(zip(keys, row))
                else:
                    raise ValueError
                row["period"] = {"start": row.pop("start"), "end": row.pop("end")}
                metrics.append(MarketingMetric.model_validate(row))
            return metrics
        except TimeoutError:
            raise SalesforceUnavailable("Data 360 query timed out.") from None
        except (KeyError, TypeError, ValueError, ValidationError):
            raise SalesforceUnavailable("Data 360 returned an unexpected query result.") from None

    async def query(self, sql: str):
        path = f"{self.rest.api}/ssot/query-sql"
        params = {"dataspace": self.dataspace, "workloadName": "PathPilot"}
        page = await self.rest.request("POST", path, params=params, json={"sql": sql, "rowLimit": 10})
        status = page["status"]
        query_id = quote(unquote(status["queryId"]), safe="")
        if not query_id:
            raise ValueError
        rows = self.rows(page)
        final = {"Finished", "ResultsProduced"}
        while status["completionStatus"] not in final or float(status.get("progress", 1)) < 1:
            if status["completionStatus"].lower() in {"failed", "canceled", "cancelled", "error"}:
                raise SalesforceUnavailable("Data 360 reported that the query failed.")
            status = await self.rest.request("GET", f"{path}/{query_id}", params=params | {"waitTimeMs": 1000})
            await asyncio.sleep(.25)
        total = int(status["rowCount"])
        if not len(rows) <= total <= 20:
            raise ValueError
        while len(rows) < total:
            chunk = await self.rest.request("GET", f"{path}/{query_id}/rows", params=params | {
                "offset": len(rows), "rowLimit": total - len(rows), "omitSchema": "true",
            })
            batch = self.rows(chunk)
            if not batch or len(rows) + len(batch) > total:
                raise ValueError
            rows.extend(batch)
        return rows

    @staticmethod
    def rows(page: dict):
        rows = page.get("data", page.get("rows", []))
        if not isinstance(rows, list) or page.get("returnedRows", len(rows)) != len(rows):
            raise ValueError
        return [row["row"] if isinstance(row, dict) and "row" in row else row for row in rows]
