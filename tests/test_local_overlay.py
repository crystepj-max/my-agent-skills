import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('manager', Path(__file__).resolve().parents[1]/'scripts/manage-skills.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BASE = dict(pool='~/.agents/skills', agent_roots=[], projects={}, project_entry_roots=['.agents/skills'],
            skills=[dict(name='alpha', state='active', scope='global', source='my-skills/alpha')])


class LocalOverlayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root/'skill-policy.json'
        self.base.write_text(json.dumps(BASE, ensure_ascii=False))
        self.overlay = self.root/module.LOCAL_OVERLAY

    def test_without_overlay_config_is_unchanged(self):
        config = module.load_config(self.base)
        self.assertEqual([skill['name'] for skill in config['skills']], ['alpha'])
        self.assertNotIn('report', config['projects'])

    def test_overlay_adds_project_and_skill(self):
        self.overlay.write_text(json.dumps(dict(
            projects={'report': 'D:/workspace/report'},
            skills=[dict(name='beta', state='active', scope='report', source='project:report/.agents/skills/beta')])))
        config = module.load_config(self.base)
        self.assertEqual(config['projects']['report'], 'D:/workspace/report')
        self.assertEqual([skill['name'] for skill in config['skills']], ['alpha', 'beta'])

    def test_overlay_replaces_entry_by_name(self):
        self.overlay.write_text(json.dumps(dict(
            skills=[dict(name='alpha', state='reference', scope='global', source='~/.local/share/refs/alpha')])))
        config = module.load_config(self.base)
        self.assertEqual([skill['name'] for skill in config['skills']], ['alpha'])
        self.assertEqual(config['skills'][0]['state'], 'reference')

    def test_unknown_overlay_key_is_rejected(self):
        self.overlay.write_text(json.dumps(dict(project={'report': 'D:/workspace/report'})))
        with self.assertRaises(ValueError):
            module.load_config(self.base)

    def test_entry_without_name_is_rejected(self):
        self.overlay.write_text(json.dumps(dict(skills=[dict(state='active', scope='global')])))
        with self.assertRaises(ValueError):
            module.load_config(self.base)

    def test_other_machine_reports_nothing_for_overlay_only_skill(self):
        """没有本机覆盖的主干配置，不应因缺失项目根或来源而产生 MISSING 噪音。"""
        other = self.root/'other'
        other.mkdir()
        (other/'skill-policy.json').write_text(self.base.read_text())
        self.overlay.write_text(json.dumps(dict(
            skills=[dict(name='beta', state='active', scope='report', source='project:report/.agents/skills/beta')])))
        config = module.load_config(other/'skill-policy.json')
        rows = module.Manager(Path(self.temp.name), config, False, self.root).run()
        self.assertFalse(any('beta' in row['path'] or 'report' in row['path'] for row in rows))
        self.assertFalse(any(row['status'] == 'MISSING' and 'beta' in row['detail'] for row in rows))


if __name__ == '__main__':
    unittest.main()
