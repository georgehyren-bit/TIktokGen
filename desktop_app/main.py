
from __future__ import annotations

import datetime
import os
import shutil
import sys
import threading
import traceback
from pathlib import Path

import ttkbootstrap as tb
from ttkbootstrap.constants import BOTH, END, LEFT, RIGHT, X, Y
from tkinter import PhotoImage, filedialog, messagebox

from tiktokvideogen import db, paths, settings, storage
from tiktokvideogen.generator import GenerateOptions, generate_video, render_intro_preview
from tiktokvideogen.updater import download_installer, fetch_latest_release, is_newer, run_installer
from tiktokvideogen.version import APP_VERSION, GITHUB_REPO


def _log_exception(context: str, exc: BaseException) -> None:
    try:
        log_dir = paths.app_data_dir() / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / 'app.log'
        ts = datetime.datetime.now().isoformat(timespec='seconds')
        tb = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        with log_path.open('a', encoding='utf-8', errors='ignore') as f:
            f.write(f'[{ts}] {context}\n{tb}\n')
    except Exception:
        pass


class App(tb.Window):
    def __init__(self) -> None:
        super().__init__(themename='darkly')
        self.title(f'TikTokVideoGen v{APP_VERSION}')
        self.geometry('1120x720')

        paths.ensure_dirs()
        db.init_db()

        self.current_output: Path | None = None

        root = tb.Frame(self, padding=12)
        root.pack(fill=BOTH, expand=True)

        sidebar = tb.Frame(root, width=200)
        sidebar.pack(side=LEFT, fill=Y)

        main = tb.Frame(root)
        main.pack(side=LEFT, fill=BOTH, expand=True, padx=(12, 0))

        tb.Label(sidebar, text='TikTokVideoGen', font=('Segoe UI', 14, 'bold')).pack(fill=X, pady=(0, 12))

        self.pages: dict[str, tb.Frame] = {
            'music': MusicPage(main, self),
            'intros': IntrosPage(main, self),
            'images': ImagesPage(main, self),
            'create': CreatePage(main, self),
            'temp_create': TempCreatePage(main, self),
        }

        def nav(title: str, key: str) -> None:
            tb.Button(sidebar, text=title, bootstyle='secondary', command=lambda: self.show_page(key)).pack(
                fill=X, pady=6
            )

        nav('Create Video', 'create')
        nav('Temporary Generator', 'temp_create')
        tb.Button(sidebar, text='Check for Updates', bootstyle='info', command=self.check_for_updates).pack(
            fill=X, pady=(18, 6)
        )
        nav('Music', 'music')
        nav('Intros', 'intros')
        nav('Images', 'images')

        for p in self.pages.values():
            p.pack_forget()

        self.show_page('create')

    def show_page(self, key: str) -> None:
        for k, p in self.pages.items():
            if k == key:
                p.pack(fill=BOTH, expand=True)
            else:
                p.pack_forget()

        page = self.pages.get(key)
        if page is not None and hasattr(page, 'refresh'):
            try:
                getattr(page, 'refresh')()
            except Exception as e:
                _log_exception(f'page.refresh failed: {key}', e)
                messagebox.showerror('Error', f'An error occurred while loading this page:\n\n{e}')

    def check_for_updates(self) -> None:
        if not messagebox.askyesno('Update', 'Check GitHub Releases for updates now?'):
            return

        def work() -> None:
            try:
                rel = fetch_latest_release(GITHUB_REPO)
                if not is_newer(rel.version, APP_VERSION):
                    self.after(0, lambda: messagebox.showinfo('Update', f'You are up to date. (v{APP_VERSION})'))
                    return

                def prompt_install() -> None:
                    ok = messagebox.askyesno(
                        'Update Available',
                        f'New version available: v{rel.version}\n\nDownload and install now?',
                    )
                    if not ok:
                        return

                    def dl_work() -> None:
                        try:
                            installer = download_installer(rel.asset_url)
                            run_installer(installer)
                            self.after(
                                0,
                                lambda: messagebox.showinfo(
                                    'Update',
                                    'Installer started. Close the app if prompted, then re-open after install finishes.',
                                ),
                            )
                        except Exception as e:
                            _log_exception('update download/install failed', e)
                            self.after(0, lambda: messagebox.showerror('Update failed', str(e)))

                    threading.Thread(target=dl_work, daemon=True).start()

                self.after(0, prompt_install)
            except Exception as e:
                _log_exception('update check failed', e)
                self.after(0, lambda: messagebox.showerror('Update failed', str(e)))

        threading.Thread(target=work, daemon=True).start()


