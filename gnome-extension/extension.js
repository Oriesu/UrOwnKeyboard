import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import Gio from 'gi://Gio';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';
import { ShortcutRuntime } from './shortcuts.js';

const IFACE = '<node><interface name="org.urownkeyboard.InputSources">' +
    '<method name="GetCurrent"><arg type="s" direction="out"/><arg type="s" direction="out"/></method>' +
    '<method name="Activate"><arg type="s" direction="in"/><arg type="s" direction="in"/>' +
    '<arg type="b" direction="out"/></method>' +
    '<method name="ShortcutsAvailable"><arg type="b" direction="out"/></method>' +
    '<method name="ReloadShortcuts"><arg type="b" direction="out"/></method>' +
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
