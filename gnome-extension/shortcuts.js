import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';

// Generalization of the state probe. GNOME Shell private APIs are version
// dependent; a failure must leave the ordinary input-source bridge working.
const HEADER = '// UOK shortcut plan v1 ';
const MASK = Clutter.ModifierType;
const PROBES = new Set(['uok_state_probe', 'uok_ctrl_probe', 'uok_layers_probe']);
const MODS = ['ctrl', 'alt', 'super', 'shift', 'altgr'];

function readPlan(id) {
    if (!/^uok_[a-z0-9_]{1,100}$/.test(id) || PROBES.has(id))
        return null;
    const path = GLib.build_filenamev([GLib.get_user_config_dir(), 'xkb', 'symbols', id]);
    if (!GLib.file_test(path, GLib.FileTest.IS_REGULAR) ||
        GLib.file_test(path, GLib.FileTest.IS_SYMLINK))
        return null;
    const [ok, bytes] = GLib.file_get_contents(path);
    if (!ok)
        return null;
    const line = new TextDecoder().decode(bytes).split('\n', 1)[0];
    if (!line.startsWith(HEADER))
        return null;
    const plan = JSON.parse(line.slice(HEADER.length));
    if (plan.source !== id || !/^[a-f0-9]{64}$/.test(plan.token) ||
        !Array.isArray(plan.groups) || plan.groups.length > 2 ||
        !plan.states || typeof plan.states !== 'object')
        throw new Error('Invalid UOK shortcut plan for ' + id);
    for (const [i, group] of plan.groups.entries()) {
        const native = (group.layout === 'us' && group.variant === 'altgr-intl') ||
            (['de', 'fr'].includes(group.layout) && group.variant === '');
        const generated = group.layout === id &&
            group.variant === 'uok_sc_' + plan.token.slice(0, 16) + '_' + (i + 1);
        if (!native && !generated)
            throw new Error('Invalid UOK shortcut group for ' + id);
    }
    for (let bits = 0; bits < 32; bits++) {
        const key = MODS.filter((_, i) => bits & (1 << i)).join('+');
        const index = plan.states[key];
        if (!Number.isInteger(index) || index < 0 || index > plan.groups.length ||
            ((bits & 16 || !(bits & 7)) && index !== 0))
            throw new Error('Invalid UOK shortcut state mapping for ' + id);
    }
    return plan;
}

function wantedGroup(mods, plan) {
    if (mods & MASK.MOD5_MASK)
        return 0;
    const keys = [];
    if (mods & MASK.CONTROL_MASK) keys.push('ctrl');
    if (mods & MASK.MOD1_MASK) keys.push('alt');
    if (mods & (MASK.MOD4_MASK | MASK.SUPER_MASK)) keys.push('super');
    if (mods & MASK.SHIFT_MASK) keys.push('shift');
    return plan.states[keys.join('+')];
}

function layoutInfo(manager, id) {
    const [found, displayName, shortName, layout, variant] = manager._xkbInfo.get_layout_info(id);
    return found ? {id, displayName, shortName, layout, variant} : null;
}

