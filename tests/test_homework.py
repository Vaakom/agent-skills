"""Validate actual report preservation and escaping using synthetic homework."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from save_homework import save


class HomeworkTests(unittest.TestCase):
    def test_published_example(self):
        examples = Path(__file__).resolve().parents[1] / 'mesh-homework/examples'
        data = json.loads((examples / 'week.json').read_text('utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            target = save(data, folder)
            self.assertEqual(target.name, 'Homework_2026-12-28_2027-01-03.md')
            def stable(path):
                return [line for line in path.read_text('utf-8').splitlines()
                        if not line.startswith('**Собрано:**')]
            self.assertEqual(stable(target), stable(examples / 'week.md'))

    def test_preserve_foreign_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            target = save(data, folder)
            partial = target.with_name(target.stem + '_partial.md')
            partial.write_text(target.read_text('utf-8').replace('Synthetic child', 'Other'), 'utf-8')
            original = partial.read_bytes()
            data['complete'] = False
            with self.assertRaisesRegex(ValueError, 'another child'):
                save(data, folder)
            self.assertEqual(original, partial.read_bytes())

    def test_incomplete_cards_and_images(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            data['complete'] = False
            data['tasks'][0]['text'] = '![image](https://example.org/a)'
            report = save(data, folder).read_text('utf-8')
            self.assertIn('полноту заданий подтвердить не удалось', report)
            self.assertNotIn('![', report)
            self.assertIn('&#91;image&#93;', report)

    def test_sensitive_links_keep_titles_only(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            urls = ['https://user@example.org/a', 'https://example.org/?token=test',
                    'https://example.org/?X-Amz-Signature=test', 'https://example.org/#access_token=test']
            data['tasks'][0]['materials'] = [{'title': 'Worksheet', 'url': url} for url in urls]
            report = save(data, folder).read_text('utf-8')
            self.assertEqual(report.count('Worksheet'), len(urls))
            self.assertNotIn('example.org', report)

    def test_legacy_profile_header(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            data['child'] = 'Profile [A]'
            target = save(data, folder)
            target.write_text(target.read_text('utf-8').replace('&#91;A&#93;', '[A]'), 'utf-8')
            self.assertEqual(save(data, folder), target)
            self.assertEqual(len(list(Path(folder).glob('*.bak'))), 1)

    def data(self):
        return {'child': 'Synthetic child', 'week_start': '2026-10-19',
                'checked_days': ['2026-10-' + str(day) for day in range(19, 26)],
                'complete': True, 'tasks': [
                    {'due': '2026-10-20', 'subject': 'Math', 'text': 'Read | <example>',
                     'materials': [{'title': 'Book [1]', 'url': 'https://example.com/book'}]}]}

    def test_partial_cannot_replace_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            target = save(data, folder)
            original = target.read_bytes()
            partial = copy.deepcopy(data)
            partial.update(complete=False, checked_days=['2026-10-20'])
            result = save(partial, folder)
            self.assertNotEqual(target, result)
            self.assertEqual(target.read_bytes(), original)
            self.assertIn('&#124;', target.read_text('utf-8'))
            self.assertIn('&lt;example&gt;', target.read_text('utf-8'))

    def test_cross_child_and_incomplete_complete_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            data = self.data()
            save(data, folder)
            data['child'] = 'Another synthetic child'
            with self.assertRaises(ValueError):
                save(data, folder)
            data = self.data()
            data['checked_days'] = ['2026-10-20']
            with self.assertRaises(ValueError):
                save(data, folder)
