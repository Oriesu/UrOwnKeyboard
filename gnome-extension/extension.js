import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import Gio from 'gi://Gio';
import IBus from 'gi://IBus';
import * as IBusManager from 'resource:///org/gnome/shell/misc/ibusManager.js';
import GnomeDesktop from 'gi://GnomeDesktop';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';
import { ShortcutRuntime } from './shortcuts.js';
import { NativePanel } from './panel.js';

const IFACE = '<node><interface name="org.urownkeyboard.InputSources">' +
    '<method name="GetCurrent"><arg type="s" direction="out"/><arg type="s" direction="out"/></method>' +
    '<method name="Activate"><arg type="s" direction="in"/><arg type="s" direction="in"/>' +
    '<arg type="b" direction="out"/></method>' +
    '<method name="ActivateIME"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>' +
    '<method name="GetIMELayout"><arg type="s" direction="out"/></method>' +
    '<method name="GetIMEProperties"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>' +
    '<method name="SetIMEProperty"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>' +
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
        this._imeLayouts = new Map();
        const sources = Keyboard.getInputSourceManager();
        this._imeSourcesChanged = sources.connect('sources-changed', () => {
            const all = Object.values(sources.inputSources ?? {});
            for (const source of all) {
                const layout = this._imeLayouts.get(source.id);
                if (source.type === 'ibus' && layout &&
                    all.some(s => s.type === 'xkb' && s.id === layout))
                    source.xkbId = layout;
            }
        });
        this._object = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._object.export(Gio.DBus.session, '/org/urownkeyboard/InputSources');
        if (Config.PACKAGE_VERSION.split('.')[0] === '50') {
            try {
                this._panel = new NativePanel();
                this._panel.enable();
            } catch (error) {
                this._panel?.disable();
                this._panel = null;
                logError(error, 'UOK native panel unavailable');
            }
        }
    }

    disable() {
        this._panel?.disable();
        this._panel = null;
        const sources = Keyboard.getInputSourceManager();
        if (this._imeSourcesChanged)
            sources.disconnect(this._imeSourcesChanged);
        this._imeSourcesChanged = null;
        if (this._imeLayouts?.size) {
            for (const source of Object.values(sources.inputSources ?? {})) {
                if (source.type === 'ibus' && this._imeLayouts.has(source.id) &&
                    typeof source._getXkbId === 'function')
                    source.xkbId = source._getXkbId();
            }
            this._imeLayouts.clear();
            sources.reload();
        }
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

    ActivateIME(id, layout) {
        // GNOME 50's native source manager applies source.xkbId independently
        // of the IBus engine ID. Keep the existing XKB source, never intercept keys.
        if (Config.PACKAGE_VERSION.split('.')[0] !== '50')
            return false;
        const manager = Keyboard.getInputSourceManager();
        const keyboard = KeyboardManager.getKeyboardManager();
        const all = Object.values(manager.inputSources ?? {});
        const source = all.find(s => s.type === 'ibus' && s.id === id);
        const base = all.find(s => s.type === 'xkb' && s.id === layout);
        if (!source || !base || typeof source.xkbId !== 'string' ||
            typeof keyboard.setUserLayouts !== 'function')
            return false;
        const previous = source.xkbId;
        const previousLayout = this._imeLayouts.get(id);
        try {
            source.xkbId = base.xkbId;
            this._imeLayouts.set(id, base.xkbId);
            keyboard.setUserLayouts([...new Set(all.map(s => s.xkbId))]);
            source.activate(true);
            return true;
        } catch (error) {
            source.xkbId = previous;
            if (previousLayout)
                this._imeLayouts.set(id, previousLayout);
            else
                this._imeLayouts.delete(id);
            keyboard.setUserLayouts([...new Set(all.map(s => s.xkbId))]);
            logError(error, 'UOK IME layout activation failed');
            return false;
        }
    }

    GetIMELayout() {
        const source = Keyboard.getInputSourceManager()?.currentSource;
        return source?.type === 'ibus' &&
            this._imeLayouts.get(source.id) === source.xkbId ? source.xkbId : '';
    }

    _imeProperties(id) {
        const source = Keyboard.getInputSourceManager()?.currentSource;
        if (source?.type !== 'ibus' || source.id !== id)
            return null;
        const result = [];
        const visit = (list, path, depth, enabled) => {
            if (!list || depth > 8)
                return;
            for (let i = 0; i < 256; i++) {
                const prop = list.get(i);
                if (!prop)
                    break;
                if (!prop.get_visible())
                    continue;
                const label = prop.get_label()?.get_text() || prop.get_key();
                const type = prop.get_prop_type();
                const sensitive = enabled && prop.get_sensitive();
                if (type === IBus.PropType.MENU) {
                    visit(prop.get_sub_props(), [...path, label], depth + 1, sensitive);
                } else if (sensitive && (type === IBus.PropType.RADIO || type === IBus.PropType.TOGGLE)) {
                    result.push({key: prop.get_key(), label: [...path, label].join(' · '),
                        type: type === IBus.PropType.RADIO ? 'radio' : 'toggle',
                        checked: prop.get_state() === IBus.PropState.CHECKED});
                }
            }
        };
        visit(source.properties, [], 0, true);
        return result;
    }

    GetIMEProperties(id) {
        try {
            return JSON.stringify(this._imeProperties(id));
        } catch (error) {
            logError(error, 'UOK IME properties unavailable');
            return 'null';
        }
    }

    SetIMEProperty(id, key) {
        try {
            const property = this._imeProperties(id)?.find(p => p.key === key);
            if (!property)
                return false;
            if (property.type === 'radio' && property.checked)
                return true;
            const state = property.type === 'toggle' && property.checked
                ? IBus.PropState.UNCHECKED : IBus.PropState.CHECKED;
            IBusManager.getIBusManager().activateProperty(key, state);
            return true;
        } catch (error) {
            logError(error, 'UOK IME property change failed');
            return false;
        }
    }

    Activate(kind, id) {
        const manager = Keyboard.getInputSourceManager();
        const source = Object.values(manager?.inputSources ?? {}).find(
            item => item && item.type === kind && item.id === id);
        if (!source || typeof source.activate !== 'function')
            return false;
        if (manager.currentSource !== source || kind === 'ibus')
            source.activate();
        return true;
    }
}
