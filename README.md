# Folio

A quiet text editor for Linux, made for writing first and code second. It is a small GTK 4 app with the editor drawn in WebKit, dark by default, and it forgets what you opened when you close it.

## What it does

- A centred writing column, four themes and three bundled typefaces
- Spell check, word count, Markdown highlighting and a read-only preview
- Focus mode and typewriter scrolling
- Syntax colours for about 15 languages, line numbers and the usual editing keys
- Tabs, find and replace with regex, and safe saves that keep line endings and encoding

Folio writes only its own settings file. It keeps no list of recent files, has no network access and never checks for updates.

## Run

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
python3 folio.py [FILE ...]
./install.sh    # adds it to the app menu; --uninstall removes it
```

Tests: `python3 -m unittest discover -s tests`

## Shortcuts

| | |
| --- | --- |
| New, open, save, save as | Ctrl+N, Ctrl+O, Ctrl+S, Ctrl+Shift+S |
| Find, replace | Ctrl+F, Ctrl+H |
| Focus mode, full screen | Ctrl+Shift+F, F11 |
| Markdown preview | Ctrl+Shift+M |
| Settings | Ctrl+, |

## License

MIT. The bundled fonts are under the SIL Open Font License 1.1 ([ui/fonts/licenses](ui/fonts/licenses)).
