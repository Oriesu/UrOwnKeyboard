import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Atk from 'gi://Atk';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const NAME = 'org.urownkeyboard.Indicator';
const PATH = '/org/urownkeyboard/Indicator';

// Only mirrors UOK's menu. No modifications to other indicators, Shell
// extensions, keyboard devices, or system configuration.
export class NativePanel {
    enable() {
        this._enabled = true;
        this._serial = 0;
        this._watch = Gio.bus_watch_name_on_connection(Gio.DBus.session, NAME,
            Gio.BusNameWatcherFlags.NONE,
            (_bus, _name, owner) => this._appeared(owner),
            () => this._vanished());
    }

    _call(owner, method, parameters, signature, callback = null) {
        Gio.DBus.session.call(owner, PATH, NAME, method, parameters,
            new GLib.VariantType(signature), Gio.DBusCallFlags.NONE, 3000, null,
            (connection, result) => {
                try {
                    const value = connection.call_finish(result).deepUnpack();
                    callback?.(value);
                } catch (error) {
                    callback?.(null);
                }
            });
    }

    _appeared(owner) {
        this._vanished();
        this._owner = owner;
        this._subscription = Gio.DBus.session.signal_subscribe(owner, NAME,
            'MenuChanged', PATH, null, Gio.DBusSignalFlags.NONE, () => this._refresh());
        this._refresh();
    }

    _vanished() {
        this._serial++;
        if (this._subscription)
            Gio.DBus.session.signal_unsubscribe(this._subscription);
        this._subscription = null;
        this._owner = null;
        this._button?.destroy();
        this._button = null;
    }

    _refresh() {
        const owner = this._owner;
        if (!this._enabled || !owner)
            return;
        const serial = ++this._serial;
        this._call(owner, 'GetMenu', null, '(s)', value => {
            if (!this._enabled || owner !== this._owner || serial !== this._serial)
                return;
            try {
                const data = JSON.parse(value?.[0] ?? '');
                if (typeof data.generation !== 'string' || !Array.isArray(data.rows))
                    throw new Error('Invalid UOK menu');
                this._render(data);
                this._call(owner, 'SetPresented', new GLib.Variant('(b)', [true]), '(b)', reply => {
                    if (!reply?.[0] && owner === this._owner && serial === this._serial) {
                        this._button?.destroy();
                        this._button = null;
                    }
                });
            } catch (error) {
                this._button?.destroy();
                this._button = null;
                this._call(owner, 'SetPresented', new GLib.Variant('(b)', [false]), '(b)');
                logError(error, 'UOK native menu unavailable; preserving AppIndicator');
            }
        });
    }

    _render(data) {
        if (!this._button) {
            this._button = new PanelMenu.Button(0.0, 'UrOwnKeyboard');
            this._button.add_child(new St.Icon({
                icon_name: 'input-keyboard-symbolic', style_class: 'system-status-icon',
            }));
            Main.panel.addToStatusArea('uok-native-indicator', this._button, 0, 'right');
        }
        this._button.menu.removeAll();
        const owner = this._owner;
        const invoke = (action, close = true) => {
            if (owner !== this._owner || typeof action !== 'string')
                return;
            if (close)
                this._button?.menu.close();
            this._call(owner, 'Invoke', new GLib.Variant('(ss)', [data.generation, action]), '(b)',
                result => {
                    if (!result?.[0] && owner === this._owner)
                        this._refresh();
                });
        };
        const add = (menu, rows, depth = 0) => {
            if (depth > 8 || rows.length > 2000)
                throw new Error('Invalid UOK menu size');
            for (const row of rows) {
                let item;
                switch (row.kind) {
                case 'separator':
                    item = new PopupMenu.PopupSeparatorMenuItem();
                    break;
                case 'submenu':
                    item = new PopupMenu.PopupSubMenuMenuItem(row.label);
                    add(item.menu, row.rows, depth + 1);
                    item.setSensitive(row.enabled);
                    break;
                case 'ime':
                    // Two separate actions in one native row: label opens
                    // the manager; the right-hand switch controls composition.
                    item = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
                    const label = new St.Button({
                        child: new St.Label({text: row.label, x_align: Clutter.ActorAlign.START, opacity: 230}),
                        x_expand: true, x_align: Clutter.ActorAlign.FILL,
                        reactive: row.enabled, can_focus: row.enabled, track_hover: true,
                        accessible_name: row.label,
                    });
                    label.connect('clicked', () => invoke(row.action));
                    item.add_child(label);
                    const visual = new PopupMenu.Switch(Boolean(row.checked));
                    // The button owns the click so the visual state only
                    // changes after the Python service reports actual state.
                    visual.reactive = false;
                    const toggle = new St.Button({
                        child: visual, x_align: Clutter.ActorAlign.END,
                        reactive: Boolean(row.toggleEnabled), can_focus: Boolean(row.toggleEnabled),
                        track_hover: true, accessible_name: 'Activar o desactivar método de entrada',
                        accessible_role: Atk.Role.CHECK_BOX,
                    });
                    if (row.checked)
                        toggle.add_accessible_state(Atk.StateType.CHECKED);
                    toggle.connect('clicked', () => {
                        toggle.reactive = false;
                        invoke(row.toggle, false);
                    });
                    item.add_child(toggle);
                    item.label_actor = label;
                    break;
                case 'action':
                    item = new PopupMenu.PopupMenuItem(row.label);
                    item.setSensitive(row.enabled);
                    item.connect('activate', () => invoke(row.action));
                    break;
                default:
                    throw new Error('Unknown UOK menu row');
                }
                menu.addMenuItem(item);
            }
        };
        add(this._button.menu, data.rows);
    }

    disable() {
        this._enabled = false;
        if (this._owner)
            this._call(this._owner, 'SetPresented', new GLib.Variant('(b)', [false]), '(b)');
        if (this._watch)
            Gio.bus_unwatch_name(this._watch);
        this._watch = null;
        this._vanished();
    }
}
