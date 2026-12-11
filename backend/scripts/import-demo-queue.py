#!/usr/bin/env python3
"""Import demonstration drafts via the authenticated API; never dispatch a job."""
import argparse
import getpass
import hashlib
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PROFILES = (
    ('闭馆后的检票大厅', '小海豚乐乐看了一眼手表，松一口气，缓慢向镜头挥手。', 20, 0, 5, 1),
    ('隧道里的轻快脚步', '乐乐沿海底隧道轻快小跑，肢体动作夸张有弹性，镜头平稳跟拍。', 30, 100084, 8, 3),
    ('休息室的惊讶表情', '企鹅阿呆突然听到声音，瞪大眼睛，随后露出夸张的惊讶表情。', 50, 20261212, 10, 3),
    ('珊瑚礁前的温柔对白', '海龟老王慢慢抬头，微笑着说：今天也辛苦了。柔和暖光，固定中景。', 60, 4294967295, 5, 2),
    ('池边的夜景展示', '闭馆后的水池微光闪烁，主体角色轻轻摆手，背景稳定，镜头缓慢推进。', 70, 31415926, 8, 1),
    ('取消方案示例', '小海豚在空旷大厅做一次夸张的转身动作，随后定格微笑。', 40, 27182818, 10, 2),
)


def plan(engineering_id, project_id, dataset):
    jobs = []
    for index, (title, action, steps, seed, seconds, count) in enumerate(PROFILES):
        key = hashlib.sha256(f'kaka-demo-queue-v1:{dataset}:{project_id}:{index}'.encode()).hexdigest()
        jobs.append({
            'engineering_id': engineering_id, 'project_id': project_id,
            'kind': 'full' if index == 4 else 'candidate', 'workflow_id': 'ref2va-v1',
            'candidate_count': count, 'idempotency_key': 'demo-queue-v1-' + key,
            'parameters': {
                'prompt': f'【演示数据 · {title}】\n镜头编号：{index+1:02d}\n画面与动作：{action}\n画面风格：3D 卡通动画，角色形象一致。\n避免出现：画面闪烁、主体变形。',
                'steps': steps, 'seed': seed, 'duration_seconds': seconds, 'shot_index': index,
            },
        })
    return jobs


def import_demo(request, engineering_id, dataset):
    """request(method, path, body=None) is injectable for mock/integration tests."""
    marker = 'kaka-demo-queue-v1:' + dataset
    projects = request('GET', '/api/projects?' + urllib.parse.urlencode({'engineering_id': engineering_id}))['items']
    matches = [p for p in projects if p.get('demo_dataset') == marker]
    if len(matches) > 1:
        raise RuntimeError('发现多个相同标识的演示项目，请先在界面确认保留哪个项目。')
    project = matches[0] if matches else request('POST', '/api/projects', {
        'engineering_id': engineering_id,
        'payload': {
            'name': '[演示] 任务队列 · ' + dataset, 'demo_dataset': marker,
            'theme': '甲方演示数据；仅展示任务参数，不代表已经生成的视频。',
            'audience': '项目演示', 'style': '3D 卡通动画', 'channel': '内部演示',
            'duration': sum(p[4] for p in PROFILES), 'shots': len(PROFILES),
            'status': '草稿', 'progress': 0,
            'shotList': [{'title': p[0], 'content': p[1], 'seconds': p[4], 'source': 'AI 生成'} for p in PROFILES],
        },
    })
    jobs = []
    for index, body in enumerate(plan(engineering_id, project['id'], dataset)):
        job = request('POST', '/api/generation/jobs', body)
        if index == len(PROFILES)-1 and job['status'] == 'awaiting_configuration':
            job = request('POST', '/api/generation/jobs/' + urllib.parse.quote(job['id'], safe='') + '/cancel')
        jobs.append(job)
    return project, jobs


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, base_url):
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
            raise ValueError('--url 必须是站点地址，例如 http://127.0.0.1:4173，不含路径、账号或密码。')
        self.base_url = base_url.rstrip('/')
        self.csrf = ''
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None):
        headers = {'Accept': 'application/json'}
        if self.csrf:
            headers['X-CSRF-Token'] = self.csrf
        if body is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base_url + path, method=method, headers=headers,
                                     data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None)
        try:
            with self.opener.open(req, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read()).get('detail', '请求失败')
            except (ValueError, AttributeError):
                detail = '返回格式异常，请检查站点地址与服务状态。'
            raise RuntimeError(f'{method} {path}：HTTP {error.code}，{detail}') from None
        except urllib.error.URLError:
            raise RuntimeError('无法连接服务，请检查 --url 地址以及前后端是否已启动。') from None


def main():
    parser = argparse.ArgumentParser(description='导入 6 条甲方演示任务草稿，不生成视频，不启动 GPU。')
    parser.add_argument('--url', default='http://127.0.0.1:4173', help='卡卡工坊站点地址')
    parser.add_argument('--username', help='已有账号；未填写时交互输入')
    parser.add_argument('--engineering-id', default='aquarium', help='已有且有权限访问的工程编号')
    parser.add_argument('--dataset', default='client-demo', help='演示批次名称；同账号同批次重复执行不会新增任务')
    parser.add_argument('--dry-run', action='store_true', help='仅输出计划，不连接服务或导入数据')
    args = parser.parse_args()
    if not args.dataset.strip() or len(args.dataset) > 40 or len(args.engineering_id) > 100 or not args.engineering_id.strip():
        parser.error('批次名称须为 1–40 字，工程编号须为 1–100 字。')
    if args.dry_run:
        print(json.dumps({'demo_project': '[演示] 任务队列 · ' + args.dataset, 'tasks': plan(args.engineering_id, '<demo-project>', args.dataset), 'last_task_status': 'cancelled'}, ensure_ascii=False, indent=2))
        return 0
    client = Client(args.url)
    username = args.username or input('用户名：').strip()
    password = os.environ.get('KAKA_DEMO_PASSWORD') or getpass.getpass('密码（不回显）：')
    logged_in = False
    try:
        login = client.request('POST', '/api/auth/login', {'username': username, 'password': password})
        client.csrf = login['csrf_token']
        logged_in = True
        required = {'projects.read', 'projects.write', 'generation.read', 'generation.submit'}
        if not required.issubset(login['user']['permissions']):
            raise RuntimeError('账号需要查看/编辑项目、查看/提交生成任务的权限。')
        project, jobs = import_demo(client.request, args.engineering_id, args.dataset)
        print(f"演示项目：{project['name']}（{project['id']}）")
        for index, job in enumerate(jobs):
            p = job['parameters']
            print(f"{index+1}. {PROFILES[index][0]} | {job['status']} | steps={p['steps']} seed={p['seed']} | {job['id']}")
        print('已确保 6 条演示任务存在。请在对应工程的任务队列刷新查看；未执行生成。')
        return 0
    finally:
        if logged_in:
            try:
                client.request('POST', '/api/auth/logout')
            except RuntimeError:
                print('提示：临时登录会话退出失败，将按服务端期限过期。', file=sys.stderr)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, EOFError, KeyboardInterrupt) as error:
        print('导入未完成：' + str(error), file=sys.stderr)
        print('可修正后用相同账号、工程和批次重新运行，已导入的任务会复用。', file=sys.stderr)
        sys.exit(1)
