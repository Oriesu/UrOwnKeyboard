import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';

// Experimental only: standard modifiers in both groups, no SetGroup actions.
const PROBE = 'uok_state_probe';
const REFERENCE = 'us+altgr-intl';
const MASK = Clutter.ModifierType;

function readPlan() {
    const path = GLib.build_filenamev([GLib.get_home_dir(), '.config',
        'teclado-indicador', 'profiles', 'state_probe.json']);
    const [ok, bytes] = GLib.file_get_contents(path);
    if (!ok)
        throw new Error('Cannot read state probe profile');
    const profile = JSON.parse(new TextDecoder().decode(bytes));
    if (profile.id !== 'state_probe' || profile.state_probe !== 'gnome-state-v1')
        throw new Error('Unknown state probe identity');
    const plan = profile.state_probe_plan;
    if (!plan)
        return null;
    if (!Array.isArray(plan.groups) || plan.groups.length > 2 ||
        !plan.states || typeof plan.states !== 'object')
        throw new Error('Invalid state probe group plan');
    for (const group of plan.groups) {
        const native = (group.layout === 'us' && group.variant === 'altgr-intl') ||
            (['de', 'fr'].includes(group.layout) && group.variant === '');
        const generated = group.layout === PROBE &&
            /^uok_shortcuts_[12]$/.test(group.variant);
        if (!native && !generated)
            throw new Error('Unknown shortcut group');
    }
    const names = ['ctrl', 'alt', 'super', 'shift', 'altgr'];
    for (let bits = 0; bits < 32; bits++) {
        const key = names.filter((_, i) => bits & (1 << i)).join('+');
        const index = plan.states[key];
        if (!Number.isInteger(index) || index < 0 || index > plan.groups.length ||
            ((bits & 16 || !(bits & 7)) && index !== 0))
            throw new Error('Invalid shortcut state mapping');
    }
    return plan;
}

function wantedGroup(mods, plan) {
    if (mods & MASK.MOD5_MASK)
        return 0;
    if (!plan)
        return mods & (MASK.CONTROL_MASK | MASK.MOD1_MASK |
            MASK.MOD4_MASK | MASK.SUPER_MASK) ? 1 : 0;
    const keys = [];
    if (mods & MASK.CONTROL_MASK) keys.push('ctrl');
    if (mods & MASK.MOD1_MASK) keys.push('alt');
    if (mods & (MASK.MOD4_MASK | MASK.SUPER_MASK)) keys.push('super');
    if (mods & MASK.SHIFT_MASK) keys.push('shift');
    return plan.states[keys.join('+')];
}

function layoutInfo(manager, id) {
    const [found, displayName, shortName, layout, variant] =
        manager._xkbInfo.get_layout_info(id);
    return found ? {id, displayName, shortName, layout, variant} : null;
}

