"""Isolated native parser check for a generated m17n input method."""
import ctypes as C
from ctypes.util import find_library
import sys


def main(name, keys=()):
    library = find_library("m17n")
    if not library:
        raise RuntimeError("libm17n no está instalada.")
    m = C.CDLL(library)
    ptr = C.c_void_p
    def function(name, result, *args):
        f = getattr(m, name)
        f.restype, f.argtypes = result, list(args)
        return f
    init = function("m17n_init", None)
    fini = function("m17n_fini", None)
    sym = function("msymbol", ptr, C.c_char_p)
    open_im = function("minput_open_im", ptr, ptr, ptr, ptr)
    create = function("minput_create_ic", ptr, ptr, ptr)
    destroy = function("minput_destroy_ic", None, ptr)
    close = function("minput_close_im", None, ptr)
    init()
    try:
        im = open_im(sym(b"t"), sym(name.encode("ascii")), None)
        if not im:
            raise RuntimeError("No se pudo cargar el archivo MIM.")
        try:
            ic = create(im, None)
            if not ic:
                raise RuntimeError("No se pudo crear el contexto de composición.")
            try:
                if keys:
                    filtered = function("minput_filter", C.c_int, ptr, ptr, ptr)
                    lookup = function("minput_lookup", C.c_int, ptr, ptr, ptr, ptr)
                    mtext = function("mtext", ptr)
                    length = function("mtext_len", C.c_int, ptr)
                    char = function("mtext_ref_char", C.c_int, ptr, C.c_int)
                    unref = function("m17n_object_unref", C.c_int, ptr)
                    output = []
                    for key in keys:
                        symbol = sym(key.encode("ascii"))
                        if not filtered(ic, symbol, None):
                            mt = mtext()
                            try:
                                lookup(ic, symbol, None, mt)
                                output.extend(chr(char(mt, i)) for i in range(length(mt)))
                            finally:
                                unref(mt)
                    print("".join(output))
            finally:
                destroy(ic)
        finally:
            close(im)
    finally:
        fini()


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2:])
    except (RuntimeError, OSError, AttributeError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
