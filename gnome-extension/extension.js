import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import Gio from 'gi://Gio';

const IFACE = '<node><interface name="org.urownkeyboard.InputSources">' +
    '<method name="GetCurrent"><arg type="s" direction="out"/><arg type="s" direction="out"/></method>' +
    '<method name="Activate"><arg type="s" direction="in"/><arg type="s" direction="in"/>' +
    '<arg type="b" direction="out"/></method></interface></node>';

export default class UokInputSourceBridge extends Extension {
    enable() {
        this._object = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._object.export(Gio.DBus.session, '/org/urownkeyboard/InputSources');
    }

    disable() {
        this._object?.unexport();
        this._object = null;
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