export default class UokStateProbe extends Extension {
    enable() {
        const manager = KeyboardManager.getKeyboardManager();
        const sources = Keyboard.getInputSourceManager();
        const backend = global.backend;
        const keymap = global.stage.context.get_backend().get_default_seat().get_keymap();
        if (typeof manager.setUserLayouts !== 'function' ||
            typeof manager._doApply !== 'function' ||
            typeof manager.isExternal !== 'function' ||
            typeof backend.set_keymap_async !== 'function' ||
            manager.MAX_LAYOUTS_PER_GROUP !== 4 ||
            !layoutInfo(manager, REFERENCE) ||
            !MASK.MOD5_MASK)
            throw new Error('Unsupported GNOME keyboard manager or reference');

        const plan = readPlan();
        const state = {
            plan, enabled: true, manager, sources, backend, keymap,
            tail: Promise.resolve(), nativePending: 0,
            queued: false, last: null, failed: false,
        };
        this._state = state;
        const originalLayouts = manager.setUserLayouts;
        const originalApply = manager._doApply;
        state.originalLayouts = originalLayouts;
        state.originalApply = originalApply;

        const enqueue = operation => {
            const result = state.tail.then(operation);
            state.tail = result.catch(error => {
                logError(error, 'UOK state probe');
            });
            return result;
        };

        state.reconcile = () => {
            if (!state.enabled || state.failed || state.nativePending ||
                state.queued)
                return;
            if (sources.currentSource?.id !== PROBE ||
                manager._current?.id !== PROBE)
                return;
            state.queued = true;
            enqueue(async () => {
                if (!state.enabled || state.failed || state.nativePending ||
                    sources.currentSource?.id !== PROBE ||
                    manager._current?.id !== PROBE ||
                    manager.isExternal())
                    return;
                const description = manager._ourKeymapDescription;
                if (!description || description.is_locked())
                    return;
                const [, , mods] = global.get_pointer();
                const target = wantedGroup(mods, state.plan);
                if (state.last === target)
                    return;
                try {
                    // Same description: Mutter updates only the layout index.
                    await backend.set_keymap_async(description, target, null);
                    state.last = target;
                } catch (error) {
                    state.failed = true;
                    logError(error, 'UOK state probe suspended; select a native layout');
                }
            }).finally(() => {
                state.queued = false;
                if (state.enabled && !state.failed && !state.nativePending &&
                    sources.currentSource?.id === PROBE &&
                    manager._current?.id === PROBE &&
                    !manager.isExternal() && state.last !== null &&
                    state.last !== wantedGroup(global.get_pointer()[2], state.plan))
                    state.reconcile();
            }).catch(logError);
        };

        state.wrappedLayouts = function (ids) {
            if (!state.enabled || !ids.includes(PROBE))
                return originalLayouts.call(this, ids);
            const probe = layoutInfo(this, PROBE);
            const reference = layoutInfo(this, REFERENCE);
            if (!probe || !reference)
                return originalLayouts.call(this, ids);
            originalLayouts.call(this, ids.filter(id => id !== PROBE));
            probe.groupIndex = 0;
            const configured = state.plan ? state.plan.groups.map((group, i) => ({
                id: PROBE + '-shortcut-' + (i + 1),
                displayName: 'UOK shortcut group ' + (i + 1),
                shortName: 'uok', layout: group.layout, variant: group.variant,
            })) : [reference];
            probe.group = [probe, ...configured];
            configured.forEach((info, i) => {
                info.groupIndex = i + 1;
                info.group = probe.group;
            });
            this._layoutInfos[PROBE] = probe;
        };

        // Serialize native switches with outstanding experimental group
        // changes, so an old group request cannot replace a native map.
        state.wrappedApply = function (id) {
            state.nativePending++;
            return enqueue(async () => {
                try {
                    return await originalApply.call(this, id);
                } finally {
                    state.nativePending--;
                    state.last = null;
                    if (state.enabled) {
                        state.failed = false;
                        state.reconcile();
                    }
                }
            });
        };

        try {
            manager.setUserLayouts = state.wrappedLayouts;
            manager._doApply = state.wrappedApply;
            state.signal = keymap.connect('state-changed', state.reconcile);
            sources.reload();
        } catch (error) {
            this.disable();
            throw error;
        }
    }

    disable() {
        const state = this._state;
        if (!state)
            return;
        this._state = null;
        state.enabled = false;
        if (state.signal)
            state.keymap.disconnect(state.signal);
        const {manager, sources} = state;
        if (manager.setUserLayouts === state.wrappedLayouts)
            manager.setUserLayouts = state.originalLayouts;
        // Leave the native apply wrapper in place until outstanding requests
        // drain; reload enqueues the stock map behind them.
        if (manager._doApply === state.wrappedApply) {
            sources.reload();
            state.tail.then(() => {
                if (manager._doApply === state.wrappedApply)
                    manager._doApply = state.originalApply;
            }).catch(logError);
        }
    }
}
