import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';

// GNOME Shell 50.1 experiment only. Never register the reference as a source.
const PROBE = 'uok_group_probe';
const REFERENCE = 'us';

function layoutInfo(manager, id) {
    const [found, displayName, shortName, layout, variant] =
        manager._xkbInfo.get_layout_info(id);
    return found ? {id, displayName, shortName, layout, variant} : null;
}

export default class UokGroupProbe extends Extension {
    enable() {
        const manager = KeyboardManager.getKeyboardManager();
        if (typeof manager.setUserLayouts !== 'function' ||
            typeof manager._buildGroupStrings !== 'function' ||
            !manager._xkbInfo || manager.MAX_LAYOUTS_PER_GROUP !== 4)
            throw new Error('Unsupported GNOME keyboard manager');

        const original = manager.setUserLayouts;
        const wrapped = function (ids) {
            if (!ids.includes(PROBE))
                return original.call(this, ids);
            const probe = layoutInfo(this, PROBE);
            const reference = layoutInfo(this, REFERENCE);
            if (!probe || !reference)
                return original.call(this, ids);

            // The original method retains normal grouping for native sources.
            original.call(this, ids.filter(id => id !== PROBE));
            probe.groupIndex = 0;
            reference.groupIndex = 1;
            probe.group = [probe, reference];
            reference.group = probe.group;
            // Do not insert reference in _layoutInfos: the native source
            // manager must never be able to select it as an extra source.
            this._layoutInfos[PROBE] = probe;
        };
        this._manager = manager;
        this._original = original;
        this._wrapped = wrapped;
        manager.setUserLayouts = wrapped;
        try {
            Keyboard.getInputSourceManager().reload();
        } catch (error) {
            manager.setUserLayouts = original;
            this._manager = null;
            throw error;
        }
    }

    disable() {
        if (!this._manager)
            return;
        if (this._manager.setUserLayouts === this._wrapped) {
            this._manager.setUserLayouts = this._original;
            Keyboard.getInputSourceManager().reload();
        }
        this._manager = null;
        this._original = null;
        this._wrapped = null;
    }
}