export class ShortcutRuntime {
    enable() {
        const manager = KeyboardManager.getKeyboardManager();
        const sources = Keyboard.getInputSourceManager();
        const backend = global.backend;
        const keymap = global.stage.context.get_backend().get_default_seat().get_keymap();
        if (typeof manager.setUserLayouts !== 'function' ||
            typeof manager._doApply !== 'function' ||
            typeof manager.isExternal !== 'function' ||
            typeof backend.set_keymap_async !== 'function' ||
            manager.MAX_LAYOUTS_PER_GROUP !== 4 || !MASK.MOD5_MASK)
            throw new Error('Unsupported GNOME shortcut backend');

        const state = {
            enabled: true, manager, sources, backend, keymap,
            plans: new Map(), tail: Promise.resolve(), nativePending: 0,
            queued: false, last: null, failed: false,
        };
        this._state = state;
        const originalLayouts = manager.setUserLayouts;
        const originalApply = manager._doApply;
        state.originalLayouts = originalLayouts;
        state.originalApply = originalApply;

        const enqueue = operation => {
            const result = state.tail.then(operation);
            state.tail = result.catch(error => logError(error, 'UOK shortcuts'));
            return result;
        };
        const currentPlan = () => {
            const source = sources.currentSource;
            const id = source?.xkbId ?? source?.id;
            return id && manager._current?.id === id
                ? state.plans.get(id) : null;
        };
        state.reconcile = () => {
            if (!state.enabled || state.failed || state.nativePending ||
                state.queued || !currentPlan())
                return;
            state.queued = true;
            enqueue(async () => {
                const plan = currentPlan();
                if (!state.enabled || state.failed || state.nativePending || !plan ||
                    manager.isExternal())
                    return;
                const description = manager._ourKeymapDescription;
                if (!description || description.is_locked())
                    return;
                const target = wantedGroup(global.get_pointer()[2], plan);
                const identity = plan.token + ':' + target;
                if (state.last === identity)
                    return;
                try {
                    await backend.set_keymap_async(description, target, null);
                    state.last = identity;
                } catch (error) {
                    state.failed = true;
                    logError(error, 'UOK shortcuts suspended; select a native layout');
                }
            }).finally(() => {
                state.queued = false;
                const plan = currentPlan();
                if (state.enabled && !state.failed && !state.nativePending && plan &&
                    !manager.isExternal() && state.last !== null &&
                    state.last !== plan.token + ':' + wantedGroup(global.get_pointer()[2], plan))
                    state.reconcile();
            }).catch(logError);
        };

        state.wrappedLayouts = function (ids) {
            if (!state.enabled)
                return originalLayouts.call(this, ids);
            const plans = new Map(), descriptors = new Map();
            for (const id of ids) {
                try {
                    const plan = readPlan(id);
                    if (!plan)
                        continue;
                    const descriptor = layoutInfo(this, id);
                    if (!descriptor)
                        continue;
                    plans.set(id, plan);
                    descriptors.set(id, descriptor);
                } catch (error) {
                    logError(error, 'UOK ignored an invalid shortcut plan');
                }
            }
            originalLayouts.call(this, ids.filter(id => !plans.has(id)));
            for (const [id, plan] of plans) {
                const base = descriptors.get(id);
                base.groupIndex = 0;
                const groups = plan.groups.map((group, i) => ({
                    id: id + '-shortcut-' + (i + 1),
                    displayName: 'UOK shortcut group ' + (i + 1),
                    shortName: 'uok', layout: group.layout, variant: group.variant,
                }));
                base.group = [base, ...groups];
                groups.forEach((info, i) => {
                    info.groupIndex = i + 1;
                    info.group = base.group;
                });
                this._layoutInfos[id] = base;
            }
            state.plans = plans;
            state.last = null;
        };

        state.wrappedApply = function (id) {
            // Do not change the ordinary native path unless a managed map
            // is involved or an outstanding shortcut request must drain.
            if (state.plans.size === 0 && !state.queued && !state.nativePending) {
                state.last = null;
                return originalApply.call(this, id);
            }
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

    available() {
        const state = this._state;
        return !!state?.enabled &&
            state.manager.setUserLayouts === state.wrappedLayouts &&
            state.manager._doApply === state.wrappedApply;
    }

    reload() {
        if (!this.available())
            return false;
        this._state.sources.reload();
        return true;
    }

    token(id) {
        return this.available() && !this._state.failed
            ? this._state.plans.get(id)?.token ?? '' : '';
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
        if (manager._doApply === state.wrappedApply) {
            sources.reload();
            state.tail.then(() => {
                if (manager._doApply === state.wrappedApply)
                    manager._doApply = state.originalApply;
            }).catch(logError);
        }
    }
}
