"""Exercise the state/group routing logic without a real GNOME session."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from uok_backends import manual_shortcuts as compiler, profile_shortcuts as service

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node.js not installed (Shell routing simulation)")
class ShellRuntimeTests(unittest.TestCase):
    def test_multiple_profiles_and_native_fallback(self):
        original = 'default partial alphanumeric_keys xkb_symbols "basic" { include "us(dvorak)" };'
        config = {"version": 1, "reference": "qwerty", "bindings": []}
        data = {
            "uok_first": compiler.build_publication(
                original, service.bind(config, "Ctrl+H", "Ctrl+Z", True), "uok_first", verify=False),
            "uok_second": compiler.build_publication(
                original, service.bind(config, "Alt+H", "Alt+X", True), "uok_second", verify=False),
        }
        code = (ROOT / "gnome-extension/shortcuts.js").read_text()
        code = "\n".join(line for line in code.splitlines() if not line.startswith("import "))
        code = code.replace("export class ShortcutRuntime", "class ShortcutRuntime")
        setup = """
const assert = (condition, message) => { if (!condition) throw Error(message); };
const Clutter = {ModifierType: {MOD5_MASK: 16, CONTROL_MASK: 1, MOD1_MASK: 2,
    MOD4_MASK: 4, SUPER_MASK: 4, SHIFT_MASK: 8}};
const GLib = {get_user_config_dir: () => '/test',
    build_filenamev: p => p.join('/'), FileTest: {IS_REGULAR: 1, IS_SYMLINK: 2},
    file_test: (p, mode) => mode === 1 && Object.hasOwn(files, p.split('/').pop()),
    file_get_contents: p => [true, new TextEncoder().encode(files[p.split('/').pop()])]};
const calls = [];
const manager = {
    MAX_LAYOUTS_PER_GROUP: 4,
    _xkbInfo: {get_layout_info: id => [true,id,id,id,'']},
    _layoutInfos: {},
    setUserLayouts(ids) { this._layoutInfos = Object.fromEntries(ids.map(id => [id, {id}])); },
    async _doApply(id) {this._current = {id}; calls.push(['native',id]);},
    isExternal: () => false, _ourKeymapDescription: {is_locked: () => false}
};
let ids = ['es','uok_first','uok_second','de'];
const sources = {currentSource: {type:'xkb',id:'es'}, reload: () => manager.setUserLayouts(ids)};
const KeyboardManager = {getKeyboardManager: () => manager};
const Keyboard = {getInputSourceManager: () => sources};
let notify;
const keymap = {connect: (_, callback) => {notify=callback;return 1;},disconnect: () => {}};
global.stage = {context:{get_backend:()=>({get_default_seat:()=>({get_keymap:()=>keymap})})}};
global.backend = {set_keymap_async: async (_,target) => calls.push(['group',target])};
let mods = 0;
global.get_pointer = () => [0,0,mods];
const logError = e => { throw e; };
"""
        check = """
const runtime = new ShortcutRuntime();
runtime.enable();
const settle = () => new Promise(resolve => setImmediate(resolve));
assert(runtime.available(), 'runtime available');
assert(manager._layoutInfos.uok_first.group.length === 3, 'first has two private groups');
assert(manager._layoutInfos.uok_second.group.length === 3, 'second has two private groups');
assert(manager._layoutInfos.es.group === undefined, 'native layout untouched');
assert(runtime.token('uok_first') !== runtime.token('uok_second'), 'tokens are profile-specific');
for (const [id, mask] of [['uok_first',1],['uok_second',2]]) {
    mods=0;
    sources.currentSource={type:'xkb',id};
    await manager._doApply(id);
    await settle();
    const plan=readPlan(id);
    mods=mask; notify(); await settle();
    assert(calls.at(-1)[1] === plan.states[mask===1?'ctrl':'alt'], 'uses its own plan');
    mods=16; notify(); await settle();
    assert(calls.at(-1)[1] === 0, 'AltGr uses original');
}
sources.currentSource={type:'xkb',id:'es'};
await manager._doApply('es');
await settle();
const count=calls.length;
mods=1; notify(); await settle();
assert(calls.length===count, 'native source not remapped');
delete files.uok_first;
assert(runtime.reload(), 'reload');
assert(runtime.token('uok_first') === '', 'removed publication has no plan');
runtime.disable();
await settle();
assert(manager._layoutInfos.uok_second.group === undefined, 'normal maps restored');
"""
        script = "const files=" + json.dumps(data) + ";\n" + setup + code + "\n" + check
        result = subprocess.run(["node", "--input-type=module"], input=script, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_refresh_replaces_both_stale_catalogue_references(self):
        code = (ROOT / "gnome-extension/extension.js").read_text()
        code = "\n".join(line for line in code.splitlines() if not line.startswith("import "))
        code = code.replace("export default class", "class")
        setup = """
const assert = (condition, message) => { if (!condition) throw Error(message); };
const Extension = class {};
const Config = {PACKAGE_VERSION: '50.0'};
const known = new Set(['es','de']);
const current = {type:'xkb',id:'es'};
const old = {get_layout_info: id => [known.has(id),id,id,id,'']};
const fresh = new Set(['es','de','uok_new']);
const GnomeDesktop = {XkbInfo: class {
    get_layout_info(id) { return [fresh.has(id),id,id,id,'']; }
}};
const keyboard = {_xkbInfo:old};
let reloads=0;
const sources = {_xkbInfo:old, inputSources:{0:current}, currentSource:current,
    _settings:{inputSources:[current]}, reload() {
        reloads++;
        this.inputSources = Object.fromEntries(this._settings.inputSources
            .filter(s => this._xkbInfo.get_layout_info(s.id)[0])
            .map((s,i) => [i,s]));
    }};
const Keyboard = {getInputSourceManager:()=>sources};
const KeyboardManager = {getKeyboardManager:()=>keyboard};
const logError = e => { throw e; };
"""
        check = """
const bridge = new UokInputSourceBridge();
assert(!bridge.SourceAvailable('uok_new'), 'source initially hidden');
assert(bridge.RefreshSource('uok_new'), 'new registry discovered');
assert(reloads===0, 'not configured: no reload or selection');
assert(sources._xkbInfo===keyboard._xkbInfo && sources._xkbInfo!==old, 'both caches refreshed');
assert(sources.currentSource===current, 'current untouched');
// Model the already-configured but filtered source that the user reported.
sources._settings.inputSources.push({type:'xkb',id:'uok_new'});
assert(bridge.RefreshSource('uok_new'), 'already configured new source refreshed');
assert(reloads===1 && bridge.SourceAvailable('uok_new'), 'native selector now includes source');
assert(sources.currentSource===current, 'current remains native');
const existing=sources._xkbInfo;
fresh.delete('es');
assert(!bridge.RefreshSource('uok_new'), 'refuses a catalogue that loses native sources');
assert(sources._xkbInfo===existing && keyboard._xkbInfo===existing, 'unchanged on rejection');
assert(!bridge.RefreshSource('uok_missing'), 'missing layout refused');
"""
        result = subprocess.run(["node", "--input-type=module"], input=setup + code + check,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
