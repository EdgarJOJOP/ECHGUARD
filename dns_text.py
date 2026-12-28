import asyncio
import ssl
import httpx
import dns.message
import dns.rdatatype
import base64
from typing import List


class DoHWireFormatResolver:
    """
    遵循 RFC 8484 的 DNS-over-HTTPS 解析器（wire format）
    一次调用同时获取 A 和 AAAA 记录

    1.0.4 起使用 httpx（aiohttp 已从依赖中移除）。本文件只是独立的命令行
    调试工具，不是主程序的导入依赖。
    """

    def __init__(self, doh_url: str, ssl_context: ssl.SSLContext | bool | None = None):
        self.doh_url = doh_url.rstrip('/')
        self.ssl_context = ssl_context
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            # aiohttp 的 ssl=None 表示默认校验；httpx 的 verify 只接受
            # bool 或 SSLContext，这里做一次等价转换。
            if self.ssl_context is None:
                verify: ssl.SSLContext | bool = True
            else:
                verify = self.ssl_context
            self._client = httpx.AsyncClient(
                verify=verify,
                timeout=httpx.Timeout(10.0),
                trust_env=False,
                follow_redirects=False,
            )
        return self._client

    async def _resolve_single(self, domain: str, rdtype: int) -> List[str]:
        """
        执行单一类型的 DNS 查询（A 或 AAAA）
        """
        query = dns.message.make_query(domain, rdtype)
        wire_data = query.to_wire()

        headers = {
            "Content-Type": "application/dns-message",
            "Accept": "application/dns-message",
        }
        client = self._get_client()
        resp = await client.post(self.doh_url, content=wire_data, headers=headers)
        if resp.status_code != 200:
            raise RuntimeError(
                f"DoH {dns.rdatatype.to_text(rdtype)} 查询失败，HTTP {resp.status_code}")
        response = dns.message.from_wire(resp.content)

        ips = []
        for answer in response.answer:
            if answer.rdtype == rdtype:
                for rdata in answer:
                    ips.append(str(rdata))
        return ips

    async def resolve(self, domain: str) -> List[str]:
        """
        同时获取 A 和 AAAA 记录，返回合并后的 IP 列表
        """
        # 并行查询 A 和 AAAA
        task_a = asyncio.create_task(self._resolve_single(domain, dns.rdatatype.A))
        task_aaaa = asyncio.create_task(self._resolve_single(domain, dns.rdatatype.AAAA))

        results = await asyncio.gather(task_a, task_aaaa, return_exceptions=True)

        # 合并结果，忽略异常（例如某些域名没有 AAAA 记录）
        ips = []
        for result in results:
            if isinstance(result, Exception):
                # 可以选择打印日志，但对于无记录的常见错误静默处理
                # print(f"查询异常（可能无此记录）: {result}")
                continue
            ips.extend(result)
        return ips

    async def close(self):
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()


async def main():
    # 你的本地 ECHGUARD DoH 地址
    doh_url = "https://127.0.0.1:8443/dns-query"

    # 测试时跳过 SSL 验证（生产环境请配置证书）
    resolver = DoHWireFormatResolver(doh_url, ssl_context=False)

    domains = ["baidu.com", "taobao.com", "qq.com", "google.com"]  # google.com 通常有 AAAA
    for domain in domains:
        try:
            ips = await resolver.resolve(domain)
            print(f"{domain:12} => {', '.join(ips) if ips else '<empty>'}")
        except Exception as e:
            print(f"{domain:12} ❌ {e}")

    await resolver.close()


if __name__ == "__main__":
    asyncio.run(main())
