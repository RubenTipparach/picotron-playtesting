#!/usr/bin/env python3
"""patch_export.py <index.html> - let the web player boot carts over ~500 KB.

Picotron 0.3.0e's page hands the cart (p64cart_str, hex) to the player through
an emscripten ccall "string" argument, which is copied onto the 1 MB wasm
stack: past ~1M characters the tab crashes at boot, before the cart runs. Put
that copy on the heap instead. Leaves the page alone if a later Picotron no
longer has the call, but then refuses a cart that would have needed it.
"""
import re
import sys

OLD = b'Module.ccall("extract_embedded_rom","number",["string"],[p64cart_str])'
NEW = (b'{var n_=p64cart_str.length+1,p_=_malloc(n_);stringToUTF8(p64cart_str,p_,n_);'
       b'Module.ccall("extract_embedded_rom","number",["number"],[p_]);_free(p_)}')

path = sys.argv[1]
page = open(path, "rb").read()
m = re.search(rb'p64cart_str="([0-9a-f]*)"', page)
size = len(m.group(1)) if m else 0
if page.count(OLD) == 1:
    open(path, "wb").write(page.replace(OLD, NEW))
    print(f"cart string {size} chars, moved off the wasm stack")
elif size > 1_000_000:
    sys.exit(f"cart string is {size} chars and the page's loader is not the one this patch knows: it may crash at boot")
else:
    print(f"cart string {size} chars; loader not recognised, left alone")
