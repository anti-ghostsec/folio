"""The page may only reach files it was handed a token for.

Run from the repository root:  python3 -m unittest discover -s tests
"""
import contextlib
import os
import re
import signal
import stat
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import gi
    gi.require_version('Gtk', '4.0')
    gi.require_version('WebKit', '6.0')
    HAVE_GTK = True
except (ImportError, ValueError):
    # No GTK here (a build machine): the file handling is plain Python and
    # is tested all the same, with empty stand-ins for the toolkit.
    HAVE_GTK = False

    class _Namespace(type):
        """Stands in for Gtk, Gdk, ...: any name in it is an empty class."""
        def __getattr__(cls, name):
            if name.startswith('__'):
                raise AttributeError(name)
            value = type(name, (), {})
            setattr(cls, name, value)
            return value

    gi = types.ModuleType('gi')
    gi.require_version = lambda *a: None
    gi.repository = types.ModuleType('gi.repository')
    for _name in ('Gdk', 'Gio', 'GLib', 'Gtk', 'WebKit'):
        setattr(gi.repository, _name, _Namespace(_name, (), {}))
    gi.repository.GLib.get_user_config_dir = staticmethod(tempfile.gettempdir)
    sys.modules['gi'] = gi
    sys.modules['gi.repository'] = gi.repository

import folio  # noqa: E402


