import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import Gio from 'gi://Gio';
import GnomeDesktop from 'gi://GnomeDesktop';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';
import { ShortcutRuntime } from './shortcuts.js';

const IFACE = '<node><interface name="org.urownkeyboard.InputSources">' +
    '<method name="GetCurrent"><arg type="s" direction="out"/><arg type="s" direction="out"/></method>' +
    '<method name="Activate"><arg type="s" direction="in"/><arg type="s" direction="in"/>' +
    '<arg type="b" direction="out"/></method>' +
    '<method name="ShortcutsAvailable"><arg type="b" direction="out"/></method>' +
    '<method name="ReloadShortcuts"><arg type="b" direction="out"/></method>' +
    '<method name="RefreshSource"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>' +
    '<method name="SourceAvailable"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>' +
    '<method name="HasInputSource"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>' +
    '<method name="ShortcutToken"><arg type="s" direction="in"/>' +
    '<arg type="s" direction="out"/></method></interface></node>';

export default class UokInputSourceBridge extends Extension {
    enable() {
        // The asynchronous state backend has only been exercised on Shell 50.
        // Other Shell versions retain the ordinary source bridge.
        if (Config.PACKAGE_VERSION.split('.')[0] === '50') {
            try {
                this._shortcuts = new ShortcutRuntime();
                this._shortcuts.enable();
            } catch (error) {
                this._shortcuts = null;
                logError(error, 'UOK shortcut backend unavailable');
            }
        }
        this._object = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._object.export(Gio.DBus.session, '/org/urownkeyboard/InputSources');
    }

    disable() {
        this._object?.unexport();
        this._object = null;
        this._shortcuts?.disable();
        this._shortcuts = null;
    }

    ShortcutsAvailable() {
        return this._shortcuts?.available() ?? false;
    }

    ReloadShortcuts() {
        try {
            return this._shortcuts?.reload() ?? false;
        } catch (error) {
            logError(error, 'UOK shortcut refresh failed');
            return false;
        }
    }

    ShortcutToken(id) {
        return this._shortcuts?.token(id) ?? '';
    }

    SourceAvailable(id) {
        return this.HasInputSource('xkb', id);
    }

    HasInputSource(kind, id) {
        const sources = Keyboard.getInputSourceManager();
        return Object.values(sources?.inputSources ?? {}).some(
            source => source?.type === kind && source.id === id);
    }

    RefreshSource(id) {
        // Shell 50 keeps the same lazily parsed GnomeDesktop.XkbInfo in
        // both managers, even after reload(). Replace both references with
        // a fresh catalogue only when the requested UOK layout is found.
        if (Config.PACKAGE_VERSION.split('.')[0] !== '50' ||
            !/^uok_[a-z0-9_]{1,100}$/.test(id))
            return false;
        const sources = Keyboard.getInputSourceManager();
        const keyboard = KeyboardManager.getKeyboardManager();
        if (!sources?._xkbInfo || !keyboard?._xkbInfo ||
            typeof sources.reload !== 'function')
            return false;
        const previousSources = sources._xkbInfo;
        const previousKeyboard = keyboard._xkbInfo;
        try {
            const fresh = new GnomeDesktop.XkbInfo();
            const [found, , , layout, variant] = fresh.get_layout_info(id);
            if (!found || layout !== id || variant)
                return false;
            // Do not discard any currently known native XKB source or
            // substitute a different layout behind an existing source ID.
            for (const source of Object.values(sources.inputSources ?? {})) {
                if (source.type !== 'xkb')
                    continue;
                const old = previousSources.get_layout_info(source.id);
                const next = fresh.get_layout_info(source.id);
                if (!next[0] || old[3] !== next[3] || old[4] !== next[4])
                    return false;
            }
            sources._xkbInfo = fresh;
            keyboard._xkbInfo = fresh;
            // When the source is not configured yet, do not reload or
            // change selection; the subsequent settings signal uses fresh.
            if (sources._settings?.inputSources?.some(s => s.type === 'xkb' && s.id === id)
                && !this.SourceAvailable(id))
                sources.reload();
            return true;
        } catch (error) {
            sources._xkbInfo = previousSources;
            keyboard._xkbInfo = previousKeyboard;
            logError(error, 'UOK source catalogue refresh failed');
            return false;
        }
    }

    GetCurrent() {
        const source = Keyboard.getInputSourceManager()?.currentSource;
        return [source?.type ?? '', source?.id ?? ''];
    }

    Activate(kind, id) {
        const manager = Keyboard.getInputSourceManager();
        const source = Object.values(manager?.inputSources ?? {}).find(
            item => item && item.type === kind && item.id === id);
        if (!source || typeof source.activate !== 'function')
            return false;
        if (manager.currentSource !== source)
            source.activate();
        return true;
    }
}
