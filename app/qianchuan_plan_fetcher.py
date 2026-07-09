from __future__ import annotations


class QianchuanPlanFetcher:
    def __init__(self, qianchuan_client):
        self.qianchuan_client = qianchuan_client

    async def fetch(self, account_uuid: str) -> dict:
        return await self.qianchuan_client.fetch_plan_list(account_uuid)