def window():
    """Just enough of the window for the bridge commands to run."""
    w = types.SimpleNamespace(docs=folio.Documents(), text_args=folio.FolioWindow.text_args)
    w.save_as = lambda *a: folio.FolioWindow.save_as(w, *a)
    return w


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.opened = self.dir / 'opened.txt'
        self.opened.write_text('opened\n')
        self.other = self.dir / 'other.txt'
        self.other.write_text('private\n')
        self.w = window()

    def cmd(self, name, **args):
        return getattr(folio.FolioWindow, 'cmd_' + name)(self.w, args, None)

    # ---- writing ----

    def test_save_to_a_path_is_refused(self):
        r = self.cmd('save', path=str(self.other), content='overwritten')
        self.assertIn('error', r)
        self.assertEqual(self.other.read_text(), 'private\n')

    def test_a_path_is_not_a_token(self):
        self.w.docs.open(str(self.opened))
        for guess in (str(self.other), str(self.opened), '', None, 0, ['x'], {'a': 1}):
            r = self.cmd('save', doc=guess, content='overwritten')
            self.assertIn('error', r, guess)
        self.assertEqual(self.other.read_text(), 'private\n')
        self.assertEqual(self.opened.read_text(), 'opened\n')

    def test_save_new_file_needs_the_dialog(self):
        target = self.dir / 'new.txt'
        self.assertIn('error', self.cmd('save', path=str(target), doc=str(target), content='x'))
        self.assertFalse(target.exists())

    def test_save_writes_the_opened_document(self):
        f = self.w.docs.open(str(self.opened))
        r = self.cmd('save', doc=f['doc'], content='changed\n')
        self.assertNotIn('error', r)
        self.assertEqual(self.opened.read_text(), 'changed\n')
        self.assertEqual(self.other.read_text(), 'private\n')

    def test_save_ignores_a_path_sent_with_the_token(self):
        f = self.w.docs.open(str(self.opened))
        self.cmd('save', doc=f['doc'], path=str(self.other), content='changed\n')
        self.assertEqual(self.opened.read_text(), 'changed\n')
        self.assertEqual(self.other.read_text(), 'private\n')

    def test_save_keeps_line_endings_and_mode(self):
        self.opened.write_bytes(b'a\r\nb\r\n')
        os.chmod(self.opened, 0o640)
        f = self.w.docs.open(str(self.opened))
        self.assertEqual(f['eol'], '\r\n')
        self.cmd('save', doc=f['doc'], content='a\nb\nc\n', eol=f['eol'], encoding=f['encoding'])
        self.assertEqual(self.opened.read_bytes(), b'a\r\nb\r\nc\r\n')
        self.assertEqual(stat.S_IMODE(self.opened.stat().st_mode), 0o640)

    def test_save_as_result_can_be_saved_again(self):
        target = self.dir / 'copy.txt'
        r = self.w.save_as(str(target), 'one\n', '\n', 'utf-8')
        self.assertEqual(r['path'], str(target))
        self.assertNotIn('error', self.cmd('save', doc=r['doc'], content='two\n'))
        self.assertEqual(target.read_text(), 'two\n')

    def test_closed_document_can_no_longer_be_written(self):
        f = self.w.docs.open(str(self.opened))
        self.cmd('close', doc=f['doc'])
        self.assertIn('error', self.cmd('save', doc=f['doc'], content='late'))
        self.assertEqual(self.opened.read_text(), 'opened\n')

    def test_each_opening_has_its_own_token(self):
        a = self.w.docs.open(str(self.opened))
        b = self.w.docs.open(str(self.opened))
        self.assertNotEqual(a['doc'], b['doc'])
        self.cmd('close', doc=b['doc'])
        self.assertNotIn('error', self.cmd('save', doc=a['doc'], content='still open\n'))

    # ---- reading ----

    def test_there_is_no_read_by_path(self):
        self.assertFalse(hasattr(folio.FolioWindow, 'cmd_read'))

    def test_reload_by_path_is_refused(self):
        for args in ({'path': str(self.other)}, {'paths': [str(self.other)]}, {'doc': str(self.other)}):
            r = self.cmd('reload', **args)
            self.assertIn('error', r)
            self.assertNotIn('content', r)

    def test_reload_reads_the_opened_document(self):
        f = self.w.docs.open(str(self.opened))
        self.opened.write_text('changed outside\n')
        self.assertEqual(self.cmd('reload', doc=f['doc'])['content'], 'changed outside\n')

    def test_stat_tells_nothing_about_other_files(self):
        f = self.w.docs.open(str(self.opened))
        r = self.cmd('stat', docs=[f['doc'], str(self.other), None, 7], paths=[str(self.other)])
        self.assertEqual(list(r), [f['doc']])
        self.assertIsInstance(r[f['doc']], str)

    def test_a_file_that_cannot_be_read_gets_no_token(self):
        f = self.w.docs.open(str(self.dir / 'missing.txt'))
        self.assertIn('error', f)
        self.assertNotIn('doc', f)
        self.assertEqual(self.w.docs.paths, {})

    def test_command_line_files_get_tokens(self):
        self.w.pending_files = [str(self.opened)]
        self.w.settings = {'theme': 'ink', '_window': {'w': 1}}
        r = self.cmd('init')
        self.assertEqual(r['files'][0]['content'], 'opened\n')
        self.assertEqual(self.w.docs.path(r['files'][0]['doc']), str(self.opened))
        self.assertEqual(r['settings'], {'theme': 'ink'})

    # ---- what isn't a text file ----

    @contextlib.contextmanager
    def time_limit(self, seconds):
        """Fails the test instead of hanging the run."""
        def stuck(*a):
            raise TimeoutError(f'still waiting after {seconds} s')
        old = signal.signal(signal.SIGALRM, stuck)
        signal.alarm(seconds)
        try:
            yield
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'needs named pipes')
    def test_a_named_pipe_is_refused_without_waiting(self):
        pipe = self.dir / 'pipe'
        os.mkfifo(pipe)
        with self.time_limit(5):
            f = self.w.docs.open(str(pipe))
        self.assertEqual(f['error'], 'pipe is not a regular file')
        self.assertNotIn('doc', f)

    @unittest.skipUnless(os.path.exists('/dev/null'), 'needs /dev/null')
    def test_a_device_is_refused(self):
        # A device's size reads as 0, so a size limit alone never stops the
        # read: /dev/zero would fill the memory. /dev/null shows the same
        # refusal without that risk if this ever breaks.
        f = self.w.docs.open('/dev/null')
        self.assertEqual(f['error'], 'null is not a regular file')
        self.assertNotIn('doc', f)

    def test_a_folder_or_a_large_file_is_refused(self):
        self.assertEqual(self.w.docs.open(str(self.dir))['error'], f'{self.dir.name} is a folder')
        with self.assertRaises(folio.Refused):
            folio.read_regular(str(self.opened), limit=3)

    # ---- changes made by someone else ----

    @staticmethod
    def base(f):
        return {'stamp': f['stamp'], 'digest': f['digest']}

    def test_save_asks_before_overwriting_a_change_on_disk(self):
        f = self.w.docs.open(str(self.opened))
        self.opened.write_text('a colleague saved this\n')
        r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f))
        self.assertEqual(r, {'conflict': True})
        self.assertEqual(self.opened.read_text(), 'a colleague saved this\n')
        r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f), overwrite=True)
        self.assertNotIn('error', r)
        self.assertEqual(self.opened.read_text(), 'mine\n')

    def test_a_touch_is_not_a_change(self):
        f = self.w.docs.open(str(self.opened))
        os.utime(self.opened, ns=(1, 1))
        r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f))
        self.assertNotIn('conflict', r)
        self.assertEqual(self.opened.read_text(), 'mine\n')

    def test_a_deleted_file_is_written_again(self):
        f = self.w.docs.open(str(self.opened))
        self.opened.unlink()
        r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f))
        self.assertNotIn('conflict', r)
        self.assertEqual(self.opened.read_text(), 'mine\n')

    def test_each_save_is_checked_against_the_last_one(self):
        f = self.w.docs.open(str(self.opened))
        first = self.cmd('save', doc=f['doc'], content='one\n', base=self.base(f))
        second = self.cmd('save', doc=f['doc'], content='two\n', base=self.base(first))
        self.assertNotIn('conflict', second)
        # The baseline from before the first save is out of date now.
        self.assertEqual(self.cmd('save', doc=f['doc'], content='three\n', base=self.base(f)), {'conflict': True})
        self.assertEqual(self.opened.read_text(), 'two\n')

    def test_an_old_time_put_back_is_still_a_change(self):
        f = self.w.docs.open(str(self.opened))
        before = self.opened.stat()
        time.sleep(0.05)
        self.opened.write_text('OPENED\n')  # the same size
        os.utime(self.opened, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertNotEqual(self.cmd('stat', docs=[f['doc']])[f['doc']], f['stamp'])
        self.assertEqual(self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f)), {'conflict': True})

    def test_a_write_just_after_the_read_is_not_the_baseline(self):
        real, done = folio.read_regular, []

        def read_then_change(path, *a, **k):
            result = real(path, *a, **k)
            if not done:
                done.append(True)
                Path(path).write_text('changed while it opened\n')
            return result

        with mock.patch.object(folio, 'read_regular', read_then_change):
            f = self.w.docs.open(str(self.opened))
        self.assertEqual(f['content'], 'opened\n')
        self.assertNotEqual(self.cmd('stat', docs=[f['doc']])[f['doc']], f['stamp'])

    def test_save_reports_the_file_it_left(self):
        f = self.w.docs.open(str(self.opened))
        r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f))
        self.assertEqual(self.cmd('stat', docs=[f['doc']])[f['doc']], r['stamp'])

    def test_a_write_just_after_a_save_is_noticed(self):
        f = self.w.docs.open(str(self.opened))
        real = folio.write_atomic

        def write_then_overwrite(path, data, mode=None):
            real(path, data, mode)
            Path(path).write_text('someone else\n')

        with mock.patch.object(folio, 'write_atomic', write_then_overwrite):
            r = self.cmd('save', doc=f['doc'], content='mine\n', base=self.base(f))
        self.assertNotEqual(self.cmd('stat', docs=[f['doc']])[f['doc']], r['stamp'])
        self.assertEqual(self.cmd('save', doc=f['doc'], content='mine again\n', base=self.base(r)),
                         {'conflict': True})

    # ---- everything else the page can send ----

    def test_only_expected_commands_exist(self):
        cmds = sorted(n[4:] for n in dir(folio.FolioWindow) if n.startswith('cmd_'))
        self.assertEqual(cmds, ['close', 'fullscreen', 'init', 'open', 'quit', 'reload', 'save', 'saveAs',
                                'saveSettings', 'setTheme', 'setTitle', 'stat'])

    def test_settings_are_plain_values(self):
        got = folio.clean_settings({'theme': 'ink', 'fontSize': 19, 'fade': True, 'lineHeight': 1.7,
                                    '_window': {'w': 1}, 'nested': {'a': 1}, 'list': [1],
                                    'long': 'x' * 5000, 3: 'x'})
        self.assertEqual(got, {'theme': 'ink', 'fontSize': 19, 'fade': True, 'lineHeight': 1.7})
        self.assertEqual(folio.clean_settings('nope'), {})

    @unittest.skipUnless(HAVE_GTK, 'needs GTK')
    def test_theme_colours_cannot_carry_css(self):
        self.assertEqual(folio.css_colour('#102030', '#000'), 'rgb(16,32,48)')
        bad = 'red; } window { background: url("file:///etc/passwd"); '
        self.assertEqual(folio.css_colour(bad, '#000'), '#000')
        self.assertEqual(folio.css_colour(None, '#000'), '#000')


