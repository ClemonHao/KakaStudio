"""Send grouped notifications to the fixed DingTalk robot endpoint."""
import base64
import hmac
import time

import httpx


async def deliver_dingtalk(client, item, credentials):
    params = {'access_token': credentials['token']}
    secret = credentials['secret']
    if secret:
        stamp = str(time.time_ns() // 1_000_000)
        signature = hmac.digest(secret.encode(), f'{stamp}\n{secret}'.encode(), 'sha256')
        params.update(timestamp=stamp, sign=base64.b64encode(signature).decode())
    payload = {'msgtype': 'text', 'text': {'content': f"卡卡工坊通知\n{item['title']}\n{item['body']}"}}
    retry = 'retry' if item['attempts'] < 3 else 'failed'
    try:
        response = await client.post('https://oapi.dingtalk.com/robot/send', params=params, json=payload)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        return retry, '钉钉连接失败'
    except httpx.HTTPError:
        return 'uncertain', '钉钉请求中断，结果待核实'
    if response.status_code == 429:
        return retry, '钉钉接口限流'
    if response.status_code >= 500:
        return 'uncertain', '钉钉接口异常，结果待核实'
    if response.status_code != 200:
        return 'failed', f'钉钉接口 HTTP {response.status_code}'
    try:
        result = response.json()
    except ValueError:
        result = None
    code = result.get('errcode') if isinstance(result, dict) else None
    if type(code) is not int:
        return 'uncertain', '钉钉接口响应无法确认'
    if code == 0:
        return 'sent', ''
    if code == 130101:
        return retry, '钉钉机器人发送频率超限'
    return 'failed', f'钉钉拒绝消息（错误码 {code}）'
