from __future__ import annotations


class QianchuanProductLinkFetcher:
    def __init__(self, qianchuan_client):
        self.qianchuan_client = qianchuan_client

    async def fetch(self, account_uuid: str, plan_id: str) -> dict:
        return await self.qianchuan_client.fetch_plan_product_links(account_uuid, plan_id)