class PageTest(unittest.TestCase):
    """The page's side: it sends tokens, and loads nothing but its own files."""

    def setUp(self):
        self.app = (ROOT / 'ui' / 'app.js').read_text(encoding='utf-8')
        self.html = (ROOT / 'ui' / 'index.html').read_text(encoding='utf-8')

    def test_page_sends_no_paths(self):
        for m in re.finditer(r"\bcall\('(\w+)',\s*\{([^}]*)\}", self.app):
            keys = re.findall(r'(\w+)\s*(?::|,|$)', m.group(2))
            for key in ('path', 'paths', 'dir'):
                self.assertNotIn(key, keys, m.group(0))
        self.assertNotIn("call('read'", self.app)

    def test_a_save_carries_the_baseline(self):
        # Without it the host can't tell that someone else changed the file.
        saves = re.findall(r"\bcall\('save',\s*\{([^}]*)\}", self.app)
        self.assertTrue(saves)
        self.assertTrue(any(re.search(r'\bbase\b', s) for s in saves))

    def test_policy_is_strict(self):
        m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', self.html)
        self.assertTrue(m, 'no content security policy')
        policy = dict(p.strip().split(' ', 1) for p in m.group(1).split(';') if p.strip())
        self.assertEqual(policy['default-src'], "'none'")
        for src in ('script-src', 'style-src', 'font-src'):
            self.assertEqual(policy[src], "'self'")
        for word in ('unsafe', 'http', '*', 'data:', 'blob:'):
            self.assertNotIn(word, m.group(1))
        # It has to come before anything the page loads.
        self.assertLess(m.start(), self.html.index('<link'))

    def test_nothing_inline_or_remote(self):
        self.assertNotRegex(self.html, r'<script(?![^>]*\bsrc=)')
        self.assertNotRegex(self.html, r'<style\b')
        self.assertNotRegex(self.html, r'\sstyle\s*=')
        self.assertNotRegex(self.html, r'\son\w+\s*=')
        self.assertNotRegex(self.html, r'(src|href)="(https?:)?//')
        for name in ('app.js', 'markdown.js', 'highlight.js'):
            js = (ROOT / 'ui' / name).read_text(encoding='utf-8')
            self.assertNotRegex(js, r'[\s"\'`]style\s*=\s*["\'\\$]', name)
            self.assertNotRegex(js, r'\beval\(|new Function\(', name)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.yml = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')

    def test_actions_are_pinned_to_commits(self):
        uses = re.findall(r'^\s*-?\s*uses:\s*(\S+)', self.yml, re.M)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r'@[0-9a-f]{40}$', u)

    def test_signing_only_from_main(self):
        job = self.yml[self.yml.index('\njobs:'):self.yml.index('\n    steps:')]
        self.assertIn("\n    if: github.ref == 'refs/heads/main'\n", job)
        self.assertIn('\n    environment: release\n', job)


if __name__ == '__main__':
    unittest.main()