class _Tree(tb.Frame):
    def __init__(
        self,
        parent: tb.Frame,
        *,
        columns: tuple[str, ...],
        headings: tuple[str, ...],
        widths: tuple[int, ...],
        height: int = 16,
    ) -> None:
        super().__init__(parent)
        self.tree = tb.Treeview(self, columns=columns, show='headings', height=height)
        for col, head, w in zip(columns, headings, widths, strict=False):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=w)

        vsb = tb.Scrollbar(self, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)

        self.tree.pack(side=LEFT, fill=BOTH, expand=True)
        vsb.pack(side=RIGHT, fill=Y)


class MusicPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.items: dict[str, db.MusicAsset] = {}
        self.beat_var = tb.StringVar(value='8')

        tb.Label(self, text='Music', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import MP3', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Label(actions, text='Beat drop (s):').pack(side=LEFT, padx=(12, 6))
        tb.Entry(actions, textvariable=self.beat_var, width=10).pack(side=LEFT)
        tb.Button(actions, text='Update Selected', bootstyle='info', command=self.on_update).pack(side=LEFT, padx=8)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        self.tree_wrap = _Tree(
            self,
            columns=('filename', 'beat'),
            headings=('Filename', 'Beat drop'),
            widths=(700, 120),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def refresh(self) -> None:
        self.items = {m.id: m for m in db.list_music()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for m in self.items.values():
            t.insert('', END, iid=m.id, values=(m.filename, m.beat_drop_time if m.beat_drop_time is not None else ''))

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        m = self.items.get(sel[0])
        if not m:
            return
        self.beat_var.set('' if m.beat_drop_time is None else str(m.beat_drop_time))

    def on_import(self) -> None:
        fp = filedialog.askopenfilename(
            title='Select audio',
            filetypes=[('Audio', '*.mp3;*.wav;*.m4a'), ('All files', '*.*')],
        )
        if not fp:
            return

        try:
            beat = None
            raw = self.beat_var.get().strip()
            if raw:
                beat = float(raw)

            dest = storage.import_asset(fp, kind='music')
            db.add_music(filename=Path(fp).name, stored_path=str(dest), beat_drop_time=beat)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_update(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return

        try:
            beat = None
            raw = self.beat_var.get().strip()
            if raw:
                beat = float(raw)
            db.update_music_beat_drop(sel[0], beat)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Update failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected music?'):
            return

        for iid in sel:
            m = self.items.get(iid)
            if m:
                storage.delete_file(m.stored_path)
            db.delete_music(iid)

        self.refresh()


class IntrosPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.IntroAsset] = {}

        tb.Label(self, text='Intros', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import MP4', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        self.tree_wrap = _Tree(
            self,
            columns=('filename',),
            headings=('Filename',),
            widths=(860,),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)

        self.refresh()

    def refresh(self) -> None:
        self.items = {i.id: i for i in db.list_intros()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for it in self.items.values():
            t.insert('', END, iid=it.id, values=(it.filename,))

    def on_import(self) -> None:
        fp = filedialog.askopenfilename(
            title='Select intro video',
            filetypes=[('Video', '*.mp4;*.mov;*.mkv'), ('All files', '*.*')],
        )
        if not fp:
            return

        try:
            dest = storage.import_asset(fp, kind='intros')
            db.add_intro(filename=Path(fp).name, stored_path=str(dest))
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected intros?'):
            return

        for iid in sel:
            it = self.items.get(iid)
            if it:
                storage.delete_file(it.stored_path)
            db.delete_intro(iid)

        self.refresh()


class ImagesPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.ImageAsset] = {}

        self.tags_var = tb.StringVar(value='')

        tb.Label(self, text='Images', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import Images', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Label(actions, text='Tags:').pack(side=LEFT, padx=(12, 6))
        tb.Entry(actions, textvariable=self.tags_var, width=42).pack(side=LEFT)
        tb.Button(actions, text='Update Selected', bootstyle='info', command=self.on_update).pack(side=LEFT, padx=8)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        self.tree_wrap = _Tree(
            self,
            columns=('filename', 'tags'),
            headings=('Filename', 'Tags'),
            widths=(560, 300),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def refresh(self) -> None:
        self.items = {i.id: i for i in db.list_images()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for it in self.items.values():
            t.insert('', END, iid=it.id, values=(it.filename, it.tags or ''))

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        it = self.items.get(sel[0])
        if not it:
            return
        self.tags_var.set(it.tags or '')

    def on_import(self) -> None:
        fps = filedialog.askopenfilenames(
            title='Select images',
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        tags = self.tags_var.get().strip() or None

        try:
            for fp in fps:
                dest = storage.import_asset(fp, kind='images')
                db.add_image(filename=Path(fp).name, stored_path=str(dest), tags=tags)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_update(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return

        try:
            tags = self.tags_var.get().strip() or None
            db.update_image_tags(sel[0], tags)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Update failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected images?'):
            return

        for iid in sel:
            it = self.items.get(iid)
            if it:
                storage.delete_file(it.stored_path)
            db.delete_image(iid)

        self.refresh()


class CreatePage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.category_var = tb.StringVar(value='Random')
        self.music_var = tb.StringVar(value='Random')
        self.intro_var = tb.StringVar(value='Random')

        self.hook_size_var = tb.StringVar(value='84')
        self.edition_size_var = tb.StringVar(value='72')
        self.stroke_var = tb.StringVar(value='8')

        self.image_count_var = tb.StringVar(value='3')
        self.ordered_image_paths: list[str] = []
        self._ordered_drag_iid: str | None = None

        self._preview_photo: PhotoImage | None = None

        self.music_map: dict[str, str] = {}
        self.intro_map: dict[str, str] = {}

        tb.Label(self, text='Create Video', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        body = tb.Frame(self)
        body.pack(fill=BOTH, expand=True)

        left = tb.Frame(body)
        left.pack(side=LEFT, fill=BOTH, expand=True)

        right = tb.Frame(body, width=420)
        right.pack(side=LEFT, fill=Y, padx=(12, 0))
        right.pack_propagate(False)

        form = tb.Frame(left)
        form.pack(fill=X)

        def row(label: str, widget: tb.Widget) -> tb.Frame:
            r = tb.Frame(form)
            r.pack(fill=X, pady=6)
            tb.Label(r, text=label, width=18).pack(side=LEFT)
            widget.pack(side=LEFT, fill=X, expand=True)
            return r

        ordered_wrap = tb.Frame(form)
        self.ordered_tree = tb.Treeview(
            ordered_wrap,
            columns=('idx', 'file'),
            show='headings',
            height=6,
            selectmode='extended',
        )
        self.ordered_tree.heading('idx', text='#')
        self.ordered_tree.heading('file', text='File')
        self.ordered_tree.column('idx', width=40, stretch=False, anchor='center')
        self.ordered_tree.column('file', width=660)

        self.ordered_tree.bind('<ButtonPress-1>', self._on_ordered_drag_start, add=True)
        self.ordered_tree.bind('<ButtonRelease-1>', self._on_ordered_drag_end, add=True)

        ordered_vsb = tb.Scrollbar(ordered_wrap, orient='vertical', command=self.ordered_tree.yview)
        self.ordered_tree.configure(yscrollcommand=ordered_vsb.set)

        ordered_btns = tb.Frame(ordered_wrap)
        tb.Button(ordered_btns, text='Add...', bootstyle='secondary', command=self.add_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Remove', bootstyle='danger', command=self.remove_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Up', bootstyle='secondary', command=self.move_ordered_image_up).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Down', bootstyle='secondary', command=self.move_ordered_image_down).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Clear', bootstyle='warning', command=self.clear_ordered_images).pack(
            fill=X, pady=2
        )

        self.ordered_tree.pack(side=LEFT, fill=BOTH, expand=True)
        ordered_vsb.pack(side=LEFT, fill=Y)
        ordered_btns.pack(side=LEFT, fill=Y, padx=8)
        row('Ordered Images', ordered_wrap)

        self.category_combo = tb.Combobox(form, textvariable=self.category_var, values=['Random'])
        row('Category', self.category_combo)

        self.music_combo = tb.Combobox(form, textvariable=self.music_var, values=['Random'])
        row('Music', self.music_combo)

        self.intro_combo = tb.Combobox(form, textvariable=self.intro_var, values=['Random'])
        row('Intro', self.intro_combo)

        self.hook_text = tb.Text(form, height=3)
        self.hook_text.insert('1.0', 'Wallpapers You Will\nDie For')
        row('Hook Text', self.hook_text)

        self.edition_text = tb.Text(form, height=2)
        row('Edition Text', self.edition_text)

        sizes = tb.Frame(form)
        sizes.pack(fill=X, pady=6)
        tb.Label(sizes, text='Hook Size', width=18).pack(side=LEFT)
        tb.Entry(sizes, textvariable=self.hook_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Edition Size').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.edition_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Stroke').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.stroke_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Images').pack(side=LEFT, padx=(12, 6))
        tb.Combobox(
            sizes,
            textvariable=self.image_count_var,
            values=[str(i) for i in range(3, 16)],
            width=6,
            state='readonly',
        ).pack(side=LEFT)

        actions = tb.Frame(left)
        actions.pack(fill=X, pady=14)

        self.preview_btn = tb.Button(actions, text='Preview', bootstyle='info', command=self.on_preview)
        self.preview_btn.pack(side=LEFT)
        self.generate_btn = tb.Button(actions, text='Generate', bootstyle='success', command=self.on_generate)
        self.generate_btn.pack(side=LEFT, padx=8)
        tb.Button(actions, text='Open Output Folder', bootstyle='secondary', command=self.open_output_folder).pack(
            side=LEFT, padx=10
        )
        tb.Button(actions, text='Open Video', bootstyle='secondary', command=self.open_video).pack(side=LEFT)
        tb.Button(actions, text='Export...', bootstyle='primary', command=self.export_video).pack(side=LEFT, padx=10)

        self.status_var = tb.StringVar(value='Ready')
        tb.Label(left, textvariable=self.status_var).pack(fill=X)

        self.preview_wrap = tb.Frame(right)
        self.preview_wrap.pack(fill=BOTH, expand=True)
        tb.Label(self.preview_wrap, text='Preview', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.preview_img_label = tb.Label(
            self.preview_wrap,
            text='Click Preview to render the first frame.',
            anchor='center',
        )
        self.preview_img_label.pack(fill=BOTH, expand=True)

        self.refresh()
        self.refresh_ordered_images_view()

    def refresh(self) -> None:
        cats = ['Random'] + db.distinct_categories()
        self.category_combo.configure(values=cats)
        if self.category_var.get() not in cats:
            self.category_var.set(cats[0] if cats else 'Random')

        self.music_map = {}
        music_vals = ['Random']
        for m in db.list_music():
            label = f"{m.filename} ({m.id[:8]})"
            self.music_map[label] = m.id
            music_vals.append(label)
        self.music_combo.configure(values=music_vals)
        if self.music_var.get() not in music_vals:
            self.music_var.set('Random')

        self.intro_map = {}
        intro_vals = ['Random']
        for it in db.list_intros():
            label = f"{it.filename} ({it.id[:8]})"
            self.intro_map[label] = it.id
            intro_vals.append(label)
        self.intro_combo.configure(values=intro_vals)
        if self.intro_var.get() not in intro_vals:
            self.intro_var.set('Random')

    def refresh_ordered_images_view(self) -> None:
        try:
            t = self.ordered_tree
        except Exception:
            return

        for item in t.get_children():
            t.delete(item)

        for i, p in enumerate(self.ordered_image_paths, start=1):
            try:
                name = Path(p).name
            except Exception:
                name = str(p)
            t.insert('', END, iid=str(i - 1), values=(i, name))

    def _on_ordered_drag_start(self, evt) -> None:
        try:
            iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            iid = ''
        self._ordered_drag_iid = iid or None

    def _on_ordered_drag_end(self, evt) -> None:
        src_iid = self._ordered_drag_iid
        self._ordered_drag_iid = None
        if not src_iid:
            return

        try:
            dst_iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            return
        if not dst_iid or dst_iid == src_iid:
            return

        try:
            src = int(src_iid)
            dst = int(dst_iid)
        except Exception:
            return
        if not (0 <= src < len(self.ordered_image_paths)):
            return

        item = self.ordered_image_paths.pop(src)
        if dst > src:
            dst -= 1
        dst = max(0, min(dst, len(self.ordered_image_paths)))
        self.ordered_image_paths.insert(dst, item)
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(dst))
        except Exception:
            pass

    def add_ordered_images(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.images_dir())
        except Exception:
            initialdir = None

        fps = filedialog.askopenfilenames(
            title='Add images',
            initialdir=initialdir,
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        for fp in fps:
            if fp not in self.ordered_image_paths:
                self.ordered_image_paths.append(fp)

        if len(self.ordered_image_paths) > 15:
            self.ordered_image_paths = self.ordered_image_paths[:15]
            messagebox.showinfo('Images', 'Maximum 15 images. Extra images were ignored.')

        self.refresh_ordered_images_view()

    def remove_ordered_images(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if not sel:
            return

        idxs: list[int] = []
        for s in sel:
            try:
                idxs.append(int(s))
            except Exception:
                continue

        for idx in sorted(set(idxs), reverse=True):
            if 0 <= idx < len(self.ordered_image_paths):
                self.ordered_image_paths.pop(idx)

        self.refresh_ordered_images_view()

    def move_ordered_image_up(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx <= 0 or idx >= len(self.ordered_image_paths):
            return
        self.ordered_image_paths[idx - 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx - 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx - 1))
        except Exception:
            pass

    def move_ordered_image_down(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx < 0 or idx >= len(self.ordered_image_paths) - 1:
            return
        self.ordered_image_paths[idx + 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx + 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx + 1))
        except Exception:
            pass

    def clear_ordered_images(self) -> None:
        self.ordered_image_paths = []
        self.refresh_ordered_images_view()

    def on_preview(self) -> None:
        try:
            self.preview_btn.configure(state='disabled')
        except Exception:
            pass
        self.status_var.set('Rendering preview...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                opts = GenerateOptions(
                    category='random',
                    intro_id=self._selected_intro_id(),
                    intro_path=None,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                )

                png = render_intro_preview(opts)

                def update() -> None:
                    try:
                        photo = PhotoImage(file=str(png))
                        self._preview_photo = photo
                        self.preview_img_label.configure(image=photo, text='')
                        self.status_var.set('Preview ready')
                    except Exception as e:
                        messagebox.showerror('Preview failed', str(e))
                        self.status_var.set('Preview failed')

                self.after(0, update)
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Preview failed', str(e)))
                self.after(0, lambda: self.status_var.set('Preview failed'))
            finally:
                self.after(0, lambda: self.preview_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def _selected_music_id(self) -> str:
        sel = self.music_var.get()
        if sel == 'Random':
            return 'random'
        return self.music_map.get(sel, 'random')

    def _selected_intro_id(self) -> str:
        sel = self.intro_var.get()
        if sel == 'Random':
            return 'random'
        return self.intro_map.get(sel, 'random')

    def on_generate(self) -> None:
        self.generate_btn.configure(state='disabled')
        self.status_var.set('Generating...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                ordered_paths = list(self.ordered_image_paths)
                if ordered_paths:
                    image_paths = ordered_paths[:15]
                else:
                    image_paths = None

                if image_paths is not None and len(image_paths) < 3:
                    raise ValueError('Please select at least 3 images.')

                if image_paths is not None:
                    image_count = len(image_paths)
                else:
                    image_count = int(self.image_count_var.get() or '3')

                cat = (self.category_var.get() or '').strip()
                if not cat or cat.lower() == 'random':
                    cat = 'random'

                opts = GenerateOptions(
                    category=cat,
                    music_id=self._selected_music_id(),
                    intro_id=self._selected_intro_id(),
                    image_paths=image_paths,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                    image_count=image_count,
                )

                out = generate_video(opts)
                self.app.current_output = out
                self.after(0, lambda: self.status_var.set(f'Done: {out}'))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Generate failed', str(e)))
                self.after(0, lambda: self.status_var.set('Failed'))
            finally:
                self.after(0, lambda: self.generate_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def open_output_folder(self) -> None:
        try:
            os.startfile(str(paths.generated_dir()))
        except Exception as e:
            messagebox.showerror('Open folder failed', str(e))

    def open_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Open Video', 'Generate a video first.')
            return
        try:
            os.startfile(str(self.app.current_output))
        except Exception as e:
            messagebox.showerror('Open video failed', str(e))

    def export_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Export', 'Generate a video first.')
            return

        initial = settings.get_last_export_dir()
        dest_dir = filedialog.askdirectory(title='Export to folder', initialdir=str(initial))
        if not dest_dir:
            return

        dest_dir_p = Path(dest_dir)
        try:
            dest_dir_p.mkdir(parents=True, exist_ok=True)
            settings.set_last_export_dir(dest_dir_p)

            src = Path(self.app.current_output)
            dest = dest_dir_p / src.name
            shutil.copyfile(str(src), str(dest))
            messagebox.showinfo('Export', f'Exported to:\n{dest}')
        except Exception as e:
            messagebox.showerror('Export failed', str(e))


class TempCreatePage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.music_path_var = tb.StringVar(value='')
        self.intro_path_var = tb.StringVar(value='')
        self.beat_drop_var = tb.StringVar(value='3.0')

        self.hook_size_var = tb.StringVar(value='84')
        self.edition_size_var = tb.StringVar(value='72')
        self.stroke_var = tb.StringVar(value='8')

        self.ordered_image_paths: list[str] = []
        self._ordered_drag_iid: str | None = None

        self._preview_photo: PhotoImage | None = None

        tb.Label(self, text='Temporary Generator', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        body = tb.Frame(self)
        body.pack(fill=BOTH, expand=True)

        left = tb.Frame(body)
        left.pack(side=LEFT, fill=BOTH, expand=True)

        right = tb.Frame(body, width=420)
        right.pack(side=LEFT, fill=Y, padx=(12, 0))
        right.pack_propagate(False)

        form = tb.Frame(left)
        form.pack(fill=X)

        def row(label: str, widget: tb.Widget) -> tb.Frame:
            r = tb.Frame(form)
            r.pack(fill=X, pady=6)
            tb.Label(r, text=label, width=18).pack(side=LEFT)
            widget.pack(side=LEFT, fill=X, expand=True)
            return r

        music_row = tb.Frame(form)
        tb.Entry(music_row, textvariable=self.music_path_var).pack(side=LEFT, fill=X, expand=True)
        tb.Button(music_row, text='Pick...', bootstyle='secondary', command=self.pick_temp_music).pack(
            side=LEFT, padx=6
        )
        tb.Button(music_row, text='Clear', bootstyle='warning', command=self.clear_temp_music).pack(side=LEFT)
        row('Music', music_row)

        intro_row = tb.Frame(form)
        tb.Entry(intro_row, textvariable=self.intro_path_var).pack(side=LEFT, fill=X, expand=True)
        tb.Button(intro_row, text='Pick...', bootstyle='secondary', command=self.pick_temp_intro).pack(side=LEFT, padx=6)
        tb.Button(intro_row, text='Clear', bootstyle='warning', command=self.clear_temp_intro).pack(side=LEFT)
        row('Intro', intro_row)

        row('Beat Drop (s)', tb.Entry(form, textvariable=self.beat_drop_var, width=12))

        ordered_wrap = tb.Frame(form)
        self.ordered_tree = tb.Treeview(
            ordered_wrap,
            columns=('idx', 'file'),
            show='headings',
            height=8,
            selectmode='extended',
        )
        self.ordered_tree.heading('idx', text='#')
        self.ordered_tree.heading('file', text='File')
        self.ordered_tree.column('idx', width=40, stretch=False, anchor='center')
        self.ordered_tree.column('file', width=660)

        self.ordered_tree.bind('<ButtonPress-1>', self._on_ordered_drag_start, add=True)
        self.ordered_tree.bind('<ButtonRelease-1>', self._on_ordered_drag_end, add=True)

        ordered_vsb = tb.Scrollbar(ordered_wrap, orient='vertical', command=self.ordered_tree.yview)
        self.ordered_tree.configure(yscrollcommand=ordered_vsb.set)

        ordered_btns = tb.Frame(ordered_wrap)
        tb.Button(ordered_btns, text='Add...', bootstyle='secondary', command=self.add_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Remove', bootstyle='danger', command=self.remove_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Up', bootstyle='secondary', command=self.move_ordered_image_up).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Down', bootstyle='secondary', command=self.move_ordered_image_down).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Clear', bootstyle='warning', command=self.clear_ordered_images).pack(
            fill=X, pady=2
        )

        self.ordered_tree.pack(side=LEFT, fill=BOTH, expand=True)
        ordered_vsb.pack(side=LEFT, fill=Y)
        ordered_btns.pack(side=LEFT, fill=Y, padx=8)
        row('Ordered Images', ordered_wrap)

        self.hook_text = tb.Text(form, height=3)
        self.hook_text.insert('1.0', 'Wallpapers You Will\nDie For')
        row('Hook Text', self.hook_text)

        self.edition_text = tb.Text(form, height=2)
        row('Edition Text', self.edition_text)

        sizes = tb.Frame(form)
        sizes.pack(fill=X, pady=6)
        tb.Label(sizes, text='Hook Size', width=18).pack(side=LEFT)
        tb.Entry(sizes, textvariable=self.hook_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Edition Size').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.edition_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Stroke').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.stroke_var, width=8).pack(side=LEFT)

        actions = tb.Frame(left)
        actions.pack(fill=X, pady=14)

        self.preview_btn = tb.Button(actions, text='Preview', bootstyle='info', command=self.on_preview)
        self.preview_btn.pack(side=LEFT)
        self.generate_btn = tb.Button(actions, text='Generate', bootstyle='success', command=self.on_generate)
        self.generate_btn.pack(side=LEFT, padx=8)
        tb.Button(actions, text='Open Output Folder', bootstyle='secondary', command=self.open_output_folder).pack(
            side=LEFT, padx=10
        )
        tb.Button(actions, text='Open Video', bootstyle='secondary', command=self.open_video).pack(side=LEFT)
        tb.Button(actions, text='Export...', bootstyle='primary', command=self.export_video).pack(side=LEFT, padx=10)

        self.status_var = tb.StringVar(value='Ready')
        tb.Label(left, textvariable=self.status_var).pack(fill=X)

        self.preview_wrap = tb.Frame(right)
        self.preview_wrap.pack(fill=BOTH, expand=True)
        tb.Label(self.preview_wrap, text='Preview', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.preview_img_label = tb.Label(
            self.preview_wrap,
            text='Click Preview to render the first frame.',
            anchor='center',
        )
        self.preview_img_label.pack(fill=BOTH, expand=True)

        self.refresh_ordered_images_view()

    def refresh(self) -> None:
        self.refresh_ordered_images_view()

    def pick_temp_music(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.music_dir())
        except Exception:
            initialdir = None

        fp = filedialog.askopenfilename(
            title='Select music',
            initialdir=initialdir,
            filetypes=[('Audio', '*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.music_path_var.set(fp)

    def clear_temp_music(self) -> None:
        self.music_path_var.set('')

    def pick_temp_intro(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.intros_dir())
        except Exception:
            initialdir = None

        fp = filedialog.askopenfilename(
            title='Select intro',
            initialdir=initialdir,
            filetypes=[('Video', '*.mp4;*.mov;*.mkv;*.webm'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.intro_path_var.set(fp)

    def clear_temp_intro(self) -> None:
        self.intro_path_var.set('')

    def refresh_ordered_images_view(self) -> None:
        try:
            t = self.ordered_tree
        except Exception:
            return

        for item in t.get_children():
            t.delete(item)

        for i, p in enumerate(self.ordered_image_paths, start=1):
            try:
                name = Path(p).name
            except Exception:
                name = str(p)
            t.insert('', END, iid=str(i - 1), values=(i, name))

    def _on_ordered_drag_start(self, evt) -> None:
        try:
            iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            iid = ''
        self._ordered_drag_iid = iid or None

    def _on_ordered_drag_end(self, evt) -> None:
        src_iid = self._ordered_drag_iid
        self._ordered_drag_iid = None
        if not src_iid:
            return

        try:
            dst_iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            return
        if not dst_iid or dst_iid == src_iid:
            return

        try:
            src = int(src_iid)
            dst = int(dst_iid)
        except Exception:
            return
        if not (0 <= src < len(self.ordered_image_paths)):
            return

        item = self.ordered_image_paths.pop(src)
        if dst > src:
            dst -= 1
        dst = max(0, min(dst, len(self.ordered_image_paths)))
        self.ordered_image_paths.insert(dst, item)
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(dst))
        except Exception:
            pass

    def add_ordered_images(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.images_dir())
        except Exception:
            initialdir = None

        fps = filedialog.askopenfilenames(
            title='Add images',
            initialdir=initialdir,
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        for fp in fps:
            if fp not in self.ordered_image_paths:
                self.ordered_image_paths.append(fp)

        if len(self.ordered_image_paths) > 15:
            self.ordered_image_paths = self.ordered_image_paths[:15]
            messagebox.showinfo('Images', 'Maximum 15 images. Extra images were ignored.')

        self.refresh_ordered_images_view()

    def remove_ordered_images(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if not sel:
            return

        idxs: list[int] = []
        for s in sel:
            try:
                idxs.append(int(s))
            except Exception:
                continue

        for idx in sorted(set(idxs), reverse=True):
            if 0 <= idx < len(self.ordered_image_paths):
                self.ordered_image_paths.pop(idx)

        self.refresh_ordered_images_view()

    def move_ordered_image_up(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx <= 0 or idx >= len(self.ordered_image_paths):
            return
        self.ordered_image_paths[idx - 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx - 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx - 1))
        except Exception:
            pass

    def move_ordered_image_down(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx < 0 or idx >= len(self.ordered_image_paths) - 1:
            return
        self.ordered_image_paths[idx + 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx + 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx + 1))
        except Exception:
            pass

    def clear_ordered_images(self) -> None:
        self.ordered_image_paths = []
        self.refresh_ordered_images_view()

    def on_preview(self) -> None:
        try:
            self.preview_btn.configure(state='disabled')
        except Exception:
            pass
        self.status_var.set('Rendering preview...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                intro_path = (self.intro_path_var.get() or '').strip() or None

                opts = GenerateOptions(
                    category='random',
                    intro_id=None,
                    intro_path=intro_path,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                )

                png = render_intro_preview(opts)

                def update() -> None:
                    try:
                        photo = PhotoImage(file=str(png))
                        self._preview_photo = photo
                        self.preview_img_label.configure(image=photo, text='')
                        self.status_var.set('Preview ready')
                    except Exception as e:
                        messagebox.showerror('Preview failed', str(e))
                        self.status_var.set('Preview failed')

                self.after(0, update)
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Preview failed', str(e)))
                self.after(0, lambda: self.status_var.set('Preview failed'))
            finally:
                self.after(0, lambda: self.preview_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def on_generate(self) -> None:
        self.generate_btn.configure(state='disabled')
        self.status_var.set('Generating...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                image_paths = list(self.ordered_image_paths)
                if len(image_paths) < 3:
                    raise ValueError('Please select at least 3 images.')
                image_paths = image_paths[:15]

                music_path = (self.music_path_var.get() or '').strip() or None
                intro_path = (self.intro_path_var.get() or '').strip() or None

                if music_path and not Path(music_path).exists():
                    raise ValueError('Selected music file does not exist.')
                if intro_path and not Path(intro_path).exists():
                    raise ValueError('Selected intro file does not exist.')

                beat_raw = (self.beat_drop_var.get() or '').strip()
                beat_drop_time: float | None = None
                if beat_raw:
                    beat_drop_time = float(beat_raw)

                opts = GenerateOptions(
                    category='random',
                    music_id=None,
                    intro_id=None,
                    music_path=music_path,
                    intro_path=intro_path,
                    image_paths=image_paths,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                    image_count=len(image_paths),
                    beat_drop_time=beat_drop_time,
                )

                out = generate_video(opts)
                self.app.current_output = out
                self.after(0, lambda: self.status_var.set(f'Done: {out}'))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Generate failed', str(e)))
                self.after(0, lambda: self.status_var.set('Failed'))
            finally:
                self.after(0, lambda: self.generate_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def open_output_folder(self) -> None:
        try:
            os.startfile(str(paths.generated_dir()))
        except Exception as e:
            messagebox.showerror('Open folder failed', str(e))

    def open_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Open Video', 'Generate a video first.')
            return
        try:
            os.startfile(str(self.app.current_output))
        except Exception as e:
            messagebox.showerror('Open video failed', str(e))

    def export_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Export', 'Generate a video first.')
            return

        initial = settings.get_last_export_dir()
        dest_dir = filedialog.askdirectory(title='Export to folder', initialdir=str(initial))
        if not dest_dir:
            return

        dest_dir_p = Path(dest_dir)
        try:
            dest_dir_p.mkdir(parents=True, exist_ok=True)
            settings.set_last_export_dir(dest_dir_p)

            src = Path(self.app.current_output)
            dest = dest_dir_p / src.name
            shutil.copyfile(str(src), str(dest))
            messagebox.showinfo('Export', f'Exported to:\n{dest}')
        except Exception as e:
            messagebox.showerror('Export failed', str(e))


def main() -> None:
    def _excepthook(exc_type, exc, tb):
        if isinstance(exc, BaseException):
            _log_exception('unhandled exception', exc)
        try:
            messagebox.showerror('Unhandled Error', f'Unhandled error:\n\n{exc}')
        except Exception:
            pass

    sys.excepthook = _excepthook
    App().mainloop()


if __name__ == '__main__':
    main()

