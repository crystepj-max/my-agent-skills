"""假绿灯回归：验证 cn 守护在各种异常下不会误报通过。

旧实现靠 grep 输出文本判断，工具报错时 grep 无匹配 → exit 0「守护通过」。
本测试直接针对退出码，锁死该行为。
"""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('manager', REPO / 'scripts/manage-skills.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def skill(path, description, block=False):
    path.mkdir(parents=True)
    if block:
        body = 'description: >\n  ' + description + '\n'
    else:
        body = 'description: ' + json.dumps(description, ensure_ascii=False) + '\n'
    (path / 'SKILL.md').write_text('---\nname: sample\n' + body + '---\n\n正文\n', encoding='utf-8')
    return path


class CnGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.pool = self.home / '.agents/skills'
        self.config = {'pool': str(self.pool), 'agent_roots': [], 'projects': {},
                       'project_entry_roots': [], 'skills': []}

    def register(self, name, folder):
        self.config['skills'].append(
            {'name': name, 'state': 'transition', 'scope': 'global', 'source': str(folder)})

    def test_chinese_description_passes(self):
        folder = skill(self.pool / 'cn-ok', '把 AI 智能做成可组合的编程原语，用于路由与抽取。')
        self.register('cn-ok', folder)
        self.assertEqual(module.cn_guard(self.config), 0)

    def test_english_description_fails(self):
        folder = skill(self.pool / 'en-bad', 'Build AI powered software with composable units of intelligence.')
        self.register('en-bad', folder)
        self.assertEqual(module.cn_guard(self.config), 1)

    def test_block_scalar_english_is_detected(self):
        """块标量必须被折叠读出，否则会误判为「空」而漏报。"""
        folder = skill(self.pool / 'blk-bad', 'Build AI powered software with composable units.', block=True)
        self.register('blk-bad', folder)
        self.assertEqual(module.cn_guard(self.config), 1)

    def test_block_scalar_chinese_passes(self):
        folder = skill(self.pool / 'blk-ok', '把 AI 智能做成可组合的编程原语。', block=True)
        self.register('blk-ok', folder)
        self.assertEqual(module.cn_guard(self.config), 0)

    def test_missing_description_fails(self):
        folder = self.pool / 'no-desc'
        folder.mkdir(parents=True)
        (folder / 'SKILL.md').write_text('---\nname: no-desc\n---\n\n正文\n', encoding='utf-8')
        self.register('no-desc', folder)
        self.assertEqual(module.cn_guard(self.config), 1)

    def test_empty_scope_returns_error_not_pass(self):
        """核心回归：校验范围为空必须报错，不能当成「全部通过」。"""
        self.assertEqual(module.cn_guard(self.config), 2)

    def test_unreadable_skill_returns_error(self):
        """读取失败必须让守护结论不可信（exit 2），不能报通过。"""
        folder = skill(self.pool / 'locked', '把 AI 智能做成可组合的编程原语。')
        self.register('locked', folder)
        (folder / 'SKILL.md').unlink()
        (folder / 'SKILL.md').mkdir()  # 目录占位，read_text 抛 IsADirectoryError
        self.assertEqual(module.cn_guard(self.config), 2)

    def test_retired_entry_not_checked(self):
        """退役条目不在执行目录，不该被校验；范围内仍需至少一个有效技能。"""
        folder = skill(self.pool / 'old', 'Build AI powered software with composable units.')
        self.config['skills'].append(
            {'name': 'old', 'state': 'retired', 'scope': 'global', 'source': str(folder)})
        active = skill(self.pool / 'live', '把 AI 智能做成可组合的编程原语。')
        self.register('live', active)
        # 退役的英文条目若被误纳入校验，这里会返回 1
        self.assertEqual(module.cn_guard(self.config), 0)

    def test_retired_only_scope_is_error(self):
        """全部条目都已退役 → 范围为空，报错而非「通过」。"""
        folder = skill(self.pool / 'old', '把 AI 智能做成可组合的编程原语。')
        self.config['skills'].append(
            {'name': 'old', 'state': 'retired', 'scope': 'global', 'source': str(folder)})
        self.assertEqual(module.cn_guard(self.config), 2)

    def test_cjk_threshold_allows_embedded_english(self):
        """技术类中文描述内嵌成串英文（报错原文/API 名）不应误判为英文。"""
        text = ('排查 ClashX 代理导致 stream closed before response.completed 的问题，'
                '覆盖热重载引发的 DNS 崩溃与节点选择。')
        self.assertFalse(module.needs_translation(text))

    def test_cjk_ratio_and_sentence_detection(self):
        self.assertEqual(module.cjk_ratio('全是中文内容'), 1.0)
        self.assertEqual(module.cjk_ratio(''), 0.0)
        self.assertTrue(module.needs_translation('Build AI powered software with units.'))
        self.assertFalse(module.needs_translation('来源：skills/bottleneck-hunter.md 的说明'))

    def test_exempt_english_description_passes_with_report(self):
        folder = skill(self.pool / 'rea', 'Reverse engineering workflows for binary analysis.')
        self.register('rea', folder)
        self.config['skills'][0]['cn_exempt_reason'] = '上游身份自校验要求保留英文原文'
        report = self.home / 'cn-report.json'
        self.assertEqual(module.cn_guard(self.config, report=report), 0)
        data = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(data['exempt'], ['rea'])
        self.assertEqual(data['needs'], [])

    def test_blank_or_non_string_exemption_reason_is_config_error(self):
        for index, bad in enumerate(('', '   ', True)):
            with self.subTest(reason=bad):
                self.config['skills'] = []
                folder = skill(self.pool / f'ex-bad-{index}', '中文描述。')
                self.register(f'ex-bad-{index}', folder)
                self.config['skills'][0]['cn_exempt_reason'] = bad
                self.assertEqual(module.cn_guard(self.config), 2)

    def test_exemption_does_not_hide_empty_description_or_unreadable(self):
        folder = skill(self.pool / 'ex-empty', '中文占位。')
        self.register('ex-empty', folder)
        self.config['skills'][0]['cn_exempt_reason'] = '上游英文豁免'
        # description 被清空时仍按缺失报 exit 1
        (folder / 'SKILL.md').write_text('---\nname: ex-empty\ndescription:\n---\n', encoding='utf-8')
        self.assertEqual(module.cn_guard(self.config), 1)
        # 文件不可读时仍报 exit 2
        (folder / 'SKILL.md').unlink()
        (folder / 'SKILL.md').mkdir()
        self.assertEqual(module.cn_guard(self.config), 2)

    def test_unmounted_project_workspace_is_skipped_and_reported(self):
        active = skill(self.pool / 'live-global', '中文描述内容。')
        self.register('live-global', active)
        missing_root = self.home / 'mac-only-project'
        self.config['projects'] = {'gawain': str(missing_root)}
        self.config['skills'].append({
            'name': 'gawain-skill', 'state': 'active', 'scope': 'gawain',
            'source': 'project:gawain/skills/abc',
        })
        report = self.home / 'cn-skip.json'
        self.assertEqual(module.cn_guard(self.config, report=report), 0)
        data = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(data['unreadable'], [])
        self.assertEqual(data['skipped_unmounted_projects'], ['gawain-skill@gawain'])

    def test_mounted_project_workspace_missing_source_still_fails(self):
        project_root = self.home / 'mounted-gawain'
        project_root.mkdir()
        self.config['projects'] = {'gawain': str(project_root)}
        self.config['skills'].append({
            'name': 'gawain-missing', 'state': 'active', 'scope': 'gawain',
            'source': 'project:gawain/skills/absent',
        })
        # 项目已挂载但来源文件缺失：仍须报环境异常，不可被跳过掩盖
        self.assertEqual(module.cn_guard(self.config), 2)

    def test_unregistered_project_is_not_silently_skipped(self):
        self.config['projects'] = {}
        self.config['skills'].append({
            'name': 'unknown-proj-skill', 'state': 'active', 'scope': 'unknown-proj',
            'source': 'project:unknown-proj/skills/x',
        })
        report = self.home / 'cn-unknown.json'
        self.assertEqual(module.cn_guard(self.config, report=report), 2)
        data = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(data['skipped_unmounted_projects'], [])

    def test_relative_and_project_sources_resolve_against_repo_and_project_root(self):
        cfg = {'pool': str(self.pool), 'projects': {'demo': str(self.home / 'demo-proj')}}
        expected_rel = (REPO / 'my-skills/demo-skill').resolve()
        prev_cwd = os.getcwd()
        try:
            os.chdir(self.home)
            got_rel = module.config_source_path(cfg, 'my-skills/demo-skill').resolve()
            got_proj = module.config_source_path(cfg, 'project:demo/sub/s').resolve()
        finally:
            os.chdir(prev_cwd)
        self.assertEqual(got_rel, expected_rel)
        self.assertEqual(got_proj, (self.home / 'demo-proj/sub/s').resolve())


if __name__ == '__main__':
    unittest.main()
